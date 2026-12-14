"""Privacy retention script redacting lead profiles/notes and old email cache rows."""

import argparse
import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.core.database import async_session_factory, engine  # noqa: E402
from app.services.maintenance import purge_old_profile_data  # noqa: E402


async def _run(days: int, dry_run: bool) -> dict[str, int]:
    async with async_session_factory() as db:
        summary = await purge_old_profile_data(db, retention_days=days, dry_run=dry_run)
    await engine.dispose()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Purge stored lead profile data and email cache older than retention days."
    )
    parser.add_argument(
        "--days",
        type=int,
        default=settings.PROFILE_RETENTION_DAYS,
        help=f"Retention window in days (default: {settings.PROFILE_RETENTION_DAYS}).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview counts without mutating DB.",
    )
    args = parser.parse_args()

    summary = asyncio.run(_run(days=args.days, dry_run=args.dry_run))
    prefix = "[DRY RUN] " if args.dry_run else ""
    print(
        f"{prefix}Retention ({args.days}d): redacted {summary['leads_redacted']} lead(s), "
        f"deleted {summary['cache_deleted']} cache row(s)."
    )


if __name__ == "__main__":
    main()
