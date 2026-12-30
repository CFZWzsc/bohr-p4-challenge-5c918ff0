"""LitMesh PRISMA Federator — Clean-room offline systematic literature search engine."""

from __future__ import annotations

LITMESH_VERSION = "litmesh.prisma_federator.v3"

from .deliverables import OverlayFinalizer, PipelineRunner, run_selftest_suite  # noqa: E402
from .dialects import DialectEngine  # noqa: E402
from .harvester import SnapshotHarvester  # noqa: E402
from .reconciler import PrismaReconciler  # noqa: E402

__all__ = [
    "LITMESH_VERSION",
    "DialectEngine",
    "SnapshotHarvester",
    "PrismaReconciler",
    "PipelineRunner",
    "OverlayFinalizer",
    "run_selftest_suite",
]
