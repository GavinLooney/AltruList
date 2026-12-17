"""Back up (and verify) Truly's persistent data. Never includes .env or secrets.

  python scripts/backup.py backup  [--data data/local] [--out backups] [--keep 14]
  python scripts/backup.py restore BACKUP.tar.gz [--data data/local]    (refuses to overwrite unless --force)
  python scripts/backup.py verify  BACKUP.tar.gz

Schedule `backup` daily (Render cron job / Windows Task Scheduler) and copy the archive off the server.
"""
import argparse
import hashlib
import tarfile
import time
from pathlib import Path

SKIP = {".env"}


def backup(data: Path, out: Path, keep: int) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"truly-data-{time.strftime('%Y%m%d-%H%M%S')}.tar.gz"
    with tarfile.open(dest, "w:gz") as tar:
        for p in sorted(data.rglob("*")):
            if p.is_file() and p.name not in SKIP and not p.name.endswith(".tmp") and "shots" not in p.parts:
                tar.add(p, arcname=str(p.relative_to(data)))
    dest.with_suffix(".sha256").write_text(hashlib.sha256(dest.read_bytes()).hexdigest() + "\n")
    old = sorted(out.glob("truly-data-*.tar.gz"))[:-keep] if keep > 0 else []
    for f in old:
        f.unlink()
        f.with_suffix(".sha256").unlink(missing_ok=True)
    return dest


def verify(archive: Path) -> bool:
    sha = archive.with_suffix(".sha256")
    if sha.exists() and sha.read_text().strip() != hashlib.sha256(archive.read_bytes()).hexdigest():
        return False
    with tarfile.open(archive) as tar:
        return all(m.isfile() and not m.name.startswith(("/", "..")) and ".." not in Path(m.name).parts for m in tar.getmembers())


def restore(archive: Path, data: Path, force: bool) -> None:
    if not verify(archive):
        raise SystemExit("Backup failed verification; not restoring.")
    if data.exists() and any(data.iterdir()) and not force:
        raise SystemExit(f"{data} is not empty; use --force to overwrite (stop the server first).")
    data.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        tar.extractall(data, filter="data")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["backup", "restore", "verify"])
    ap.add_argument("archive", nargs="?")
    ap.add_argument("--data", default="data/local")
    ap.add_argument("--out", default="backups")
    ap.add_argument("--keep", type=int, default=14)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if a.cmd == "backup":
        print("wrote", backup(Path(a.data), Path(a.out), a.keep))
    elif a.cmd == "verify":
        print("OK" if verify(Path(a.archive)) else "FAILED")
    else:
        restore(Path(a.archive), Path(a.data), a.force)
        print("restored")
