"""Copy the user guide into the package, where the app's search and assistant read it.

Run after editing docs/guide/USER-GUIDE.md. A test fails when the two differ.
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "guide" / "USER-GUIDE.md"
TARGET = ROOT / "src" / "synthgen" / "assist" / "guide.md"

if __name__ == "__main__":
    shutil.copyfile(SOURCE, TARGET)
    print(f"copied {SOURCE.relative_to(ROOT)} -> {TARGET.relative_to(ROOT)}")
