"""Put a backup back (the zip the bot sends to the owner's DM, or a backups/<date> folder).

  systemctl stop ssbot
  venv/bin/python tools/restore_backup.py restore/              # folder with the downloaded .zip or .zip.001, .002 ...
  venv/bin/python tools/restore_backup.py restore/ --apply      # really replace the databases
  systemctl start ssbot

Without --apply it only checks the backup. The databases in use now are kept in before_restore_<time>/.
"""
import io
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(os.environ.get("RC_ROOT") or Path(__file__).resolve().parent.parent)
NAMES = ("economy.db", "cards_maker.db", "cards.db")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    src = Path(args[0])
    if not src.exists():
        sys.exit(f"Not found: {src}")
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        folder = src if src.is_dir() else src.parent
        dbs = [folder / n for n in NAMES if (folder / n).exists()] if src.is_dir() else []
        if dbs:
            for f in dbs:
                shutil.copy2(f, t / f.name)
        else:
            files = sorted(folder.glob("RushCricket_*.zip*")) if src.is_dir() else [src]
            if not files:
                sys.exit("No RushCricket_*.zip file in that folder.")
            if len({f.name.split(".zip")[0] for f in files}) > 1:
                sys.exit("Backups of more than one day are in that folder. Keep only one day.")
            if files[0].suffix != ".zip":
                nums = [int(f.suffix[1:]) for f in files]
                if nums != list(range(1, len(files) + 1)):
                    sys.exit(f"A part is missing. Found: {nums}")
            try:
                with zipfile.ZipFile(io.BytesIO(b"".join(f.read_bytes() for f in files))) as z:
                    for n in NAMES:
                        if n in z.namelist():
                            z.extract(n, t)
            except zipfile.BadZipFile:
                sys.exit("The zip is damaged or its last part is missing.")
        found = [n for n in NAMES if (t / n).exists()]
        if not found:
            sys.exit("No database in that backup.")
        for n in found:
            c = sqlite3.connect(str(t / n))
            ok = c.execute("PRAGMA quick_check").fetchone()[0]
            tables = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            c.close()
            print(f"  {n}: {(t / n).stat().st_size / 1048576:.1f} MB, {tables} tables, {ok}")
            if ok != "ok":
                sys.exit("This backup is damaged. Nothing was changed.")
        if "--apply" not in sys.argv:
            print("Backup is fine. Stop the bot, then run again with --apply.")
            return
        keep = ROOT / f"before_restore_{time.strftime('%Y%m%d_%H%M%S')}"
        keep.mkdir()
        for n in found:
            for suffix in ("", "-wal", "-shm"):           # an old -wal must never be replayed on the restored file
                old = ROOT / (n + suffix)
                if old.exists():
                    shutil.move(str(old), str(keep / old.name))
            shutil.copy2(t / n, ROOT / n)
        print(f"Restored: {', '.join(found)}. The old files are in {keep.name}/. Start the bot: systemctl start ssbot")


main()
