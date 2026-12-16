"""Back up the database (and optionally the media folder) and keep the newest copies.

    python scripts/backup.py                         # pg_dump from PATH, into .local/backups
    python scripts/backup.py --docker someadbs-postgres-1 --media --keep 14
    python scripts/backup.py --out /mnt/backups      # any folder, e.g. one synced off the server

Restore a database copy with:
    gunzip -c postroom-YYYYMMDD-HHMM.sql.gz | psql "$DATABASE_URL"
Run it daily from cron (Linux) or Task Scheduler (Windows). Keep at least one copy off the server.
"""

import argparse
import gzip
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import core  # noqa: E402  (loads .env)


def dump_command(container):
    if container:
        # Inside the container the database's own user and name are in its environment.
        return ["docker", "exec", container, "sh", "-c",
                'pg_dump --no-owner --no-privileges -U "$POSTGRES_USER" "$POSTGRES_DB"'], None
    if not shutil.which("pg_dump"):
        sys.exit("pg_dump is not on PATH. Install the PostgreSQL client tools or pass --docker CONTAINER.")
    url = urlsplit(core.DATABASE_URL)
    environment = os.environ | ({"PGPASSWORD": url.password} if url.password else {})
    # The password goes through the environment, never the command line.
    safe = url._replace(netloc=url.netloc.rsplit("@", 1)[-1] if "@" in url.netloc else url.netloc)
    user = ["-U", url.username] if url.username else []
    return ["pg_dump", "--no-owner", "--no-privileges", *user, safe.geturl()], environment


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(ROOT / ".local/backups"))
    parser.add_argument("--docker", default="", help="dump through this running Postgres container")
    parser.add_argument("--media", action="store_true", help="also archive the media folder (posters, logos, photos)")
    parser.add_argument("--keep", type=int, default=14, help="how many of each kind of backup to keep")
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")

    target = out / f"postroom-{stamp}.sql.gz"
    partial = target.with_suffix(".partial")
    command, environment = dump_command(args.docker)
    with subprocess.Popen(command, stdout=subprocess.PIPE, env=environment) as process, gzip.open(partial, "wb") as file:
        shutil.copyfileobj(process.stdout, file)
    if process.returncode != 0:
        partial.unlink(missing_ok=True)
        sys.exit(f"pg_dump failed with exit code {process.returncode}; no backup was written.")
    partial.rename(target)
    print(f"Database: {target} ({target.stat().st_size // 1024} KB)")

    if args.media and core.MEDIA_DIR.is_dir():
        archive = shutil.make_archive(str(out / f"media-{stamp}"), "zip", core.MEDIA_DIR)
        print(f"Media: {archive} ({Path(archive).stat().st_size // 1024} KB)")

    for pattern in ("postroom-*.sql.gz", "media-*.zip"):
        for old in sorted(out.glob(pattern))[:-args.keep]:
            old.unlink()
            print(f"Removed old backup {old.name}")


if __name__ == "__main__":
    main()
