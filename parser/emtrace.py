#!/usr/bin/env python
import sys
from pathlib import Path

_PARSER_DIR = Path(__file__).resolve().parent
# Remove parser/ itself from sys.path so this script (parser/emtrace.py)
# never shadows the `emtrace` package in parser/emtrace/emtrace/.
_parser_str = str(_PARSER_DIR)
sys.path[:] = [p for p in sys.path if p != _parser_str]
for _pkg_root in (_PARSER_DIR / "emtrace-core", _PARSER_DIR / "emtrace"):
    _path = str(_pkg_root)
    if _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)

from emtrace.cli.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
