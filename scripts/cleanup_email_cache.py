"""Scheduled cleanup script deleting expired email_lookup_cache rows."""

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import async_session_factory, engine  # noqa: E402
from app.services.maintenance import purge_expired_email_cache  # noqa: E402


async def _run(dry_run: bool) -> int:
    async with async_session_factory() as db:
        count = await purge_expired_email_cache(db, dry_run=dry_run)
    await engine.dispose()
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Delete expired email_lookup_cache entries.")
    parser.add_argument("--dry-run", action="store_true", help="Count rows without deleting.")
    args = parser.parse_args()

    deleted = asyncio.run(_run(dry_run=args.dry_run))
    verb = "Would delete" if args.dry_run else "Deleted"
    print(f"{verb} {deleted} expired email_lookup_cache row(s).")


if __name__ == "__main__":
    main()
