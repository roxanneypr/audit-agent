"""Test doubles: a scripted tool-calling chat model and canned tool outputs."""

import itertools
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import Field

_ids = itertools.count(1)


def tool_call(name: str, /, **args: Any) -> dict[str, Any]:
    return {"name": name, "args": args, "id": f"call_{next(_ids)}", "type": "tool_call"}


def ai_calls(*calls: dict[str, Any]) -> AIMessage:
    """An assistant turn that requests one or more tool calls."""
    return AIMessage(content="", tool_calls=list(calls))


def ai_text(text: str) -> AIMessage:
    return AIMessage(content=text)


class ScriptedChatModel(BaseChatModel):
    """Returns pre-scripted AIMessages in order and records every request it receives.

    `bind_tools` is supported, so production code paths (tool loops, forced tool choice)
    run unchanged against it.
    """

    responses: list[AIMessage]
    requests: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], tool_choice=tool_choice)

    def _generate(
        self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs: Any
    ) -> ChatResult:
        self.requests.append(
            {
                "messages": messages,
                "tools": [t["function"]["name"] for t in kwargs.get("tools") or []],
                "tool_choice": kwargs.get("tool_choice"),
            }
        )
        if not self.responses:
            raise AssertionError("ScriptedChatModel ran out of responses")
        return ChatResult(generations=[ChatGeneration(message=self.responses.pop(0))])
