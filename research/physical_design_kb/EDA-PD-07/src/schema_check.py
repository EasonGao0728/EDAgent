"""JSON Schema validation helpers reusing EDA-PD-04's zero-dependency Draft 2020-12 validator."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PD04_SRC = ROOT.parent / "EDA-PD-04/src"
if str(PD04_SRC) not in sys.path:
    sys.path.insert(0, str(PD04_SRC))

from schema_validator import (  # noqa: E402
    SchemaValidationError,
    assert_valid_schema,
    load_schema,
    validate_against_schema,
)

SCHEMAS_DIR = ROOT / "schemas"


def validate_pd07(instance: Any, schema_filename: str, *, label: str = "instance") -> None:
    """Load a schema from EDA-PD-07/schemas and raise SchemaValidationError on violation."""
    schema = load_schema(SCHEMAS_DIR / schema_filename)
    assert_valid_schema(instance, schema, label=label)


__all__ = [
    "ROOT",
    "SCHEMAS_DIR",
    "SchemaValidationError",
    "assert_valid_schema",
    "load_schema",
    "validate_against_schema",
    "validate_pd07",
]
