"""Allow running via `python3 -m spotify_to_qobuz`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
