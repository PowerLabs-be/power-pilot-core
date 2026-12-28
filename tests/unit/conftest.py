"""Make the build scripts importable."""

from pathlib import Path
import sys

ROOT = Path(__file__).parent.parent.parent
sys.path[:0] = [str(ROOT / folder) for folder in ("", "ci", "transform", "tests/fixes")]
