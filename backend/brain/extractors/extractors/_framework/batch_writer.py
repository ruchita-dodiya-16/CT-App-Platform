"""Batched MERGE writer.

Buffer up to BRAIN_BATCH_SIZE atoms OR BRAIN_BATCH_TIMEOUT_MS, then flush in
one Cypher transaction. Idempotent on `(org_id, id)`. V1 §8d.2 #5.

After Neo4j write, each batch is sent to brain-embedder for vector embedding.
Embedding vectors are stored back on `n.embedding` (feeding the HNSW index).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable
from typing import Any

import httpx
import structlog

from extractors._framework.config import get_settings
from extractors._framework.metrics import (
    EXTRACTOR_ATOMS_OUT,
    EXTRACTOR_BATCHES,
)
from extractors._framework.neo4j_writer import Neo4jWriter
from extractors._framework.producer import producer

_log = structlog.get_logger("brain_extractors.batch_writer")


def _atom_label_for(atom_type: str) -> str:
    """Map AtomType.value -> Neo4j label (CamelCase + 'Atom')."""
    parts = atom_type.split("_")
    base = "".join(p.capitalize() for p in parts)
    return f"{base}Atom" if not base.endswith("Atom") else base


class BatchWriter:
    """Coalesces atoms by type and flushes on size or time."""

    def __init__(
        self,
        *,
        extractor: str,
        neo4j_writer: Neo4jWriter,
        reemit_atoms: bool = True,
    ) -> None:
        self._extractor = extractor
        self._neo = neo4j_writer
        self._reemit_atoms = reemit_atoms
        self._buffer: dict[str, list[dict[str, Any]]] = {}
        self._buffer_at: float = time.monotonic()
        self._lock = asyncio.Lock()
        self._settings = get_settings()
        self._embed_client: httpx.AsyncClient | None = None
        self._embed_url = self._settings.BRAIN_EMBEDDER_URL

    async def add(self, atoms: Iterable[dict[str, Any]]) -> None:
        async with self._lock:
            for atom in atoms:
                t = atom["type"]
                self._buffer.setdefault(t, []).append(atom)
            n = sum(len(v) for v in self._buffer.values())
            if n >= self._settings.BRAIN_BATCH_SIZE:
                await self._flush_locked()

    async def maybe_flush(self) -> None:
        async with self._lock:
            elapsed_ms = (time.monotonic() - self._buffer_at) * 1000
            if elapsed_ms >= self._settings.BRAIN_BATCH_TIMEOUT_MS and any(
                self._buffer.values()
            ):
                await self._flush_locked()

    async def flush(self) -> None:
        async with self._lock:
            await self._flush_locked()

    async def _flush_locked(self) -> None:
        if not self._buffer:
            return
        all_flushed: list[dict[str, Any]] = []
        for atom_type, items in list(self._buffer.items()):
            if not items:
                continue
            try:
                # 1. Write to Neo4j.
                await self._neo.merge_atoms(items, label=_atom_label_for(atom_type))
                # 2. Re-emit on `atoms.<type>` for downstream linkers. Atom-topic
                # pass-through extractors disable this to avoid self-feeding loops.
                if self._reemit_atoms:
                    topic = f"atoms.{atom_type}"
                    for atom in items:
                        await producer.emit(
                            topic=topic, key=atom.get("org_id"), payload=atom
                        )
                EXTRACTOR_BATCHES.labels(
                    extractor=self._extractor, atom_type=atom_type
                ).inc()
                EXTRACTOR_ATOMS_OUT.labels(
                    extractor=self._extractor, atom_type=atom_type
                ).inc(len(items))
                all_flushed.extend(items)
            except Exception as exc:
                _log.error(
                    "batch_writer.flush_error",
                    atom_type=atom_type,
                    n=len(items),
                    error=str(exc),
                )
        # 3. Embed summaries and store vectors on Neo4j nodes (non-blocking).
        if all_flushed:
            asyncio.create_task(self._embed_and_store(all_flushed))
        self._buffer.clear()
        self._buffer_at = time.monotonic()

    @staticmethod
    def _atom_text_for_embed(a: dict[str, Any]) -> str | None:
        """Extract embeddable text from an atom, checking both top-level and payload.

        Uses type-specific fields so that function, import, dependency, code,
        and verification atoms also produce meaningful embedding text.
        """
        pl = a.get("payload") if isinstance(a.get("payload"), dict) else {}
        title = a.get("title") or pl.get("title") or ""
        summary = a.get("summary") or pl.get("summary") or ""
        if title or summary:
            return f"{title}: {summary}" if title and summary else (title or summary)

        atype = a.get("type", "")

        if atype == "function":
            name = pl.get("name", "")
            path = pl.get("path", "")
            lang = pl.get("language", "")
            repo = pl.get("repo", "")
            if name:
                return f"{lang} function {name} in {repo}/{path}"

        if atype == "import":
            module = pl.get("module", "")
            path = pl.get("path", "")
            if module:
                return f"import {module} in {path}"

        if atype == "dependency":
            name = pl.get("name", "")
            version = pl.get("version", "")
            eco = pl.get("ecosystem", "")
            if name:
                return f"{eco} dependency {name}=={version}"

        if atype == "code":
            path = a.get("path") or pl.get("path", "")
            lang = pl.get("language", "")
            repo = pl.get("repo", "")
            if path:
                return f"{lang} file {repo}/{path}"

        if atype == "verification":
            action = pl.get("proposed_action_summary", "")
            verdict = pl.get("verdict", "")
            if action:
                return f"verification {verdict}: {action}"

        if atype == "review":
            body = pl.get("body", "")
            state = pl.get("state", "")
            if body or state:
                return f"review {state}: {body}"

        return None

    async def _embed_and_store(self, atoms: list[dict[str, Any]]) -> None:
        """Call brain-embedder for atom summaries, SET n.embedding in Neo4j."""
        embeddable = [a for a in atoms if self._atom_text_for_embed(a)]
        if not embeddable:
            return
        try:
            if self._embed_client is None:
                self._embed_client = httpx.AsyncClient(timeout=15.0)
            texts = [self._atom_text_for_embed(a) or "" for a in embeddable]
            batch_size = 32
            for i in range(0, len(texts), batch_size):
                chunk_texts = texts[i : i + batch_size]
                chunk_atoms = embeddable[i : i + batch_size]
                resp = await self._embed_client.post(
                    f"{self._embed_url}/embed",
                    json={"texts": chunk_texts},
                )
                if resp.status_code != 200:
                    _log.warning(
                        "batch_writer.embed_error",
                        status=resp.status_code,
                        n=len(chunk_texts),
                    )
                    continue
                vectors = resp.json()["vectors"]
                for atom, vec in zip(chunk_atoms, vectors):
                    try:
                        await self._neo.set_embedding(
                            atom_id=atom["id"],
                            org_id=int(atom["org_id"]),
                            embedding=vec,
                        )
                    except Exception:
                        pass
            _log.info(
                "batch_writer.embedded",
                n=len(embeddable),
                extractor=self._extractor,
            )
        except Exception as exc:
            _log.warning(
                "batch_writer.embed_failed",
                error=str(exc),
                n=len(embeddable),
            )
