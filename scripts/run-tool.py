"""Load the same Python environment as Web before importing CLI services."""
import os
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "services/training-agent"
sys.path.insert(0, str(BACKEND))

from app.runtime_config import load_runtime_environment


def main():
    tool, *args = sys.argv[1:]
    os.environ.update(load_runtime_environment(ROOT))
    if tool == "agent":
        debug = args[:1] == ["debug"]
        if debug:
            args.pop(0)
        if not args:
            raise SystemExit("Usage: npm run agent:cli -- [debug] <command> [arguments]")
        os.chdir(BACKEND)
        sys.argv[1:] = args
        runpy.run_module("app.debug_cli" if debug else "app.cli", run_name="__main__", alter_sys=True)
    else:
        script = {"database": "database-tool.py", "data": "runtime-data-tool.py"}[tool]
        sys.argv[1:] = args
        runpy.run_path(str(ROOT / "scripts" / script), run_name="__main__")


if __name__ == "__main__":
    main()
