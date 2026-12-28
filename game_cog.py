"""Rush Cricket 3D (the phone game): the link between the game and the bot.

  * `rclink`       the bot sends a 6 digit code in DM; typed into the game it brings the player's own XI into the game
  * `rcunlink`     the game on every phone is unlinked again
  * `rcgamedm`     on / off: DM when somebody challenges you while you are not in the game
  * `rcchallenge`  challenge somebody from Discord: rcchallenge @user 5
  * `rcmail`       the mailbox: all challenges of the last 24 hours, with buttons to accept or decline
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
import sigbox
import squad_logic as sl

CODE_LIFE = 600                 # seconds a link code works
MAIL_LIFE = 24 * 3600           # seconds a challenge stays in the mailbox
MAIL_MAX = 20                   # challenges in one mailbox; the oldest goes first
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
    # state 0 = waits for an answer, 1 = accepted, the match starts when both are in the game
    conn.execute("CREATE TABLE IF NOT EXISTS game_mail (from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, overs INTEGER NOT NULL, "
                 "state INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, PRIMARY KEY (from_id, to_id))")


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


# ── mailbox ──────────────────────────────────────────────────────────────────
def mail_put(a: int, b: int, overs: int) -> None:
    with economy._tx() as conn:
        _ensure(conn)
        conn.execute("DELETE FROM game_mail WHERE created < ?", (time.time() - MAIL_LIFE,))
        conn.execute("INSERT OR REPLACE INTO game_mail VALUES (?, ?, ?, 0, ?)", (a, b, overs, time.time()))
        conn.execute("DELETE FROM game_mail WHERE to_id = ? AND from_id NOT IN "
                     "(SELECT from_id FROM game_mail WHERE to_id = ? ORDER BY created DESC LIMIT ?)", (b, b, MAIL_MAX))


def mail_get(a: int, b: int) -> dict | None:
    with economy._tx() as conn:
        _ensure(conn)
        row = conn.execute("SELECT * FROM game_mail WHERE from_id = ? AND to_id = ? AND created > ?", (a, b, time.time() - MAIL_LIFE)).fetchone()
    return dict(row) if row else None


def mail_accept(a: int, b: int) -> bool:
    with economy._tx() as conn:
        _ensure(conn)
        return conn.execute("UPDATE game_mail SET state = 1, created = ? WHERE from_id = ? AND to_id = ? AND created > ?",
                            (time.time(), a, b, time.time() - MAIL_LIFE)).rowcount > 0


def mail_drop(a: int, b: int) -> bool:
    with economy._tx() as conn:
        _ensure(conn)
        return conn.execute("DELETE FROM game_mail WHERE from_id = ? AND to_id = ?", (a, b)).rowcount > 0


def mail_of(uid: int) -> list[dict]:
    """Everything that concerns him, newest first: challenges he got, and the ones he sent."""
    with economy._tx() as conn:
        _ensure(conn)
        rows = conn.execute("SELECT m.*, u.team_name AS team FROM game_mail m JOIN users u ON u.user_id = "
                            "CASE WHEN m.to_id = ? THEN m.from_id ELSE m.to_id END "
                            "WHERE (m.to_id = ? OR m.from_id = ?) AND m.created > ? ORDER BY m.created DESC LIMIT 40",
                            (uid, uid, uid, time.time() - MAIL_LIFE)).fetchall()
    return [dict(r) for r in rows]


def saved_name(uid: int) -> str:
    with economy._tx() as conn:
        _ensure(conn)
        row = conn.execute("SELECT name FROM game_players WHERE user_id = ?", (uid,)).fetchone()
    return (row["name"] if row else "") or ""


def save_name(uid: int, name: str) -> None:
    with economy._tx() as conn:
        _ensure(conn)
        conn.execute("INSERT INTO game_players (user_id, name) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET name = excluded.name", (uid, name))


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
                    "ovr": int(c["ovr"]), "img": picture_id(c), "c": str(c["country"] or "")[:24],
                    **game_looks.of(c["playername"], c["role"] if "role" in c.keys() else None)})
    return {"name": str(user["team_name"])[:22], "ovr": sl.average_ovr(cards), "players": out}


def wallet_of(uid: int) -> dict:
    """Coins and RCP for the top bar of the game. Only ever sent to the owner."""
    try:
        return {"coins": int(economy.get_balance(uid)), "rcp": int(sigbox.rcp_balance(uid))}
    except Exception:
        return {}


def find_linked(me: int, limit: int = 30) -> list[tuple[int, str]]:
    """Players who have the game on their phone, the last linked ones first."""
    with economy._tx() as conn:
        _ensure(conn)
        return [(int(r["user_id"]), str(r["team_name"])) for r in conn.execute(
            "SELECT u.user_id, u.team_name, MAX(l.created) AS c FROM game_links l JOIN users u ON u.user_id = l.user_id "
            "WHERE u.user_id != ? AND u.user_id IN (SELECT user_id FROM xi) GROUP BY u.user_id ORDER BY c DESC LIMIT ?", (me, limit))]


def find_teams(q: str, me: int, limit: int = 20) -> list[tuple[int, str]]:
    """Teams whose name, or whose owner's Discord name, contains q (and that have an XI)."""
    q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    with economy._tx() as conn:
        _ensure(conn)
        return [(int(r["user_id"]), str(r["team_name"])) for r in conn.execute(
            "SELECT u.user_id, u.team_name FROM users u LEFT JOIN game_players g ON g.user_id = u.user_id "
            "WHERE (u.team_name LIKE ? ESCAPE '\\' OR g.name LIKE ? ESCAPE '\\') AND u.user_id != ? AND u.user_id IN (SELECT user_id FROM xi) "
            "ORDER BY LENGTH(u.team_name) LIMIT ?", (f"%{q}%", f"%{q}%", me, limit))]


# ── the live part ────────────────────────────────────────────────────────────
class Player:
    __slots__ = ("uid", "ws", "name", "team", "room", "n", "t0", "asked", "last", "away", "late", "v")

    def __init__(self, uid: int, ws, name: str, team: dict):
        self.uid, self.ws, self.name, self.team = uid, ws, name, team
        self.room = None
        self.n, self.t0, self.asked = 0, 0.0, []
        self.last = time.monotonic()    # his last ball
        self.v = 0                      # rules of the game on his phone; two phones must have the same
        self.late = None                # the match he has finished and left while the other one still plays its end
        self.away = False               # in the app, but playing the computer: no pop-ups, only the mailbox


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

    def __init__(self, name_of, tell, ready):
        self.name_of = name_of          # uid -> Discord name (may ask the database)
        self.tell = tell                # async (to_uid, from_uid, from_name, team, overs): challenge for somebody who is not in the game
        self.ready = ready              # async (to_uid, name, overs): his challenge was accepted while he is not in the game
        self.online: dict[int, Player] = {}
        self.rooms: dict[str, Room] = {}
        self.codes: dict[str, tuple] = {}         # code -> (uid, until[, ip that used it])
        self.tries: dict[str, list[float]] = {}
        self.told: dict[int, list[float]] = {}
        self.met: dict[frozenset, float] = {}
        self.closed: dict[str, float] = {}        # matches that ended here; one that is not in here was cut off by a restart of the bot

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
        name = await asyncio.to_thread(self.name_of, hit[0])
        token = await asyncio.to_thread(new_token, hit[0], name)
        return {"token": token, "user": name, "team": team, **await asyncio.to_thread(wallet_of, hit[0])}

    async def _team(self, ip: str, body: dict) -> dict:
        if self.too_many("t" + ip, 40, 60):
            return {"err": "Too fast. Wait a minute."}
        uid = await asyncio.to_thread(user_of, body.get("token"))
        if uid is None:
            return {"err": "Link your Discord team again."}
        team = await asyncio.to_thread(team_of, uid)
        return {"team": team, **await asyncio.to_thread(wallet_of, uid)} if team else {"err": "Your XI is empty. Set it in Discord with rcautoxi first."}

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
            p = self.online[uid] = Player(uid, ws, await asyncio.to_thread(self.name_of, uid), team)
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
        try:
            p.v = int(m.get("v") or 0)
        except (TypeError, ValueError):
            pass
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
            await self.send(p.uid, {"t": "left" if p.v == 0 or str(m["room"]) in self.closed else "void"})
        await self.mail(p.uid)
        await self._meet(p)

    async def _meet(self, p: Player) -> None:
        """An accepted challenge whose other man is here too: ask him now, one tap starts the match."""
        for r in await asyncio.to_thread(mail_of, p.uid):
            o = self.online.get(r["from_id"] if r["to_id"] == p.uid else r["to_id"])
            pair = frozenset((p.uid, o.uid)) if o else None
            if r["state"] == 1 and o is not None and not (o.room or o.away or p.room or p.away) and self.met.get(pair, 0) < time.time() - 60:
                self.met[pair] = time.time()                    # a bad line must not bring the pop-up again and again
                await self._pop(p.uid, o.uid, r["overs"])
                return

    # -- mailbox
    async def mail(self, uid: int) -> None:
        """The mailbox as it is now, to the phone if it is in the game."""
        if uid not in self.online:
            return
        out = []
        for r in await asyncio.to_thread(mail_of, uid):
            mine = r["from_id"] == uid
            other = r["to_id"] if mine else r["from_id"]
            o = self.online.get(other)
            out.append({"id": str(other), "team": r["team"], "name": await asyncio.to_thread(self.name_of, other), "overs": r["overs"], "mine": mine,
                        "ok": r["state"] == 1, "on": o is not None, "busy": bool(o and (o.room or o.away)), "age": int(time.time() - r["created"])})
        await self.send(uid, {"t": "mail", "list": out})

    async def request(self, a: int, a_team: str, b: int, overs: int) -> None:
        """A challenge from the game or from Discord goes into the mailbox; a phone in the game gets it at once."""
        if await asyncio.to_thread(mail_get, b, a):             # each has asked the other: that is a yes
            why = await self.accept(b, a)
            if why:
                await self.send(a, {"t": "no", "why": why})
            return
        await asyncio.to_thread(mail_put, a, b, overs)
        await self.mail(a)
        await self.mail(b)
        o = self.online.get(b)
        if o is not None and not o.room:
            if not o.away and a in self.online:
                await self._show_ask(a, b, overs)
            return
        now = time.time()
        told = self.told[b] = [x for x in self.told.get(b, []) if x > now - 3600]
        if len(told) < 3 and (not told or told[-1] < now - 600):       # at most 3 DMs an hour, 10 minutes apart
            told.append(now)
            await self.tell(b, a, await asyncio.to_thread(self.name_of, a), a_team, overs)

    async def accept(self, a: int, b: int) -> str:
        """b says yes to the challenge of a. "" = the match starts now, else what is still missing."""
        r = await asyncio.to_thread(mail_get, a, b)
        if r is None:
            return "This challenge is over."
        o, p = self.online.get(a), self.online.get(b)
        if o and p and not (o.room or p.room or o.away or p.away):
            if o.v != p.v:
                say = {q.uid: (f"{w.team['name']} has an old version of the game. They must install the new one first." if q.v > w.v else
                               "Your game is too old for this match. Install the newest version first.") for q, w in ((o, p), (p, o))}
                await self.send(a, {"t": "no", "why": say[a]})
                return say[b]
            await self.start(o, p, r["overs"])
            return ""
        await asyncio.to_thread(mail_accept, a, b)
        await self.mail(a)
        await self.mail(b)
        if o is None:
            await self.ready(a, await asyncio.to_thread(self.name_of, b), r["overs"])
        if o is not None and (o.room or o.away):
            return "Accepted. The other player is in a match now. It starts from the mailbox when both of you are free."
        return "Accepted. The match can start when both of you have the game open."

    async def decline(self, a: int, b: int) -> bool:
        if not await asyncio.to_thread(mail_drop, a, b):
            return False
        team = await asyncio.to_thread(team_of, b)
        await self.send(a, {"t": "no", "why": f"{team['name'] if team else 'The other player'} declined the challenge."})
        await self.mail(a)
        await self.mail(b)
        return True

    async def _pop(self, a: int, b: int, overs: int) -> None:
        """a waits, b gets the pop-up."""
        await asyncio.to_thread(self._turn, a, b, overs)
        await self.send(a, {"t": "asked", "team": self.online[b].team["name"], "on": True})
        await self._show_ask(a, b, overs)

    @staticmethod
    def _turn(a: int, b: int, overs: int) -> None:              # b accepted once already or asked himself: now he is the one asked
        mail_drop(b, a)
        mail_put(a, b, overs)
        mail_accept(a, b)

    async def start(self, o: Player, p: Player, overs: int) -> None:
        self.met.pop(frozenset((o.uid, p.uid)), None)
        for x, y in ((o.uid, p.uid), (p.uid, o.uid)):
            await asyncio.to_thread(mail_drop, x, y)
        for q in (o, p):
            q.team = await asyncio.to_thread(team_of, q.uid) or q.team          # the XI as it is now
        room = Room(o.uid, p.uid, overs)
        self.rooms[room.id] = room
        o.room = p.room = room.id
        o.last = p.last = time.monotonic()
        first, day = random.random() < .5, random.random() < .5
        for me, opp, bat in ((o, p, first), (p, o, not first)):
            await self.send(me.uid, {"t": "start", "room": room.id, "overs": room.overs, "day": day, "bat": bat, "me": me.team, "opp": opp.team})

    async def _slow(self, room: Room, uid: int) -> None:
        await asyncio.sleep(120)
        if not room.saved:
            await self.send(room.other(uid), {"t": "left"})
        await self.end(room)

    async def _gone_for_good(self, room: Room, uid: int) -> None:
        await asyncio.sleep(BACK_LIFE)
        await self.end(room, uid)

    async def end(self, room: Room | None, leaver: int | None = None) -> None:
        """The room closes; whoever is still there is told when the other one left."""
        if room is None or self.rooms.pop(room.id, None) is None:
            return
        now = time.time()
        self.closed = {k: t for k, t in self.closed.items() if t > now - 600}
        self.closed[room.id] = now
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
        return {"id": str(uid), "team": team, "name": self.name_of(uid), "ovr": ovr, "on": p is not None, "busy": bool(p and (p.room or p.away))}

    async def _show_ask(self, a: int, b: int, overs: int) -> None:
        p = self.online[a]
        await self.send(b, {"t": "ask", "id": str(a), "team": p.team["name"], "ovr": p.team["ovr"], "overs": overs})

    async def on(self, p: Player, m: dict) -> None:
        t = m.get("t")
        if t == "play":                                         # a ball: straight to the other phone
            room = self.rooms.get(p.room or p.late or "")
            if room is not None and isinstance(m.get("m"), dict):
                p.last = time.monotonic()
                await self.send(room.other(p.uid), {"t": "play", "m": m["m"]})
        elif t == "find":
            q = str(m.get("q") or "").strip()[:30]
            here = [o for o in list(self.online.values())
                    if o.uid != p.uid and (not q or q.lower() in o.team["name"].lower() or q.lower() in o.name.lower())][:40]
            rows = [await asyncio.to_thread(self._row, o.uid, o.team["name"], o.team["ovr"]) for o in here]
            have = {r["id"] for r in rows}
            more = await asyncio.to_thread(find_teams, q, p.uid) if len(q) >= 2 else (await asyncio.to_thread(find_linked, p.uid) if not q else [])
            for uid, team in more:                              # also those who are not in the game now: they get it in the mailbox
                if str(uid) not in have:
                    rows.append(await asyncio.to_thread(lambda u=uid, n=team: self._row(u, n, sl.average_ovr(sl.xi_cards(u)))))
            rows.sort(key=lambda r: (not r["on"], r["busy"], -r["ovr"]))
            await self.send(p.uid, {"t": "list", "players": rows})
        elif t == "ask":
            await self._ask(p, m)
        elif t == "cancel":                                     # he does not want to wait any more; the challenge stays in the mailbox
            try:
                to = int(m.get("to") or 0)
            except (TypeError, ValueError):
                return
            await self.send(to, {"t": "gone", "id": str(p.uid)})
            if m.get("drop") and to:
                await asyncio.to_thread(mail_drop, p.uid, to)
                await self.mail(p.uid)
                await self.mail(to)
        elif t == "mail":
            await self.mail(p.uid)
        elif t == "wallet":
            await self.send(p.uid, {"t": "wallet", **await asyncio.to_thread(wallet_of, p.uid)})
        elif t == "ping":                                       # lets the phone notice a dead line
            await self.send(p.uid, {"t": "pong"})
        elif t == "away":
            p.away = bool(m.get("on"))
            if not p.away:
                await self.mail(p.uid)
                await self._meet(p)
        elif t in ("yes", "no"):
            await self._answer(p, m, t == "yes")
        elif t == "leave":
            room = self.rooms.get(p.room or "")
            if room is not None and p.uid in room.done and not room.saved:
                # his match is over, the slower phone still shows the end: it may finish and report, nobody loses by leaving now
                p.room, p.late = None, room.id
                room.gone[p.uid] = asyncio.create_task(self._slow(room, p.uid))
            elif room is not None:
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
            await self.send(p.uid, {"t": "no", "why": "This match is not possible. Overs: 2, 5 or 10."})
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
        await self.send(p.uid, {"t": "asked", "team": team["name"], "id": str(to), "on": o is not None and not o.room and not o.away})
        await self.request(p.uid, p.team["name"], to, overs)

    async def _answer(self, p: Player, m: dict, yes: bool) -> None:
        try:
            a = int(m["to"])
        except (KeyError, TypeError, ValueError):
            return
        if not yes:
            await self.decline(a, p.uid)
            return
        why = await self.accept(a, p.uid)
        if why:
            await self.send(p.uid, {"t": "no", "why": why})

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
            if any(self.online.get(u) is None or self.online[u].room != room.id for u in room.uids):
                await self.end(room)                            # the other one has left already

    def app(self) -> web.Application:
        app = web.Application(client_max_size=4096)
        app.router.add_post("/game/link", self.http_api)
        app.router.add_post("/game/team", self.http_api)
        app.router.add_post("/game/card", self.http_api)
        app.router.add_get("/game/ws", self.http_ws)
        app.router.add_get("/game", lambda r: asyncio.sleep(0, web.Response(text="Rush Cricket 3D server is running")))
        return app


# ── Discord ──────────────────────────────────────────────────────────────────
RED, GREEN = discord.Color.from_rgb(237, 33, 56), discord.Color.from_rgb(38, 180, 90)


class MailView(discord.ui.View):
    """Accept / Decline for up to 5 challenges. Only the man whose mailbox it is may press."""

    def __init__(self, cog: "GameCog", uid: int, items: list[tuple[int, str, int]]):
        super().__init__(timeout=900)
        self.cog, self.uid = cog, uid
        for row, (a, team, overs) in enumerate(items[:5]):
            for yes in (True, False):
                b = discord.ui.Button(label=(f"Accept {team}, {overs} ov" if yes else "Decline")[:80], row=row,
                                      style=discord.ButtonStyle.success if yes else discord.ButtonStyle.secondary)
                b.callback = self._press(a, row, yes)
                self.add_item(b)

    def _press(self, a: int, row: int, yes: bool):
        async def go(it: discord.Interaction) -> None:
            if it.user.id != self.uid:
                await it.response.send_message("This is not your mailbox. Yours: `rcmail`", ephemeral=True)
                return
            for c in self.children:
                if c.row == row:
                    c.disabled = True
            await it.response.edit_message(view=self)
            if yes:
                said = await self.cog.hub.accept(a, self.uid) or "The match starts now. Look at your phone."
            else:
                said = "Declined." if await self.cog.hub.decline(a, self.uid) else "This challenge is over."
            await it.followup.send(said, ephemeral=True)
        return go


class GameCog(commands.Cog, name="Rush Cricket 3D"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.names: dict[int, str] = {}
        self.hub = Hub(self._name, self._tell, self._ready)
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
        """The bot does not keep all members in memory, so the name he had last time is remembered."""
        u = self.bot.get_user(uid)
        if u:
            if self.names.get(uid) != u.display_name:
                self.names[uid] = u.display_name
                save_name(uid, u.display_name[:24])
            return u.display_name[:24]
        return (saved_name(uid) or "Player")[:24]

    async def _dm(self, uid: int, embed: discord.Embed, view: discord.ui.View | None = None) -> None:
        if not await asyncio.to_thread(set_dm, uid, None):
            return
        try:
            u = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await u.send(embed=embed, view=view) if view else await u.send(embed=embed)
        except discord.HTTPException:
            pass

    async def _tell(self, uid: int, a: int, name: str, team: str, overs: int) -> None:
        esc = discord.utils.escape_markdown
        await self._dm(uid, discord.Embed(
            title="Rush Cricket 3D challenge", color=RED,
            description=f"**{esc(team)}** ({esc(name)}) wants to play you, **{overs} overs**.\n"
                        "The challenge stays in your mailbox for 24 hours: `rcmail`, or the envelope at the top of the game.\n"
                        "-# No more of these messages: `rcgamedm off`"), MailView(self, uid, [(a, team, overs)]))

    async def _ready(self, uid: int, name: str, overs: int) -> None:
        await self._dm(uid, discord.Embed(
            title="Challenge accepted", color=GREEN,
            description=f"**{discord.utils.escape_markdown(name)}** accepted your {overs} over match. Open the game now, the match starts when both of you are in.\n"
                        "-# No more of these messages: `rcgamedm off`"))

    @commands.command(name="rclink")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def rclink(self, ctx: commands.Context):
        """Link your team to the Rush Cricket 3D game."""
        if await asyncio.to_thread(team_of, ctx.author.id) is None:
            await ctx.send("You need a playing XI first. Use `rcstarterpack` for your first players, or `rcautoxi`.")
            return
        code = self.hub.new_code(ctx.author.id)
        emb = discord.Embed(title="Rush Cricket 3D", color=discord.Color.from_rgb(237, 33, 56),
                            description=f"Your code: **`{code}`**\n\nOpen the game, open **MY SQUAD**, press **LINK DISCORD TEAM** and type this code. "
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

    @commands.command(name="rcchallenge")
    @commands.cooldown(3, 60, commands.BucketType.user)
    async def rcchallenge(self, ctx: commands.Context, user: discord.User | None = None, overs: int = 2):
        """Challenge somebody to a Rush Cricket 3D match: rcchallenge @user 5"""
        if user is None or overs not in OVERS:
            await ctx.send("Use it like this: `rcchallenge @user 2`. Overs: 2, 5 or 10.")
            return
        if user.bot or user.id == ctx.author.id:
            await ctx.send("Challenge another player.")
            return
        mine, his = await asyncio.to_thread(team_of, ctx.author.id), await asyncio.to_thread(team_of, user.id)
        if mine is None or his is None:
            await ctx.send("You need a playing XI first: `rcautoxi`." if mine is None else "This player has no playing XI yet.")
            return
        for u in (ctx.author, user):
            await asyncio.to_thread(save_name, u.id, u.display_name[:24])
        await self.hub.request(ctx.author.id, mine["name"], user.id, overs)
        await ctx.send(f"Your challenge ({overs} overs) is in the mailbox of **{discord.utils.escape_markdown(his['name'])}** for 24 hours. "
                       "Keep the game open to start as soon as it is accepted.", allowed_mentions=discord.AllowedMentions.none())

    @commands.command(name="rcmail", aliases=["rcmailbox"])
    @commands.cooldown(2, 10, commands.BucketType.user)
    async def rcmail(self, ctx: commands.Context):
        """Your Rush Cricket 3D challenges."""
        rows = await asyncio.to_thread(mail_of, ctx.author.id)
        esc = discord.utils.escape_markdown
        got = [r for r in rows if r["to_id"] == ctx.author.id]
        ago = lambda r: f"<t:{int(r['created'])}:R>"
        lines = [f"**{esc(r['team'])}**  |  {r['overs']} overs  |  {ago(r)}" + ("  |  accepted" if r["state"] else "") for r in got]
        sent = [f"**{esc(r['team'])}**  |  {r['overs']} overs  |  {'accepted, open the game' if r['state'] else 'no answer yet'}" for r in rows if r["from_id"] == ctx.author.id]
        emb = discord.Embed(title="Mailbox", color=RED, description=("\n".join(lines) or "No challenges for you.") + ("\n\n**You sent**\n" + "\n".join(sent[:10]) if sent else ""))
        emb.set_footer(text="Challenges stay here for 24 hours. New one: rcchallenge @user 2")
        new = [(r["from_id"], r["team"], r["overs"]) for r in got if not r["state"]]
        await ctx.send(embed=emb, view=MailView(self, ctx.author.id, new)) if new else await ctx.send(embed=emb)

    @commands.command(name="rcgamedm")
    async def rcgamedm(self, ctx: commands.Context, mode: str | None = None):
        """Private messages when somebody challenges you in Rush Cricket 3D: on / off."""
        want = {"on": True, "off": False}.get((mode or "").lower())
        on = await asyncio.to_thread(set_dm, ctx.author.id, want)
        await ctx.send(f"Challenge messages are **{'on' if on else 'off'}**." + ("" if want is not None else " Change it with `rcgamedm on` or `rcgamedm off`."))


async def setup(bot: commands.Bot):
    await bot.add_cog(GameCog(bot))
