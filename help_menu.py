"""Text help menu for `rchelp` and `/help` (replaces the old help image).

    Navigation: a topic dropdown AND buttons (Previous / All Commands / Next).

    rchelp  ->  first page lists EVERY command, grouped by topic.
                A "Select a help topic" menu under it opens one topic
                (Rewards, Squad, Economy, Packs, Match, Ranked ...) with a short
                explanation of each command.

Look is the same as `rccd`: a bold name, the command in monospace, and the
explanation as a quote line under it. No emojis.

To change the help text, edit TOPICS below (nothing else needs to change).
The Packs page is built live from squad_logic.PACKS, so prices / OVR ranges /
packs switched off with `admin pack off` are always correct.
"""
from __future__ import annotations

from coinfmt import short_coins as _sc
import discord
from discord import ui

from security import OwnedView

MENU_TIMEOUT = 180.0
OVERVIEW_KEY = "all"

# Each topic: key -> (menu label, menu description, [(name, command, explanation[, overview text])])
# The optional 4th item is what the first page shows for that row (default: first word of command).
TOPICS: dict[str, tuple[str, str, list[tuple]]] = {
    "start": ("Start", "Create your team and first players", [
        ("Debut", "rcdebut", "Create your team. Do this first."),
        ("Starter Pack", "rcstarterpack", "Opens with rcdebut: 11 players + a random 80-85 OVR walkout card."),
        ("Coins", "rcbal [@user]", "See your coins, vouchers and RCP, or another player's."),
        ("Profile", "rcprofile [@user]", "Your team profile (or another player's): OVR, captain, streak and recent form."),
        ("Achievements", "rcachievements [@user]", "Every achievement with its level (Bronze to Legendary) and your progress.", "rcachievements"),
        ("Showcase", "rcshowcase", "Pick 3 unlocked achievements to show on your profile."),
        ("Team Name", "rcteamname <name>", "Change your team name.", "rcteamname"),
    ]),
    "rewards": ("Rewards", "Daily, weekly, monthly and claim", [
        ("Daily", "rcdaily", "Daily coins and a random player (75-99 OVR, high OVR is rare). Every 7th day gives a streak bonus."),
        ("Weekly", "rcweekly", "Premium only. Weekly coins and a random player (83-99 OVR)."),
        ("Monthly", "rcmonthly", "Monthly coins and a random player (88-99 OVR)."),
        ("Redeem Code", "rcredeem <code>", "Got a code from an event or announcement? Type it here to get its rewards. Each code works once per player."),
        ("Claim", "rcclaim", "A free random player every hour."),
        ("Cooldowns", "rccd", "Shows when daily, weekly, monthly and claim are ready again."),
        ("Quests", "rcquest", "Your daily quests and progress. Finishing a quest gives a voucher."),
    ]),
    "squad": ("Squad", "Your players, XI, captain and subs", [
        ("Squad", "rcsquad [@user]", "Show your squad (up to 500 cards, Premium 700). Copies of a card are listed one by one.", "rcsquad"),
        ("Player Card", "rcshow <player>", "Show any player's card and stats.", "rcshow"),
        ("Your Card Stats", "rcview <player>", "A card you own, with your own career batting and bowling stats.", "rcview"),
        ("Playstyle Info", "rcview <playstyle>", "What a playstyle does and its Silver / Gold / Golden Pink badges (e.g. rcview Centurion).", "rcview"),
        ("Premium XI Background", "rcxibg on / off", "Premium: gold stadium background on your rcovr team image.", "rcxibg"),
        ("My Player", "rcmyp / rcmyp create <name> / rcmyp upgrade / rcmyp photo", "Premium: your OWN card (only you have it). Level 60 → 95 OVR with Energy Drinks (rcdaily +1, rcweekly +20).", "rcmyp"),
        ("All-Time Stats", "rcdata <player>", "Premium only. That card's stats across every owner.", "rcdata"),
        ("Playing XI", "rcxi", "Your playing XI in batting order. Use rcxi @user to see another player's XI."),
        ("XI Image", "rcovr [@user]", "Your playing XI as an image with the team OVR, or another player's."),
        ("Auto XI", "rcautoxi", "Pick your best XI automatically."),
        ("Swap", "rcswap 3 14", "Swap players. 1-11 = XI spot, 12+ = number in rcsquad (s5 = squad number 5). Names work too: rcswap 3 Virat Kohli or rcswap Player A | Player B.", "rcswap"),
        ("Impact Subs", "rcsubs", "View your Impact Player subs (max 4). Use rcsubs add <player>, rcsubs remove <player> or rcsubs clear."),
        ("Captain", "rccaptain <player>", "Set your captain. The player must be in your XI.", "rccaptain"),
    ]),
    "game3d": ("Rush Cricket 3D", "The phone game with your own XI", [
        ("Link the Game", "rclink", "Get a 6 digit code in a private message. Type it in the game under My team and your playing XI comes into the game."),
        ("Unlink", "rcunlink", "Unlink the game on all your phones."),
        ("Challenge", "rcchallenge @user 5", "Challenge a player to a match in the phone game: 2, 5 or 10 overs. It waits in their mailbox for 24 hours.", "rcchallenge"),
        ("Mailbox", "rcmail", "All challenges for you from the last 24 hours, with buttons to accept or decline. The same mailbox is in the game."),
        ("Challenge Messages", "rcgamedm on / off", "Private messages when somebody challenges you in the game. Winning or losing there does not change your coins, stars or cards."),
    ]),
    "economy": ("Economy", "Buy, sell, trade and leaderboard", [
        ("Coins", "rcbal [@user]", "See your coins, vouchers and RCP, or another player's."),
        ("Premium Store", "rcprem", "Prices of the RCP packs and the Signature card. To buy, open a ticket in the Rush Cricket server."),
        ("RCP Store", "rcstore", "Buy Premium, Star Pass, vouchers, Legendary, End of an Era and TOTY packs and Energy Drinks with RCP. Buy with rcstore buy <item>."),
        ("SBC", "rcsbc", "Squad Building Challenges: hand in cards that meet the requirements and get a reward."),
        ("Undo a Sell", "rcundo", "Take back your last sell within 5 minutes. The coins it paid are taken back."),
        ("Buy a Player", "rcbuy <player>", "Buy a player card with coins.", "rcbuy"),
        ("Sell a Player", "rcsell <player>", "Sell one of your players. You get 60% of the buy price.", "rcsell"),
        ("Multi Sell", "rcms 1 20", "Sell cards by squad number (1 to 20 of rcsquad). XI players and copies can be sold too.", "rcms"),
        ("Market View", "rcmk <player>", "Player market: Sale Quantity, Purchase Quantity, price range and the best buy / sell prices.", "rcmk"),
        ("Market Buy Order", "rcmkbuy 2.8cr <player>", "Place a buy order. Coins are held until a seller matches. The card is claimed with rcmkclaim. k, l, m and cr work in prices.", "rcmkbuy"),
        ("Market Sell Order", "rcmksell 2.8cr <player>", "Place a sell order. The card is held until a buyer matches, then you get the coins minus 10% tax. A player in your XI must be taken out first.", "rcmksell"),
        ("My Orders", "rcorders", "Your open market orders and bought cards waiting to be claimed.", "rcorders"),
        ("Claim / Cancel", "rcmkclaim / rcmkcancel <no.>", "Claim the cards your buy orders got, or cancel an open order (coins / card come back). Orders expire after 48 hours.", "rcmkclaim"),
        ("Pending Cards", "rcpending", "Duplicates and cards that came while your squad was full. Keep, sell or replace a player."),
        ("Card Bet", "rcbet @user", "Two players put in cards, a fair 50-50 draw picks one, the winner takes every card. Only free cards can be used: wild spawns, claims, votes, ranked, redeem codes and giveaways. `rcbet add <card>, <card>`, `rcbet remove <card>`, `rcbet cancel`, `rcbet history`.", "rcbet @user"),
        ("Trade", "rctrade @user my player", "Trade players of the same OVR. The other player picks one of their same-OVR players from a menu, then you press Accept. Each side pays a 5,000 coin fee. You can still name both: `rctrade @user my player | their player`.", "rctrade"),
        ("Leaderboard", "rcleaderboard ovr", "Top teams. Use rcleaderboard ovr or rcleaderboard coins.", "rcleaderboard"),
    ]),
    # "packs" page is built live, see _pack_rows()
    "packs": ("Packs", "Pack shop, prices and opening", []),
    "match": ("Match", "Play against other players", [
        ("Challenge", "rcmp @user <overs>", "Challenge a player. Overs can be 1 to 20, default is 5.", "rcmp"),
        ("Cancel", "rccancel", "End the match running in this channel. Either player or a moderator can use it."),
        ("Resume", "rcresume", "Re-send the current prompt if your match looks stuck."),
        ("Auto Play", "rcautoplay", "Premium only. The bot plays your side for you (ranked matches may have a daily limit). Use it again to switch it off."),
        ("Bowling", "Line + Power", "Pick a line first (Wide Off, Off, Stumps, Pads, Wide Leg), then the power (Slow, Medium, Fast, MAX). The batter can't see your line. MAX is fastest but can be a no-ball.", "bowling"),
        ("Batting", "Direction + shot", "Top row = where: Cover, Straight, Mid-wicket, Behind. Bottom row = how: Drive (hit hard), Loft (sixes, risky), Block (safest), Flick (safe singles, no six). Pick both. The ball decides the stroke: a short ball through Cover is a Cut, a full one a Drive; a short ball to Mid-wicket is a Pull, a full one a Flick. Each ball has 2-3 perfect shots, so read the delivery.", "batting"),
    ]),
    "auction": ("Auction", "Daily Live Auction at 9 PM", [
        ("Auction", "rcauction", "Next auction time, or the lot that is live now. Every day at 9 PM: 5 mystery players (85-99 OVR)."),
        ("Join", "rcjoin auction", "Join tonight's auction (or press the red JOIN button). Only players who joined can bid.", "rcjoin auction"),
        ("Bid", "bid 30L", "Type in the auction channel while a lot is live: bid 500k, bid 30L, bid 2.5m, bid 1.2cr. Coins are held and come back if someone bids higher.", "bid"),
        ("Leave", "rcauction leave", "Leave tonight's auction. You can't join the same auction again.", "rcauction leave"),
        ("Notify", "rcauction notify", "Get pinged when the auction starts.", "rcauction notify"),
        ("Results", "rcauction history", "Last auction results. rcauction won shows the players you won.", "rcauction history"),
    ]),
    "spawn": ("Spawn", "Catch wild cricketers in chat", [
        ("Wild Cricketer", "Catch me", "Chat in the server and a wild cricketer appears in the spawn channel with his name hidden. Press Catch me and type his name to get the card. For event cards like Virat Kohli (S1) just type Virat Kohli."),
        ("Your Catches", "rcspawns", "How many cricketers you caught. Every 30 catches gives 1 Draft Voucher.", "rcspawns"),
        ("Spawn Channel", "/spawn channel", "Slash command. Pick the channel where cricketers spawn in your server (needs Manage Server and at least 40 members in the server)."),
    ]),
    "ranked": ("Ranked", "Ranked mode, tiers and rewards", [
        ("Find a Match", "rcmp ranked", "Join the ranked queue against a player of a similar tier. Default is 8 overs. Add a number (5 to 20) to ask for a different length: `rcmp ranked 12`. If you and your opponent ask for different numbers, the match gets a random 5 to 8 overs.", "rcmp ranked"),
        ("Your Rank", "rcrank [@user]", "Your tier, stars and season record as a card.", "rcrank"),
        ("Top Players", "rcranktop", "Global top 10 by stars this season. Every player is shown in his own theme."),
        ("Hall of Fame", "rchall [season]", "The champion of every finished ranked season on the honours board. Add a number to open that season: `rchall 1`.", "rchall"),
        ("Leaderboard Theme", "rcranktheme", "Choose the anime style theme that shows behind your name on rcranktop: Thunder Dragon, Phoenix, Fox Spirit, Lone Ronin and more.", "rcranktheme"),
        ("Rank Rewards", "rcrankrewards", "Rewards for every tier, what you already claimed, and when the season ends."),
        ("Season", "rcseason", "The current ranked season and when it ends."),
    ]),
    "events": ("Events", "Passes, drafts and themes", [
        ("Star Pass", "rcstarpass", "Show the Star Pass. Use rcstarpass halloween to open an event pass by name."),
        ("Halloween Pass", "rchalloween", "Show the Halloween Pass."),
        ("Draft", "rcdraft", "Spend vouchers on a player draft. Use rcdraft halloween for an event draft."),
        ("Halloween Draft", "rchalloweendraft", "Open the Halloween Draft directly."),
        ("Summary Theme", "rcsb", "Open the match summary theme menu. Use rcsb use <name> to equip a theme and rcsb off to go back to normal."),
    ]),
    "other": ("Other", "Bot info and card list", [
        ("Bot Info", "rc about", "Bot latency, uptime and usage statistics.", "rc about"),
        ("All Cards", "/rcrarity", "Slash command. All cards with role (BAT/BOWL/AR/WK), bowling type, BAT, BOWL and price. Filter by role, country, OVR or name and sort by OVR, batting, bowling or price. Only you can see it."),
        ("Guess the Cricketer", "rcgtc", "6 games a day in chat: type the player's name first to score. Winner gets 5 RCP, 3 correct in a row gets 15 RCP extra. rcgtc lb, rcgtc top, rcgtc notify.", "rcgtc"),
        ("Signature Box", "rcbox", "Spin for the Signature card and 9 other rewards. Every reward drops once, spin 10 always gives the Signature card. `rcp` shows your RC Points.", "rcbox"),
        ("Playstyles", "rcplaystyles [name]", "Every playstyle badge with its name. Add a name to see that badge in Silver, Gold and Golden Pink.", "rcplaystyles"),
        ("Help", "rchelp", "This menu."),
    ]),
    "premium": ("Premium", "What Premium members get", [
        ("Weekly Reward", "rcweekly", "Weekly coins and a random 83-99 OVR player."),
        ("All-Time Stats", "rcdata <player>", "A card's stats across every owner.", "rcdata"),
        ("Auto Play", "rcautoplay", "The bot plays your side of the match for you."),
    ]),
}

ORDER = ["start", "rewards", "squad", "game3d", "economy", "packs", "match", "spawn", "auction", "ranked", "events", "other", "premium"]


# ── Packs page (live from squad_logic.PACKS) ────────────────────────────────

def _pack_rows() -> list[tuple]:
    import squad_logic as sl
    rows: list[tuple] = [
        ("Pack Shop", "rcpack", "Open the pack shop, pick a pack from the menu and press Confirm to buy."),
        ("Buy Directly", "rcpack <type>", "Buy a pack by name, for example rcpack gold.", "rcpack"),
        ("Open a Pack", "rcopen <type>", "Open a pack you own. A short animation plays, then your player appears.", "rcopen"),
    ]
    try:
        import economy
        off = economy.packs_off()
    except Exception:
        off = set()
    for key, spec in sl.PACKS.items():
        if spec.get("shop") is False:
            continue
        try:
            if not sl.pack_available(key):
                continue
        except Exception:
            continue
        lo, hi = spec["range"]
        text = f"{_sc(spec['price'])} coins. One player of {lo}-{hi} OVR."
        if spec.get("event"):
            text += " Only event players."
        if key in off:
            text += " Not available right now."
        rows.append((spec["label"], f"rcpack {key}", text, ""))   # "" = not repeated on the first page
    rows.append(("Duplicates", "rcopen", "A player you already own is turned into coins automatically.", ""))
    return rows


def _rows(key: str) -> list[tuple]:
    return _pack_rows() if key == "packs" else TOPICS[key][2]


# ── Embeds ───────────────────────────────────────────────────────────────────

def _fit(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _overview_names(key: str) -> list[str]:
    seen: list[str] = []
    for row in _rows(key):
        if len(row) >= 4:
            short = row[3]
        else:
            short = row[1].split(" ")[0]
        if short and short not in seen:
            seen.append(short)
    return seen


def overview_embed(user_name: str) -> discord.Embed:
    embed = discord.Embed(
        title="Help",
        description="Every command is listed below, grouped by topic.\n"
                    "Use the menu or the buttons under this message to see how each command works.",
        color=discord.Color.teal(),
    )
    for key in ORDER:
        names = _overview_names(key)
        if names:
            embed.add_field(name=TOPICS[key][0], value=_fit(" ".join(f"`{n}`" for n in names), 1024), inline=False)
    embed.set_footer(text=f"Requested by: {user_name}")
    return embed


def topic_embed(key: str, user_name: str) -> discord.Embed:
    title = TOPICS[key][0]
    blocks = [f"**{row[0]}** `{row[1]}`\n> {row[2]}" for row in _rows(key)]
    embed = discord.Embed(title=f"Help: {title}", description=_fit("\n\n".join(blocks), 4000),
                          color=discord.Color.teal())
    embed.set_footer(text=f"Requested by: {user_name}  |  Use the menu or buttons below")
    return embed


def build_embed(key: str, user_name: str) -> discord.Embed:
    return overview_embed(user_name) if key == OVERVIEW_KEY else topic_embed(key, user_name)


# ── Menu ─────────────────────────────────────────────────────────────────────

class HelpSelect(ui.Select):
    def __init__(self, current: str = OVERVIEW_KEY):
        options = [discord.SelectOption(label="All Commands", value=OVERVIEW_KEY,
                                        description="Every command in one list", default=current == OVERVIEW_KEY)]
        for key in ORDER:
            label, desc, _ = TOPICS[key]
            options.append(discord.SelectOption(label=label, value=key, description=desc[:100],
                                                default=key == current))
        super().__init__(placeholder="Select a help topic", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        key = self.values[0]
        view: HelpView = self.view            # type: ignore[assignment]
        view.rebuild(key)
        await interaction.response.edit_message(embed=build_embed(key, view.user_name), view=view)


PAGES = [OVERVIEW_KEY] + ORDER


class HelpNavButton(ui.Button):
    """Previous / All Commands / Next."""

    def __init__(self, action: str, current: str):
        idx = PAGES.index(current) if current in PAGES else 0
        if action == "prev":
            super().__init__(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary,
                             row=1, disabled=idx == 0)
        elif action == "home":
            super().__init__(label="All Commands", style=discord.ButtonStyle.primary,
                             row=1, disabled=current == OVERVIEW_KEY)
        else:
            super().__init__(label="Next", emoji="▶️", style=discord.ButtonStyle.secondary,
                             row=1, disabled=idx == len(PAGES) - 1)
        self.action = action
        self.current = current

    async def callback(self, interaction: discord.Interaction):
        idx = PAGES.index(self.current) if self.current in PAGES else 0
        if self.action == "prev":
            idx = max(0, idx - 1)
        elif self.action == "next":
            idx = min(len(PAGES) - 1, idx + 1)
        else:
            idx = 0
        key = PAGES[idx]
        view: HelpView = self.view            # type: ignore[assignment]
        view.rebuild(key)
        await interaction.response.edit_message(embed=build_embed(key, view.user_name), view=view)


class HelpView(OwnedView):
    def __init__(self, user_id: int, user_name: str):
        super().__init__(user_id, timeout=MENU_TIMEOUT)
        self.user_name = user_name
        self.rebuild(OVERVIEW_KEY)

    def rebuild(self, current: str) -> None:
        self.clear_items()
        self.add_item(HelpSelect(current))                 # row 0: topic dropdown
        for action in ("prev", "home", "next"):            # row 1: buttons
            self.add_item(HelpNavButton(action, current))


async def send_help(ctx) -> None:
    """Called by the rchelp command."""
    name = ctx.author.display_name
    view = HelpView(ctx.author.id, name)
    view.message = await ctx.send(embed=overview_embed(name), view=view)


async def send_help_slash(interaction: discord.Interaction) -> None:
    """Called by the /help slash command."""
    name = interaction.user.display_name
    view = HelpView(interaction.user.id, name)
    await interaction.response.send_message(embed=overview_embed(name), view=view)
    try:
        view.message = await interaction.original_response()
    except discord.HTTPException:
        pass
