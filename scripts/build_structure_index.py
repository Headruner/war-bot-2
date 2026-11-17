#!/usr/bin/env python3
"""Download the public structure datasets and build data/structure-index.jsonl.

The code lives in the package (``evedm.structure_index_build``) so that the application image can run it too; see the
docstring there for the files, the merge rules and the options.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("EVEDM_DATA_DIR", str(ROOT / "data"))

from evedm.structure_index_build import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
