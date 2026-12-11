"""Best-practices retrieval over the Chroma collection."""

import asyncio
import threading
from typing import Protocol

import chromadb
from pydantic import BaseModel

from audit_agent.config import Settings
from audit_agent.rag.embeddings import get_embedding_function


class KBChunk(BaseModel):
    source: str
    section: str
    content: str
    score: float | None = None


class Retriever(Protocol):
    async def search(self, query: str, k: int | None = None) -> list[KBChunk]: ...


class KnowledgeBaseNotIngested(RuntimeError):
    pass


class ChromaRetriever:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._collection = None
        self._lock = threading.Lock()  # parallel tool calls must not race to open the client

    def _get_collection(self):
        with self._lock:
            return self._open_collection()

    def _open_collection(self):
        if self._collection is None:
            client = chromadb.PersistentClient(path=str(self._settings.chroma_path))
            try:
                self._collection = client.get_collection(
                    self._settings.chroma_collection,
                    embedding_function=get_embedding_function(self._settings),
                )
            except Exception as exc:  # chromadb raises different types across versions
                raise KnowledgeBaseNotIngested(
                    "Knowledge base not found. Run `uv run python scripts/ingest_kb.py` first."
                ) from exc
        return self._collection

    def _search_sync(self, query: str, k: int) -> list[KBChunk]:
        result = self._get_collection().query(query_texts=[query], n_results=k)
        docs = (result.get("documents") or [[]])[0]
        metas = (result.get("metadatas") or [[]])[0]
        dists = (result.get("distances") or [[]])[0]
        return [
            KBChunk(
                source=str(meta.get("source", "")),
                section=str(meta.get("section", "")),
                content=doc,
                score=round(1 - dist, 4) if dist is not None else None,
            )
            for doc, meta, dist in zip(docs, metas, dists, strict=False)
        ]

    async def search(self, query: str, k: int | None = None) -> list[KBChunk]:
        return await asyncio.to_thread(self._search_sync, query, k or self._settings.rag_top_k)
