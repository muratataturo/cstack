"""Module entrypoint for `python3 -m cstack`."""

from __future__ import annotations

from cstack.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
