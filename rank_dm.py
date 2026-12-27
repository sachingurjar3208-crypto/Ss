"""Owner tool, run by hand on the server (the bot keeps running, no restart):

    venv/bin/python rank_dm.py          shows who would get the message, sends nothing
    venv/bin/python rank_dm.py send     sends it as a DM from the bot

Who: players with Silver or higher (20+ stars) at the end of the last season, or 10+ ranked matches this
season. Banned players are left out, everyone gets it once per season, one DM every few seconds
(Discord blocks bots that open many DMs at once), and it stops by itself if Discord says "slow down".
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import discord

import economy
import emojis
import ranked

MIN_STARS_LAST = 20
MIN_MATCHES_NOW = 10
MAX_DMS = 60
DELAY = 5.0
PICTURE = Path(__file__).with_name("rank_top3.jpg")


def players(season: str) -> list[dict]:
    with economy._tx() as conn:
        ranked._ensure(conn)
        conn.execute("CREATE TABLE IF NOT EXISTS ranked_dm (season TEXT NOT NULL, user_id INTEGER NOT NULL, "
                     "PRIMARY KEY (season, user_id))")
        r = conn.execute("SELECT season FROM ranked_history WHERE season != ? ORDER BY rowid DESC LIMIT 1", (season,)).fetchone()
        last = r["season"] if r else ""
        out = {int(x["user_id"]): {"last": last, "stars": int(x["stars"]), "tier": x["tier"], "played": 0} for x in conn.execute(
            "SELECT user_id, stars, tier FROM ranked_history WHERE season = ? AND stars >= ?", (last, MIN_STARS_LAST))}
        skip = {int(x[0]) for x in conn.execute("SELECT user_id FROM ranked_dm WHERE season = ?", (season,))}
        now = time.time()
        for x in conn.execute("SELECT user_id, played, blacklist_until FROM ranked_players").fetchall():
            uid = int(x["user_id"])
            if float(x["blacklist_until"] or 0) > now:
                skip.add(uid)
            elif int(x["played"]) >= MIN_MATCHES_NOW:
                out.setdefault(uid, {"last": "", "stars": 0, "tier": "", "played": 0})["played"] = int(x["played"])
        team = {int(x["user_id"]): x["team_name"] for x in conn.execute("SELECT user_id, team_name FROM users WHERE banned = 0")}
    rows = [dict(v, uid=u, team=team[u]) for u, v in out.items() if u > 0 and u in team and u not in skip]
    return sorted(rows, key=lambda v: (-v["stars"], -v["played"]))[:MAX_DMS]


def message(p: dict, info: dict) -> discord.Embed:
    if p["stars"]:
        hello = f"You finished **{p['last']}** in **{p['tier']}** with **{p['stars']}** stars. Thank you for playing so much ranked."
    else:
        hello = f"You have already played **{p['played']}** ranked matches this season. Thank you for the effort."
    prizes = ["**#1**  One random Signature Card"] + [f"**#{n}**  {emojis.RCP} {r:,} RCP" for n, r in sorted(ranked.TOP_RCP.items())]
    e = discord.Embed(
        title=f"{info['name']}: new rewards for the Top 3", color=0xF5B342,
        description=(f"{hello}\n\nThe best three players on the leaderboard at the end of the season now win:\n"
                     + "\n".join(prizes)
                     + "\n\nThese come **on top of** your normal season reward."
                     + f"\nThe season ends <t:{info['end']}:R>."
                     + "\n\n`rcmp ranked` to play\n`rcranktop` to see the leaderboard"))
    e.set_footer(text=f"At least {ranked.TOP1_MIN_STARS} stars are needed to win a Top 3 reward")
    return e


def _token() -> str:
    pid = subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", "ssbot"], text=True).strip()
    env = dict(x.split("=", 1) for x in Path(f"/proc/{pid}/environ").read_text().split("\0") if "=" in x)
    try:
        from dotenv import dotenv_values
        env = {**dotenv_values(Path(__file__).with_name(".env")), **env}
    except ImportError:
        pass
    return env["DISCORD_TOKEN"]


async def send(rows: list[dict], info: dict) -> None:
    bot = discord.Client(intents=discord.Intents.none())
    ok = closed = 0
    try:
        await bot.login(_token())
        for p in rows:
            try:
                user = await bot.fetch_user(p["uid"])
                e = message(p, info)
                kw = {}
                if PICTURE.exists():
                    e.set_image(url="attachment://top3.jpg")
                    kw["file"] = discord.File(PICTURE, filename="top3.jpg")
                await user.send(embed=e, **kw)
                ok += 1
                print("sent  ", p["team"])
            except discord.Forbidden as x:
                if x.code != 50007:              # anything but "this user has DMs closed"
                    print("STOPPED: Discord refused the DM, code", x.code)
                    break
                closed += 1
                print("closed", p["team"])
            except discord.HTTPException as x:
                print("STOPPED: Discord says slow down, code", x.code, "- run it again later, nobody gets it twice")
                break
            with economy._tx() as conn:
                conn.execute("INSERT OR IGNORE INTO ranked_dm (season, user_id) VALUES (?, ?)", (info["name"], p["uid"]))
            await asyncio.sleep(DELAY)
    finally:
        await bot.close()
    print(f"\nDONE: {ok} sent, {closed} have DMs closed, {len(rows) - ok - closed} left")


def main() -> None:
    info = ranked.season_info()
    if not info["active"]:
        print("No season is running, nothing to send.")
        return
    rows = players(info["name"])
    if "send" in sys.argv[1:]:
        asyncio.run(send(rows, info))
        return
    for p in rows:
        print(f"{p['team'][:28]:28} | {p['last'] or '-'}: {p['stars']} stars {p['tier']} | this season {p['played']} matches")
    print(f"\n{len(rows)} players would get the DM. Send it with:  venv/bin/python rank_dm.py send")


if __name__ == "__main__":
    main()
