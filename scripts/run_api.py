"""Run the FastAPI backend on a SelectorEventLoop for Windows psycopg async compatibility."""

import argparse
import asyncio
import sys
from pathlib import Path

import uvicorn

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def main() -> None:
    """Start uvicorn.Server inside asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)."""
    parser = argparse.ArgumentParser(description="Start Outreach Agent API (Selector loop).")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host.")
    parser.add_argument("--port", type=int, default=8000, help="Bind port.")
    args = parser.parse_args()

    config = uvicorn.Config(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=False,
    )
    server = uvicorn.Server(config)
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(server.serve())


if __name__ == "__main__":
    main()
