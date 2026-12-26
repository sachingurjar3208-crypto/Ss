"""Rush Cricket 3D (the phone game): the link between the game and the bot.

  * `rclink`       the bot sends a 6 digit code in DM; typed into the game it brings the player's own XI into the game
  * `rcunlink`     the game on every phone is unlinked again
  * `rcgamedm`     on / off: DM when somebody challenges you while you are not in the game
  * card pictures the game shows the cards of the bot. A phone that is linked may ask for the picture of a card
  * live 1v1       the game keeps a WebSocket open here. The bot finds players, passes challenges on and hands
                   every ball of a match from one phone to the other. No coins, stars or cards are won or lost.

The game only READS names, team names and playing XIs. Nothing in here can change a squad or a balance.
Port: GAME_PORT in .env, 8090 if nothing is set (Razorpay keeps its own port).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import random
import secrets
import tempfile
import time
from pathlib import Path

import discord
from aiohttp import WSMsgType, web
from discord.ext import commands
from PIL import Image

import card_db
import economy
import game_looks
import squad_logic as sl

CODE_LIFE = 600                 # seconds a link code works
ASK_LIFE = 15 * 60              # seconds a challenge stays open
IDLE_LIFE = 80                  # seconds without a ball before the waiting player wins
BACK_LIFE = 45                  # seconds to come back after a lost connection
MAX_MSG = 6000                  # bytes
OVERS = (2, 5, 10)
STYLES = {"fast": "fast", "medium pacer": "medium", "medium": "medium", "off spin": "off", "leg spin": "leg",
          "left arm orthodox": "leg", "orthodox": "leg"}


# ── storage ──────────────────────────────────────────────────────────────────
def _ensure(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS game_links (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created REAL)")
    conn.execute("CREATE TABLE IF NOT EXISTS game_players (user_id INTEGER PRIMARY KEY, name TEXT, won INTEGER NOT NULL DEFAULT 0, "
                 "lost INTEGER NOT NULL DEFAULT 0, tied INTEGER NOT NULL DEFAULT 0, dm INTEGER NOT NULL DEFAULT 1)")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(uid: int, name: str) -> str:
    token = secrets.token_urlsafe(32)
    with economy._tx() as conn:
        _ensure(conn)
        conn.execute("INSERT INTO game_links VALUES (?, ?, ?)", (_hash(token), uid, time.time()))
        conn.execute("DELETE FROM game_links WHERE user_id = ? AND token_hash NOT IN "
                     "(SELECT token_hash FROM game_links WHERE user_id = ? ORDER BY created DESC LIMIT 3)", (uid, uid))
        conn.execute("INSERT INTO game_players (user_id, name) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET name = excluded.name", (uid, name))
    return token


def user_of(token) -> int | None:
    if not isinstance(token, str) or not 20 <= len(token) <= 100:
        return None
    with economy._tx() as conn:
        _ensure(conn)
        row = conn.execute("SELECT user_id FROM game_links WHERE token_hash = ?", (_hash(token),)).fetchone()
    return int(row["user_id"]) if row else None


def unlink(uid: int) -> int:
    with economy._tx() as conn:
        _ensure(conn)
        return conn.execute("DELETE FROM game_links WHERE user_id = ?", (uid,)).rowcount


def set_dm(uid: int, on: bool | None) -> bool:
    """on = None only asks. Returns the setting."""
    with economy._tx() as conn:
        _ensure(conn)
        if on is not None:
            conn.execute("INSERT INTO game_players (user_id, dm) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET dm = excluded.dm", (uid, int(on)))
        row = conn.execute("SELECT dm FROM game_players WHERE user_id = ?", (uid,)).fetchone()
    return bool(row["dm"]) if row else True


def add_result(winner: int | None, loser: int | None, tie: tuple = ()) -> None:
    with economy._tx() as conn:
        _ensure(conn)
        for uid, col in ((winner, "won"), (loser, "lost"), *((u, "tied") for u in tie)):
            if uid is not None:
                conn.execute(f"UPDATE game_players SET {col} = {col} + 1 WHERE user_id = ?", (uid,))


# ── card pictures ────────────────────────────────────────────────────────────
CARD_W = 420                    # pixels; the phone shows it at most this wide
CARD_DIR = Path(tempfile.gettempdir()) / "rush_game_cards"
_pictures: dict[str, str] = {}  # picture id -> image file of the card


def picture_id(card) -> str:
    """Id of the card's picture as it is now ("" = no picture). A redrawn card gets a new id, so phones load it again."""
    path = card["image_path"]
    try:
        stamp = Path(path).stat().st_mtime_ns if path else None
    except OSError:
        stamp = None
    if stamp is None:
        return ""
    pid = hashlib.sha256(f"{path}|{stamp}".encode()).hexdigest()[:20]
    _pictures[pid] = path
    return pid


def picture(pid) -> str | None:
    """The card picture, small, as base64 WebP. None = there is no such picture (any more)."""
    if not isinstance(pid, str) or len(pid) != 20 or not pid.isalnum():
        return None
    if pid not in _pictures:                                    # after a restart: learn all ids again
        for c in card_db.list_all_cards():
            picture_id(c)
    path = _pictures.get(pid)
    if path is None:
        return None
    small = CARD_DIR / f"{pid}.webp"
    if not small.exists():
        CARD_DIR.mkdir(exist_ok=True)
        with Image.open(path) as im:
            im = im.convert("RGBA")
            box = im.getbbox()
            if box:
                im = im.crop(box)
            im.thumbnail((CARD_W, CARD_W * 2), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, "WEBP", quality=82, method=4)
        tmp = small.with_suffix(f".{secrets.token_hex(4)}")
        tmp.write_bytes(buf.getvalue())
        tmp.replace(small)
    return base64.b64encode(small.read_bytes()).decode()


def team_of(uid: int) -> dict | None:
    """The playing XI in batting order, as the game wants it. None = no team / empty XI."""
    user = economy.get_user(uid)
    if user is None:
        return None
    cards = sl.xi_cards(uid)
    if not cards:
        return None
    out = []
    for c in cards[:11]:
        bt = str(card_db.effective_bowling_type(c) or "").strip().lower()
        out.append({"name": str(c["playername"])[:28], "short": str(c["displayname"] or c["playername"])[:16], "role": card_db.effective_role(c),
                    "bat": int(c["bat"]), "bowl": int(c["bowl"]), "style": STYLES.get(bt, "medium"),
                    "ovr": int(c["ovr"]), "img": picture_id(c),
                    **game_looks.of(c["playername"], c["role"] if "role" in c.keys() else None)})
    return {"name": str(user["team_name"])[:22], "ovr": sl.average_ovr(cards), "players": out}


def find_teams(q: str, me: int, limit: int = 20) -> list[tuple[int, str]]:
    """Teams whose name contains q (and that have an XI)."""
    q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    conn = economy._conn()
    try:
        return [(int(r["user_id"]), str(r["team_name"])) for r in conn.execute(
            "SELECT user_id, team_name FROM users WHERE team_name LIKE ? ESCAPE '\\' AND user_id != ? AND user_id IN (SELECT user_id FROM xi) "
            "ORDER BY LENGTH(team_name) LIMIT ?", (f"%{q}%", me, limit))]
    finally:
        conn.close()


# ── the live part ────────────────────────────────────────────────────────────
class Player:
    __slots__ = ("uid", "ws", "name", "team", "room", "n", "t0", "asked", "last")

    def __init__(self, uid: int, ws, name: str, team: dict):
        self.uid, self.ws, self.name, self.team = uid, ws, name, team
        self.room = None
        self.n, self.t0, self.asked = 0, 0.0, []
        self.last = time.monotonic()    # his last ball


class Room:
    def __init__(self, a: int, b: int, overs: int):
        self.id = secrets.token_hex(8)
        self.uids = (a, b)
        self.overs = overs
        self.done: dict[int, int] = {}
        self.gone: dict[int, asyncio.Task] = {}
        self.saved = False

    def other(self, uid: int) -> int:
        return self.uids[1] if uid == self.uids[0] else self.uids[0]


class Hub:
    """Who is in the game, open challenges and running matches. No Discord in here, so it can be tested alone."""

    def __init__(self, name_of, tell):
        self.name_of = name_of          # uid -> Discord name
        self.tell = tell                # async (to_uid, from_name, team, overs): challenge for somebody who is not in the game
        self.online: dict[int, Player] = {}
        self.rooms: dict[str, Room] = {}
        self.asks: dict[tuple[int, int], tuple[float, int]] = {}      # (from, to) -> (until, overs)
        self.codes: dict[str, tuple] = {}         # code -> (uid, until[, ip that used it])
        self.tries: dict[str, list[float]] = {}
        self.told: dict[int, list[float]] = {}

    # -- link codes
    def new_code(self, uid: int) -> str:
        now = time.time()
        self.codes = {c: v for c, v in self.codes.items() if v[1] > now and v[0] != uid}
        while True:
            code = f"{secrets.randbelow(900_000) + 100_000}"
            if code not in self.codes:
                self.codes[code] = (uid, now + CODE_LIFE)
                return code

    def too_many(self, ip: str, limit: int = 8, window: float = 600.0) -> bool:
        now = time.time()
        if len(self.tries) > 5000:
            self.tries = {k: v for k, v in self.tries.items() if v and v[-1] > now - window}
        t = self.tries[ip] = [x for x in self.tries.get(ip, []) if x > now - window]
        if len(t) >= limit:
            return True
        t.append(now)
        return False

    async def _link(self, ip: str, body: dict) -> dict:
        if self.too_many(ip):
            return {"err": "Too many tries. Wait 10 minutes."}
        code = str(body.get("code"))
        hit = self.codes.get(code)
        if hit is None or hit[1] < time.time():
            return {"err": "Wrong or old code. Type rclink in Discord for a new one."}
        team = await asyncio.to_thread(team_of, hit[0])
        if team is None:
            return {"err": "Your XI is empty. Set it in Discord with rcautoxi first."}
        # used up, but for a minute the same phone may ask again when the answer got lost on the way
        if len(hit) == 2:
            self.codes[code] = (hit[0], time.time() + 60, ip)
        elif hit[2] != ip:
            return {"err": "Wrong or old code. Type rclink in Discord for a new one."}
        name = self.name_of(hit[0])
        token = await asyncio.to_thread(new_token, hit[0], name)
        return {"token": token, "user": name, "team": team}

    async def _team(self, ip: str, body: dict) -> dict:
        if self.too_many("t" + ip, 40, 60):
            return {"err": "Too fast. Wait a minute."}
        uid = await asyncio.to_thread(user_of, body.get("token"))
        if uid is None:
            return {"err": "Link your Discord team again."}
        team = await asyncio.to_thread(team_of, uid)
        return {"team": team} if team else {"err": "Your XI is empty. Set it in Discord with rcautoxi first."}

    async def _card(self, ip: str, body: dict) -> dict:
        uid = await asyncio.to_thread(user_of, body.get("token"))
        if uid is None:
            return {"err": "Link your Discord team again."}
        if self.too_many(f"c{uid}", 150, 60):
            return {"err": "Too fast. Wait a minute."}
        img = await asyncio.to_thread(picture, body.get("img"))
        return {"img": img} if img else {"err": "No picture"}

    async def api(self, ip: str, path: str, body) -> dict:
        """One question from the game. Comes over HTTP or, when a network spoils that, over the WebSocket."""
        do = {"/game/link": self._link, "/game/team": self._team, "/game/card": self._card}.get(path)
        if do is None or not isinstance(body, dict):
            return {"err": "Wrong question"}
        try:
            return await do(ip, body)
        except Exception as e:
            print(f"✗ Rush Cricket 3D {path}: {type(e).__name__}: {e}", flush=True)
            return {"err": f"Server error ({type(e).__name__}). Tell the bot owner."}

    async def http_api(self, req: web.Request) -> web.Response:
        try:
            body = await req.json()
        except Exception:
            body = None
        return web.json_response(await self.api(req.remote or "?", req.path, body))

    # -- live
    async def send(self, uid: int, m: dict) -> bool:
        p = self.online.get(uid)
        if p is None or p.ws.closed:
            return False
        try:
            await asyncio.wait_for(p.ws.send_str(json.dumps(m)), 5)
            return True
        except Exception:
            return False

    async def http_ws(self, req: web.Request) -> web.StreamResponse:
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_MSG)
        await ws.prepare(req)
        p = None
        try:
            first = await asyncio.wait_for(ws.receive(), 10)
            m = json.loads(first.data) if first.type == WSMsgType.TEXT else {}
            if isinstance(m, dict) and m.get("t") == "api":
                await ws.send_str(json.dumps(await self.api(req.remote or "?", str(m.get("path")), m.get("body"))))
                await asyncio.wait_for(ws.receive(), 10)        # the game closes; closing first would lose the answer
                return ws
            uid = await asyncio.to_thread(user_of, m.get("token")) if isinstance(m, dict) and m.get("t") == "hi" else None
            team = await asyncio.to_thread(team_of, uid) if uid else None
            if uid is None or team is None:
                await ws.send_str(json.dumps({"t": "bad"}))
                await asyncio.wait_for(ws.receive(), 10)
                return ws
            old = self.online.get(uid)
            p = self.online[uid] = Player(uid, ws, self.name_of(uid), team)
            if old is not None:
                p.room = old.room
                await old.ws.close()
            await self._hello(p, m)
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    break
                now = time.monotonic()
                if now - p.t0 > 1:
                    p.t0, p.n = now, 0
                p.n += 1
                if p.n > 400:
                    break
                try:
                    m = json.loads(msg.data)
                except ValueError:
                    break
                if isinstance(m, dict):
                    await self.on(p, m)
        except (asyncio.TimeoutError, ConnectionError, ValueError):
            pass
        finally:
            if p is not None and self.online.get(p.uid) is p:
                self.online.pop(p.uid, None)
                room = self.rooms.get(p.room or "")
                if room is not None:                            # some time to come back
                    room.gone[p.uid] = asyncio.create_task(self._gone_for_good(room, p.uid))
            if not ws.closed:
                await ws.close()
        return ws

    async def _hello(self, p: Player, m: dict) -> None:
        room = self.rooms.get(str(m.get("room") or ""))
        if room is not None and p.uid in room.uids:
            p.room = room.id
            task = room.gone.pop(p.uid, None)
            if task:
                task.cancel()
            await self.send(p.uid, {"t": "hi"})
            await self.send(room.other(p.uid), {"t": "resend", "got": int(m.get("got", 0) or 0)})    # what he missed
            await self.send(p.uid, {"t": "resend", "got": 0})                                       # and what the other missed
            return
        if p.room:
            await self.end(self.rooms.get(p.room), p.uid)
        p.room = None
        await self.send(p.uid, {"t": "hi"})
        if m.get("room"):
            await self.send(p.uid, {"t": "left"})
        for (a, b), (until, overs) in list(self.asks.items()):  # challenges that came while he was away
            if until < time.time():
                self.asks.pop((a, b), None)
            elif b == p.uid and a in self.online and not self.online[a].room:
                await self._show_ask(a, b, overs)

    async def _gone_for_good(self, room: Room, uid: int) -> None:
        await asyncio.sleep(BACK_LIFE)
        await self.end(room, uid)

    async def end(self, room: Room | None, leaver: int | None = None) -> None:
        """The room closes; whoever is still there is told when the other one left."""
        if room is None or self.rooms.pop(room.id, None) is None:
            return
        for t in room.gone.values():
            if t is not asyncio.current_task():
                t.cancel()
        inside = [u for u in room.uids if u in self.online and self.online[u].room == room.id]
        for u in inside:
            self.online[u].room = None
        if leaver is not None and not room.saved:
            room.saved = True
            if room.other(leaver) in inside:                    # not when he is already in a new match
                await self.send(room.other(leaver), {"t": "left"})
            await asyncio.to_thread(add_result, room.other(leaver), leaver)

    def _row(self, uid: int, team: str, ovr: int) -> dict:
        p = self.online.get(uid)
        return {"id": str(uid), "team": team, "name": self.name_of(uid), "ovr": ovr, "on": p is not None, "busy": bool(p and p.room)}

    async def _show_ask(self, a: int, b: int, overs: int) -> None:
        p = self.online[a]
        await self.send(b, {"t": "ask", "id": str(a), "team": p.team["name"], "ovr": p.team["ovr"], "overs": overs})

    async def on(self, p: Player, m: dict) -> None:
        t = m.get("t")
        if t == "play":                                         # a ball: straight to the other phone
            room = self.rooms.get(p.room or "")
            if room is not None and isinstance(m.get("m"), dict):
                p.last = time.monotonic()
                await self.send(room.other(p.uid), {"t": "play", "m": m["m"]})
        elif t == "find":
            q = str(m.get("q") or "").strip()[:30]
            rows = [self._row(o.uid, o.team["name"], o.team["ovr"]) for o in list(self.online.values())
                    if o.uid != p.uid and (not q or q.lower() in o.team["name"].lower() or q.lower() in o.name.lower())][:40]
            if len(q) >= 3:
                have = {r["id"] for r in rows}
                for uid, team in await asyncio.to_thread(find_teams, q, p.uid):
                    if str(uid) not in have:
                        rows.append(self._row(uid, team, await asyncio.to_thread(lambda u=uid: sl.average_ovr(sl.xi_cards(u)))))
            rows.sort(key=lambda r: (not r["on"], r["busy"], -r["ovr"]))
            await self.send(p.uid, {"t": "list", "players": rows})
        elif t == "ask":
            await self._ask(p, m)
        elif t == "cancel":
            for k in [k for k in self.asks if k[0] == p.uid]:
                self.asks.pop(k, None)
                await self.send(k[1], {"t": "gone"})
        elif t in ("yes", "no"):
            await self._answer(p, m, t == "yes")
        elif t == "leave":
            room = self.rooms.get(p.room or "")
            if room is not None:
                await self.end(room, None if room.saved else p.uid)
        elif t == "idle":                                       # he waits and the other one does nothing
            room = self.rooms.get(p.room or "")
            o = self.online.get(room.other(p.uid)) if room else None
            if o is not None and o.room == room.id and time.monotonic() - max(o.last, p.last) > IDLE_LIFE:
                await self.end(room, o.uid)
                await self.send(o.uid, {"t": "idle"})
        elif t == "done":
            await self._done(p, m)

    async def _ask(self, p: Player, m: dict) -> None:
        try:
            to, overs = int(m["to"]), int(m["overs"])
        except (KeyError, TypeError, ValueError):
            return
        now = time.time()
        p.asked = [x for x in p.asked if x > now - 60]
        if p.room or to == p.uid or overs not in OVERS:
            return
        if len(p.asked) >= 6:
            await self.send(p.uid, {"t": "no", "why": "Too many challenges. Wait a minute."})
            return
        p.asked.append(now)
        team = await asyncio.to_thread(team_of, to)
        if team is None:
            await self.send(p.uid, {"t": "no", "why": "This player has no team."})
            return
        o = self.online.get(to)
        if o is not None and o.room:
            await self.send(p.uid, {"t": "no", "why": "This player is in a match now."})
            return
        self.asks[(p.uid, to)] = (now + ASK_LIFE, overs)
        await self.send(p.uid, {"t": "asked", "team": team["name"], "on": o is not None})
        if o is not None:
            await self._show_ask(p.uid, to, overs)
            return
        told = self.told[to] = [x for x in self.told.get(to, []) if x > now - 3600]
        if len(told) < 3 and (not told or told[-1] < now - 600):       # at most 3 DMs an hour, 10 minutes apart
            told.append(now)
            await self.tell(to, p.name, p.team["name"], overs)

    async def _answer(self, p: Player, m: dict, yes: bool) -> None:
        try:
            a = int(m["to"])
        except (KeyError, TypeError, ValueError):
            return
        ask = self.asks.pop((a, p.uid), None)
        if ask is None or ask[0] < time.time():
            if yes:
                await self.send(p.uid, {"t": "no", "why": "This challenge is over."})
            return
        o = self.online.get(a)
        if not yes:
            await self.send(a, {"t": "no", "why": f"{p.team['name']} declined the challenge."})
            return
        if o is None or o.room or p.room:
            await self.send(p.uid, {"t": "no", "why": "The other player is not there any more."})
            return
        for q in (o, p):
            q.team = await asyncio.to_thread(team_of, q.uid) or q.team          # the XI as it is now
        room = Room(o.uid, p.uid, ask[1])
        self.rooms[room.id] = room
        o.room = p.room = room.id
        o.last = p.last = time.monotonic()
        first, day = random.random() < .5, random.random() < .5
        for me, opp, bat in ((o, p, first), (p, o, not first)):
            await self.send(me.uid, {"t": "start", "room": room.id, "overs": room.overs, "day": day, "bat": bat, "me": me.team, "opp": opp.team})

    async def _done(self, p: Player, m: dict) -> None:
        """Both phones report the same result, otherwise nothing is counted."""
        room = self.rooms.get(p.room or "")
        if room is None or room.saved:
            return
        try:
            room.done[p.uid] = max(-1, min(1, int(m["w"])))
        except (KeyError, TypeError, ValueError):
            return
        a, b = room.uids
        if len(room.done) == 2:
            room.saved = True
            if room.done[a] == -room.done[b]:
                if room.done[a] == 0:
                    await asyncio.to_thread(add_result, None, None, room.uids)
                else:
                    await asyncio.to_thread(add_result, *((a, b) if room.done[a] > 0 else (b, a)))

    def app(self) -> web.Application:
        app = web.Application(client_max_size=4096)
        app.router.add_post("/game/link", self.http_api)
        app.router.add_post("/game/team", self.http_api)
        app.router.add_post("/game/card", self.http_api)
        app.router.add_get("/game/ws", self.http_ws)
        app.router.add_get("/game", lambda r: asyncio.sleep(0, web.Response(text="Rush Cricket 3D server is running")))
        return app


# ── Discord ──────────────────────────────────────────────────────────────────
class GameCog(commands.Cog, name="Rush Cricket 3D"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.hub = Hub(self._name, self._tell)
        self.runner: web.AppRunner | None = None

    async def cog_load(self) -> None:
        port = int(os.getenv("GAME_PORT", "8090"))
        try:
            self.runner = web.AppRunner(self.hub.app(), access_log=None)
            await self.runner.setup()
            await web.TCPSite(self.runner, "0.0.0.0", port).start()
            print(f"✓ Rush Cricket 3D server on port {port}", flush=True)
        except Exception as e:                                   # the bot itself must always start
            print(f"✗ Rush Cricket 3D server did not start: {type(e).__name__}: {e}")

    async def cog_unload(self) -> None:
        for p in list(self.hub.online.values()):
            await p.ws.close()
        if self.runner:
            await self.runner.cleanup()

    def _name(self, uid: int) -> str:
        u = self.bot.get_user(uid)
        return (u.display_name if u else "Player")[:24]

    async def _tell(self, uid: int, name: str, team: str, overs: int) -> None:
        if not await asyncio.to_thread(set_dm, uid, None):
            return
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(embed=discord.Embed(
                title="Rush Cricket 3D challenge", color=discord.Color.from_rgb(237, 33, 56),
                description=f"**{discord.utils.escape_markdown(team)}** ({discord.utils.escape_markdown(name)}) wants to play you, **{overs} overs**.\n"
                            "Open the game and go to **Challenge a player** to accept. The challenge stays open for 15 minutes while they wait.\n"
                            "-# No more of these messages: `rcgamedm off`"))
        except discord.HTTPException:
            pass

    @commands.command(name="rclink")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def rclink(self, ctx: commands.Context):
        """Link your team to the Rush Cricket 3D game."""
        if await asyncio.to_thread(team_of, ctx.author.id) is None:
            await ctx.send("You need a playing XI first. Use `rcstarterpack` for your first players, or `rcautoxi`.")
            return
        code = self.hub.new_code(ctx.author.id)
        emb = discord.Embed(title="Rush Cricket 3D", color=discord.Color.from_rgb(237, 33, 56),
                            description=f"Your code: **`{code}`**\n\nOpen the game, go to **My team**, press **Link Discord** and type this code. "
                                        "It works for 10 minutes, once.\n-# Never give this code to anyone.")
        try:
            await ctx.author.send(embed=emb)
        except discord.HTTPException:
            await ctx.send("I can't send you a private message. Allow direct messages from this server, then use `rclink` again.")
            return
        if ctx.guild:
            await ctx.send("I sent you the code in a private message.")

    @commands.command(name="rcunlink")
    async def rcunlink(self, ctx: commands.Context):
        """Unlink the Rush Cricket 3D game on all your phones."""
        n = await asyncio.to_thread(unlink, ctx.author.id)
        p = self.hub.online.get(ctx.author.id)
        if p:
            await p.ws.close()
        await ctx.send("The game is unlinked." if n else "No game is linked to your account.")

    @commands.command(name="rcgamedm")
    async def rcgamedm(self, ctx: commands.Context, mode: str | None = None):
        """Private messages when somebody challenges you in Rush Cricket 3D: on / off."""
        want = {"on": True, "off": False}.get((mode or "").lower())
        on = await asyncio.to_thread(set_dm, ctx.author.id, want)
        await ctx.send(f"Challenge messages are **{'on' if on else 'off'}**." + ("" if want is not None else " Change it with `rcgamedm on` or `rcgamedm off`."))


async def setup(bot: commands.Bot):
    await bot.add_cog(GameCog(bot))
