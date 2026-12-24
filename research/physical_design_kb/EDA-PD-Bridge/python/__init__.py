"""Zero-invasive cross-module Python bridge package for EDAgent."""
from __future__ import annotations

import sys

# Prevent creating __pycache__ bytecode inside read-only EDAgent or upstream PD directories.
sys.dont_write_bytecode = True
