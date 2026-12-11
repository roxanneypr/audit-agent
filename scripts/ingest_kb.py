"""Embed the Markdown knowledge base into the local Chroma collection.

Usage:
    uv run python scripts/ingest_kb.py
"""

import asyncio

from audit_agent.config import get_settings
from audit_agent.rag.ingest import ingest
from audit_agent.rag.retriever import ChromaRetriever


def main() -> None:
    settings = get_settings()
    count = ingest(settings)
    print(f"Ingested {count} chunks from {settings.knowledge_base_dir} into {settings.chroma_path}")

    hits = asyncio.run(ChromaRetriever(settings).search("ideal meta description length", k=2))
    print("Sanity check, query 'ideal meta description length':")
    for hit in hits:
        print(f"  {hit.score}  {hit.source} / {hit.section}")


if __name__ == "__main__":
    main()
