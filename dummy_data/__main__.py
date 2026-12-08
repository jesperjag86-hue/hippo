"""uv run python -m dummy_data [--json-only] [folder]   (default folder: .data)
   uv run python -m dummy_data --mails <folder>        the demo mails for Horizon's mail handler"""

import sys
from pathlib import Path

from dummy_data import make_all

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--mails" in sys.argv[1:]:
        from dummy_data.mails import write_demo_mails

        if not args:
            raise SystemExit("usage: python -m dummy_data --mails <folder>")
        written = write_demo_mails(Path(args[0]))
    else:
        written = make_all(Path(args[0]) if args else Path(".data"), json_only="--json-only" in sys.argv[1:])
    for path in written:
        print(path)
