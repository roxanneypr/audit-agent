"""Chunk the Markdown knowledge base and load it into Chroma."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import chromadb

from audit_agent.config import Settings
from audit_agent.rag.embeddings import get_embedding_function

MAX_CHUNK_CHARS = 1200


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    source: str
    title: str
    section: str


def chunk_markdown(path: Path) -> list[Chunk]:
    """Split a Markdown doc on `##` headings, keeping the doc title for context."""
    raw = path.read_text(encoding="utf-8")
    title_match = re.search(r"^#\s+(.+)$", raw, re.MULTILINE)
    title = title_match.group(1).strip() if title_match else path.stem

    sections = re.split(r"^(?=##\s)", raw, flags=re.MULTILINE)
    chunks: list[Chunk] = []
    for section in sections:
        section = section.strip()
        if not section or re.fullmatch(r"#\s+.+", section):
            continue
        heading_match = re.match(r"##\s+(.+)", section)
        heading = heading_match.group(1).strip() if heading_match else "Overview"
        for i, piece in enumerate(_split_long(section)):
            digest = hashlib.sha1(f"{path.name}:{heading}:{i}".encode()).hexdigest()[:12]
            chunks.append(
                Chunk(
                    id=f"{path.stem}-{digest}",
                    text=f"{title} — {heading}\n\n{piece}",
                    source=path.name,
                    title=title,
                    section=heading,
                )
            )
    return chunks


def _split_long(text: str) -> list[str]:
    if len(text) <= MAX_CHUNK_CHARS:
        return [text]
    parts, current = [], ""
    for para in text.split("\n\n"):
        if current and len(current) + len(para) > MAX_CHUNK_CHARS:
            parts.append(current.strip())
            current = ""
        current += para + "\n\n"
    if current.strip():
        parts.append(current.strip())
    return parts


def ingest(settings: Settings, *, reset: bool = True) -> int:
    """Embed every `*.md` file in the knowledge base dir. Returns the number of chunks."""
    files = sorted(settings.knowledge_base_dir.glob("*.md"))
    if not files:
        raise FileNotFoundError(f"No Markdown files in {settings.knowledge_base_dir}")
    chunks = [c for f in files for c in chunk_markdown(f)]

    client = chromadb.PersistentClient(path=str(settings.chroma_path))
    if reset and settings.chroma_collection in [c.name for c in client.list_collections()]:
        client.delete_collection(settings.chroma_collection)
    collection = client.get_or_create_collection(
        settings.chroma_collection,
        embedding_function=get_embedding_function(settings),
        metadata={"hnsw:space": "cosine"},
    )
    collection.upsert(
        ids=[c.id for c in chunks],
        documents=[c.text for c in chunks],
        metadatas=[{"source": c.source, "title": c.title, "section": c.section} for c in chunks],
    )
    return len(chunks)
