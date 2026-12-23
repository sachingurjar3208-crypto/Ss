"""Runs the bonus drop planned by tools/bonus_spawn.py (see bonus_spawn.py)."""
from __future__ import annotations

import asyncio
import secrets
import time

import discord
from discord.ext import commands, tasks

import bonus_spawn
import card_db
import spawn_cog
import spawn_db
from bot_guard import OWNER_ID, maintenance_on

ACTIVE_WITHIN = 1800     # first choice: servers where someone wrote in the last 30 minutes
LATE = 1800              # cards that could not spawn in time get 30 extra minutes, then the drop ends
MIN_APART = 180          # never two bonus cards within 3 minutes (after a restart)

_rng = secrets.SystemRandom()


def card_pool(lo: int, hi: int) -> list:
    """Cards of these OVRs that may spawn normally (no unob, turned-off or closed-event cards)."""
    blocked = spawn_db.blocked_keys()
    events = {e["event_key"]: e for e in card_db.list_events()}
    out = []
    for c in card_db.list_spawnable_cards():
        if not lo <= int(c["ovr"]) <= hi or c["playername_key"] in blocked:
            continue
        key = card_db._rget(c, "event_key", None)
        if key and card_db.event_spawn_weight(events.get(str(key).lower())) <= 0:
            continue
        out.append(c)
    return out


class BonusSpawnCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.loop.start()

    async def cog_unload(self):
        self.loop.cancel()

    def _channels(self, sc, used: set[int], final: bool) -> list:
        """Spawn channels to try, best first: servers that are talking now and had no bonus card yet."""
        now, ranked = time.time(), []
        for gid, cfg in sc.configs.items():
            g = self.bot.get_guild(int(gid))
            if g is None or not cfg["enabled"] or not cfg["channel_id"] or (g.member_count or 0) < spawn_cog.MIN_MEMBERS:
                continue
            ch = g.get_channel(int(cfg["channel_id"]))
            if ch is None or sc.active.get(g.id) or g.id in sc.busy:          # one live card per server
                continue
            p = ch.permissions_for(g.me)
            if not (p.view_channel and p.send_messages and p.attach_files):
                continue
            c = sc.counters.get(g.id)
            awake = bool(c and now - c.last_count <= ACTIVE_WITHIN)
            if awake or final:
                ranked.append((g.id in used, not awake, _rng.random(), ch))
        return [r[3] for r in sorted(ranked, key=lambda r: r[:3])]

    @tasks.loop(seconds=30)
    async def loop(self):
        try:
            await self._tick()
        except Exception as e:
            print(f"[bonus] {type(e).__name__}: {e}")

    async def _tick(self):
        plan = await asyncio.to_thread(bonus_spawn.load)
        if not plan:
            return
        now, done = time.time(), plan["done"]
        if len(done) >= len(plan["times"]) or now > plan["end"] + LATE:
            await self._finish(plan)
            return
        due = plan["times"][len(done)]
        if now < due or maintenance_on() or (done and now - done[-1]["ts"] < MIN_APART):
            return
        sc = self.bot.get_cog("SpawnCog")
        if sc is None:
            return
        pool = await asyncio.to_thread(card_pool, plan["lo"], plan["hi"])
        shown = {d["key"] for d in done}
        pool = [c for c in pool if c["playername_key"] not in shown] or pool
        if not pool:
            print("[bonus] no card with these OVRs can spawn")
            return
        # nobody is talking anywhere: wait up to 10 minutes, then take any server
        for ch in self._channels(sc, {d["guild"] for d in done}, final=now - due > 600)[:4]:
            card = spawn_cog.pick_from(pool)
            res = await sc.spawn(ch, card=card, manual=True)
            if res.startswith("Spawned"):
                fresh = await asyncio.to_thread(bonus_spawn.load)
                done.append({"ts": time.time(), "guild": ch.guild.id, "server": ch.guild.name,
                             "key": card["playername_key"], "card": card["playername"], "ovr": int(card["ovr"])})
                if fresh and fresh.get("id") == plan["id"]:         # stopped or replaced meanwhile: leave that alone
                    await asyncio.to_thread(bonus_spawn.save, plan)
                    if len(done) >= len(plan["times"]):
                        await self._finish(plan)
                return
            print(f"[bonus] {ch.guild.name}: {res}")

    async def _finish(self, plan: dict):
        await asyncio.to_thread(bonus_spawn.stop)
        lines = [f"<t:{int(d['ts'])}:t> **{discord.utils.escape_markdown(d['card'])}** ({d['ovr']} OVR) in "
                 f"{discord.utils.escape_markdown(d['server'])}" for d in plan["done"]]
        text = f"**Bonus drop finished: {len(plan['done'])}/{len(plan['times'])} cards**\n" + "\n".join(lines)
        print("[bonus] finished", len(plan["done"]), "cards")
        try:
            owner = self.bot.get_user(OWNER_ID) or await self.bot.fetch_user(OWNER_ID)
            await owner.send(text[:2000])
        except discord.HTTPException:
            pass

    @loop.before_loop
    async def _ready(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(BonusSpawnCog(bot))
