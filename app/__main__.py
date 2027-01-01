"""`python -m app`: the web UI and scheduler (uvicorn), or with UPDOCK_RUN_ONCE=true (or
--run-once) a single run that exits with 0, or 1 if anything failed."""
import os
import sys


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--run-once" in argv or os.getenv("UPDOCK_RUN_ONCE", "").lower() in ("1", "true", "yes"):
        from app.main import run_once
        return run_once()
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8080,  # noqa: S104 (in a container)
                timeout_graceful_shutdown=5)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
