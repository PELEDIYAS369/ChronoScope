"""
python -m src.chronoscope.universal convert photo.png table.csv --out all.rec
python -m src.chronoscope.universal ask all.rec "How many problems did K03 have?"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.chronoscope.pilot.config import PilotError
from src.chronoscope.universal import language
from src.chronoscope.universal.ask import ask
from src.chronoscope.universal.convert import convert


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m src.chronoscope.universal", description="Any input in one language, and questions answered from it.")
    sub = p.add_subparsers(dest="do", required=True)
    c = sub.add_parser("convert", help="Turn files into one record.")
    c.add_argument("files", nargs="+", type=Path)
    c.add_argument("--out", required=True, type=Path)
    c.add_argument("--look-for", choices=("words", "objects"), help="In pictures: words on a page, or bright objects in the sky.")
    a = sub.add_parser("ask", help="Answer a question from a record.")
    a.add_argument("record", type=Path)
    a.add_argument("question")
    args = p.parse_args(argv)
    try:
        if args.do == "convert":
            names = [f.stem for f in args.files]
            got = [s for f in args.files for s in convert(f, None if names.count(f.stem) == 1 else f.name.replace(".", "_"), args.look_for)]
            args.out.write_text(language.dumps(got), encoding="utf-8")
            print(f"{len(got)} statements from {len(args.files)} files in {args.out}")
        else:
            print(ask(language.loads(args.record.read_text(encoding="utf-8")), args.question))
    except (OSError, ValueError, RuntimeError, PilotError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
