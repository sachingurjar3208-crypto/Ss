"""`rcprem`: what RCP and a Signature card cost in real money.

RCP amounts come from razorpay_cog.RCP_PACKS, so the picture and the automatic payout always agree. The dollar prices
are written here by hand: change them together with the packs.
"""
from __future__ import annotations

import asyncio
import io

import discord
from discord.ext import commands

import emojis
import premium_image
import sales
from razorpay_cog import RCP_PACKS

USD = {1000: "10.77", 500: "5.38"}           # rupees -> dollars
SIGNATURE_USD = "13"
UPI_ID = "sachingurjar3208@okaxis"           # also inside premium_art/upi_qr.png: change both
PAYPAL = "sharonz119988@gmail.com"            # for players outside India, prices in dollars


def packs() -> tuple:
    """((RCP, rupees, dollars), ...), the biggest pack first."""
    return tuple((RCP_PACKS[inr * 100], inr, usd) for inr, usd in sorted(USD.items(), reverse=True) if inr * 100 in RCP_PACKS)


class PremiumCog(commands.Cog, name="Premium"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="rcprem", aliases=["rcpremium", "rcprice", "rcprices"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def rcprem(self, ctx: commands.Context):
        """RCP packs and the Signature card price."""
        if not sales.OPEN:
            await ctx.send(f"Nothing is for sale. You earn {emojis.RCP} for free by playing.")
            return
        rows = [f"**{rcp:,}** {emojis.RCP}  for  **₹{inr:,}** (${usd})" for rcp, inr, usd in packs()]
        rows.append(f"**Signature card**  for  **${SIGNATURE_USD}** each")
        rows += ["", f"**UPI (India):** `{UPI_ID}`", f"**PayPal (outside India):** `{PAYPAL}`", "",
                 "**How to buy**",
                 "1. Pay the exact amount: rupees by UPI, or dollars by PayPal.",
                 "2. Open a ticket in the Rush Cricket server.",
                 "3. Send the payment screenshot and your Discord ID.",
                 "",
                 "-# Staff will never DM you another UPI ID or PayPal address. Spend RCP with `rcstore`."]
        emb = discord.Embed(title="Premium Store", description="\n".join(rows), color=discord.Color.from_rgb(255, 204, 92))
        kw = {}
        try:
            data = await asyncio.to_thread(premium_image.price_image, packs(), SIGNATURE_USD, UPI_ID, PAYPAL)
            kw["file"] = discord.File(io.BytesIO(data), filename="premium.jpg")
            emb.set_image(url="attachment://premium.jpg")
        except Exception as e:                    # the prices still show as text
            print(f"[premium] picture skipped ({type(e).__name__}: {e})")
        await ctx.send(embed=emb, **kw)


async def setup(bot: commands.Bot):
    await bot.add_cog(PremiumCog(bot))
