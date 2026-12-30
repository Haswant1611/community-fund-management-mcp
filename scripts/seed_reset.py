"""Standalone repeatable PostgreSQL database setup/reset command.

Usage:
    python -m scripts.seed_reset
"""

from __future__ import annotations

import json
import sys

from sqlalchemy.engine import make_url

from app.config import get_settings
from app.database.seed import seed_database
from app.database.session import create_db_engine, reset_db_globals


def main() -> int:
    settings = get_settings()
    reset_db_globals()
    engine = create_db_engine(settings.database_url)
    try:
        counts = seed_database(engine, reset=True)
    finally:
        engine.dispose()

    safe_url = make_url(settings.database_url).render_as_string(hide_password=True)
    print(
        json.dumps(
            {
                "status": "ok",
                "database": safe_url,
                "seeded": counts,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
