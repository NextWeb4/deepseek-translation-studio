from __future__ import annotations

import sys

from src.app import run, run_playwright_smoke_test


if __name__ == "__main__":
    if "--playwright-smoke-test" in sys.argv:
        sys.exit(run_playwright_smoke_test())
    sys.exit(run(smoke_test="--smoke-test" in sys.argv))
