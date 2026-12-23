"""Daily database backup + small clean-up.

Every day at 04:00 IST (and once a few minutes after each start, if today's backup is missing) a
safe copy of every database is written to backups/<date>/ with SQLite's own backup API, so it
works while the bot is running. The last KEEP_DAYS days are kept, older folders are deleted.

Those copies are on the SAME server, so once a day the backup is also checked, zipped and sent to the
owner's Discord DM (in 9 MB parts). If the server dies, the data is still there. Put it back with
tools/restore_backup.py. Owner command: rcbackupnow = make a fresh backup and send it right away.

Also: coin-history rows (ledger) older than LEDGER_KEEP_DAYS are removed, so economy.db doesn't grow
forever. Nothing else is deleted.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
import sqlite3
import time
import zipfile
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path

import discord
from discord.ext import commands, tasks

from bot_guard import OWNER_ID

IST = timezone(timedelta(hours=5, minutes=30))
HERE = Path(__file__).parent
BACKUP_DIR = HERE / "backups"
DATABASES = ("economy.db", "cards_maker.db", "cards.db")
KEEP_DAYS = 7
LEDGER_KEEP_DAYS = 180
RUN_AT = dtime(hour=4, minute=0, tzinfo=IST)
PART_BYTES = 9 * 1024 * 1024          # Discord lets a bot upload 10 MB per file
SEND_TRIES, SEND_WAIT = 3, 1800       # DM failed: try again after 30 minutes


def _copy(src: Path, dst: Path) -> None:
    s = sqlite3.connect(str(src), timeout=30)
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def make_backup(force: bool = False) -> str:
    day = datetime.now(IST).strftime("%Y-%m-%d")
    folder = BACKUP_DIR / day
    if folder.exists() and not force:
        return f"already done today ({folder.name})"
    tmp = BACKUP_DIR / f".{day}.part"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    done = []
    for name in DATABASES:
        src = HERE / name
        if src.exists():
            _copy(src, tmp / name)
            done.append(name)
    shutil.rmtree(folder, ignore_errors=True)
    tmp.rename(folder)                                    # a half-written backup never looks finished
    # keep only the last KEEP_DAYS folders
    for old in sorted(p for p in BACKUP_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))[:-KEEP_DAYS]:
        shutil.rmtree(old, ignore_errors=True)
    return f"{folder.name}: {', '.join(done) or 'no databases found'}"


def check_folder(folder: Path) -> list[str]:
    """Names of the databases in a backup folder that are damaged (empty list = all fine)."""
    bad = []
    for f in sorted(folder.glob("*.db")):
        try:
            c = sqlite3.connect(str(f))
            try:
                ok = c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            finally:
                c.close()
        except sqlite3.Error:
            ok = False
        if not ok:
            bad.append(f.name)
    return bad


def pack(folder: Path) -> tuple[Path, int, str]:
    """Zip a backup folder next to it. Returns (zip path, number of parts, sha256 of the zip)."""
    out = folder.parent / f".RushCricket_{folder.name}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(folder.glob("*.db")):
            z.write(f, f.name)
    h = hashlib.sha256()
    with open(out, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return out, max(1, -(-out.stat().st_size // PART_BYTES)), h.hexdigest()


def _read_part(path: Path, i: int) -> bytes:
    with open(path, "rb") as fh:
        fh.seek(i * PART_BYTES)
        return fh.read(PART_BYTES)


def trim_ledger() -> int:
    path = HERE / "economy.db"
    if not path.exists():
        return 0
    conn = sqlite3.connect(str(path), timeout=30)
    try:
        cur = conn.execute("DELETE FROM ledger WHERE ts < ?", (time.time() - LEDGER_KEEP_DAYS * 86400,))
        conn.commit()
        return cur.rowcount or 0
    except sqlite3.Error:
        return 0
    finally:
        conn.close()


class BackupCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._lock = asyncio.Lock()

    async def cog_load(self):
        self.daily.start()
        self._first = asyncio.create_task(self._first_run())

    async def cog_unload(self):
        self.daily.cancel()
        if getattr(self, "_first", None):
            self._first.cancel()

    async def _run(self):
        async with self._lock:
            try:
                msg = await asyncio.to_thread(make_backup)
                n = await asyncio.to_thread(trim_ledger)
                print(f"✓ Backup {msg}" + (f" · removed {n} old coin-history rows" if n else ""))
            except Exception as e:
                print(f"✗ Backup failed: {type(e).__name__}: {e}")
                await self._tell_owner(f"**Backup failed:** {type(e).__name__}: {e}")
                return
            folder = BACKUP_DIR / datetime.now(IST).strftime("%Y-%m-%d")
        for left in range(SEND_TRIES - 1, -1, -1):
            async with self._lock:
                if not folder.exists() or (folder / ".sent").exists():      # once a day, not on every restart
                    return
                try:
                    print("✓ Backup sent to the owner:", await self._send(folder))
                    return
                except Exception as e:
                    print(f"✗ Backup not sent: {type(e).__name__}: {e}")
            if left:
                await asyncio.sleep(SEND_WAIT)

    async def _owner(self):
        return self.bot.get_user(OWNER_ID) or await self.bot.fetch_user(OWNER_ID)

    async def _tell_owner(self, text: str):
        try:
            await (await self._owner()).send(text)
        except discord.HTTPException:
            pass

    async def _send(self, folder: Path) -> str:
        """Check, zip and DM one backup folder to the owner."""
        bad = await asyncio.to_thread(check_folder, folder)
        path, parts, sha = await asyncio.to_thread(pack, folder)
        try:
            owner = await self._owner()
            size = path.stat().st_size / 1048576
            name = f"RushCricket_{folder.name}.zip"
            note = (f"**Rush Cricket backup | {folder.name}**\n{size:.1f} MB, {parts} file{'s' if parts > 1 else ''}\n"
                    + (f"**Warning, damaged database: {', '.join(bad)}**\n" if bad else "All databases checked: OK\n")
                    + f"-# Keep this private. sha256 {sha[:16]}")
            for i in range(parts):
                data = await asyncio.to_thread(_read_part, path, i)
                fname = name if parts == 1 else f"{name}.{i + 1:03d}"
                await owner.send(note if i == 0 else None, file=discord.File(io.BytesIO(data), filename=fname))
        finally:
            path.unlink(missing_ok=True)
        (folder / ".sent").touch()
        return f"{folder.name}, {size:.1f} MB, {parts} part(s)"

    @commands.command(name="rcbackupnow", hidden=True)
    async def backupnow(self, ctx: commands.Context):
        """Owner only: make a fresh backup and DM it now."""
        if ctx.author.id != OWNER_ID:
            return
        if self._lock.locked():
            await ctx.reply("A backup is already running.")
            return
        async with self._lock:
            await ctx.reply("Making the backup. It will come to your DM.")
            try:
                await asyncio.to_thread(make_backup, True)
                text = "Backup sent to your DM: " + await self._send(
                    BACKUP_DIR / datetime.now(IST).strftime("%Y-%m-%d"))
            except discord.Forbidden:
                text = "I can't DM you. Turn on direct messages for this server and try again."
            except Exception as e:
                text = f"Backup failed: {type(e).__name__}: {e}"
        await ctx.send(text)

    async def _first_run(self):
        await asyncio.sleep(300)                        # let the bot finish starting first
        await self._run()

    @tasks.loop(time=RUN_AT)
    async def daily(self):
        await self._run()


async def setup(bot):
    await bot.add_cog(BackupCog(bot))
