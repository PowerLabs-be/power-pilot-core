"""Make the build scripts importable."""

from pathlib import Path
import sys

ROOT = Path(__file__).parent.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "ci"), str(ROOT / "transform")]
