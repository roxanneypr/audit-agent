"""Reusable agent primitives: a tool-calling loop and tool-based structured output."""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool
from pydantic import BaseModel, TypeAdapter, ValidationError

from audit_agent.graph.state import AgentStep

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)
MAX_TOOL_RESULT_CHARS = 12_000


@dataclass
class ToolResult:
    name: str
    args: dict[str, Any]
    output: Any = None
    error: str | None = None


@dataclass
class ToolLoopResult:
    messages: list[BaseMessage]
    results: list[ToolResult] = field(default_factory=list)
    trace: list[AgentStep] = field(default_factory=list)

    @property
    def errors(self) -> list[str]:
        return [f"{r.name}: {r.error}" for r in self.results if r.error]

    def outputs(self, tool_name: str) -> list[Any]:
        return [r.output for r in self.results if r.name == tool_name and r.error is None]


def _serialize(output: Any) -> str:
    try:
        text = TypeAdapter(type(output)).dump_json(output, exclude_none=True).decode()
    except Exception:
        text = json.dumps(output, default=str)
    if len(text) > MAX_TOOL_RESULT_CHARS:
        text = text[:MAX_TOOL_RESULT_CHARS] + "...[truncated]"
    return text


async def _run_tool(tool: BaseTool | None, call: dict[str, Any]) -> tuple[ToolResult, ToolMessage]:
    name, args, call_id = call["name"], call.get("args") or {}, call["id"]
    if tool is None:
        result = ToolResult(name, args, error=f"Unknown tool {name!r}")
    else:
        try:
            result = ToolResult(name, args, output=await tool.ainvoke(args))
        except Exception as exc:  # report tool failures back to the LLM instead of crashing
            result = ToolResult(name, args, error=f"{type(exc).__name__}: {exc}")
    content = _serialize(result.output) if result.error is None else f"ERROR: {result.error}"
    return result, ToolMessage(content=content, tool_call_id=call_id, name=name)


async def run_tool_loop(
    llm: BaseChatModel,
    tools: list[BaseTool],
    messages: list[BaseMessage],
    *,
    agent_name: str,
    max_iterations: int = 6,
) -> ToolLoopResult:
    """Let the LLM call tools until it answers without a tool call (or hits the limit).

    Parallel tool calls from one LLM turn run concurrently.
    """
    by_name = {t.name: t for t in tools}
    bound = llm.bind_tools(tools)
    history = list(messages)
    loop = ToolLoopResult(messages=history)

    for _ in range(max_iterations):
        ai: AIMessage = await bound.ainvoke(history)
        history.append(ai)
        if not ai.tool_calls:
            break
        executed = await asyncio.gather(
            *(_run_tool(by_name.get(call["name"]), call) for call in ai.tool_calls)
        )
        for result, tool_message in executed:
            logger.info(
                "[%s] tool %s %s",
                agent_name,
                result.name,
                "ERROR " + result.error if result.error else "ok",
            )
            history.append(tool_message)
            loop.results.append(result)
            loop.trace.append(
                AgentStep(
                    agent=agent_name,
                    action=result.name,
                    detail=result.error or json.dumps(result.args, default=str)[:300],
                    ok=result.error is None,
                )
            )
    else:
        loop.trace.append(
            AgentStep(agent=agent_name, action="max_iterations", detail="stopped", ok=False)
        )
    return loop


class StructuredOutputError(ValueError):
    pass


async def structured_output(
    llm: BaseChatModel,
    schema: type[T],
    messages: list[BaseMessage],
    *,
    instruction: str | None = None,
    attempts: int = 2,
) -> T:
    """Force a single tool call whose arguments are validated as `schema`.

    Uses forced tool choice, which behaves the same way on OpenAI and Anthropic. A missing or
    invalid call is retried, with the validation error fed back to the model.
    """
    history = list(messages)
    if instruction:
        history.append(HumanMessage(content=instruction))
    bound = llm.bind_tools([schema], tool_choice=schema.__name__)
    problem = ""
    for attempt in range(1, attempts + 1):
        ai: AIMessage = await bound.ainvoke(history)
        calls = [c for c in ai.tool_calls if c["name"] == schema.__name__]
        if calls:
            try:
                return schema.model_validate(calls[0]["args"])
            except ValidationError as exc:
                details = "; ".join(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:5]
                )
                problem = f"invalid arguments ({exc.error_count()} errors: {details})"
                feedback = f"Your {schema.__name__} call was invalid:\n{exc}\nCall it again."
        else:
            finish = ai.response_metadata.get("finish_reason") or ai.response_metadata.get(
                "stop_reason"
            )
            invalid = "; ".join(str(c.get("error"))[:200] for c in ai.invalid_tool_calls)
            usage = (ai.usage_metadata or {}).get("output_tokens")
            problem = (
                f"no tool call (finish_reason={finish}, output_tokens={usage}"
                f"{', ' + invalid if invalid else ''})"
            )
            feedback = f"You must respond by calling the {schema.__name__} tool."
        logger.warning("%s attempt %d/%d failed: %s", schema.__name__, attempt, attempts, problem)
        # Feed the failure back as a new user turn (no dangling tool calls in history).
        history = [*history, HumanMessage(content=feedback)]
    raise StructuredOutputError(f"LLM did not return a valid {schema.__name__}: {problem}")
