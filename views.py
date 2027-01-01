import functools
import asyncio
import io
from pathlib import Path
import os
import random

import scorecard
import discord
import emojis
from discord import ui

_TOSS_IMG_PATH   = os.path.join(os.path.dirname(__file__), "toss_image.png")
_TOSS_HEADS_PATH = os.path.join(os.path.dirname(__file__), "toss_heads.png")
_TOSS_TAILS_PATH = os.path.join(os.path.dirname(__file__), "toss_tails.png")


def _toss_image_file() -> discord.File:
    return discord.File(_TOSS_IMG_PATH, filename="toss_image.png")


def _toss_result_file(result: str) -> tuple[discord.File, str]:
    if result == "Head" and os.path.exists(_TOSS_HEADS_PATH):
        return discord.File(_TOSS_HEADS_PATH, filename="toss_heads.png"), "toss_heads.png"
    if result == "Tail" and os.path.exists(_TOSS_TAILS_PATH):
        return discord.File(_TOSS_TAILS_PATH, filename="toss_tails.png"), "toss_tails.png"
    return discord.File(_TOSS_IMG_PATH, filename="toss_image.png"), "toss_image.png"

from game import GameState, _pname, SUPER_OVER_WICKETS
from logic import calculate_outcome, player_attributes, player_attr_levels
from commentary import build_ball_commentary
import commentary as _comm
import drs_text as _drs
import match_show
import moments as _moments
from embeds import build_scoreboard_embed, build_playing_xi_embed, build_result_embed, card_status


def _delivery_announcement(bowler_label: str, speed: float, batter: discord.Member, *, free_hit: bool = False) -> str:
    """The single line shown right before the batter picks a shot, e.g.
    "**Inswing Yorker** is coming with **147.3 kmph** — @batter, pick your shot!"
    The bowler's name and the delivery type are NOT repeated in the result
    commentary afterwards — this line is the only place they're announced."""
    from emojis import MATCH_BALL, MATCH_METER
    from embeds import SCOREBOARD_ICONS
    b_ic = f"{MATCH_BALL} " if SCOREBOARD_ICONS else ""
    m_ic = f"{MATCH_METER} " if SCOREBOARD_ICONS else ""
    prefix = "**FREE HIT!**  " if free_hit else ""
    return (f"{prefix}{b_ic}**{bowler_label}** is coming with {m_ic}**{speed:.1f} kmph** — "
            f"{batter.mention}, pick your shot!")


# ─────────────────────────────────────────────────────────────────────────────
# Crash safety net — a match must NEVER get stuck because one Discord call
# (a slow network, an expired interaction, a rate limit) happened to fail.
#
# How it works:
#   1. Every step that decides something (toss result, bat/bowl choice,
#      openers, bowler, delivery type…) ALWAYS mutates game state first and
#      ONLY THEN tries to send the next prompt. Those state changes are plain
#      assignments (e.g. `game.current_bowler = bowler`), so re-running them
#      is harmless even if the send that follows had already failed and is
#      being retried.
#   2. `_run_safely` wraps that "send the next prompt" part. If it raises,
#      the error is logged and a small `_ContinueView` (one button) is
#      posted in the channel — pressing it just retries the exact same send,
#      no game data is touched again.
#   3. For steps deep inside ball-by-ball play (where the state change is
#      NOT safely repeatable — runs/wickets already added), the fallback
#      instead calls `_resume_prompt`, which never re-applies a game event;
#      it only LOOKS at the current state and re-sends whichever prompt
#      should be showing right now. That is always safe to call again.
# ─────────────────────────────────────────────────────────────────────────────

def _match_ids(game: GameState) -> set[int]:
    ids = set()
    for attr in ("challenger", "opponent", "batting_user", "bowling_user"):
        who = getattr(game, attr, None)
        if who is not None:
            ids.add(getattr(who, "id", who))
    return ids


class _ContinueView(ui.View):
    """Last-resort: one button that retries a failed send. Only used when
    BOTH the in-place edit AND a fresh channel message have already failed
    (e.g. a real outage) — normal hiccups never reach this."""

    def __init__(self, work, allowed_ids: set[int] | None = None, timeout: float = 600.0, attempt: int = 1):
        super().__init__(timeout=timeout)
        self.work = work
        self.allowed_ids = allowed_ids
        self.attempt = attempt

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.allowed_ids and interaction.user.id not in self.allowed_ids:
            await interaction.response.send_message("This match isn't yours to continue.", ephemeral=True)
            return False
        return True

    @ui.button(label="Continue", style=discord.ButtonStyle.success)
    async def cont(self, interaction: discord.Interaction, button: ui.Button):
        for child in self.children:
            child.disabled = True
        try:
            await interaction.response.edit_message(view=self)
        except discord.HTTPException:
            pass
        self.stop()
        await _run_safely(
            self.work, allowed_ids=self.allowed_ids, notify_channel=interaction.channel,
            attempt=self.attempt + 1,
        )


_MAX_RECOVERY_ATTEMPTS = 3


async def _run_safely(work, *, allowed_ids: set[int] | None = None, notify_channel=None, attempt: int = 1) -> None:
    """Run `work()` (a no-arg async callable that only touches `channel` /
    `game`, never a specific interaction). If it raises, log it and — only
    as a last resort — post a manual Continue button so the match can
    never be silently stuck.

    If the SAME step fails `_MAX_RECOVERY_ATTEMPTS` times in a row, it's not
    a transient network hiccup — it's a real bug (bad asset, bad payload,
    etc). Stop offering a Continue button that will just fail identically
    forever, and say so plainly instead so it gets reported/fixed."""
    try:
        await work()
    except Exception as e:
        print(f"[match recovery] step failed (attempt {attempt}): {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        if notify_channel is None:
            return
        try:
            if attempt >= _MAX_RECOVERY_ATTEMPTS:
                await notify_channel.send(
                    content=(
                        "This step keeps failing the same way — that's not a network blip, "
                        "it's a bug. Please report this to the bot admins; your match progress "
                        "is still saved, but it can't continue on its own from here."
                    ),
                )
            else:
                await notify_channel.send(
                    content="A small hiccup sending that step — nothing was lost. Tap to continue.",
                    view=_ContinueView(work, allowed_ids, attempt=attempt),
                )
        except discord.HTTPException:
            pass


async def _advance(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    *,
    content: str | None = None,
    embed: discord.Embed | None = None,
    view: ui.View | None = None,
    file: discord.File | None = None,
    allowed_ids: set[int] | None = None,
) -> None:
    """Show the next step of the match. This is THE fix for "interaction
    failed": it never depends on a single fragile Discord call succeeding.

    1. Try to edit the message the button/select lives on (tidiest look).
    2. If that fails for ANY reason (expired token, already acknowledged,
       a network hiccup — exactly the situations that show the user
       "This interaction failed") — instead of giving up, just POST A NEW
       MESSAGE with the same content. This alone fixes the vast majority
       of cases, silently, with no visible error to the players.
    3. Only if that fresh message ALSO fails does a manual Continue button
       appear, as a final safety net.
    """
    kwargs = {}
    if content is not None:
        kwargs["content"] = content
    if embed is not None:
        kwargs["embed"] = embed
    kwargs["view"] = view  # explicit, even if None — clears old buttons on edit

    async def _send():
        send_kwargs = dict(kwargs)
        if view is None:
            send_kwargs.pop("view")  # channel.send(view=None) is fine, but keep kwargs minimal
        if file is not None:
            send_kwargs["file"] = file
        await channel.send(**send_kwargs)

    # Ranked (mirrored) match: the old prompt's buttons are stripped from BOTH channels by
    # ranked_mirror._after_view as soon as that prompt's view stops. If we put the NEW buttons
    # onto the old message with an in-place edit, that cleanup lands afterwards and wipes them
    # ("striker buttons disappear"). So post the next prompt as a fresh message instead
    # (the mirror also shows it to both players) and just acknowledge the click.
    if view is not None and type(channel).__name__ == "MirrorChannel":
        try:
            if not interaction.response.is_done():
                await interaction.response.defer()
        except Exception:
            pass
        await _run_safely(_send, allowed_ids=allowed_ids, notify_channel=channel)
        return

    try:
        await interaction.response.edit_message(**kwargs)
        return
    except Exception as e:
        print(f"[match recovery] in-place edit failed ({type(e).__name__}: {e}) — sending a fresh message instead")

    await _run_safely(_send, allowed_ids=allowed_ids, notify_channel=channel)


async def _send_opener_prompt(channel: discord.TextChannel, game: GameState) -> None:
    xi_embed    = build_playing_xi_embed(game.get_batting_team())
    opener_view = OpenerSelectView(game)
    opener_view._channel = channel
    await channel.send(
        content=f"Select your openers, {game.batting_user.mention}",
        embed=xi_embed,
        view=opener_view,
    )


async def _resume_prompt(channel: discord.TextChannel, game: GameState) -> bool:
    """Re-send whatever prompt SHOULD currently be showing, purely by
    reading the current game state — it never repeats a game event (no
    runs/wickets/overs are touched here). Safe to call as many times as
    needed. Returns False if there's nothing to resume (match not live).

    Order matters: openers are checked before "current bowler" / "next
    batsman", because right after `start_second_innings()` runs, EVERY one
    of those is empty at once (striker, non_striker, current_bowler are all
    reset together) — openers must be picked first, same as at the very
    start of the match."""
    if game.is_innings_over():
        if game.innings == 1:
            await _start_second_innings(channel, game)
        elif game.super_over_due():
            await _start_super_over(channel, game)
        else:
            if game.__dict__.get("so_active"):
                game.end_super_over()
            if game.__dict__.get("_match_finished"):
                return True
            game.__dict__["_match_finished"] = True
            for _u in (getattr(game, "batting_user_id", None), getattr(game, "bowling_user_id", None)):
                if _u is not None:
                    print(f"[quest] uid={_u} match finished through the 'Tap to continue' recovery path - "
                          f"quest tracking only counted if the lines for this match appeared earlier")
            _start_match_summary(game)
            result_embed = build_result_embed(game)
            await channel.send(embed=result_embed)
            await _send_match_summary(channel, game)
            active_games.pop(channel.id, None)
        return True

    if game.striker is None and game.non_striker is None:
        # Either the match/innings just started and openers were never
        # confirmed sent, or start_second_innings() already ran (which
        # resets both to None) but its own openers prompt failed to send.
        await _send_opener_prompt(channel, game)
        return True

    if game.current_bowler is None:
        await _send_next_bowler_prompt(channel, game)
        return True

    if game.striker is None or game.non_striker is None:
        available = game.get_available_batsmen()
        if available:
            try:
                xi_embed = build_playing_xi_embed(game.get_batting_team())
            except Exception:
                xi_embed = None
            nb_view = NextBatsmanView(game)
            nb_view._channel = channel
            await channel.send(
                content=f"Choose your next batter {game.batting_user.mention}",
                embed=xi_embed, view=nb_view,
            )
            return True

    if game.pending_delivery:
        # A delivery was already decided — resend the shot-selection prompt
        # with the same announcement (speed is cached when the delivery is set).
        speed = getattr(game, "pending_delivery_speed", None)
        stage1_choice = getattr(game, "pending_stage1_choice", "")
        is_free_hit = getattr(game, "current_ball_free_hit", False)
        _btype = (game.current_bowler or {}).get("bowling_type", "Fast")
        label = delivery_label(_btype, stage1_choice, game.pending_delivery)
        batting_view = BattingView(game, stage1_choice=stage1_choice, is_free_hit=is_free_hit)
        batting_view._channel = channel
        content = (
            _delivery_announcement(label, speed, game.batting_user, free_hit=is_free_hit)
            if speed is not None
            else f"**{label}** — {game.batting_user.mention}, pick your shot!"
        )
        await channel.send(content=content, view=batting_view)
        return True

    await _send_bowling_prompt(channel, game)
    return True


async def _safe_next(channel: discord.TextChannel, game: GameState, work) -> None:
    """Run `work()` (a no-arg async callable that only sends/edits — no game
    event is repeated by calling it). If it fails, fall back to a Continue
    button that calls `_resume_prompt`, which re-derives the right prompt
    from state instead of retrying `work` itself."""
    try:
        await work()
    except Exception as e:
        print(f"[match recovery] step failed: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        try:
            await channel.send(
                content="A small hiccup — your match is safe. Tap to continue.",
                view=_ContinueView(lambda: _resume_prompt(channel, game), _match_ids(game)),
            )
        except discord.HTTPException:
            pass
from data import (
    TOSS_HEAD_EMOJI, TOSS_TAIL_EMOJI, TIMELINE_EMOJIS,
    FAST_STAGE1, FAST_STAGE2,
    OFF_SPIN_BUTTONS, LEG_SPIN_BUTTONS,
    is_two_stage, get_two_stage_buttons, get_spin_buttons, button_label,
    BATTING_BUTTONS, SHOT_BUTTON_MAP, bat_label, delivery_label,
    get_delivery_speed, resolve_delivery, BOWLING_TYPE_ICON,
    DELIVERY_BUTTON_MAP,
    FAST_SHOT_GUIDE, SPIN_SHOT_GUIDE,
    BAT_DIRECTIONS, BAT_INTENTS, BAT_INTENT_LABEL, dir_label, intent_to_shot, is_perfect_combo,
    direction_guide_key, is_perfect_direction,
    NOT_OUT_EMOJI, LBW_EMOJI,
)
from career_stats import save_innings as _save_innings


def save_game_innings_stats(game, batting_user_id=None, bowling_user_id=None, is_final=False):
    """Persist per-card stats for the innings that just ended.

    batting_user_id/bowling_user_id identify who was batting/bowling this
    innings, so the personal (per-user) card stats used by `rcview` get
    credited to the right person, not just the shared all-owners totals.
    """
    try:
        _save_innings(
            game,
            is_final=is_final,
            batting_user_id=batting_user_id,
            bowling_user_id=bowling_user_id,
        )
    except Exception as e:
        print(f"[career_stats] save failed: {type(e).__name__}: {e}")


def get_career_stats(user_id, player_name):
    """ALL-TIME career totals of this user's card (zeros if never played)."""
    try:
        from career_stats import _key_for, get_career_personal
        key = _key_for(player_name, user_id)
        return get_career_personal(user_id, key) if key else {}
    except Exception as e:
        print(f"[stats] career lookup failed: {type(e).__name__}: {e}")
        return {}
from match_records import record_match_result as _record_match_result


async def _flush_quest_notes(channel, game):
    """Tell the players which daily quests they just finished (never raises)."""
    try:
        import quest
        await quest.flush_notes(channel, [game.batting_user_id, game.bowling_user_id])
    except Exception as e:
        print(f"[quest] announce failed: {type(e).__name__}: {e}")


def _ranked_finish(game, winner_id, loser_id):
    """Ranked match decided: +1 star winner / -1 star loser (once per game, never raises)."""
    if not getattr(game, "ranked", False) or game.__dict__.get("_ranked_done"):
        return
    game._ranked_done = True
    try:
        import ranked
        game.ranked_result = ranked.apply_result(winner_id, loser_id)
    except Exception as e:
        game.ranked_result = {}
        print(f"[ranked] result failed: {type(e).__name__}: {e}")


async def _ranked_announce(channel, game):
    """Post the star changes (and any tier reward) after a ranked match. Never raises."""
    try:
        if not getattr(game, "ranked", False) or game.__dict__.get("_ranked_announced"):
            return
        res = game.__dict__.get("ranked_result")
        if res is None:
            return
        game._ranked_announced = True
        import ranked
        if not res:
            await channel.send("🤝 Tied match — no stars changed.")
            return
        lines, pend = [], []
        for uid, r in res.items():
            who = game.challenger if game.challenger.id == uid else game.opponent
            if r["delta"] > 0:
                change = f"**+1** ⭐  ({r['old']} → **{r['new']}**)"
            elif r["delta"] < 0:
                change = f"**-1** ⭐  ({r['old']} → **{r['new']}**)"
            else:
                change = f"stays at **{r['new']}** ⭐"
            tier = ranked.tier_of(r["new"])
            line = f"{who.mention}: {change}  {ranked.tier_emoji(tier)} {tier}"
            if r["tier_new"] != r["tier_old"] and not r["won"]:
                line += f"\n⬇️ Dropped to {ranked.tier_emoji(tier)} **{tier}**"
            for text in r["rewards"]:
                line += f"\n🎉 {text}"
            if r.get("blacklist_until"):
                line += (f"\n🚫 Too many losses on Bronze. Blacklisted from ranked "
                         f"until <t:{int(r['blacklist_until'])}:D>.")
            lines.append(line)
            if r["pending"]:
                pend.append(uid)
        embed = discord.Embed(title="⭐ Ranked Result", description="\n\n".join(lines),
                              color=discord.Color.from_rgb(212, 175, 55))
        await channel.send(embed=embed)
        if pend:
            from economy_cog import send_next_pending
            for uid in pend:
                await send_next_pending(channel, uid)
    except Exception as e:
        print(f"[ranked] announce failed: {type(e).__name__}: {e}")


async def _ranked_credits_announce(channel, game):
    """Tell the players how many Star Pass credits the ranked match gave. Never raises."""
    try:
        res = game.__dict__.get("ranked_credits")
        if not res or game.__dict__.get("_ranked_credits_announced"):
            return
        game._ranked_credits_announced = True
        import starpass
        lines = []
        for who in (game.challenger, game.opponent):
            r = res.get(who.id)
            if r:
                lines.append(
                    f"{who.mention}: **+{r['credits']}** Star Pass credits {'(win)' if r.get('won') else '(tie)' if r.get('tie') else '(loss)'} "
                    f"({r['n']}/{starpass.STARPASS_RANKED_MATCHES_PER_DAY} ranked matches today)"
                )
        if lines:
            await channel.send(embed=discord.Embed(
                title="Star Pass", description="\n".join(lines), color=discord.Color.from_rgb(212, 175, 55)))
    except Exception as e:
        print(f"[starpass] ranked credits announce failed: {type(e).__name__}: {e}")


async def _achievements_announce(channel, game):
    """Achievement levels reached in this match (real matches only, once per game). Never raises."""
    try:
        if game.__dict__.get("_ach_announced") or not game.__dict__.get("_record_saved"):
            return
        game._ach_announced = True
        import achievements_cog
        await achievements_cog.announce(channel, [game.batting_user_id, game.bowling_user_id])
    except Exception as e:
        print(f"[achievements] hook failed: {type(e).__name__}: {e}")


async def _tournament_announce(channel, game):
    """Tournament match finished: record the result, post it and move the tournament on. Never raises."""
    if not game.__dict__.get("tournament"):
        return
    try:
        import tournament_cog
        await tournament_cog.after_match(channel, game)
    except Exception as e:
        print(f"[tournament] result failed: {type(e).__name__}: {e}")


def _save_match_record(game):
    """Derive winner/loser and persist to match_records. Ignores ties."""
    if game.__dict__.get("_record_saved"):          # BUG FIX: records / coins / quests only once
        return
    game.__dict__["_record_saved"] = True
    t1 = game.runs[0]
    t2 = game.runs[1]
    # After start_second_innings():
    #   bowling_user_id  = innings-1 batter (defending team)
    #   batting_user_id  = innings-2 batter (chasing team)
    inn1_uid = game.bowling_user_id
    inn2_uid = game.batting_user_id
    # Daily quests (real matches only: practice never calls this). Ties count as played.
    try:
        import quest
        quest.on_match_end(game, inn1_uid, inn2_uid, t1, t2)
    except Exception as e:
        print(f"[quest] match tracking failed: {type(e).__name__}: {e}")
    idx = game.winner_index()                # scores level -> boundary count, then fewer wickets lost
    # Star Pass credits for finished RANKED matches (once per game): win 100, loss / tie 50.
    if getattr(game, "ranked", False) and not game.__dict__.get("_ranked_credits_done"):
        game._ranked_credits_done = True
        try:
            import starpass
            if starpass.STARPASS_RANKED_VS_BOT or not getattr(game, "is_bot_match", False):
                win_uid = None if idx is None else (inn2_uid if idx == 1 else inn1_uid)
                game.ranked_credits = starpass.award_ranked_match_credits([inn1_uid, inn2_uid], win_uid)
        except Exception as e:
            print(f"[starpass] ranked credits failed: {type(e).__name__}: {e}")
    if idx is None:
        if getattr(game, "ranked", False):   # a real tie (everything level): no star change
            game.ranked_result = {}
            game._ranked_done = True
        return  # tie — don't record
    if idx == 1:
        winner_id, loser_id = inn2_uid, inn1_uid
        winner_score, loser_score = t2, t1
    else:
        winner_id, loser_id = inn1_uid, inn2_uid
        winner_score, loser_score = t1, t2
    _ranked_finish(game, winner_id, loser_id)
    try:
        game.match_record_id = _record_match_result(winner_id, loser_id, winner_score, loser_score, game.overs)
    except Exception as e:
        print(f"[match_records] Failed to save result: {e}")
    # Economy: reward winner and loser with coins
    try:
        from economy import reward_match_winner
        reward_match_winner(str(winner_id), str(loser_id), game.overs)
    except Exception as e:
        print(f"[economy] Failed to reward match coins: {e}")
try:
    from stats_image import generate_bat_card, generate_bowl_card
except ImportError:
    generate_bat_card = generate_bowl_card = None
try:
    from database import get_background
except ImportError:
    def get_background(*args, **kwargs):
        return None
try:
    from card_generator import generate_card_image
except ImportError:
    generate_card_image = None
try:
    from media import get_player_media, get_milestone_gif, get_umpire_gif
except ImportError:
    def get_player_media(*args, **kwargs):
        return None

    def get_milestone_gif(*args, **kwargs):
        return None

    def get_umpire_gif(*args, **kwargs):
        return None

from ranked_mirror import GameRegistry

# channel id -> game. A cross-server ranked match is stored under BOTH channel ids (see ranked_mirror.py).
active_games: dict[int, GameState] = GameRegistry()


def _ch(interaction, game):
    """The channel to post the next prompt in: the mirror (both players' channels) for a
    cross-server ranked match, otherwise the channel the button was pressed in (as before)."""
    return game.__dict__.get("mirror") or interaction.channel

VIEW_TIMEOUT = 300  # 5 minutes per action
TOURNAMENT_VIEW_TIMEOUT = 120  # tournament matches: 2 minutes per action
REAL_SHOTS = True   # Direction + Shot buttons use the realistic shot table (real_shots.py); False = old intent rules


# ─────────────────────────────────────────────────────────────────────────────
# Autoplay (premium) — `rcautoplay`
# ─────────────────────────────────────────────────────────────────────────────
# A premium player can type `rcautoplay` during a match and the bot then makes
# THEIR choices (bowler, batter, delivery, shot, toss, openers ...) on their
# behalf. If only one side has it on, only that side is automatic; if both
# sides have it on, the whole match runs by itself.

# Batting buttons: "direction_intent" = Cover/Straight/Mid-wicket/Behind + Drive/Loft/Block/Flick
# (old style, default), "single" = the 8 one-click shots (Flick, Hit, Cut, Pull, Cover, Sweep, Defend, Leave).
BAT_STYLE = "direction_intent"

AUTOPLAY_DELAY = 3.0   # seconds before the bot "clicks" for the player
RANKED_BOT_THINK_RANGE = (1.0, 2.0)   # ranked bot opponent's per-ball "thinking" delay (was 3.0-8.0)


def autoplay_ids(game) -> set:
    """Ids of the players in this match who have autoplay switched on."""
    ids = getattr(game, "autoplay_ids", None)
    if ids is None:
        ids = set()
        game.autoplay_ids = ids
    return ids


class _AutoResponse:
    """Stands in for `interaction.response` when the bot clicks for a player."""

    def __init__(self, owner):
        self._owner = owner
        self._done = False

    def is_done(self) -> bool:
        return self._done

    async def send_message(self, *args, **kwargs):
        # Only ever warnings meant for a human ("not your turn" ...). Skip.
        self._done = True

    async def defer(self, *args, **kwargs):
        self._done = True

    async def edit_message(self, **kwargs):
        msg = self._owner.message
        if msg is None or self._done:
            # Callers already fall back to posting a fresh message.
            raise RuntimeError("autoplay: nothing to edit")
        self._done = True
        await msg.edit(**kwargs)


class _AutoInteraction:
    """Just enough of discord.Interaction for the match views to run."""

    def __init__(self, user, channel, message, values=None):
        self.user = user
        self.channel = channel
        self.channel_id = channel.id
        self.message = message
        self.data = {"values": list(values or [])}
        self.response = _AutoResponse(self)

    async def edit_original_response(self, **kwargs):
        if self.message is None:
            raise RuntimeError("autoplay: nothing to edit")
        await self.message.edit(**kwargs)


def _first_select(view):
    return next((c for c in view.children if isinstance(c, ui.Select)), None)


def _acting_skill(view):
    """0..1 skill if the player being auto-played is a ranked BOT, else None
    (None = normal rcautoplay behaviour for real premium players)."""
    uid = view.__dict__.get("_autoplay_uid")
    game = getattr(view, "game", None)
    if uid is None or game is None or uid not in getattr(game, "bot_ids", ()):
        return None
    return float(getattr(game, "bot_skill", 0.5))


BOT_PICK_RANGE = 12   # a weaker bot's "wrong" batter / bowler is at most this many rating points below the best one


def _near_best(view, names: list) -> list:
    """The names (best first) whose rating is close to the best one: BOWL in the bowler menus, BAT elsewhere."""
    bowling = "Bowler" in type(view).__name__
    try:
        team = view.game.get_bowling_team() if bowling else view.game.get_batting_team()
        key = "bowl" if bowling else "bat"
        rating = {_pname(p): int(p.get(key) or 0) for p in team.get("players", [])}
        best = max(rating.get(n, 0) for n in names)
        return [n for n in names if rating.get(n, 0) >= best - BOT_PICK_RANGE]
    except Exception as e:
        print(f"[autoplay] near-best skipped: {type(e).__name__}: {e}")
        return names[:3]


async def _auto_pick_from_select(view, make, n: int = 1) -> None:
    select = _first_select(view)
    if select is None:
        return
    all_values = [o.value for o in select.options]
    if not all_values or all_values[0] == "none":
        return
    values = all_values[:n]   # the dropdown is already sorted best-first
    skill = _acting_skill(view)
    if skill is not None and len(all_values) > n and random.random() > skill:
        # a weaker bot sometimes picks a worse player, but never a silly one (no bowler as opener
        # while real batters are waiting)
        near = _near_best(view, all_values)
        if len(near) >= n:
            values = random.sample(near, n)
    await select.callback(make(values))


async def _auto_toss(view, make):
    btns = [c for c in view.children if isinstance(c, ui.Button)]
    if btns:
        await random.choice(btns).callback(make())


async def _auto_bat_bowl(view, make):
    await view._choose(make(), bat=True)


async def _auto_openers(view, make):
    await _auto_pick_from_select(view, make, n=2)


async def _auto_striker(view, make):
    btns = [c for c in view.children if isinstance(c, ui.Button)]
    if btns:
        await btns[0].callback(make())


async def _auto_select_one(view, make):
    await _auto_pick_from_select(view, make, n=1)


async def _auto_fast_bowl(view, make):
    await random.choice(view._stage1_btns).callback(make())
    # skip greyed-out buttons (e.g. Toe Crusher after 2 in the over)
    allowed = [b for b in view._stage2_btns if not b.disabled] or view._stage2_btns
    await random.choice(allowed).callback(make())


async def _auto_spin_bowl(view, make):
    btns = [c for c in view.children if isinstance(c, ui.Button) and not c.disabled]
    if btns:
        await random.choice(btns).callback(make())


def _shot_key(btn) -> str:
    """Original shot name of a batting button (label shows the new display name)."""
    cid = getattr(btn, "custom_id", None) or ""
    return cid[len("bat_"):] if cid.startswith("bat_") else (btn.label or "")


async def _auto_bat(view, make):
    if getattr(view, "is_direction_intent", False):
        combos = [(d, i) for d in BAT_DIRECTIONS for i in BAT_INTENTS if i != "Block"] + [("Straight", "Block")]
        good = [c for c in combos if view.perfect(c[0], c[1])]
        skill = _acting_skill(view)
        if skill is not None and random.random() > skill:
            good = []   # a weaker bot often misses the perfect shot
        pool = good or [c for c in combos if c[0] != "Behind"]
        d, i = random.choice(pool)
        await view.play_combo(make(), d, i)
        return
    btns = [c for c in view.children if isinstance(c, ui.Button)]
    good = [b for b in btns if _shot_key(b) in (view.recommended or [])]
    skill = _acting_skill(view)
    if skill is not None and random.random() > skill:
        good = []   # a weaker bot often ignores the recommended shot
    pool = good or [b for b in btns if _shot_key(b) not in ("Leave", "Scoop")] or btns
    if pool:
        await random.choice(pool).callback(make())


_AUTOPLAY_HANDLERS = {
    "TossView": _auto_toss,
    "BatBowlView": _auto_bat_bowl,
    "OpenerSelectView": _auto_openers,
    "StrikerDesignateView": _auto_striker,
    "BowlerSelectView": _auto_select_one,
    "NextBowlerView": _auto_select_one,
    "NextBatsmanView": _auto_select_one,
    "FastBowlStage1View": _auto_fast_bowl,
    "BowlingView": _auto_spin_bowl,
    "BattingView": _auto_bat,
}


def _autoplay_member(game, uid: int):
    for who in (getattr(game, "challenger", None), getattr(game, "opponent", None)):
        if who is not None and getattr(who, "id", None) == uid:
            return who
    return None


def autoplay_schedule(view) -> None:
    """Called for every new match view: if the player who has to act has
    autoplay on, click for them after a short pause."""
    game = getattr(view, "game", None)
    if game is None:
        return
    game.__dict__["_live_view"] = view
    if type(view).__name__ not in _AUTOPLAY_HANDLERS:
        return
    try:
        uid = view._get_leaver_id(game)
    except Exception:
        return
    if uid is None or uid not in autoplay_ids(game):
        return
    if view.__dict__.get("_autoplay_pending"):
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    view.__dict__["_autoplay_pending"] = True
    loop.create_task(_autoplay_act(view, uid))


async def _autoplay_boot(view) -> None:
    await asyncio.sleep(0)
    try:
        autoplay_schedule(view)
    except Exception as e:
        print(f"[autoplay] schedule failed ({type(e).__name__}: {e})")


def autoplay_kick(game) -> None:
    """Right after `rcautoplay` is switched on: handle the prompt that is
    already on screen."""
    view = game.__dict__.get("_live_view")
    if view is not None and not view.is_finished():
        autoplay_schedule(view)


async def _find_view_message(channel, view):
    """The message that carries this view's buttons / dropdown.

    Most prompts are sent with `channel.send(view=...)` and the message is never stored on
    the view. A human click brings the message along (interaction.message), but an autoplay /
    ranked-bot click does not, so its edit failed and the old buttons stayed on screen.
    Find it by the components' custom_ids in the last few messages of the channel(s)."""
    ids = {getattr(c, "custom_id", None) for c in getattr(view, "children", [])}
    ids.discard(None)
    if not ids:
        return None
    found = []
    for ch in (getattr(channel, "channels", None) or [channel]):   # mirrored ranked match: every channel
        try:
            async for m in ch.history(limit=15):
                for row in getattr(m, "components", []) or []:
                    kids = getattr(row, "children", None) or [row]
                    if any(getattr(k, "custom_id", None) in ids for k in kids):
                        found.append(m)
                        break
                else:
                    continue
                break
        except Exception as e:
            print(f"[autoplay] message lookup skipped ({type(e).__name__}: {e})")
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    try:
        from ranked_mirror import MirrorMessage
        return MirrorMessage(channel, found)
    except Exception:
        return found[0]


async def _autoplay_act(view, uid: int) -> None:
    try:
        # A ranked bot "thinks" for a random, human-like time; real players' autoplay uses the fixed delay.
        _g = getattr(view, "game", None)
        if uid in getattr(_g, "bot_ids", ()):
            await asyncio.sleep(random.uniform(*RANKED_BOT_THINK_RANGE))
        else:
            await asyncio.sleep(AUTOPLAY_DELAY)
        view.__dict__["_autoplay_uid"] = uid
        game = view.game
        message = getattr(view, "message", None)
        channel = getattr(view, "_channel", None) or getattr(message, "channel", None)
        # a prompt that timed out in a tournament is answered by the bot once (takeover), so is_finished is OK there
        if channel is None or (view.is_finished() and not view.__dict__.get("_takeover")):
            return
        if active_games.get(channel.id) is not game:
            return
        if uid not in autoplay_ids(game) or view._get_leaver_id(game) != uid:
            return
        member = _autoplay_member(game, uid)
        handler = _AUTOPLAY_HANDLERS.get(type(view).__name__)
        if member is None or handler is None:
            return
        if message is None:
            # FIX: buttons stayed on screen after a bot / autoplay click (nothing to edit).
            message = await _find_view_message(channel, view)
            if message is not None:
                view.__dict__["message"] = message

        def make(values=None):
            return _AutoInteraction(member, channel, message, values)

        await handler(view, make)
    except Exception as e:
        print(f"[autoplay] failed ({type(e).__name__}: {e})")
        import traceback
        traceback.print_exc()
    finally:
        view.__dict__["_autoplay_pending"] = False


# ─────────────────────────────────────────────────────────────────────────────
# Timeout mixin
# ─────────────────────────────────────────────────────────────────────────────

class _TimeoutMixin:
    """
    Attach to every in-match View.
    Set view._channel = channel after creating the view.
    Call self.stop() in every successful callback so the timer cancels.
    """
    _message: discord.Message | None = None

    # Every prompt sets `view._channel = channel` right after it is created. We
    # use that moment to mark this view as the game's CURRENT prompt, so an
    # older / leftover view that times out later can never abandon a match
    # that has already moved on.
    @property
    def _channel(self):
        return self.__dict__.get("_channel_val")

    @_channel.setter
    def _channel(self, ch):
        self.__dict__["_channel_val"] = ch
        g = getattr(self, "game", None)
        if g is not None:
            try:
                g._live_view = self
            except Exception:
                pass
            # Tournament: 2 minutes per action instead of 5, so a player who runs away is decided fast
            try:
                if g.__dict__.get("tournament") and self.timeout == VIEW_TIMEOUT:
                    self.timeout = TOURNAMENT_VIEW_TIMEOUT
            except Exception:
                pass

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Premium `rcautoplay`: if the player who must act has it on, the bot
        # makes the choice for them.
        # (self.game etc. are set by the subclass AFTER this runs, so look at
        # the view on the next event-loop tick, not right now.)
        try:
            asyncio.get_running_loop().create_task(_autoplay_boot(self))
        except RuntimeError:
            pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """Block every button/select on this view once the match is no
        longer registered in active_games. Without this, `rccancel` only
        removed the game from that dict — the views already on-screen kept
        calling straight into `self.game` and the match carried on as if
        nothing happened."""
        # BUG FIX: a click that arrives after this prompt was already answered (double tap,
        # or the autoplay timer firing at the same moment) is ignored instead of acting twice.
        if self.is_finished():
            try:
                await interaction.response.defer()
            except Exception:
                pass
            return False
        game = getattr(self, "game", None)
        if game is not None and active_games.get(interaction.channel_id) is not game:
            try:
                await interaction.response.send_message(
                    "This match has been cancelled.", ephemeral=True
                )
            except discord.InteractionResponded:
                pass
            return False
        try:
            import security as _sec
            if _sec.is_banned(interaction.user.id):
                try:
                    await interaction.response.send_message("🚫 You are blacklisted from using this bot.", ephemeral=True)
                except discord.InteractionResponded:
                    pass
                return False
        except ImportError:
            pass
        # Stale-prompt guard: after `rcresume` a NEW prompt is sent and becomes
        # the game's live view. Buttons on any older message must do nothing.
        if game is not None:
            live = game.__dict__.get("_live_view")
            if live is not None and live is not self and not live.is_finished():
                try:
                    await interaction.response.send_message(
                        "⚠️ Ye purana prompt hai — naye message ke buttons use karo.",
                        ephemeral=True,
                    )
                except discord.InteractionResponded:
                    pass
                return False
        return True

    def _get_leaver_id(self, game) -> int | None:
        """
        Identify whose turn it was when this view timed out.
        Each view class is expected by a specific user — return their Discord user ID.
        """
        class_name = type(self).__name__
        # Bowling views — bowling_user_id is responsible
        if class_name in (
            "FastBowlStage1View", "FastBowlStage2View",
            "BowlingView", "BowlerSelectView", "NextBowlerView",
        ):
            return getattr(game, "bowling_user_id", None)
        # Batting views — batting_user_id is responsible
        if class_name in (
            "BattingView", "OpenerSelectView", "StrikerDesignateView",
            "NextBatsmanView", "DRSView",
        ):
            return getattr(game, "batting_user_id", None)
        # Toss / bat-bowl choice — challenger calls toss, toss winner picks bat/bowl
        if class_name == "TossView":
            return getattr(game.challenger, "id", None) if hasattr(game, "challenger") else None
        if class_name == "BatBowlView":
            return getattr(game, "toss_winner_id", None)
        # Fallback — unknown view, can't tell who left
        return None

    async def on_timeout(self):
        ch   = self._channel
        game = getattr(self, "game", None)
        if not ch or not game:
            return
        if active_games.get(ch.id) is not game:
            return
        # A view that is no longer the game's current prompt (already answered,
        # replaced, or left over) must NEVER abandon the match or fine anyone.
        live = game.__dict__.get("_live_view")
        if live is not None and live is not self:
            return
        if game.__dict__.get("_afk_sent"):
            return
        # Tournament: nobody loses for going quiet. The bot takes over that player's side (autoplay);
        # he can type `rcautoplay` to take control back. Only if we can't tell whose turn it was,
        # or the bot can't answer this prompt, does the old AFK path run.
        if game.__dict__.get("tournament") and type(self).__name__ in _AUTOPLAY_HANDLERS:
            try:
                uid = self._get_leaver_id(game)
            except Exception:
                uid = None
            if uid is not None and uid not in autoplay_ids(game):
                autoplay_ids(game).add(uid)
                try:
                    await ch.send(f"⏱️ <@{uid}> did not answer for 2 minutes, so the **bot plays for them** now. "
                                  f"Type `rcautoplay` to take control back.",
                                  allowed_mentions=discord.AllowedMentions(users=True))
                except Exception:
                    pass
                self.__dict__.pop("_autoplay_pending", None)
                self.__dict__["_takeover"] = True
                autoplay_schedule(self)
                return
        game._afk_sent = True
        active_games.pop(ch.id, None)

        # ── Identify and penalise the leaver ────────────────────────────────
        leaver_id   = self._get_leaver_id(game)
        penalty     = 20_000
        penalty_msg = ""
        leaver_mention = ""

        if leaver_id is not None:
            try:
                from economy import add_coins, get_balance, fmt_coins
                # add_coins with negative amount — balance CAN go below 0
                old_bal  = get_balance(str(leaver_id))
                new_bal  = add_coins(str(leaver_id), -penalty, "Left a match midway")
                # Resolve a display name for the message
                leaver_obj = getattr(game, "challenger", None)
                if leaver_obj and getattr(leaver_obj, "id", None) == leaver_id:
                    leaver_mention = leaver_obj.mention
                else:
                    opp = getattr(game, "opponent", None)
                    if opp and getattr(opp, "id", None) == leaver_id:
                        leaver_mention = opp.mention
                    else:
                        leaver_mention = f"<@{leaver_id}>"
                penalty_msg = (
                    f"\n{leaver_mention} left the match midway and was fined "
                    f"**{fmt_coins(penalty)}**!\n"
                    f"New balance: **{fmt_coins(new_bal)}**"
                    + (" (negative balance)" if new_bal < 0 else "")
                )
            except Exception as e:
                print(f"[economy] penalty deduction failed: {e}")

        for _u in (getattr(game, "batting_user_id", None), getattr(game, "bowling_user_id", None)):
            if _u is not None:
                print(f"[quest] uid={_u} NOT COUNTED: match abandoned (a player went AFK), no quest tracking for abandoned matches")
        try:
            await ch.send(
                "**Match abandoned — a player went AFK.**\n"
                "No response was received in time. Use `rcmp @user <overs>` to start a fresh match."
                + penalty_msg
            )
        except Exception:
            pass
        if game.__dict__.get("tournament"):
            # Tournament: the player who went AFK loses the match (the cog records it and moves on).
            try:
                import tournament_cog
                await tournament_cog.after_afk(ch, game, leaver_id)
            except Exception as e:
                print(f"[tournament] afk handling failed: {type(e).__name__}: {e}")
        if getattr(game, "ranked", False) and leaver_id is not None:
            # Ranked: leaving counts as a loss for the leaver and a win for the other player.
            other = game.opponent if getattr(game.challenger, "id", None) == leaver_id else game.challenger
            _ranked_finish(game, other.id, leaver_id)
            await _ranked_announce(ch, game)


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────────────────────

def _dismissal_type(text: str) -> str:
    """Guess the dismissal from the commentary line (used for bowler credit)."""
    t = (text or "").upper()
    if "LBW" in t or "PLUMB" in t or "IN FRONT" in t:
        return "LBW"
    if "STUMP" in t:
        return "Stumped"
    if "CAUGHT" in t or "CATCH" in t or "HOLES OUT" in t:
        return "Caught"
    return "Bowled"


def _timeline_emoji(outcome: str) -> str:
    return TIMELINE_EMOJIS.get(outcome, "•")


def _drs_overturn_chance(delivery_internal: str, shot_internal: str) -> float:
    HIGH_RISK = {
        ("Yorker",  "Drive"), ("Yorker",  "Pull"),  ("Yorker",  "Lofted"),
        ("Bouncer", "Drive"), ("Bouncer", "Sweep"),  ("Bouncer", "Flick"),
        ("Swing",   "Drive"), ("Swing",   "Lofted"), ("Swing",   "Reverse-Sweep"),
        ("Googly",  "Sweep"), ("Flipper", "Sweep"),  ("Doosra",  "Sweep"),
    }
    LOW_RISK = {
        ("Yorker",      "Defend"),  ("Full",       "Defend"),
        ("Good Length", "Defend"),  ("Arm Ball",   "Flick"),
        ("Drift Ball",  "Sweep"),   ("Leg Break",  "Cut"),
        ("Off Break",   "Sweep"),   ("Googly",     "Reverse-Sweep"),
        ("Slider",      "Sweep"),   ("Carrom Ball","Flick"),
    }
    key = (delivery_internal, shot_internal)
    if key in HIGH_RISK: return 0.15
    if key in LOW_RISK:  return 0.60
    return 0.40


SUMMARY_JPEG_OVER = 900_000   # a static PNG summary bigger than this is sent as a sharp JPEG (much faster upload)


def _build_summary_payload(game):
    """(bytes, filename) of the summary card. Runs in a worker thread."""
    from match_summary import build_summary_file
    data, filename = build_summary_file(game)
    if filename.lower().endswith(".png") and len(data) > SUMMARY_JPEG_OVER:
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert("RGB")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=92, optimize=True, subsampling=0)   # 4:4:4 keeps text crisp
            if out.tell() < len(data):
                return out.getvalue(), filename[:-4] + ".jpg"
        except Exception as e:
            print(f"[summary] jpeg skipped ({type(e).__name__}: {e})")
    return data, filename


def _start_match_summary(game):
    """Start building the summary card right away (in the background) so it is ready
    by the time the result has been posted. Returns a task (or None)."""
    try:
        task = asyncio.get_running_loop().create_task(asyncio.to_thread(_build_summary_payload, game))
        game.__dict__["_summary_task"] = task
        return task
    except Exception as e:
        print(f"[summary] early start skipped ({type(e).__name__}: {e})")
        return None


async def _send_match_summary(channel, game) -> None:
    """Match end: summary card + Player of the Match card + both scorecards in ONE message,
    all in the match's rcsb theme. Never breaks the match end."""
    files = []
    try:
        task = game.__dict__.pop("_summary_task", None)
        if task is not None:
            data, filename = await task
        else:
            data, filename = await asyncio.to_thread(_build_summary_payload, game)
        files.append(discord.File(io.BytesIO(data), filename=filename))
    except Exception as e:
        print(f"[summary] card failed: {type(e).__name__}: {e}")
    embed, potm_file = (await _potm_embed(game)) if POTM_CARD else (None, None)
    if potm_file is not None:
        files.append(potm_file)
    files += await scorecard.card_files(game, 2)          # full scorecard of innings 2
    if not files and embed is None:
        await _send_win_celebration(channel, game)
        return
    try:
        kw = {"files": files} if files else {}
        if embed is not None:
            kw["embed"] = embed
        await channel.send(**kw)
    except Exception as e:                               # fall back to one message each
        print(f"[summary] combined send failed ({type(e).__name__}: {e}), sending separately")
        for f in files:
            try:
                f.reset()
                await channel.send(file=f)
            except Exception:
                pass
    _turn = await asyncio.to_thread(match_show.turning_picture, game)     # the over that changed the match
    if _turn is not None:
        try:
            await channel.send(file=discord.File(_turn, filename=match_show.match_cards.FILENAME))
        except Exception:
            pass
    await _send_win_celebration(channel, game)


POTM_CARD = True     # Player of the Match card after the summary (False = off)


async def _potm_embed(game):
    """(embed, card discord.File or None) for the Player of the Match, or (None, None)."""
    try:
        from match_summary import potm_details
        import card_cache
        import match_theme
        p = await asyncio.to_thread(potm_details, game)
        if not p:
            return None, None
        lines = []
        if p["bat"] and (p["bat"]["balls"] or p["bat"]["runs"]):
            b = p["bat"]
            sr = round(b["runs"] * 100 / b["balls"]) if b["balls"] else 0
            star = "*" if b["not_out"] else ""
            lines.append(f"**Batting:** {b['runs']}{star} ({b['balls']})  ·  {b['fours']} fours  ·  "
                         f"{b['sixes']} sixes  ·  SR {sr}")
        if p["bowl"]:
            w = p["bowl"]
            lines.append(f"**Bowling:** {w['wickets']}/{w['runs']} ({p['overs']} overs)")
        title_name = discord.utils.escape_markdown(p["name"])
        pal = match_theme.palette(match_theme.theme_for(game)[0])
        embed = discord.Embed(
            title="🏅 PLAYER OF THE MATCH",
            description=f"## {title_name}\n" + (f"-# {discord.utils.escape_markdown(p['team'])}\n\n" if p["team"] else "\n")
                        + "\n".join(lines),
            color=discord.Color(pal["embed"]) if pal else discord.Color.gold())
        import card_db
        card = await asyncio.to_thread(card_db.get_card, p["name"])
        path = card["image_path"] if card is not None else None
        url = card_cache.cached_url(path)
        if url:
            embed.set_image(url=url)
            return embed, None
        file = await card_cache.card_file(path)
        if file is not None:
            embed.set_image(url=f"attachment://{file.filename}")
        return embed, file
    except Exception as e:
        print(f"[potm] card skipped: {type(e).__name__}: {e}")
        return None, None


async def _send_potm_card(channel, game) -> None:
    """Player of the Match on its own (kept for other callers)."""
    embed, file = await _potm_embed(game)
    if embed is None:
        return
    try:
        await channel.send(embed=embed, **({"file": file} if file else {}))
    except Exception as e:
        print(f"[potm] send failed: {type(e).__name__}: {e}")


async def _get_card_image_bytes(player: dict) -> bytes | None:
    try:
        bg_pathname = player.get("background_pathname") or ""
        bg_rec      = get_background(bg_pathname) if bg_pathname else None
        bg_url      = bg_rec["url"] if bg_rec else None
        return await generate_card_image(player, bg_url=bg_url)
    except Exception:
        return None


def _game_theme(game):
    if game is None:
        return None
    try:
        import match_theme
        return match_theme.theme_for(game)
    except Exception:
        return None


async def _bat_stats_file(user_id: int, player: dict, status: str = "", filename: str = "bat_stats.jpg",
                          game=None) -> discord.File | None:
    try:
        name  = _pname(player)
        stats = get_career_stats(str(user_id), name)
        img   = await asyncio.to_thread(generate_bat_card, name, stats, None, status, _game_theme(game))
        return discord.File(fp=io.BytesIO(img), filename=filename)
    except Exception as e:
        print(f"[stats] bat card error: {e}")
        return None


async def _bowl_stats_file(user_id: int, player: dict, game=None) -> discord.File | None:
    try:
        name  = _pname(player)
        stats = get_career_stats(str(user_id), name)
        img   = await asyncio.to_thread(generate_bowl_card, name, stats, None, "CURRENT BOWLER", _game_theme(game))
        return discord.File(fp=io.BytesIO(img), filename="bowl_stats.jpg")
    except Exception as e:
        print(f"[stats] bowl card error: {e}")
        return None


async def _send_commentary_with_gifs(
    channel: discord.TextChannel,
    commentary: str,
    embed: discord.Embed,
    gif_urls: list[str],
    interaction: discord.Interaction | None = None,
    background: bool = False,
    anim: list[str] | None = None,
    file: discord.File | None = None,
):
    """
    Show ball commentary + scoreboard embed.
    If `interaction` is given, edit the batting-prompt message in-place (keeps
    the channel clean).  Otherwise send a fresh message.
    `background=True` posts the GIFs/banners without making the caller wait for them.
    """
    # The shot message keeps its "X is coming with N kmph" line (buttons already removed).
    # Then: 1) the scoreboard, 2) the commentary as its OWN message right below it.
    if embed is not None:
        if file is not None:
            await channel.send(embed=embed, file=file)
        else:
            await channel.send(embed=embed)
    shown = await _comm.play_animated(channel, commentary, None, anim) if (anim and MATCH_ANIMATIONS) else False
    if not shown:
        await channel.send(content=commentary)

    if not gif_urls:
        return
    if background:
        # PERF: GIF / banner uploads used to be awaited one by one, so the next delivery
        # prompt waited for all of them. Now they go out in the background (still in order,
        # one after another) and the match moves on straight after the commentary.
        _t = asyncio.create_task(_send_gif_items(channel, list(gif_urls)))
        _BG_GIF_TASKS.add(_t)                      # keep a reference so it isn't garbage-collected
        _t.add_done_callback(_BG_GIF_TASKS.discard)
    else:
        await _send_gif_items(channel, gif_urls)


async def _send_bowler_intro(channel, bname: str) -> None:
    """GIF set with /addgif key:introofbowler, shown when a bowler is picked.
    The player's own GIF first, else a universal one. Never breaks the match."""
    try:
        from gif_store import pick_gif
        url = pick_gif("introofbowler", bname)
        if url:
            await channel.send(url)
    except Exception as e:
        print(f"[bowler intro] skipped ({type(e).__name__}: {e})")


async def _send_batsman_intro(channel, name: str, own_only: bool = False) -> None:
    """GIF set with /addgif key:introofbatsman, shown when a batter walks in.
    The player's own GIF first, else a universal one (own_only = no universal). Never breaks the match."""
    try:
        from gif_store import pick_gif, pick_own_gif
        url = pick_own_gif("introofbatsman", name) if own_only else pick_gif("introofbatsman", name)
        if url:
            await channel.send(url)
    except Exception as e:
        print(f"[batsman intro] skipped ({type(e).__name__}: {e})")


async def _send_win_celebration(channel, game) -> None:
    """GIF set with /addgif key:winchase / windefend / win, shown when the match ends (not on a tie).
    Winning team's Player of the Match first, else any winning player with his own win GIF,
    else a universal one. Never breaks the match end."""
    try:
        wid = getattr(game, "winner_id", None)
        if wid is None:
            return
        from gif_store import pick_gif, pick_own_gif
        names = []
        try:
            from match_summary import potm_details
            p = await asyncio.to_thread(potm_details, game)
            if p and p.get("uid") == wid and p.get("name"):
                names.append(p["name"])
        except Exception:
            pass
        team = game.teams.get(wid) if hasattr(game, "teams") else None
        players = team.get("players", []) if isinstance(team, dict) else (team or [])
        names += [_pname(pl) for pl in players if _pname(pl) not in names]
        # batting last and won = chased it down; bowling last and won = defended the total
        try:
            chased = game.winner_index() == 1
        except Exception:
            chased = wid == getattr(game, "batting_user_id", None)
        keys = ("winchase" if chased else "windefend", "win")
        url = None
        for k in keys:                       # own GIFs first: the right kind, then plain "win"
            for n in names:
                url = await asyncio.to_thread(pick_own_gif, k, n)
                if url:
                    break
            if url:
                break
        if not url:                          # universal: the right kind, then plain "win"
            for k in keys:
                url = await asyncio.to_thread(pick_gif, k, None)
                if url:
                    break
        if url:
            await channel.send(url)
    except Exception as e:
        print(f"[win gif] skipped ({type(e).__name__}: {e})")


_BG_GIF_TASKS: set = set()


# ── End-of-over scoreboard image (small, one per over) ──────────────────────
async def _over_image_file(game: GameState) -> discord.File | None:
    """The end-of-over picture, ONCE per over (None if already sent / not at an over end).
    match_show.py picks a different one every time."""
    try:
        key = (game.innings, game.current_legal_balls)
        if game.__dict__.get("_over_img_key") == key:
            return None
        if not game.timeline or game.timeline[-1] != "|":
            return None
        game.__dict__["_over_img_key"] = key           # set first: two messages can ask at the same moment
        buf = await asyncio.to_thread(match_show.over_picture, game)
        return discord.File(buf, filename=match_show.match_cards.FILENAME) if buf else None
    except Exception as e:
        print(f"[over image] skipped ({type(e).__name__}: {e})")
        return None


async def _send_gif_items(channel, items: list[str]) -> None:
    """Post GIF items one after another. Cosmetic only: a failure is skipped, never raised."""
    for url in items:
        try:
            await _send_gif_item(channel, url)
        except Exception as e:
            print(f"[gif] send skipped ({type(e).__name__}: {e})")


async def _post_delivery_prompt(interaction, channel, game, *, content, view, allowed_ids=None):
    """Show the next delivery the Glenn McGrath way:
    1) the old bowling message loses its buttons,
    2) a fresh scoreboard is posted with the current state,
    3) the "X is coming with N kmph" line + shot buttons go BELOW it.
    So the next-bowl line is always the last thing under the score box."""
    try:
        await interaction.response.edit_message(view=None)
    except Exception:
        pass  # cosmetic only

    async def _send():
        # (no extra score box here any more: the last ball's scoreboard is right above)
        await channel.send(content=content, view=view)

    await _run_safely(_send, allowed_ids=allowed_ids, notify_channel=channel)


async def _send_bowling_prompt(
    channel: discord.TextChannel,
    game: GameState,
    *,
    intro: str | None = None,
    files: list | None = None,
    scoreboard: bool = True,
):
    """Send the bowling UI for the current bowler.

    scoreboard=False: no score box on this prompt, because the ball result has just
    posted a fresh scoreboard + commentary right above it (one score box per ball).

    `intro` (e.g. "X starts a new over") is rendered as the last line INSIDE
    the scoreboard box, so the next-bowler info sits directly under the score.
    """
    # Guard – if bowler was cleared (innings ended) don't crash
    if not game.current_bowler:
        return
    embed = build_scoreboard_embed(game)
    if intro:
        embed.set_footer(text=intro)
    btype = game.current_bowler.get("bowling_type", "Fast")

    # Show FREE HIT banner if the previous ball was a no-ball
    is_free_hit = getattr(game, "pending_free_hit", False)
    if is_free_hit:
        embed.set_footer(text="FREE HIT — batsman cannot be dismissed (except run out)")
        game.pending_free_hit = False  # consume the flag
    # Remember that THIS ball is a free hit — the shot handler reads it from here
    # (the flag above is already cleared by the time the batter plays).
    game.current_ball_free_hit = is_free_hit

    if is_two_stage(btype):   # Fast + Medium Pacer
        view = FastBowlStage1View(game, is_free_hit=is_free_hit)
    else:
        view = BowlingView(game, is_free_hit=is_free_hit)
    view._channel = channel
    prefix = "**FREE HIT!**  " if is_free_hit else ""
    content = f"{prefix}Choose delivery  {game.bowling_user.mention}"
    if not scoreboard:
        if intro:
            content = f"{intro}\n{content}"
        await channel.send(content=content, view=view, files=files or [])
        return
    await channel.send(content=content, embed=embed, view=view, files=files or [])


async def _send_next_bowler_prompt(channel: discord.TextChannel, game: GameState):
    """Prompt the bowling captain to choose the next over's bowler."""
    _ofile = await _over_image_file(game)          # only if this over's image wasn't shown yet
    if _ofile is not None:
        try:
            _oe = build_scoreboard_embed(game)
            _oe.set_image(url="attachment://match.jpg")
            await channel.send(embed=_oe, file=_ofile)
        except discord.HTTPException:
            pass
    for _item in _moments.drain_pending_items(game):   # maiden-over banner (if the over just ended was one)
        try:
            await _send_gif_item(channel, _item)
        except Exception:
            pass
    xi_embed = build_playing_xi_embed(game.get_bowling_team())
    nb_view  = NextBowlerView(game)
    nb_view._channel = channel
    msg = await channel.send(
        content=f"Over is up — choose your next bowler {game.bowling_user.mention}",
        embed=xi_embed,
        view=nb_view,
    )
    nb_view._message = msg


async def _send_next_batsman_prompt(
    channel: discord.TextChannel, game: GameState, *, content: str | None = None
):
    """Prompt the batting captain to choose the next batter."""
    try:
        xi_embed = build_playing_xi_embed(game.get_batting_team())
    except Exception as e:
        print(f"[wicket] XI embed error: {e}")
        xi_embed = None
    nb_view = NextBatsmanView(game)
    nb_view._channel = channel
    msg = await channel.send(
        content=content or f"Choose your next batter {game.batting_user.mention}",
        embed=xi_embed,
        view=nb_view,
    )
    nb_view._message = msg


# ─────────────────────────────────────────────────────────────────────────────
# Core delivery processor
# ─────────────────────────────────────────────────────────────────────────────

RANKED_LEVEL_CAP = {"CheatCode": 2}   # ranked matches: these playstyles play at most at this level (2 = Gold)


RANKED_FULL_POWER_TIERS = {"Legendary", "Ruby"}   # in these ranked tiers the cap above does not apply


def _owner_tier(game) -> str:
    """Ranked tier of the batting side's owner (looked up once per match)."""
    uid = getattr(game, "batting_user_id", None)
    key = f"_rank_tier_{uid}"
    if key not in game.__dict__:
        try:
            import ranked
            game.__dict__[key] = ranked.get_player(uid)["tier"] if uid and int(uid) > 0 else ""
        except Exception:
            game.__dict__[key] = ""
    return game.__dict__[key]


def _match_levels(game, player) -> dict:
    """Playstyle levels for this match. In ranked, CheatCode's Golden Pink cheat mode is capped to Gold,
    except for players in the Legendary and Ruby tiers (full power there)."""
    lv = dict(player_attr_levels(player) or {})
    if getattr(game, "ranked", False) and _owner_tier(game) not in RANKED_FULL_POWER_TIERS:
        for name, cap in RANKED_LEVEL_CAP.items():
            if lv.get(name, 2) > cap:
                lv[name] = cap
    return lv


OVERDRIVE_FROM_TOURNAMENT = 8      # tournaments before this one started without Overdrive, so they stay without it


def _overdrive(game, striker) -> int:
    """Level of the batter's Overdrive playstyle in this match (0 = none)."""
    if "Overdrive" not in player_attributes(striker):
        return 0
    t = game.__dict__.get("tournament")
    if t and int(t.get("tid", 0)) < OVERDRIVE_FROM_TOURNAMENT:
        return 0
    return _match_levels(game, striker).get("Overdrive", 2)


def _cheat_plan(game, striker, current_over: int) -> dict | None:
    """CheatCode (L3) over plan for this batter, made on the first ball he faces in the over."""
    try:
        if "CheatCode" not in player_attributes(striker) or _match_levels(game, striker).get("CheatCode", 2) < 3:
            return None
        import logic
        plans = game.__dict__.setdefault("_cheat_plans", {})
        key = (game.innings, current_over, _pname(striker))
        if key not in plans:
            plans[key] = logic.cheatcode_plan(game.current_over_balls, _overdrive(game, striker))
        return plans[key]
    except Exception as e:
        print(f"[cheatcode] plan skipped: {type(e).__name__}: {e}")
        return None


GENIUS_PLAN_CHANCE = {1: 0.5, 2: 1.0, 3: 1.0}   # Silver: half his overs get the plan, Gold / Golden Pink: every over
GENIUS_TWO_WICKETS = 0.30                       # a planned over: 70% one wicket, 30% two wickets
GENIUS_MAX_RUNS = 15                            # a Genius over never goes for more than this


def _genius_over_plan(game, bowler, striker, outcome: str, current_over: int) -> str:
    """Genius playstyle: each of his overs gets 1 wicket (70%) or 2 wickets (30%) on random legal
    balls, and the over never goes for more than 15 runs."""
    try:
        if "Genius" not in player_attributes(bowler):
            return outcome
        key = (game.innings, current_over, _pname(bowler))
        plans = game.__dict__.setdefault("_genius_plans", {})
        if key not in plans:
            lvl = player_attr_levels(bowler).get("Genius", 2)
            wk = set()
            if random.random() < GENIUS_PLAN_CHANCE.get(lvl, 1.0):
                wk = set(random.sample(range(6), 2 if random.random() < GENIUS_TWO_WICKETS else 1))
            plans[key] = {"W": wk, "runs": 0}
        plan = plans[key]
        left = max(0, GENIUS_MAX_RUNS - plan["runs"])
        if outcome in ("Wd", "NB", "NB+1"):
            if left < (2 if outcome == "NB+1" else 1):
                outcome = "0"                       # no extras once the over is at 15
            else:
                plan["runs"] += 2 if outcome == "NB+1" else 1
                return outcome
        ball = game.current_over_balls              # legal balls already bowled in this over
        if ball in plan["W"]:
            vs_cheat = "CheatCode" in player_attributes(striker) and _match_levels(game, striker).get("CheatCode", 2) >= 3
            from logic import OVERDRIVE_GENIUS
            if not vs_cheat or random.random() < OVERDRIVE_GENIUS.get(_overdrive(game, striker), 0.5):   # CheatCode (L3) beats him half the time
                return "W"
        elif outcome == "W" and plan["W"]:
            outcome = "0"                           # planned over: only the planned balls take wickets
        if outcome in ("1", "2", "3", "4", "6"):
            r = int(outcome)
            if r > left:                            # keep the over at 15 or less
                r = max([v for v in (0, 1, 2, 3, 4) if v <= left])
            plan["runs"] += r
            outcome = str(r)
    except Exception as e:
        print(f"[genius] plan skipped: {type(e).__name__}: {e}")
    return outcome


async def _process_delivery(
    interaction: discord.Interaction,
    game: GameState,
    shot_button: str,
    *,
    stage1_choice: str = "",
    is_recommended_shot: bool = False,
    guide_entry_exists: bool = False,
    is_free_hit: bool = False,
    intent: str | None = None,
    direction: str | None = None,
    off_target: bool = False,
):
    # BUG FIX: `rccancel` only removed the game from active_games — it never
    # stopped the match itself, because this function (and every other
    # button callback) kept acting on `game` directly regardless of whether
    # it was still registered. That let players keep playing balls on a
    # "cancelled" match. Bail out here if the game is no longer live.
    channel_id = interaction.channel_id
    if active_games.get(channel_id) is not game:
        try:
            await interaction.response.send_message(
                "This match has been cancelled.", ephemeral=True
            )
        except discord.InteractionResponded:
            pass
        return

    # BUG FIX (double ball): two shot clicks at the same moment (double tap, or a click
    # while the autoplay timer fires) played the SAME ball twice. On the last ball of
    # innings 1 that ended the innings twice, swapped the sides back, and one team
    # batted both innings with a wrong result. The delivery is consumed right below
    # (no await in between), so the second call sees None and stops here.
    if game.pending_delivery is None:
        try:
            await interaction.response.defer()
        except Exception:
            pass
        return

    shot_internal     = SHOT_BUTTON_MAP.get(shot_button, "Drive")
    delivery_button   = game.pending_delivery
    delivery_internal = game.pending_delivery_internal
    bowler            = game.current_bowler
    striker           = game.striker

    # The shot is being played now, so this delivery is no longer "pending" —
    # clear it so match-recovery (_resume_prompt) doesn't think a shot is
    # still waiting to be picked once this ball has actually been bowled.
    _announced_speed               = game.pending_delivery_speed
    game.pending_delivery          = None
    game.pending_delivery_internal = None
    game.pending_delivery_speed    = None
    game.pending_stage1_choice     = ""

    # BUG FIX #1: Guard against race-condition where game state was reset
    # (timeout, innings ended) between button render and user click.
    if not bowler or not striker:
        try:
            await interaction.response.send_message(
                "Game state error — the match may have ended or timed out. "
                "Please wait for the next prompt.",
                ephemeral=True,
            )
        except discord.InteractionResponded:
            pass
        return

    # FIX (ranked "match ruk jata hai"): Discord gives only 3 seconds to answer a button
    # click. Everything below (heavy image work, ~5s of CPU on a small
    # VPS) used to run BEFORE the ack, so the token expired, the late ack raised
    # discord.NotFound (not caught), and the function died AFTER the ball was already
    # counted -> no commentary, no next prompt, view already stopped = stuck match.
    # So: acknowledge FIRST, and never let a failed ack stop the ball.
    try:
        await interaction.response.edit_message(view=None)
    except Exception as _ack_err:
        # NotFound/HTTPException (expired token), InteractionResponded, or RuntimeError
        # (autoplay's stand-in interaction). The ack is cosmetic - carry on; the result
        # is posted as a normal channel message if edit_original_response can't be used.
        if not str(_ack_err).startswith("autoplay"):
            print(f"[match recovery] shot ack skipped ({type(_ack_err).__name__}: {_ack_err})")

    bname = _pname(bowler)
    sname = _pname(striker)

    # Same speed that was announced ("is coming with X kmph"); fall back to a fresh roll.
    speed_range  = get_delivery_speed(delivery_button, bowler.get("bowling_type"))
    speed        = _announced_speed if _announced_speed is not None else random.uniform(*speed_range)
    current_over = game.current_legal_balls // 6

    # For the playstyle commentary lines (moments.py): same attributes the engine uses,
    # plus a few numbers that change once this ball has been applied to the game.
    _bat_attrs   = player_attributes(striker)
    if "Overdrive" in _bat_attrs and not _overdrive(game, striker):
        _bat_attrs = [x for x in _bat_attrs if x != "Overdrive"]      # off in this tournament
    _bowl_attrs  = player_attributes(bowler)
    _prev_delivery       = getattr(game, "last_delivery_internal", None)
    _bowler_balls_before = game.bowler_ball_count.get(bname, 0)

    _real_ball = None
    if REAL_SHOTS and intent:
        import real_shots as _RS
        _real_ball = _RS.ball_of(bowler.get("bowling_type", "Fast"), stage1_choice or "", delivery_button)
    if shot_button == "Leave":
        # BUG FIX: "Leave" was mapped to the "Defend" internal shot purely
        # for matchup/narrative lookups, but that meant it also went through
        # the normal weighted outcome roll — so leaving the ball could
        # occasionally come back as a 4 or even a 6, which makes no sense
        # (nobody scores runs off a ball they didn't play at). A genuine
        # leave is always a dot ball: no runs, no wicket.
        outcome, is_extra = "0", False
    else:
        _wkt_row, _over_wkts = game.wicket_run()
        _roll = functools.partial(
            calculate_outcome,
            delivery_internal, shot_internal,
            bowler.get("bowl", 80), striker.get("bat", 80),
            bowler_attrs=_bowl_attrs,
            batsman_attrs=_bat_attrs,
            innings=game.innings,
            current_over=current_over,
            rrr=game.rrr(),
            balls_since_wicket=game.striker_balls_faced(),   # balls THIS batter has faced (new batter rule)
            partnership_runs=game.partnership_runs,
            is_recommended_shot=is_recommended_shot,
            guide_entry_exists=guide_entry_exists,
            total_overs=game.overs,
            ground_type=getattr(game, "pitch_type", None),
            delivery_button=delivery_button,
            prev_delivery=getattr(game, "last_delivery_internal", None),
            bowler_balls_done=game.bowler_ball_count.get(bname, 0),
            bowler_max_balls=game.max_bowler_balls(),
            bowler_levels=player_attr_levels(bowler),
            batsman_levels=_match_levels(game, striker),
            intent=intent,   # Direction + Intent buttons: logic.INTENT_MULT (None = old single-click shots)
            off_target=off_target,
            ball_in_over=game.current_over_balls,
            batter_runs=int(game.batsman_stats.get(game._player_key(striker), {}).get("r", 0) or 0),
            cheat_plan=_cheat_plan(game, striker, current_over),
            direction=direction,
            real_ball=_real_ball,
            batter=striker,   # hidden real-life powers (real_power.py)
            bowler=bowler,
            wkt_row=_wkt_row,
            over_wkts=_over_wkts,
            **game.streaks(),
        )
        outcome, is_extra = _roll()
    outcome = _genius_over_plan(game, bowler, striker, outcome, current_over)
    if shot_button != "Leave":
        import blazer
        outcome = blazer.ball(game, striker, outcome, intent, shot_internal == "Defend" or intent == "Block")
    if game.__dict__.get("comeback_uid") and shot_button != "Leave":
        import comeback
        outcome = comeback.steer(game, outcome, lambda: _roll()[0])
    _dismissal = None
    if outcome == "W" and _real_ball is not None:
        import real_shots as _RS
        _dismissal = _RS.dismissal(_real_ball, direction or "Straight", intent)
    is_extra = outcome in ("Wd", "NB", "NB+1")
    # Toe Crusher / Bouncer / Mystery Turn: count this ball for the 2-per-over limit (not a wide or no ball).
    if not is_extra:
        game.count_special_ball(delivery_button)
    # Remember this delivery type for the next ball ("Mind Games" playstyle).
    game.last_delivery_internal = delivery_internal

    # ── Free-hit: batsman cannot be dismissed (except run out) ───────────
    # If the previous delivery was a no-ball, this is a free-hit.
    # We consume the flag here (before _send_bowling_prompt clears it) so
    # the flag is accurate for this ball's processing.
    this_ball_is_free_hit = bool(is_free_hit or getattr(game, "current_ball_free_hit", False))
    game.current_ball_free_hit = False
    if this_ball_is_free_hit and outcome == "W":
        # Downgrade to a dot ball — batsman survives
        outcome  = "0"
        is_extra = False
        commentary_suffix = "That would have been out, but it is a FREE HIT. He survives."
    else:
        commentary_suffix = ""
    game.note_outcome(outcome, shot_button != "Leave" and shot_internal != "Defend")

    commentary = build_ball_commentary(
        bowler_name=bname,
        bowler_ovr=bowler.get("ovr", 80),
        delivery_button=delivery_button,
        delivery_internal=delivery_internal,
        speed=speed,
        batsman_name=sname,
        shot_button=shot_button,
        shot_internal=shot_internal,
        outcome=outcome,
        bowling_type=bowler.get("bowling_type", "Fast"),
        stage1_choice=stage1_choice,
        game=game,
        shot_quality=("good" if is_recommended_shot else ("bad" if guide_entry_exists else None)),
        direction=direction,
        dismissal=_dismissal,
    )
    if commentary_suffix:
        commentary = _comm.add_lines(commentary, commentary_suffix)
    _anim = _comm.pop_animation(game)   # rare suspense frames for this ball ([] usually)

    # BUG FIX #8: bowler_stats[bname] is initialised inside BowlerSelectView
    # when the bowler is first chosen, but the snapshot below is taken before
    # any guard.  If the initialization order ever shifts this would silently
    # return 0 via .get({}) — correct by luck, not by design.
    # Ensure the entry exists here so the snapshot is always reading real data.
    if bname not in game.bowler_stats:
        game.bowler_stats[bname] = {"balls": 0, "runs": 0, "wickets": 0}

    # Snapshot pre-delivery state for milestone / GIF detection
    striker_runs_before   = game.batsman_stats.get(sname, {}).get("runs", 0)
    bowler_wickets_before = game.bowler_stats[bname]["wickets"]

    match_show.note(game, batter=sname, bowler=bname, outcome=outcome, stage1=stage1_choice or "", button=delivery_button,
                    btype=bowler.get("bowling_type", ""), speed=speed, shot=shot_internal, direction=direction,
                    how=_dismissal_type(commentary) if outcome == "W" else "", bat_rating=striker.get("bat", 80))

    # ── Update game state ─────────────────────────────────────────────────
    scorecard.note_batter(game, game.striker)        # batting order for the scorecard
    scorecard.note_batter(game, game.non_striker)
    if outcome in ("0", "W"):
        scorecard.note_dot(game, bowler)

    if outcome == "W":
        game.add_legal_ball()
        # Save partnership state BEFORE add_wicket() wipes it — DRS may restore it
        _pre_wicket_pship_runs  = game.partnership_runs
        _pre_wicket_pship_balls = game.partnership_balls
        _pre_wicket_balls_since = game.balls_since_wicket
        _pre_wicket_striker     = game.striker
        game.add_wicket(_dismissal_type(commentary))
        scorecard.note_wicket(game, _dismissal_type(commentary), _pname(_pre_wicket_striker), bowler)
        # Timeline emoji deferred until DRS decision (or added immediately if no DRS)

    elif outcome == "Wd":
        game.add_extra_runs(1, charge_bowler=True)
        game.timeline.append(_timeline_emoji("Wd"))
        # BUG FIX #6: a wide concedes 1 penalty run but the batsman faces no
        # ball, so it should still count as a dot for consecutive_dots (the
        # batter got nothing off the bat).  add_extra_runs() doesn't touch
        # consecutive_dots, so we increment it manually here.
        game.consecutive_dots += 1
        if this_ball_is_free_hit:
            game.pending_free_hit = True   # a wide does not use up the free hit
        # Wide: re-bowled; no legal ball, no batsman credit, no strike rotation

    elif outcome == "NB":
        game.add_extra_runs(1, charge_bowler=True)
        game.timeline.append(_timeline_emoji("NB"))
        # No-ball: re-bowled; no legal ball. Mark free-hit pending.
        game.pending_free_hit = True

    elif outcome == "NB+1":
        # NB+1: penalty run (not credited to batsman) + batsman's single.
        game.add_extra_runs(1, charge_bowler=True)
        game.add_runs(1)
        # BUG FIX #4: partnership_runs was incremented by add_runs() but
        # partnership_balls was not (no add_legal_ball() call on a no-ball).
        # This caused the momentum modifier to trigger too early.
        # Manually sync partnership_balls so runs and balls stay in step.
        game.partnership_balls += 1
        # BUG FIX: balls_since_wicket was not updated on NB+1, keeping
        # the new batter in the vulnerability window (×1.4 wicket risk)
        # indefinitely against illegal deliveries. Mirror partnership_balls.
        game.balls_since_wicket += 1
        game.timeline.append(_timeline_emoji("NB+1"))
        # Batsmen crossed on the single — rotate strike
        game.rotate_strike()
        # NB+1 is NOT a legal ball — do NOT call add_legal_ball().
        # However, if current_over_balls was already at 5 before this no-ball,
        # the over still hasn't ended (this ball doesn't count), so we just
        # re-bowl. Free-hit still applies.
        game.pending_free_hit = True

    else:
        # Normal outcomes: 0, 1, 2, 3, 4, 6
        game.add_legal_ball()
        game.add_runs(int(outcome))
        game.timeline.append(_timeline_emoji(outcome))
        # 4s/6s are already counted in game.add_runs(); counting them again here doubled them.
        # Odd runs → rotate strike
        if outcome in ("1", "3"):
            game.rotate_strike()

    # ── GIF collection ────────────────────────────────────────────────────
    gif_urls: list[str] = []

    if outcome in ("4", "6") and BOUNDARY_GIFS:
        event = "four" if outcome == "4" else "six"
        gif = get_player_media(sname, event)
        if gif:
            gif_urls.append(gif)
    elif outcome == "W":
        wkts_now = game.bowler_stats.get(bname, {}).get("wickets", 0)
        if wkts_now >= 5 and bowler_wickets_before < 5:
            gif = get_player_media(bname, "5wicket")
        else:
            gif = get_player_media(bname, "wicket")
        if gif:
            gif_urls.append(gif)

    # Commentary GIFs set with /addgif (player-specific first, else universal, random pick)
    try:
        from gif_store import collect_ball_gifs
        gif_urls += collect_ball_gifs(
            outcome=outcome, shot_button=shot_button, batter=sname, bowler=bname,
            runs_before=striker_runs_before,
            runs_after=game.batsman_stats.get(sname, {}).get("runs", 0),
            bowler_wkts_before=bowler_wickets_before,
            bowler_wkts_after=game.bowler_stats.get(bname, {}).get("wickets", 0),
            boundary=BOUNDARY_GIFS,
        )
    except Exception as _ge:
        print(f"[gif] skipped ({type(_ge).__name__}: {_ge})")

    # Umpire GIFs (global — fire for every player on top of player GIFs)
    _umpire_event = {
        "4": "four", "6": "six", "W": "out",
        "Wd": "wide", "NB": "noball", "NB+1": "noball",
    }.get(outcome)
    if _umpire_event and MATCH_ANIMATIONS:          # umpire signal (banner or saved GIF): off with the animations
        if UMPIRE_BANNER:
            gif_urls.append(f"umpire:{_umpire_event}")
        else:
            ump_gif = get_umpire_gif(_umpire_event)
            if ump_gif:
                gif_urls.append(ump_gif)

    # FOUR / SIX / WICKET score-bar animation right after the ball (first in the queue).
    _bar = {"4": "four", "6": "six", "W": "wicket", "NB": "noball", "NB+1": "noball"}.get(outcome)
    if outcome in ("4", "6") and not BOUNDARY_GIFS:
        _bar = None
    if _bar and SCORE_BAR_GIFS:
        gif_urls.insert(0, f"bar:{_bar}")

    # Memorable moments: playstyle line, milestone / hat-trick / 5-wicket banners, chase pressure.
    # (Cosmetic only — moments.py never changes the score and never raises.)
    _mom = _moments.after_ball(
        game, outcome=outcome, shot_internal=shot_internal, delivery_internal=delivery_internal,
        delivery_button=delivery_button, prev_delivery=_prev_delivery,
        striker_name=sname, bowler_name=bname, bat_attrs=_bat_attrs, bowl_attrs=_bowl_attrs,
        striker_runs_before=striker_runs_before, bowler_wkts_before=bowler_wickets_before,
        over_index=current_over, bowler_balls_before=_bowler_balls_before,
    )
    if _mom["style"]:
        commentary = _comm.add_lines(commentary, _mom["style"])
    gif_urls += _mom["items"]

    # Batting milestone GIFs (50, 100, 150, …)
    if outcome in ("1", "2", "3", "4", "6"):
        runs_after = game.batsman_stats.get(sname, {}).get("runs", 0)
        for milestone in (50, 100, 150, 200, 250, 300):
            if striker_runs_before < milestone <= runs_after:
                if milestone in (50, 100):
                    _m_word = "CENTURY" if milestone == 100 else "HALF-CENTURY"
                    commentary = _comm.add_lines(commentary, f"{_m_word} for {sname}! {runs_after} runs.")
                    if SCORE_BAR_GIFS:   # thick FIFTY / CENTURY bar right after the FOUR/SIX bar
                        gif_urls.insert(1 if _bar else 0, "bar:" + ("century" if milestone == 100 else "fifty"))
                gif = get_milestone_gif(sname, str(milestone))
                if not gif:
                    gif = get_player_media(sname, str(milestone))
                if gif:
                    gif_urls.append(gif)
                break

    # Last-overs chase tension ("12 needed off 6 balls 😰") goes at the very end of the commentary
    if _mom["pressure"]:
        commentary = _comm.add_lines(commentary, _mom["pressure"])

    # (The shot-button ack now happens at the top of this function - see FIX above.)
    channel      = _ch(interaction, game)
    embed        = build_scoreboard_embed(game)
    innings_over = game.is_innings_over()

    # Everything below only SENDS messages — every run/wicket/over update for
    # this ball is already committed above. So if anything here fails (a
    # network hiccup, an expired interaction reference…), it is always safe
    # to fall back to _resume_prompt: it never repeats a game event, it just
    # looks at the state we already have and shows whichever prompt belongs
    # next — the match can never get stuck on a botched send.
    try:
        # ── Wicket (not the last one) → show DRS ─────────────────────────
        if outcome == "W" and not innings_over:
            batting_uid = game.batting_user_id
            reviews     = game.drs_reviews.get(batting_uid, 0)
            if batting_uid in getattr(game, "bot_ids", ()):
                reviews = 0   # a ranked bot never asks for a review
            # While a review is possible the wicket is NOT final yet, so the
            # umpire / wicket GIFs are held back and only shown once the
            # decision is confirmed (see DRSView._flush_held_gifs).
            await _send_commentary_with_gifs(
                channel, commentary, embed,
                [] if reviews > 0 else gif_urls, interaction, anim=_anim)
            if reviews > 0:
                drs_view = DRSView(
                    game, channel, delivery_internal, shot_internal,
                    commentary=commentary,
                    held_gifs=gif_urls,
                    pre_wicket_pship_runs=_pre_wicket_pship_runs,
                    pre_wicket_pship_balls=_pre_wicket_pship_balls,
                    pre_wicket_balls_since=_pre_wicket_balls_since,
                    pre_wicket_striker=_pre_wicket_striker,
                )
                _pre_name = _pname(_pre_wicket_striker) if _pre_wicket_striker else sname
                _pre_st   = game.batsman_stats.get(_pre_name, {})
                drs_view.message = await channel.send(
                    content=(
                        f"{game.batting_user.mention}\n"
                        + _drs.drs_prompt(
                            _dismissal_type(commentary), _pre_name,
                            _pre_st.get("runs", 0), _pre_st.get("balls", _pre_st.get("b", 0)),
                            bname, reviews, 10,
                        )
                    ),
                    view=drs_view,
                )
                return
            # No reviews left — stamp W on timeline and proceed
            game.timeline.append(_timeline_emoji("W"))
            await _handle_wicket_fall(channel, game)
            return

        # ── Innings over ──────────────────────────────────────────────────
        if innings_over:
            if outcome == "W":
                game.timeline.append(_timeline_emoji("W"))
            gif_urls += _moments.last_over_items(game)   # maiden in the innings' final over
            if game.innings == 1:
                await _do_innings_break(channel, game, commentary, embed, gif_urls, interaction, anim=_anim)
            else:
                if game.super_over_due():                    # scores level -> Super Over
                    await _send_commentary_with_gifs(channel, commentary, embed, gif_urls, interaction,
                                                     background=False, anim=_anim)
                    await _start_super_over(channel, game)
                    return
                _so_sent = False
                if game.__dict__.get("so_active"):          # Super Over done -> back to the real match
                    await _send_commentary_with_gifs(channel, commentary, embed, gif_urls, interaction,
                                                     background=False, anim=_anim)
                    _so_sent = True
                    game.end_super_over()
                if game.__dict__.get("_match_finished"):     # BUG FIX: never finish (and pay) a match twice
                    return
                game.__dict__["_match_finished"] = True
                save_game_innings_stats(game, game.batting_user_id, game.bowling_user_id, is_final=True)
                _save_match_record(game)
                _start_match_summary(game)          # card renders while the messages below go out
                if not _so_sent:
                    await _send_commentary_with_gifs(channel, commentary, embed, gif_urls, interaction, anim=_anim)
                result_embed = build_result_embed(game)
                await channel.send(embed=result_embed)
                await _send_match_summary(channel, game)   # right after the result, not at the very end
                await _ranked_announce(channel, game)
                await _ranked_credits_announce(channel, game)
                await _flush_quest_notes(channel, game)
                await _tournament_announce(channel, game)
                await _achievements_announce(channel, game)
                active_games.pop(channel.id, None)
            return

        # ── Over ended (no wicket at this point) ────────────────────────
        # BUG FIX #5: "over ended" check must use current_over_balls, NOT
        # is_extra.  Wides and no-balls don't increment current_over_balls so
        # they can never trigger this branch, but the original double-checked
        # `not is_extra` which could mask bugs — kept here as explicit safety.
        over_ended = (not is_extra) and (game.current_over_balls >= 6)
        if over_ended:
            # Change of ends: strike ALWAYS swaps once at the end of an over, on top of
            # any odd-run crossing already done for the last ball. So a single on ball 6
            # (cross + change of ends) leaves the SAME batsman on strike for the new over,
            # and an even-run last ball hands strike to the other batsman.
            game.rotate_strike()
            game.timeline.append("|")
            game.end_over()
            _ofile = await _over_image_file(game)
            if _ofile is not None:
                embed.set_image(url="attachment://match.jpg")
            await _send_commentary_with_gifs(channel, commentary, embed, gif_urls, interaction, anim=_anim, file=_ofile)
            await _send_next_bowler_prompt(channel, game)
            return

        # ── Extras (wide / no-ball) — re-bowl ────────────────────────────
        if is_extra:
            await _send_commentary_with_gifs(channel, commentary, embed, gif_urls, interaction, anim=_anim)
            # NB outcomes set pending_free_hit; wides do not.
            # _send_bowling_prompt reads and clears the flag to show FREE HIT label.
            await _send_bowling_prompt(channel, game, scoreboard=False)
            return

        # ── Normal continue ───────────────────────────────────────────────
        await _send_commentary_with_gifs(channel, commentary, embed, gif_urls, interaction, anim=_anim)
        await _send_bowling_prompt(channel, game, scoreboard=False)

    except Exception as e:
        print(f"[match recovery] _process_delivery tail failed: {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        try:
            await channel.send(
                content="A small hiccup showing that result — your score is safe. Tap to continue.",
                view=_ContinueView(lambda: _resume_prompt(channel, game), _match_ids(game)),
            )
        except discord.HTTPException:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Wicket fall handler
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_wicket_fall(channel, game: GameState):
    """
    Show next-batsman UI.  Commentary has already been sent before this runs.
    Handles all-out case (innings transition) without resending commentary.
    """
    available = game.get_available_batsmen()

    if not available:
        # All out
        if game.innings == 1:
            await _do_innings_break_allout(channel, game)
        else:
            if game.super_over_due():
                await _start_super_over(channel, game)
                return
            if game.__dict__.get("so_active"):
                game.end_super_over()
            if game.__dict__.get("_match_finished"):         # BUG FIX: never finish (and pay) a match twice
                return
            game.__dict__["_match_finished"] = True
            save_game_innings_stats(game, game.batting_user_id, game.bowling_user_id, is_final=True)
            _save_match_record(game)
            _start_match_summary(game)
            result_embed = build_result_embed(game)
            await channel.send(embed=result_embed)
            await _send_match_summary(channel, game)   # (this path used to send no summary at all)
            await _ranked_announce(channel, game)
            await _ranked_credits_announce(channel, game)
            await _flush_quest_notes(channel, game)
            await _tournament_announce(channel, game)
            await _achievements_announce(channel, game)
            active_games.pop(channel.id, None)
        return

    # BUG FIX #6: clear game.striker before showing the dropdown so that
    # get_available_batsmen() doesn't accidentally include the dismissed
    # batsman (who is still referenced in game.striker at this point because
    # add_wicket() only appends to dismissed[], it doesn't clear game.striker).
    game.striker = None

    _hat = await asyncio.to_thread(match_show.hattrick_picture, game)     # two in two: "hat-trick ball" picture
    if _hat is not None:
        try:
            await channel.send(file=discord.File(_hat, filename=match_show.match_cards.FILENAME))
        except discord.HTTPException:
            pass

    await _send_next_batsman_prompt(
        channel, game, content=f"Wicket! Choose your next batter {game.batting_user.mention}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Innings transition helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _do_innings_break(channel, game: GameState, commentary, embed, gif_urls=None, interaction=None, anim=None):
    """End of innings via overs exhausted: save stats, send commentary, start break."""
    if not game.__dict__.get("so_active"):       # Super Over runs never go into career stats
        save_game_innings_stats(game, game.batting_user_id, game.bowling_user_id)
    # background=False: the innings-break messages follow right after, keep the order
    await _send_commentary_with_gifs(channel, commentary, embed, gif_urls or [], interaction, background=False, anim=anim)
    await _start_second_innings(channel, game)


async def _do_innings_break_allout(channel, game: GameState):
    """End of innings via all-out: commentary already sent, just announce, save & start break."""
    if not game.__dict__.get("so_active"):
        save_game_innings_stats(game, game.batting_user_id, game.bowling_user_id)
    team_name = game.get_batting_team().get("name", "The batting team")
    total_runs = game.current_runs
    overs_used = game.overs_str()
    try:
        await channel.send(
            f"**ALL OUT!**  {team_name} are bowled out for **{total_runs}** "
            f"in {overs_used} overs!"
        )
    except Exception:
        pass
    await _start_second_innings(channel, game)


async def _start_super_over(channel, game: GameState):
    """Scores level after 20 (or N) overs: play a 1-over Super Over. The chasing team bats first."""
    level = game.runs[0]
    game.start_super_over()
    bat = game.get_batting_team().get("name", "Team 1")
    bowl = game.get_bowling_team().get("name", "Team 2")
    try:
        await channel.send(
            content=(
                f"# MATCH TIED!\n"
                f"Both teams finished on **{level}**. It goes to a **SUPER OVER**.\n"
                f"- **{bat}** bat first, **{bowl}** bowl\n"
                f"- 1 over each side, **{SUPER_OVER_WICKETS} wickets** ends the innings\n"
                f"- Super Over tied too? The team with **more boundaries** (4s + 6s) wins"
            )
        )
    except discord.HTTPException:
        pass
    await _send_opener_prompt(channel, game)


async def _start_second_innings(channel, game: GameState):
    # BUG FIX: never start innings 2 twice (a second call swapped the batting side back).
    if game.innings != 1 or game.__dict__.get("_inn2_started"):
        print(f"[match] second innings start ignored (innings={game.innings})")
        return
    game.__dict__["_inn2_started"] = True
    game.start_second_innings()
    target  = game.target()
    balls   = game.overs * 6
    rrr_val = round((target / balls) * 6, 1) if balls > 0 else 0

    # BUG FIX #7: target() returns runs[0]+1 (i.e. the runs needed to WIN),
    # but the innings-break message should show the score to BEAT, not the
    # winning target.  Display as "<team> require <target> to win".
    score_to_beat = game.runs[0]
    if game.__dict__.get("so_active"):
        await channel.send(
            content=(
                f"**Super Over: second half**\n"
                f"**{game.get_batting_team()['name']} need {score_to_beat + 1} to win off 6 balls** "
                f"({SUPER_OVER_WICKETS} wickets)"
            )
        )
        await _send_opener_prompt(channel, game)
        return
    await channel.send(
        content=(
            f"**Innings Break!**\n"
            f"**{game.get_batting_team()['name']} require {score_to_beat + 1} to win "
            f"off {balls} balls  (RRR: {rrr_val})**"
        )
    )
    await scorecard.send_cards(channel, game, 1)      # full scorecard of innings 1
    await _send_opener_prompt(channel, game)


# ── Umpire banner (generated GIF for four / six / out / wide / noball) ───────
UMPIRE_BANNER = True   # False = go back to the GIF links saved in the umpire_media table
# Generated animations (umpire signal banner for 4 / 6 / W / wide / no-ball, milestone 50 / 100,
# maiden, hat-trick, 5-wicket banners, animated commentary). False = all of them OFF.
# GIF links you saved yourself (player / umpire GIFs) still show.
MATCH_ANIMATIONS = False


# FOUR / SIX / WICKET score-bar animations (score_bars/*.gif, made by score_bars/make_bars.py).
# Shown right after a four, a six or a wicket (a wicket only once DRS has kept it OUT). False = off.
BOUNDARY_GIFS = False      # GIFs on a four / six (batter, shot and FOUR / SIX bar). 50 / 100 and wickets are not affected
SCORE_BAR_GIFS = True
_SCORE_BAR_DIR = Path(__file__).resolve().parent / "score_bars"
_score_bar_bytes: dict = {}


def _score_bar_file(kind: str):
    if kind not in ("four", "six", "wicket", "noball", "fifty", "century"):
        return None
    data = _score_bar_bytes.get(kind)
    if data is None:
        data = (_SCORE_BAR_DIR / f"{kind}.gif").read_bytes()
        _score_bar_bytes[kind] = data
    return discord.File(io.BytesIO(data), filename=f"{kind}.gif")


async def _send_gif_item(channel, item: str) -> None:
    """gif_urls holds plain URLs, "umpire:<event>" for the generated umpire banner,
    or "bar:<four|six|wicket>" for the score-bar animation."""
    if item.startswith("bar:"):
        try:
            f = _score_bar_file(item[4:])
            if f is not None:
                await channel.send(file=f)
        except Exception as e:
            print(f"[score bar] skipped ({type(e).__name__}: {e})")
        return
    if not MATCH_ANIMATIONS and (item.startswith("moment:") or item.startswith("umpire:")):
        return                       # generated animations are switched off
    if item.startswith("moment:"):   # milestone / hat-trick / maiden / 5-wicket banner
        from moments import send_moment_item
        await send_moment_item(channel, item)
        return
    if item.startswith("umpire:"):
        try:
            from umpire_gif import umpire_file
            f = await umpire_file(item[7:])
            if f is not None:
                await channel.send(file=f)
        except Exception as e:
            print(f"[umpire_gif] skipped ({type(e).__name__}: {e})")
        return
    await channel.send(item)


# ── MATCH STARTING banner (animated GIF, made on the fly) ────────────────────
def _banner_names(game: GameState) -> tuple[str, str]:
    """Team names for the banner: the XI's team name, else the player's display name."""
    out = []
    for m in (game.challenger, game.opponent):
        t = game.teams.get(m.id) or {}
        out.append(str(t.get("name") or getattr(m, "display_name", "") or "Team"))
    return out[0], out[1]


async def _send_match_banner(channel, game: GameState) -> None:
    """Posts the MATCH STARTING GIF. Cosmetic only: any failure is skipped, the match goes on."""
    try:
        # ranked matches already showed the RANKED MATCH intro GIF, so no second banner there
        if not getattr(game, "ranked", False):
            from match_start_gif import match_start_file
            a, b = _banner_names(game)
            f = await match_start_file(a, b)
            if f is not None:
                await channel.send(file=f)
        if UMPIRE_BANNER:   # pre-render the umpire banners in the background
            from umpire_gif import warm
            asyncio.create_task(warm())
    except Exception as e:
        print(f"[match_banner] skipped ({type(e).__name__}: {e})")


# ─────────────────────────────────────────────────────────────────────────────
# Accept / Decline
# ─────────────────────────────────────────────────────────────────────────────

class AcceptDeclineView(ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=30)
        self.game  = game
        self._done = False
        self.message = None   # set by rcmp after sending, used on timeout

    @ui.button(label="Accept", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: ui.Button):
        if interaction.user.id != self.game.opponent.id:
            await interaction.response.send_message(
                "Only the challenged player can accept!", ephemeral=True
            )
            return
        if self._done:
            return
        self._done = True
        self.stop()

        channel = interaction.channel
        allowed = _match_ids(self.game)

        try:
            embed = interaction.message.embeds[0] if interaction.message.embeds else None
            if embed:
                card_status(embed, "ACCEPTED  toss coming up")
            await interaction.response.edit_message(embed=embed, view=None)
        except Exception:
            pass  # cosmetic only — the toss below is sent regardless

        async def _send_toss():
            await _send_match_banner(channel, self.game)
            toss_embed = _build_toss_embed(self.game)
            toss_view  = TossView(self.game)
            toss_view._channel = channel
            await channel.send(embed=toss_embed, view=toss_view, file=_toss_image_file())
        await _run_safely(_send_toss, allowed_ids=allowed, notify_channel=channel)

    @ui.button(label="Decline", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: ui.Button):
        both_ids = (self.game.challenger.id, self.game.opponent.id)
        if interaction.user.id not in both_ids:
            await interaction.response.send_message(
                "Only the two players can decline this match.", ephemeral=True
            )
            return
        if self._done:
            return
        self._done = True
        self.stop()
        active_games.pop(interaction.channel_id, None)

        who   = interaction.user.display_name
        embed = interaction.message.embeds[0] if interaction.message.embeds else None
        if embed:
            word = "CANCELLED" if interaction.user.id == self.game.challenger.id else "DECLINED"
            card_status(embed, f"{word}  by {who}"[:40])
            embed.color = discord.Color.from_rgb(180, 30, 30)
        await interaction.response.edit_message(embed=embed, view=None)

    async def on_timeout(self):
        if self._done:
            return
        self._done = True
        ch = next((c for c, g in active_games.items() if g is self.game), None)
        if ch is not None:
            active_games.pop(ch, None)
        try:
            if self.message:
                embed = self.message.embeds[0] if self.message.embeds else None
                if embed:
                    card_status(embed, "EXPIRED  no answer in 30s")
                    embed.color = discord.Color.from_rgb(100, 100, 100)
                await self.message.edit(embed=embed, view=None)
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
# Toss
# ─────────────────────────────────────────────────────────────────────────────

def _build_toss_embed(game: GameState) -> discord.Embed:
    sep = "──────────────────────"
    embed = discord.Embed(title="COIN TOSS", color=discord.Color.from_rgb(212, 175, 55))
    embed.description = (
        f"{sep}\n"
        f"**Challenger:**  {game.challenger.mention}\n"
        f"**Opponent:**    {game.opponent.mention}\n"
        f"{sep}\n\n"
        f"{game.challenger.mention}, it's your call!\n"
        f"Choose **Heads** or **Tails** below."
    )
    embed.set_footer(text="The toss winner chooses to bat or bowl.")
    embed.set_image(url="attachment://toss_image.png")
    return embed


class TossView(_TimeoutMixin, ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game
        self._add_buttons()

    def _add_buttons(self):
        head_btn = ui.Button(label="HEADS", emoji="🪙", style=discord.ButtonStyle.primary,   row=0)
        tail_btn = ui.Button(label="TAILS", emoji="🪙", style=discord.ButtonStyle.secondary, row=0)
        head_btn.callback = self._make_callback("Head")
        tail_btn.callback = self._make_callback("Tail")
        self.add_item(head_btn)
        self.add_item(tail_btn)

    def _make_callback(self, call: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.game.challenger.id:
                await interaction.response.send_message("Only the challenger calls the toss!", ephemeral=True)
                return
            self.stop()
            result = random.choice(["Head", "Tail"])
            won    = (call == result)
            winner = self.game.challenger if won else self.game.opponent
            loser  = self.game.opponent   if won else self.game.challenger
            self.game.toss_winner_id = winner.id

            channel = _ch(interaction, self.game)
            allowed = _match_ids(self.game)
            coin_face = "**HEADS**" if result == "Head" else "**TAILS**"
            sep       = "──────────────────────"

            # Best-effort only: the actual result/next-step below never
            # depends on this succeeding, so a failure here is harmless.
            try:
                await interaction.response.edit_message(view=None, embed=None, content="Coin tossed!")
            except Exception:
                pass

            async def _send_result():
                caller = self.game.challenger.display_name
                face   = "HEADS" if result == "Head" else "TAILS"
                called = "HEADS" if call == "Head" else "TAILS"
                gif = None
                try:
                    import toss_anim
                    if toss_anim.TOSS_ANIMATION_ENABLED:
                        gif = await asyncio.to_thread(toss_anim.toss_gif_bytes, result)
                        wait = toss_anim.reveal_seconds(result)
                except Exception as e:
                    print(f"[toss] animation skipped ({type(e).__name__}: {e})")
                    gif = None

                def _box(lines):
                    return "```\n" + "\n".join(lines) + "\n```"
                head_lines = ["COIN TOSS", "-" * 33, f"{caller[:16]:<16}calls  {called}"]
                final_desc = _box(head_lines + [f"{'Result':<16}       {face}",
                                                f"{winner.display_name[:20]} wins the toss"])
                result_embed = discord.Embed(color=discord.Color.from_rgb(212, 175, 55))

                if gif is None:
                    # fallback: the old static picture, result shown straight away
                    result_file, result_fname = _toss_result_file(result)
                    result_embed.description = final_desc
                    result_embed.set_footer(text=f"Next: {winner.display_name} picks Bat or Bowl")
                    result_embed.set_image(url=f"attachment://{result_fname}")
                    await channel.send(embed=result_embed, file=result_file)
                    return

                # 1) GIF + "coin is in the air", 2) when it lands, the text shows the result
                result_embed.description = _box(head_lines + ["Coin is in the air..."])
                result_embed.set_footer(text="Tossing...")
                result_embed.set_image(url="attachment://toss.gif")
                msg = await channel.send(embed=result_embed,
                                         file=discord.File(io.BytesIO(gif), filename="toss.gif"))
                await asyncio.sleep(wait)
                try:
                    done = msg.embeds[0] if getattr(msg, "embeds", None) else result_embed
                    done.description = final_desc
                    done.set_footer(text=f"Next: {winner.display_name} picks Bat or Bowl")
                    await msg.edit(embed=done)
                except Exception as e:   # cosmetic: the next step still comes
                    print(f"[toss] result edit skipped ({type(e).__name__}: {e})")
            await _run_safely(_send_result, allowed_ids=allowed, notify_channel=channel)

            async def _send_choice():
                bb_embed = discord.Embed(title="CHOOSE YOUR STRATEGY", color=discord.Color.from_rgb(8, 22, 60))
                bb_embed.description = (
                    f"{sep}\n**{winner.display_name}** won the toss!\n\n"
                    f"What would you like to do, {winner.mention}?"
                )
                bat_bowl_view = BatBowlView(self.game)
                bat_bowl_view._channel = channel
                await channel.send(embed=bb_embed, view=bat_bowl_view)
            await _run_safely(_send_choice, allowed_ids=allowed, notify_channel=channel)
        return callback


async def start_toss(channel, game: GameState) -> None:
    """Send the coin-toss prompt (used by ranked matches, which skip Accept / Decline)."""
    allowed = _match_ids(game)

    async def _send_toss():
        await _send_match_banner(channel, game)
        toss_embed = _build_toss_embed(game)
        toss_view  = TossView(game)
        toss_view._channel = channel
        await channel.send(embed=toss_embed, view=toss_view, file=_toss_image_file())
    await _run_safely(_send_toss, allowed_ids=allowed, notify_channel=channel)


# ─────────────────────────────────────────────────────────────────────────────
# Bat / Bowl choice
# ─────────────────────────────────────────────────────────────────────────────

class BatBowlView(_TimeoutMixin, ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game

    @ui.button(label="Bat First",  style=discord.ButtonStyle.success)
    async def bat(self, interaction: discord.Interaction, button: ui.Button):
        await self._choose(interaction, bat=True)

    @ui.button(label="Bowl First", style=discord.ButtonStyle.danger)
    async def bowl(self, interaction: discord.Interaction, button: ui.Button):
        await self._choose(interaction, bat=False)

    async def _choose(self, interaction: discord.Interaction, bat: bool):
        if interaction.user.id != self.game.toss_winner_id:
            await interaction.response.send_message("Only the toss winner decides!", ephemeral=True)
            return
        self.stop()
        winner = interaction.user
        other  = self.game.challenger if winner.id == self.game.opponent.id else self.game.opponent
        if bat:
            self.game.batting_user_id = winner.id
            self.game.bowling_user_id = other.id
            choice_text = "opted to **BAT FIRST**"
        else:
            self.game.bowling_user_id = winner.id
            self.game.batting_user_id = other.id
            choice_text = "opted to **BOWL FIRST**"

        # Record who is batting in innings 1 — match_result(), team1_name/
        # team2_name, and the t1_/t2_ batsmen/bowlers properties all key off
        # this. It was never being set, so it stayed None forever and the
        # winner/team labelling was effectively random (always fell back to
        # the "else" branch), which could show the losing side as the winner.
        self.game.innings1_batting_user_id = self.game.batting_user_id

        # Initialise DRS reviews for both teams
        self.game.drs_reviews[self.game.batting_user_id] = 2
        self.game.drs_reviews[self.game.bowling_user_id] = 2

        bat_team_name = self.game.get_batting_team().get("name", "Batting side")
        self.game.toss_note = f"{bat_team_name} chose to bat first" if bat else f"{bat_team_name} will bat first (opponent chose to bowl)"

        sep = "──────────────────────"
        channel = _ch(interaction, self.game)
        allowed = _match_ids(self.game)
        choice_embed = discord.Embed(title="MATCH IS SET", color=discord.Color.from_rgb(30, 160, 80))
        choice_embed.description = (
            f"{sep}\n{winner.mention} {choice_text}\n\n"
            f"**Batting:**  {self.game.batting_user.mention}\n"
            f"**Bowling:**  {self.game.bowling_user.mention}\n{sep}"
        )
        try:
            await interaction.response.edit_message(embed=choice_embed, view=None)
        except Exception:
            pass  # cosmetic only

        await _run_safely(lambda: _send_opener_prompt(channel, self.game), allowed_ids=allowed, notify_channel=channel)


# ─────────────────────────────────────────────────────────────────────────────
# Opener selection
# ─────────────────────────────────────────────────────────────────────────────

class OpenerSelectView(_TimeoutMixin, ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game
        self._add_dropdown()

    def _add_dropdown(self):
        team    = self.game.get_batting_team()
        players = sorted(team.get("players", []), key=lambda p: p.get("bat", 0), reverse=True)
        options = [
            discord.SelectOption(
                label=_pname(p),
                description=f"BAT:{p.get('bat','?')} OVR:{p.get('ovr','?')}",
                value=_pname(p),
            )
            for p in players
        ]
        select          = ui.Select(placeholder="Select 2 openers…", min_values=2, max_values=2, options=options[:25])
        select.callback = self._callback
        self.add_item(select)

    async def _callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.game.batting_user_id:
            await interaction.response.send_message("Only the batting team selects openers!", ephemeral=True)
            return
        self.stop()
        names = interaction.data["values"]
        team  = self.game.get_batting_team()

        players_by_name = {_pname(p): p for p in team.get("players", [])}
        p1 = players_by_name.get(names[0])
        p2 = players_by_name.get(names[1])
        if not p1 or not p2:
            await interaction.response.send_message("Player not found!", ephemeral=True)
            return

        n1, n2 = _pname(p1), _pname(p2)
        channel = _ch(interaction, self.game)
        striker_view = StrikerDesignateView(self.game, p1, p2)
        striker_view._channel = channel
        await _advance(
            interaction, channel,
            content=f"**{n1}** & **{n2}** selected — who takes strike?",
            view=striker_view,
            allowed_ids=_match_ids(self.game),
        )


# ─────────────────────────────────────────────────────────────────────────────
# Strike designation
# ─────────────────────────────────────────────────────────────────────────────

class StrikerDesignateView(_TimeoutMixin, ui.View):
    def __init__(self, game: GameState, p1: dict, p2: dict):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game
        self.p1   = p1
        self.p2   = p2
        self._add_buttons()

    def _add_buttons(self):
        b1 = ui.Button(label=_pname(self.p1), style=discord.ButtonStyle.primary)
        b2 = ui.Button(label=_pname(self.p2), style=discord.ButtonStyle.secondary)
        b1.callback = self._make_cb(self.p1, self.p2)
        b2.callback = self._make_cb(self.p2, self.p1)
        self.add_item(b1)
        self.add_item(b2)

    def _make_cb(self, striker: dict, non_striker: dict):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.game.batting_user_id:
                await interaction.response.send_message("Only the batting team selects!", ephemeral=True)
                return
            self.stop()
            self.game.striker     = striker
            self.game.non_striker = non_striker
            sn = _pname(striker)
            nn = _pname(non_striker)
            # BUG FIX #8: initialise batsman_stats with fours/sixes so all
            # code that does .get("fours", 0) never hits a missing-key situation.
            self.game.batsman_stats[sn] = {"runs": 0, "balls": 0, "fours": 0, "sixes": 0}
            self.game.batsman_stats[nn] = {"runs": 0, "balls": 0, "fours": 0, "sixes": 0}
            self.game.phase = "select_bowler"

            channel = _ch(interaction, self.game)
            allowed = _match_ids(self.game)
            try:
                await interaction.response.edit_message(
                    content=f"**{sn}** on strike · **{nn}** at non-striker end",
                    view=None,
                )
            except Exception:
                pass  # cosmetic only

            async def _send_openers_info():
                f1, f2 = await asyncio.gather(
                    _bat_stats_file(self.game.batting_user_id, striker, "ON STRIKE", "bat_striker.jpg", self.game),
                    _bat_stats_file(self.game.batting_user_id, non_striker, "NON-STRIKER", "bat_nonstriker.jpg", self.game),
                )
                files = [f for f in (f1, f2) if f]
                await channel.send(
                    content=f"**{sn}** ({striker.get('ovr','?')}) and **{nn}** ({non_striker.get('ovr','?')}) are opening the batting",
                    files=files,
                )
                await _send_batsman_intro(channel, sn)
                await _send_batsman_intro(channel, nn, own_only=True)   # no second copy of a universal GIF
            await _run_safely(_send_openers_info, allowed_ids=allowed, notify_channel=channel)

            async def _send_bowler_select():
                xi_embed    = build_playing_xi_embed(self.game.get_bowling_team())
                bowler_view = BowlerSelectView(self.game)
                bowler_view._channel = channel
                await channel.send(
                    content=f"Select your bowler {self.game.bowling_user.mention}",
                    embed=xi_embed,
                    view=bowler_view,
                )
            await _run_safely(_send_bowler_select, allowed_ids=allowed, notify_channel=channel)
        return callback


# ─────────────────────────────────────────────────────────────────────────────
# Bowler selection (start of innings)
# ─────────────────────────────────────────────────────────────────────────────

class BowlerSelectView(_TimeoutMixin, ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game
        self._add_dropdown()

    def _add_dropdown(self):
        bowlers = self.game.get_available_bowlers()
        if not bowlers:
            team    = self.game.get_bowling_team()
            bowlers = [p for p in team.get("players", []) if p.get("bowling_type")]
        bowlers = sorted(bowlers, key=lambda p: p.get("bowl", 0), reverse=True)

        options = [
            discord.SelectOption(
                label=_pname(p),
                description=f"{p.get('bowling_type','?')} | BOWL:{p.get('bowl','?')} | {self.game.bowler_overs_str(_pname(p))} ov",
                value=_pname(p),
            )
            for p in bowlers[:25]
        ]
        if not options:
            options = [discord.SelectOption(label="No bowlers available", value="none")]

        select          = ui.Select(placeholder="Click to select bowler", options=options)
        select.callback = self._callback
        self.add_item(select)

    async def _callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.game.bowling_user_id:
            await interaction.response.send_message("Only the bowling team selects the bowler!", ephemeral=True)
            return
        name = interaction.data["values"][0]
        if name == "none":
            await interaction.response.send_message("No bowlers available!", ephemeral=True)
            return

        team   = self.game.get_bowling_team()
        bowler = next((p for p in team.get("players", []) if _pname(p) == name), None)
        if not bowler:
            await interaction.response.send_message("Bowler not found!", ephemeral=True)
            return

        self.stop()
        self.game.current_bowler = bowler
        bname = _pname(bowler)
        if bname not in self.game.bowler_stats:
            self.game.bowler_stats[bname] = {"balls": 0, "runs": 0, "wickets": 0}

        channel = _ch(interaction, self.game)
        allowed = _match_ids(self.game)
        try:
            await interaction.response.edit_message(content=f"**{bname}** will bowl.", view=None, embed=None)
        except Exception:
            pass  # cosmetic only

        async def _send_prompt():
            await _send_bowler_intro(channel, bname)
            bowl_file = await _bowl_stats_file(self.game.bowling_user_id, bowler, self.game)
            files = [bowl_file] if bowl_file else []
            await _send_bowling_prompt(
                channel, self.game,
                intro=f"{bname} ({bowler.get('ovr','?')}) comes into the attack",
                files=files,
            )
        await _run_safely(_send_prompt, allowed_ids=allowed, notify_channel=channel)


# ─────────────────────────────────────────────────────────────────────────────
# Fast bowling — two-stage
# ─────────────────────────────────────────────────────────────────────────────

_FAST_STAGE1_STYLES = {
    "Outswing": discord.ButtonStyle.primary,
    "Inswing":  discord.ButtonStyle.secondary,
    "Fast":     discord.ButtonStyle.danger,
    "Slow":     discord.ButtonStyle.success,
}

_FAST_STAGE2_STYLES = {
    "Bouncer": discord.ButtonStyle.danger,
    "Full":    discord.ButtonStyle.primary,
    "Good":    discord.ButtonStyle.success,
    "Yorker":  discord.ButtonStyle.secondary,
}

# Medium pacer — deliberately different colours from the fast bowler's set
_MEDIUM_STAGE1_STYLES = {
    "Outswing": discord.ButtonStyle.success,
    "Inswing":  discord.ButtonStyle.primary,
    "Cutter":   discord.ButtonStyle.danger,
    "Slower":   discord.ButtonStyle.success,
}
_MEDIUM_STAGE2_STYLES = {
    "Bouncer":     discord.ButtonStyle.primary,
    "Yorker":      discord.ButtonStyle.danger,
    "Good Length": discord.ButtonStyle.success,
    "Full":        discord.ButtonStyle.primary,
}


class FastBowlStage1View(_TimeoutMixin, ui.View):
    """Fast bowling — ONE message, two rows.

    Row 0 (swing/speed) is active first; row 1 (line/length) is greyed out.
    Once row 0 is picked, row 0 turns grey/disabled and row 1 becomes active.
    Picking row 1 triggers the actual delivery.
    """

    def __init__(self, game: GameState, is_free_hit: bool = False):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game          = game
        self.is_free_hit   = is_free_hit
        self.stage1_choice = ""
        self._stage1_btns: list[ui.Button] = []
        self._stage2_btns: list[ui.Button] = []
        self._stage2_keys: list[str] = []   # original (logic) names, same order as _stage2_btns

        # Fast bowler and Medium pacer share this view; only the buttons / colours differ.
        self.btype = (game.current_bowler or {}).get("bowling_type", "Fast")
        stage1_labels, stage2_labels = get_two_stage_buttons(self.btype)
        if self.btype == "Medium Pacer":
            self._s1_styles, self._s2_styles = _MEDIUM_STAGE1_STYLES, _MEDIUM_STAGE2_STYLES
        else:
            self._s1_styles, self._s2_styles = _FAST_STAGE1_STYLES, _FAST_STAGE2_STYLES

        for label in stage1_labels:
            style = self._s1_styles.get(label, discord.ButtonStyle.secondary)
            btn   = ui.Button(label=button_label(self.btype, label), style=style, row=0)
            btn.callback = self._make_stage1_callback(label)
            self._stage1_btns.append(btn)
            self.add_item(btn)

        for label in stage2_labels:
            # Locked + grey until step 1 is chosen
            btn = ui.Button(label=button_label(self.btype, label), style=discord.ButtonStyle.secondary, row=1, disabled=True)
            btn.callback = self._make_stage2_callback(label)
            self._stage2_btns.append(btn)
            self._stage2_keys.append(label)
            self.add_item(btn)

    def _make_stage1_callback(self, stage1_label: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.game.bowling_user_id:
                await interaction.response.send_message("Only the bowling team bowls!", ephemeral=True)
                return
            if self.stage1_choice:  # already picked — ignore double taps
                try:
                    await interaction.response.defer()
                except Exception:
                    pass
                return
            self.stage1_choice = stage1_label

            # Row 0 -> grey + disabled
            for b in self._stage1_btns:
                b.disabled = True
                b.style    = discord.ButtonStyle.secondary
            # Row 1 -> unlock with the normal colours
            # (a limited ball like Toe Crusher stays grey once used 2 times this over)
            for b, key in zip(self._stage2_btns, self._stage2_keys):
                if self.game.special_ball_left(key):
                    b.disabled = False
                    b.style    = self._s2_styles.get(key, discord.ButtonStyle.secondary)
                else:
                    b.disabled = True
                    b.style    = discord.ButtonStyle.secondary

            try:
                # view only — keeps the existing message text/embed as it is
                await interaction.response.edit_message(view=self)
            except Exception as e:
                if not str(e).startswith("autoplay"):   # bot clicking for a player: nothing on screen to edit
                    print(f"[fast bowl] stage1 edit failed ({type(e).__name__}: {e})")
        return callback

    def _make_stage2_callback(self, delivery_button: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.game.bowling_user_id:
                await interaction.response.send_message("Only the bowling team bowls!", ephemeral=True)
                return
            if not self.stage1_choice:
                await interaction.response.send_message("Pehle swing/speed choose karo.", ephemeral=True)
                return
            if not self.game.special_ball_left(delivery_button):
                await interaction.response.send_message(
                    f"Is over mein **{button_label(self.btype, delivery_button)}** ki limit poori ho gayi.",
                    ephemeral=True,
                )
                return
            self.stop()
            delivery_internal = DELIVERY_BUTTON_MAP.get(delivery_button, delivery_button)
            self.game.pending_delivery          = delivery_button
            self.game.pending_delivery_internal = delivery_internal
            self.game.phase = "bat_select"

            speed    = random.uniform(*get_delivery_speed(delivery_button, self.btype))
            combined = delivery_label(self.btype, self.stage1_choice, delivery_button)
            # Cached so a failed send can be retried (or _resume_prompt used)
            # with the exact same speed/label instead of losing it.
            self.game.pending_delivery_speed  = speed
            self.game.pending_stage1_choice   = self.stage1_choice

            channel = _ch(interaction, self.game)
            batting_view = BattingView(self.game, stage1_choice=self.stage1_choice, is_free_hit=self.is_free_hit)
            batting_view._channel = channel
            await _post_delivery_prompt(
                interaction, channel, self.game,
                content=_delivery_announcement(combined, speed, self.game.batting_user, free_hit=self.is_free_hit),
                view=batting_view,
                allowed_ids=_match_ids(self.game),
            )
        return callback


# ─────────────────────────────────────────────────────────────────────────────
# Spin bowling — single step
# ─────────────────────────────────────────────────────────────────────────────

_SPIN_STYLES = {
    "Offspin":  discord.ButtonStyle.primary,
    "Carrom":   discord.ButtonStyle.danger,
    "Arm Ball": discord.ButtonStyle.success,
    "Doosra":   discord.ButtonStyle.danger,
    "Topspin":  discord.ButtonStyle.success,
    "Legspin":  discord.ButtonStyle.primary,
    "Googly":   discord.ButtonStyle.danger,
    "Flipper":  discord.ButtonStyle.success,
    "Drifter":  discord.ButtonStyle.danger,
    "Slider":   discord.ButtonStyle.success,
}

# Orthodox spinner — own colour set
_ORTHODOX_STYLES = {
    "Arm Ball":    discord.ButtonStyle.primary,
    "Top Spinner": discord.ButtonStyle.danger,
    "Doosra":      discord.ButtonStyle.success,
    "Carrom":      discord.ButtonStyle.primary,
    "Slider":      discord.ButtonStyle.success,
}


class BowlingView(_TimeoutMixin, ui.View):
    """Single-step bowling view for Off Spin and Leg Spin."""

    def __init__(self, game: GameState, is_free_hit: bool = False):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game        = game
        self.is_free_hit = is_free_hit
        self._add_buttons()

    def _add_buttons(self):
        btype   = self.game.current_bowler.get("bowling_type", "Off Spin") if self.game.current_bowler else "Off Spin"
        buttons = get_spin_buttons(btype)
        styles  = _ORTHODOX_STYLES if btype == "Orthodox" else _SPIN_STYLES
        for i, label in enumerate(buttons):
            style = styles.get(label, discord.ButtonStyle.secondary)
            left  = self.game.special_ball_left(label)   # Mystery Turn: max 2 per over
            btn   = ui.Button(label=button_label(btype, label),
                              style=style if left else discord.ButtonStyle.secondary,
                              row=i // 3, disabled=not left)
            btn.callback = self._make_callback(label)
            self.add_item(btn)

    def _make_callback(self, delivery_button: str):
        async def callback(interaction: discord.Interaction):
            if interaction.user.id != self.game.bowling_user_id:
                await interaction.response.send_message("Only the bowling team bowls!", ephemeral=True)
                return
            if not self.game.special_ball_left(delivery_button):
                await interaction.response.send_message("Is over mein is ball ki limit poori ho gayi.", ephemeral=True)
                return
            self.stop()
            btype             = self.game.current_bowler.get("bowling_type", "Off Spin")
            delivery_internal = resolve_delivery(delivery_button, btype)
            self.game.pending_delivery          = delivery_button
            self.game.pending_delivery_internal = delivery_internal
            self.game.phase = "bat_select"

            speed = random.uniform(*get_delivery_speed(delivery_button, btype))
            self.game.pending_delivery_speed = speed
            self.game.pending_stage1_choice  = ""

            channel = _ch(interaction, self.game)
            batting_view = BattingView(self.game, is_free_hit=self.is_free_hit)
            batting_view._channel = channel
            await _post_delivery_prompt(
                interaction, channel, self.game,
                content=_delivery_announcement(button_label(btype, delivery_button), speed, self.game.batting_user, free_hit=self.is_free_hit),
                view=batting_view,
                allowed_ids=_match_ids(self.game),
            )
        return callback


# ─────────────────────────────────────────────────────────────────────────────
# Batting view
# ─────────────────────────────────────────────────────────────────────────────

class BattingView(_TimeoutMixin, ui.View):
    def __init__(self, game: GameState, *, stage1_choice: str = "", is_free_hit: bool = False):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game          = game
        self.stage1_choice = stage1_choice
        self.is_free_hit   = is_free_hit

        delivery_btn = game.pending_delivery or ""
        if stage1_choice:
            guide_list = FAST_SHOT_GUIDE.get((stage1_choice, delivery_btn), [])
        else:
            guide_list = SPIN_SHOT_GUIDE.get(delivery_btn, [])

        self.recommended        = guide_list
        self.guide_entry_exists = bool(guide_list)  # False when delivery not in guide

        self._add_buttons()

    # One click = one shot (no direction / intent steps). Two rows of 4 buttons:
    #     Flick   Hit    Cut     Pull
    #     Cover   Sweep  Defend  Leave
    # (labels via data.bat_label; internal keys stay Drive / Loft)
    # Every shot can give runs, fours and sixes (SHOT_PROFILE in logic.py). The 2-3 "perfect" shots
    # for the ball (data.FAST_SHOT_GUIDE / SPIN_SHOT_GUIDE) are never shown to the player.
    _SHOT_ROWS = (("Flick", "Loft", "Cut", "Pull"), ("Drive", "Sweep", "Defend", "Leave"))
    _SHOT_STYLE = {
        "Drive":  discord.ButtonStyle.success,   "Loft": discord.ButtonStyle.danger,
        "Defend": discord.ButtonStyle.secondary, "Flick": discord.ButtonStyle.primary,
        "Sweep":  discord.ButtonStyle.primary,   "Cut":  discord.ButtonStyle.success,
        "Pull":   discord.ButtonStyle.danger,    "Leave": discord.ButtonStyle.secondary,
    }

    # ── Direction + Intent (the old-style batting, now the default) ───────────────────────
    #     Cover    Straight   Mid-wicket   Behind      <- where   (data.BAT_DIRECTIONS)
    #     Drive    Loft       Block        Flick       <- how     (data.BAT_INTENTS: Hit/Loft/Block/Push)
    # Pick both (any order; Block plays at once). The ball decides the real stroke
    # (data.intent_to_shot): short through the off side = Cut, full = Drive, short to leg = Pull ...
    is_direction_intent = False

    def _add_direction_intent(self):
        self.is_direction_intent = True
        self.sel_dir: str | None = None
        self.sel_intent: str | None = None
        self._dir_btns: dict[str, ui.Button] = {}
        self._int_btns: dict[str, ui.Button] = {}
        for d in BAT_DIRECTIONS:
            b = ui.Button(label=dir_label(d), style=discord.ButtonStyle.secondary, row=0,
                          custom_id=f"batdir_{d.replace(' ', '_')}")
            b.callback = self._pick_dir(d)
            self._dir_btns[d] = b
            self.add_item(b)
        styles = {"Hit": discord.ButtonStyle.success, "Loft": discord.ButtonStyle.danger,
                  "Block": discord.ButtonStyle.secondary, "Push": discord.ButtonStyle.primary}
        for it in BAT_INTENTS:
            b = ui.Button(label=BAT_INTENT_LABEL[it], style=styles[it], row=1, custom_id=f"batint_{it}")
            b.callback = self._pick_intent(it)
            self._int_btns[it] = b
            self.add_item(b)

    def perfect(self, direction: str, intent: str, shot: str | None = None) -> bool:
        """Perfect shot for this ball: the right DIRECTION (data.DIRECTION_GUIDE), else the old guide."""
        if REAL_SHOTS:
            import real_shots as _RS
            _bt = (self.game.current_bowler or {}).get("bowling_type", "Fast")
            _b = _RS.ball_of(_bt, self.stage1_choice or "", self.game.pending_delivery or "")
            return _RS.is_ideal(_b, direction, intent)
        key = direction_guide_key(self.stage1_choice, self.game.pending_delivery or "")
        res = is_perfect_direction(key, direction, intent)
        if res is None:
            res = is_perfect_combo(direction, intent, shot or self._shot_for(direction, intent), self.recommended)
        return bool(res)

    def _shot_for(self, direction: str, intent: str) -> str:
        return intent_to_shot(direction, intent, self.game.pending_delivery or "",
                              self.game.pending_delivery_internal or "")

    async def play_combo(self, interaction, direction: str, intent: str):
        shot = self._shot_for(direction, intent)
        await self.resolve(interaction, shot, intent=intent, direction=direction)

    async def _show_pick(self, interaction):
        for d, b in self._dir_btns.items():
            b.style = discord.ButtonStyle.success if d == self.sel_dir else discord.ButtonStyle.secondary
        try:
            await interaction.response.edit_message(view=self)
        except Exception:
            try:
                await interaction.response.defer()
            except Exception:
                pass

    def _pick_dir(self, direction: str):
        async def callback(interaction: discord.Interaction):
            if not await self._ok(interaction):
                return
            self.sel_dir = direction
            if self.sel_intent:
                await self.play_combo(interaction, direction, self.sel_intent)
            else:
                await self._show_pick(interaction)
        return callback

    def _pick_intent(self, intent: str):
        async def callback(interaction: discord.Interaction):
            if not await self._ok(interaction):
                return
            if intent == "Block":
                await self.play_combo(interaction, self.sel_dir or "Straight", "Block")
                return
            if self.sel_dir:
                await self.play_combo(interaction, self.sel_dir, intent)
                return
            self.sel_intent = intent
            try:
                await interaction.response.send_message(
                    f"**{BAT_INTENT_LABEL[intent]}** picked. Now pick where: Cover, Straight, Mid-wicket or Behind.",
                    ephemeral=True, delete_after=6)
            except Exception:
                pass
        return callback

    def _add_buttons(self):
        if BAT_STYLE == "direction_intent":
            self._add_direction_intent()
            return
        for row, shots in enumerate(self._SHOT_ROWS):
            for shot in shots:
                b = ui.Button(label=bat_label(shot), style=self._SHOT_STYLE[shot], row=row, custom_id=f"bat_{shot}")
                b.callback = self._make_shot(shot)
                self.add_item(b)

    async def _ok(self, interaction) -> bool:
        if interaction.user.id != self.game.batting_user_id:
            await interaction.response.send_message("Only the batting team plays shots!", ephemeral=True)
            return False
        return True

    def _make_shot(self, shot: str):
        async def callback(interaction: discord.Interaction):
            if not await self._ok(interaction):
                return
            await self.resolve(interaction, shot)
        return callback

    async def resolve(self, interaction, shot: str, intent: str | None = None, direction: str | None = None):
        """Play the ball with this shot button, then the normal ball processing."""
        if getattr(self, "_resolved", False) or self.is_finished():
            try:
                await interaction.response.defer()
            except Exception:
                pass
            return
        self._resolved = True
        self.stop()
        if intent:
            perfect = self.perfect(direction, intent, shot)
            # no wrong-shot penalty here: a wrong direction is an "off-target" ball instead
            # (logic.OFF_TARGET_MULT: mostly dots and 1-2-3, rarely a wicket)
            guide_flag = False
        else:
            perfect = shot in self.recommended
            guide_flag = self.guide_entry_exists
        await _process_delivery(
            interaction, self.game, shot,
            stage1_choice=self.stage1_choice,
            is_recommended_shot=perfect,
            guide_entry_exists=guide_flag,
            is_free_hit=self.is_free_hit,
            intent=intent,
            direction=direction,
            off_target=bool(intent) and not perfect,
        )


# ─────────────────────────────────────────────────────────────────────────────
# DRS
# ─────────────────────────────────────────────────────────────────────────────

DRS_GIF = True   # DRS replay GIF on every review (False = text frames only)


class DRSView(ui.View):
    """
    DRS prompt.  Commentary has already been sent before this view appears.
    Handles challenge / accept / timeout.
    """

    def __init__(
        self, game: GameState, channel,
        delivery_internal: str = "", shot_internal: str = "",
        commentary: str = "",
        pre_wicket_pship_runs: int = 0,
        pre_wicket_pship_balls: int = 0,
        pre_wicket_balls_since: int = 999,
        pre_wicket_striker=None,
        held_gifs: list[str] | None = None,
    ):
        super().__init__(timeout=10)
        self._held_gifs            = list(held_gifs or [])
        self._striker              = pre_wicket_striker
        self.game                  = game
        self.channel               = channel
        self.delivery_internal     = delivery_internal
        self.shot_internal         = shot_internal
        self._decided              = False
        self.message               = None
        text_upper                 = commentary.upper()
        self.is_lbw                = "LBW" in text_upper or "PLUMB" in text_upper or "IN FRONT" in text_upper
        self.kind                  = _dismissal_type(commentary)   # LBW / Caught / Bowled / Stumped
        self._out_emoji            = LBW_EMOJI if self.is_lbw else TIMELINE_EMOJIS.get("W", "")
        self._pship_runs           = pre_wicket_pship_runs
        self._pship_balls          = pre_wicket_pship_balls
        self._balls_since          = pre_wicket_balls_since

    async def _flush_held_gifs(self):
        """Send the wicket GIFs that were held back. Called ONLY once the OUT
        decision is final (upheld / accepted / timed out) — never on NOT OUT."""
        gifs, self._held_gifs = self._held_gifs, []
        for url in gifs:
            try:
                await _send_gif_item(self.channel, url)
            except Exception:
                pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if active_games.get(interaction.channel_id) is not self.game:
            try:
                await interaction.response.send_message(
                    "This match has been cancelled.", ephemeral=True
                )
            except discord.InteractionResponded:
                pass
            return False
        return True

    @ui.button(label="Review", style=discord.ButtonStyle.danger)
    async def challenge(self, interaction: discord.Interaction, button: ui.Button):
        if interaction.user.id != self.game.batting_user_id:
            await interaction.response.send_message("Only the batting team can challenge!", ephemeral=True)
            return
        if self._decided:
            await interaction.response.send_message("Decision has already been made.", ephemeral=True)
            return
        self._decided = True
        self.stop()

        uid = self.game.batting_user_id
        reviews_before = self.game.drs_reviews.get(uid, 0)
        # BUG FIX (cricket rule): a successful review does NOT cost you a
        # review in real DRS — only an unsuccessful one does. The review is
        # only actually deducted below once we know whether it was upheld or
        # overturned; this provisional number is just for the "pending"
        # message so the player sees what it would drop to if unsuccessful.
        provisional_remaining = max(0, reviews_before - 1)

        # Decide first (the animation only SHOWS the result).
        overturn_chance = _drs_overturn_chance(self.delivery_internal, self.shot_internal)
        if self.kind == "Bowled":
            # a bowled review can only be saved by a no ball, which is rare
            overturn_chance *= _drs.DRS_BOWLED_NOBALL_FACTOR
        overturned = random.random() < overturn_chance
        umpires_call = (not overturned and self.kind == "LBW"
                        and random.random() < _drs.DRS_UMPIRES_CALL_SHARE)
        result = "notout" if overturned else ("ucall" if umpires_call else "out")
        # Real DRS: a successful review (or umpire's call) keeps the review.
        reviews_after = reviews_before if (overturned or umpires_call) else provisional_remaining
        frames = _drs.drs_frames(self.kind, result, reviews_after)

        # Frame 1 replaces the prompt (buttons removed). Cosmetic: the decision never depends on it.
        try:
            await interaction.response.edit_message(content=frames[0], view=None)
        except Exception:
            pass
        # DRS replay GIF (ball tracking / UltraEdge / front foot / back foot) for this decision
        _drs_gif_sent = False
        if DRS_GIF:
            try:
                from drs_gif import drs_file
                _f = await drs_file(self.kind, result)
                if _f is not None:
                    await self.channel.send(file=_f)
                    _drs_gif_sent = True
            except Exception as _e:
                print(f"[drs_gif] skipped ({type(_e).__name__}: {_e})")

        try:
            final_shown = False
            for _f in frames[1:]:
                await asyncio.sleep(_drs.DRS_FRAME_DELAY)
                try:
                    await interaction.edit_original_response(content=_f)
                    final_shown = _f is frames[-1]
                except Exception:
                    final_shown = False
            if not final_shown:
                try:
                    await self.channel.send(content=frames[-1])
                except Exception:
                    pass

            if overturned:
                # Review succeeded — real DRS does not cost a review in this
                # case, so drs_reviews is left untouched (still at
                # reviews_before).
                # Undo the wicket
                inn = self.game.innings - 1
                self.game.wickets[inn] = max(0, self.game.wickets[inn] - 1)
                if self.game.dismissed:
                    self.game.dismissed.pop()
                scorecard.undo_wicket(self.game, _pname(self._striker) if self._striker is not None else "")
                match_show.undo_wicket(self.game, no_ball=self.kind == "Bowled")
                _moments.undo_wicket(self.game)   # a not-out ball breaks any hat-trick run
                bowler_key = _pname(self.game.current_bowler) if self.game.current_bowler else None
                if bowler_key and bowler_key in self.game.bowler_stats:
                    _bs = self.game.bowler_stats[bowler_key]
                    for _k in ("wickets", "w"):
                        if _k in _bs:
                            _bs[_k] = max(0, _bs[_k] - 1)

                # add_wicket() cleared the striker — put the batter back at the crease
                if self._striker is not None:
                    self.game.striker = self._striker
                self.game.last_ball_was_wicket = False

                # Restore partnership state wiped by add_wicket()
                self.game.partnership_runs   = self._pship_runs
                self.game.partnership_balls  = self._pship_balls
                self.game.balls_since_wicket = self._balls_since

                # BUG FIX #9: also restore game.striker — add_wicket() appended the
                # name to dismissed[] but the caller (_process_delivery) didn't wipe
                # game.striker yet.  _handle_wicket_fall() does it, but we never
                # called that on NOT-OUT.  game.striker is still set at this point
                # so we just leave it (the batsman is back at the crease).
                # What we MUST do is remove the name from dismissed[] — already done above.

                if self.kind == "Bowled":
                    # Bowled + no ball found: the ball was NOT legal. Undo the legal ball
                    # (the batter still faced it), add the no-ball run, give a free hit.
                    g = self.game
                    g.legal_balls[inn] = max(0, g.legal_balls[inn] - 1)
                    g.current_over_balls = max(0, g.current_over_balls - 1)
                    if bowler_key:
                        _bs = g.bowler_stats.get(bowler_key, {})
                        for _k in ("b", "balls"):
                            if _k in _bs:
                                _bs[_k] = max(0, _bs[_k] - 1)
                        if bowler_key in g.bowler_ball_count:
                            g.bowler_ball_count[bowler_key] = max(0, g.bowler_ball_count[bowler_key] - 1)
                    g.add_extra_runs(1, charge_bowler=True)
                    g.pending_free_hit = True
                    g.timeline.append(_timeline_emoji("NB"))
                    scorecard.note_dot(g, g.current_bowler, -1)    # it was a no-ball, not a dot
                else:
                    self.game.timeline.append(NOT_OUT_EMOJI)
                # (the decision itself is already on screen: last animation frame)

                _notout_gif = None if _drs_gif_sent else get_umpire_gif("notout")   # the DRS GIF already shows NOT OUT
                if _notout_gif:
                    await self.channel.send(_notout_gif)

                # BUG FIX #10: after NOT OUT, check if the over ended on that ball.
                # If current_over_balls >= 6 the over has finished — rotate & pick
                # new bowler.  If not, just send the bowling prompt.
                if self.game.current_over_balls >= 6:
                    self.game.rotate_strike()
                    self.game.timeline.append("|")
                    self.game.end_over()
                    await _send_next_bowler_prompt(self.channel, self.game)
                else:
                    await _send_bowling_prompt(self.channel, self.game)

            else:
                # OUT upheld — unsuccessful review, so it actually costs
                # them a review now.
                # (umpire's call keeps the review — reviews_after already says so)
                self.game.drs_reviews[uid] = reviews_after
                self.game.timeline.append(_timeline_emoji("W"))
                await self._flush_held_gifs()
                await _handle_wicket_fall(self.channel, self.game)
        except Exception as e:
            print(f"[match recovery] DRS challenge failed: {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()
            try:
                await self.channel.send(
                    content="A small hiccup with that review — your match is safe. Tap to continue.",
                    view=_ContinueView(lambda: _resume_prompt(self.channel, self.game), _match_ids(self.game)),
                )
            except discord.HTTPException:
                pass

    @ui.button(label="Walk off", style=discord.ButtonStyle.secondary)
    async def accept(self, interaction: discord.Interaction, button: ui.Button):
        if interaction.user.id != self.game.batting_user_id:
            await interaction.response.send_message("Only the batting team can respond!", ephemeral=True)
            return
        if self._decided:
            await interaction.response.send_message("Decision has already been made.", ephemeral=True)
            return
        self._decided = True
        self.stop()

        self.game.timeline.append(_timeline_emoji("W"))
        try:
            await interaction.response.edit_message(
                content="```\nDecision accepted. The batter walks off.\n```",
                view=None,
            )
        except Exception:
            pass  # cosmetic only
        await self._flush_held_gifs()
        await _safe_next(self.channel, self.game, lambda: _handle_wicket_fall(self.channel, self.game))

    async def on_timeout(self):
        if self._decided:
            return
        self._decided = True
        self.game.timeline.append(_timeline_emoji("W"))
        if self.message:
            try:
                await self.message.edit(
                    content="```\nReview time over. OUT stands.\nThe batter walks off.\n```",
                    view=None,
                )
            except Exception:
                pass
        await self._flush_held_gifs()
        await _safe_next(self.channel, self.game, lambda: _handle_wicket_fall(self.channel, self.game))


# ─────────────────────────────────────────────────────────────────────────────
# Next batsman
# ─────────────────────────────────────────────────────────────────────────────

async def _close_swap_views(swaps) -> None:
    """Grey out / close Impact Player lists whose origin prompt is over."""
    for sv in swaps:
        if sv.is_finished():
            continue            # already used (or timed out) - leave its message alone
        sv.stop()
        inter = getattr(sv, "_interaction", None)
        if inter is not None:
            try:
                await inter.edit_original_response(
                    content="⛔ Impact Player list closed — the selection was already made.",
                    view=None,
                )
            except Exception:
                pass


class _ImpactButtonMixin:
    """Adds an optional Impact Player button next to a next-bowler / next-
    batsman prompt. One tap opens an ephemeral ImpactPlayerSwapView; the
    button goes grey and disabled the moment that team's one sub is used."""

    def stop(self):
        """When the normal bowler / batter list is answered (or replaced), the
        Impact Player list that was opened from it is closed and greyed out, so
        it can never pick a bowler / batter afterwards."""
        super().stop()
        swaps = list(self.__dict__.get("_swap_views", []))
        if swaps:
            try:
                asyncio.get_running_loop().create_task(_close_swap_views(swaps))
            except RuntimeError:
                pass

    def _add_impact_button(self, uid: int, kind: str):
        game = self.game
        used = game.impact_used.get(uid, False)
        if not used and not game.impact_subs_pool.get(uid):
            return  # team never nominated any subs — keep the UI clean
        btn = ui.Button(
            label="Impact Player used" if used else "🔁 Impact Player",
            style=discord.ButtonStyle.secondary if used else discord.ButtonStyle.primary,
            disabled=used,
            row=1,
        )

        async def callback(interaction: discord.Interaction):
            if interaction.user.id != uid:
                await interaction.response.send_message(
                    "Only that team's captain can make this substitution!", ephemeral=True
                )
                return
            if not game.impact_available(uid):
                await interaction.response.send_message(
                    "Your Impact Player sub has already been used this match.", ephemeral=True
                )
                return
            if self.is_finished():
                await interaction.response.send_message(
                    "This selection is already done — Impact Player is closed for it.", ephemeral=True
                )
                return
            swap_view = ImpactPlayerSwapView(game, uid, origin_view=self, origin_kind=kind)
            swap_view._interaction = interaction
            self.__dict__.setdefault("_swap_views", []).append(swap_view)
            await interaction.response.send_message(
                content="🔁 **Impact Player** — choose your substitute.",
                view=swap_view,
                ephemeral=True,
            )

        btn.callback = callback
        self.add_item(btn)


class ImpactPlayerSwapView(ui.View):
    """Ephemeral 2-step flow: pick the bench sub coming IN, then the XI
    player going OUT. Only the captain who opened it can use it. Confirming
    uses up that team's one Impact Player swap for the whole match."""

    def __init__(self, game: GameState, uid: int, origin_view, origin_kind: str):
        super().__init__(timeout=120)
        self.game = game
        self.uid = uid
        self.origin_view = origin_view
        self.origin_kind = origin_kind  # "bowler" or "batsman"
        self.incoming: dict | None = None
        self._add_incoming_select()

    def _add_incoming_select(self):
        pool = self.game.impact_subs_pool.get(self.uid, [])
        options = [
            discord.SelectOption(
                label=_pname(p),
                description=f"{p.get('role', '?')} | OVR:{p.get('ovr', '?')}",
                value=_pname(p),
            )
            for p in pool[:25]
        ]
        if not options:
            options = [discord.SelectOption(label="No subs available", value="none")]
        select = ui.Select(placeholder="Choose your Impact Player substitute", options=options)
        select.callback = self._incoming_callback
        self.add_item(select)

    async def _origin_closed(self, interaction: discord.Interaction) -> bool:
        """True (and the user is told) if the normal list this was opened from is already answered."""
        if self.origin_view is not None and self.origin_view.is_finished():
            self.stop()
            try:
                await interaction.response.edit_message(
                    content="⛔ Impact Player list closed — the selection was already made.", view=None
                )
            except Exception:
                pass
            return True
        return False

    async def _incoming_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.uid:
            await interaction.response.send_message("This isn't your substitution.", ephemeral=True)
            return
        if await self._origin_closed(interaction):
            return
        name = interaction.data["values"][0]
        if name == "none":
            await interaction.response.send_message("You have no subs left to bring on.", ephemeral=True)
            return
        pool = self.game.impact_subs_pool.get(self.uid, [])
        incoming = next((p for p in pool if _pname(p) == name), None)
        if incoming is None:
            await interaction.response.send_message("That sub is no longer available.", ephemeral=True)
            return
        self.incoming = incoming
        self.clear_items()
        self._add_outgoing_select()
        await interaction.response.edit_message(
            content=f"🔁 Bringing on **{name}** — who comes off?",
            view=self,
        )

    def _add_outgoing_select(self):
        team = self.game.teams.get(self.uid, {})
        players = self.game._team_players(team)
        on_field = {
            _pname(self.game.striker),
            _pname(self.game.non_striker),
            _pname(self.game.current_bowler),
        }
        options = [
            discord.SelectOption(
                label=_pname(p),
                description=f"{p.get('role', '?')} | OVR:{p.get('ovr', '?')}",
                value=_pname(p),
            )
            for p in players
            if _pname(p) and _pname(p) not in on_field
        ][:25]
        if not options:
            options = [discord.SelectOption(label="No eligible player to replace", value="none")]
        select = ui.Select(placeholder="Choose who comes off", options=options)
        select.callback = self._outgoing_callback
        self.add_item(select)

    async def _outgoing_callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.uid:
            await interaction.response.send_message("This isn't your substitution.", ephemeral=True)
            return
        if await self._origin_closed(interaction):
            return
        outgoing_name = interaction.data["values"][0]
        if outgoing_name == "none":
            await interaction.response.send_message(
                "No one on your team can be replaced right now.", ephemeral=True
            )
            return
        ok = self.game.apply_impact_sub(self.uid, self.incoming, outgoing_name)
        if not ok:
            await interaction.response.send_message("That player couldn't be found — try again.", ephemeral=True)
            return
        self.stop()
        incoming_name = _pname(self.incoming)
        await interaction.response.edit_message(
            content=f"✅ **{incoming_name}** is on in place of **{outgoing_name}**.",
            view=None,
        )

        channel = _ch(interaction, self.game)
        team_name = self.game.teams.get(self.uid, {}).get("name", "Team")
        await channel.send(
            f"🔁 **Impact Player!** {team_name} bring on **{incoming_name}** "
            f"in place of **{outgoing_name}**."
        )

        # The original prompt's dropdown was built before this swap, so it
        # won't offer the new player — retire it and send a fresh one.
        old_view = self.origin_view
        old_msg  = getattr(old_view, "_message", None)
        if old_view is not None:
            old_view.stop()
        if old_msg is not None:
            try:
                await old_msg.edit(view=None)
            except Exception:
                pass

        if self.origin_kind == "bowler":
            await _send_next_bowler_prompt(channel, self.game)
        else:
            await _send_next_batsman_prompt(channel, self.game)


class NextBatsmanView(_ImpactButtonMixin, _TimeoutMixin, ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game
        self._add_dropdown()
        self._add_impact_button(game.batting_user_id, "batsman")

    def _add_dropdown(self):
        available = sorted(self.game.get_available_batsmen(), key=lambda p: p.get("bat", 0), reverse=True)
        options   = [
            discord.SelectOption(
                label=_pname(p),
                description=f"BAT:{p.get('bat','?')} OVR:{p.get('ovr','?')}",
                value=_pname(p),
            )
            for p in available[:25]
        ]
        if not options:
            options = [discord.SelectOption(label="No batsmen available", value="none")]

        select          = ui.Select(placeholder="Click to select batter", options=options)
        select.callback = self._callback
        self.add_item(select)

    async def _callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.game.batting_user_id:
            await interaction.response.send_message("Only the batting team selects!", ephemeral=True)
            return
        name = interaction.data["values"][0]
        if name == "none":
            await interaction.response.send_message("No batsmen left!", ephemeral=True)
            return

        team   = self.game.get_batting_team()
        player = next((p for p in team.get("players", []) if _pname(p) == name), None)
        if not player:
            await interaction.response.send_message("Player not found!", ephemeral=True)
            return

        self.stop()
        self.game.striker             = player
        self.game.batsman_stats[name] = {"runs": 0, "balls": 0, "fours": 0, "sixes": 0}
        channel = _ch(interaction, self.game)

        try:
            await interaction.response.edit_message(
                content=f"**{name}** selected.", view=None, embed=None
            )
        except Exception:
            pass  # cosmetic only

        async def _work():
            bat_file = await _bat_stats_file(self.game.batting_user_id, player, "NEW BATTER", game=self.game)
            files = [bat_file] if bat_file else []
            await channel.send(
                content=f"**{name}** ({player.get('ovr','?')}) comes to the crease",
                files=files,
            )
            await _send_batsman_intro(channel, name)

            # BUG FIX #11: if the wicket fell on ball 6 of the over, the over had
            # already ended when this view was shown.  We must rotate strike (new
            # batsman goes to non-striker end; existing non-striker faces) and then
            # prompt for a new bowler — NOT send a bowling prompt for the same over.
            if self.game.current_over_balls >= 6:
                self.game.rotate_strike()
                self.game.timeline.append("|")
                self.game.end_over()
                await _send_next_bowler_prompt(channel, self.game)
            else:
                await _send_bowling_prompt(channel, self.game)

        await _safe_next(channel, self.game, _work)


# ─────────────────────────────────────────────────────────────────────────────
# Next bowler
# ─────────────────────────────────────────────────────────────────────────────

class NextBowlerView(_ImpactButtonMixin, _TimeoutMixin, ui.View):
    def __init__(self, game: GameState):
        super().__init__(timeout=VIEW_TIMEOUT)
        self.game = game
        self._add_dropdown()
        self._add_impact_button(game.bowling_user_id, "bowler")

    def _add_dropdown(self):
        available = self.game.get_available_bowlers()
        if not available:
            team      = self.game.get_bowling_team()
            available = [p for p in team.get("players", []) if p.get("bowling_type")]
        available = sorted(available, key=lambda p: p.get("bowl", 0), reverse=True)

        options = [
            discord.SelectOption(
                label=_pname(p),
                description=f"{p.get('bowling_type','?')} | BOWL:{p.get('bowl','?')} | {self.game.bowler_overs_str(_pname(p))} ov",
                value=_pname(p),
            )
            for p in available[:25]
        ]
        if not options:
            options = [discord.SelectOption(label="No bowlers available", value="none")]

        select          = ui.Select(placeholder="Click to select bowler", options=options)
        select.callback = self._callback
        self.add_item(select)

    async def _callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.game.bowling_user_id:
            await interaction.response.send_message("Only the bowling team selects!", ephemeral=True)
            return
        name = interaction.data["values"][0]
        if name == "none":
            await interaction.response.send_message("No bowlers available!", ephemeral=True)
            return

        team   = self.game.get_bowling_team()
        bowler = next((p for p in team.get("players", []) if _pname(p) == name), None)
        if not bowler:
            await interaction.response.send_message("Bowler not found!", ephemeral=True)
            return

        # BUG FIX #12: validate the bowler hasn't exceeded their over quota.
        # get_available_bowlers() already filters this but an admin / edge-case
        # could still produce a stale dropdown.  Re-check here and reject.
        bname     = _pname(bowler)
        max_balls = self.game.max_bowler_balls()
        balls_so_far = self.game.bowler_ball_count.get(bname, 0)
        if balls_so_far >= max_balls:
            await interaction.response.send_message(
                f"**{bname}** has already bowled their maximum of "
                f"{max_balls // 6} overs. Choose someone else.",
                ephemeral=True,
            )
            return

        self.stop()
        self.game.current_bowler = bowler
        if bname not in self.game.bowler_stats:
            self.game.bowler_stats[bname] = {"balls": 0, "runs": 0, "wickets": 0}
        channel = _ch(interaction, self.game)

        try:
            await interaction.response.edit_message(
                content=f"**{bname}** starts a new over.", view=None, embed=None
            )
        except Exception:
            pass  # cosmetic only

        async def _work():
            await _send_bowler_intro(channel, bname)
            bowl_file = await _bowl_stats_file(self.game.bowling_user_id, bowler, self.game)
            files = [bowl_file] if bowl_file else []
            await _send_bowling_prompt(
                channel, self.game,
                intro=f"{bname} ({bowler.get('ovr','?')}) starts a new over",
                files=files,
            )

        await _safe_next(channel, self.game, _work)
