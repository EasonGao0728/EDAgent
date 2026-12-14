"""Read-only path registry and safe sys.path bootstrap for EDA-PD-Bridge.

Supports both execution layouts seamlessly:
1. Standalone workspace: D:\\YT\\SRTP-EDA\\EDA-PD-Bridge (reads EDAgent from EDAGENT_ROOT or local reference)
2. Embedded inside EDAgent repo: <EDAgent>/research/physical_design_kb/EDA-PD-Bridge (auto-detects <EDAgent>)

Strictly zero-invasive:
- Forces sys.dont_write_bytecode = True so importing upstream modules writes 0 .pyc files.
- All runtime receipts/caches default strictly to EDA-PD-Bridge/.cache.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True

BRIDGE_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = BRIDGE_ROOT.parent


def resolve_edagent_root(explicit: str | Path | None = None) -> Path:
    """Resolve EDAgent root via explicit arg -> EDAGENT_ROOT env -> enclosing repo -> legacy reference."""
    if explicit is not None:
        return Path(explicit).resolve()

    env_val = os.environ.get("EDAGENT_ROOT")
    if env_val:
        return Path(env_val).resolve()

    # Auto-detect when deployed inside EDAgent (e.g. <EDAgent>/research/physical_design_kb/EDA-PD-Bridge)
    for parent in BRIDGE_ROOT.parents:
        if (parent / "dsh/context-manager.mjs").is_file() and (parent / "macro_agent/algorithm_agent.py").is_file():
            return parent.resolve()

    # Fallback for local standalone workspace on Windows
    return BRIDGE_ROOT.parents[2]


DEFAULT_EDAGENT_ROOT = resolve_edagent_root()

PD02_ROOT = WORKSPACE_ROOT / "EDA-PD-02"
PD03_ROOT = WORKSPACE_ROOT / "EDA-PD-03"
PD04_ROOT = WORKSPACE_ROOT / "EDA-PD-04"
PD06_ROOT = WORKSPACE_ROOT / "EDA-PD-06"
PD07_ROOT = WORKSPACE_ROOT / "EDA-PD-07"
PD08_ROOT = WORKSPACE_ROOT / "EDA-PD-08"

PD_SRC_DIRS = (
    PD02_ROOT / "src",
    PD03_ROOT / "src",
    PD04_ROOT / "src",
    PD06_ROOT / "src",
    PD07_ROOT / "src",
    PD08_ROOT / "src",
)


def ensure_pd_paths() -> None:
    """Attach EDA-PD-02/03/04/06/07/08 src directories to sys.path in deterministic order."""
    sys.dont_write_bytecode = True
    for src_dir in PD_SRC_DIRS:
        s = str(src_dir)
        if s not in sys.path:
            sys.path.insert(0, s)


def ensure_edagent_path(edagent_root: Path | None = None) -> Path:
    """Attach read-only EDAgent root to sys.path with bytecode writes disabled."""
    sys.dont_write_bytecode = True
    root = resolve_edagent_root(edagent_root)
    if not root.is_dir():
        raise FileNotFoundError(f"EDAgent directory not found: {root}")
    s = str(root)
    if s not in sys.path:
        sys.path.append(s)
    return root


def default_bridge_cache_root() -> Path:
    """All runtime receipts/caches live strictly inside EDA-PD-Bridge/.cache."""
    cache = BRIDGE_ROOT / ".cache"
    cache.mkdir(parents=True, exist_ok=True)
    return cache
