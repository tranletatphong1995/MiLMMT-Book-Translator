from __future__ import annotations

import multiprocessing
import sys
import traceback
from pathlib import Path


def main() -> int:
    multiprocessing.freeze_support()
    try:
        from app.gui import run_app
        return run_app()
    except Exception:
        error = traceback.format_exc()
        try:
            from app.config import LOG_DIR
            (LOG_DIR / "startup_error.log").write_text(error, encoding="utf-8")
        except Exception:
            Path("startup_error.log").write_text(error, encoding="utf-8")
        print(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
