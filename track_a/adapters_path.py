"""Put adapters/ on the import path, once."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters"))

from base import Ref  # noqa: E402,F401
