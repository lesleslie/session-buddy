"""Run Session-Buddy's Pax capture hook entrypoint as a module."""

from __future__ import annotations

from .runner import main

if __name__ == "__main__":
    raise SystemExit(main())
