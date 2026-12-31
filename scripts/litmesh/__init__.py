"""LitMesh PRISMA Federator v4.5 — Cleanroom Turn-1-Complete offline systematic literature search engine."""

from __future__ import annotations

LITMESH_VERSION = "litmesh.prisma_federator.v4.5"

from .lm4_assembler import StageFourFinalizer, StageOneExtractor, run_selftest_suite  # noqa: E402
from .lm4_chunks import ChunkPacker  # noqa: E402
from .lm4_corpus import CorpusIngestor  # noqa: E402
from .lm4_dialects import DialectEngine  # noqa: E402
from .lm4_prisma import PrismaEngine  # noqa: E402

__all__ = [
    "LITMESH_VERSION",
    "DialectEngine",
    "CorpusIngestor",
    "PrismaEngine",
    "ChunkPacker",
    "StageOneExtractor",
    "StageFourFinalizer",
    "run_selftest_suite",
]
