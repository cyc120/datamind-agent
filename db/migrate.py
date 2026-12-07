"""Apply checked-in idempotent metadata migrations to existing and fresh databases."""
from pathlib import Path
import sys
import psycopg2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from datamind.common.db import meta_write_dsn


def migrate():
    dsn = meta_write_dsn(env_keys=("DATAMIND_META_WRITE_DSN", "DATAMIND_WRITE_DSN"))
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(714202610)")
        for path in sorted((ROOT / "db/migrations").glob("*.sql")):
            cur.execute(path.read_text(encoding="utf-8"))
            print("applied", path.name)


if __name__ == "__main__":
    migrate()
