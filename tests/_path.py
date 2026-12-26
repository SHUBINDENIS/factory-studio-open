"""Makes the package importable when tests run from a plain checkout."""
import os
from pathlib import Path
import sys

os.environ["FACTORY_LANGUAGE"] = "en"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
