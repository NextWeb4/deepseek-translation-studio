from __future__ import annotations

from pathlib import Path

from build_exe import build_conversation_package


def main() -> int:
    project_root = Path(__file__).resolve().parents[1]
    build_conversation_package(project_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
