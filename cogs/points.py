"""PointsCog — profile, stats, and leaderboard display commands."""

import logging
import time

import discord
from discord import mentions, AllowedMentions
from discord.ext import commands

from database.controller import Members
from modules import general
from modules.badges import get_challenge_emoji
from modules.points import calculate_points, get_ranked_leaderboard, parse_challenge_role

log = logging.getLogger(__name__)

SECONDS_PER_MONTH = 30 * 24 * 60 * 60


def get_sorted_challenges(member: discord.Member) -> list[dict]:
    """Return completed challenges by points, then alphabetically by name."""
    challenges = []

    for role in member.roles:
        info = parse_challenge_role(role)
        if info:
            challenges.append(info)

    return sorted(
        challenges,
        key=lambda challenge: (
            -challenge["points"],
            challenge["name"].lower(),
        ),
    )


def get_worn_challenge(
    member: discord.Member,
    challenges: list[dict],
) -> dict | None:
    """Find the challenge whose corresponding display badge is being worn."""
    badge_names = {
        f"👁 {challenge['name']}": challenge for challenge in challenges
    }

    for role in member.roles:
        if role.name in badge_names:
            return badge_names[role.name]

    return None


def format_number(number: int) -> str:
    return f"{number:,}".replace(",", " ")


def format_badge_strip(guild: discord.Guild, challenges: list[dict]) -> str:
    challenges = sorted(challenges, key=lambda challenge: "legacy" in challenge["name"].casefold())
    emojis = [get_challenge_emoji(guild, challenge["name"], challenge["points"]) for challenge in challenges]

    if len(emojis) > 25:
        #hidden_count = len(emojis) - 25
        emojis = (emojis[:13] + [f"(...)"] + emojis[-13:])

    lines = []
    for start in range(0, len(emojis), 9):
        line_number = start // 9 + 1
        indent = "       " if line_number % 2 == 0 else "    "
        lines.append(indent + " ".join(emojis[start : start + 9]))

    return "\n".join(lines)

async def stat_checker(ctx, member: discord.Member = None):
    if not member:
        member = ctx.author

    total_points, _ = calculate_points(member)
    challenges = get_sorted_challenges(member)
    worn_challenge = get_worn_challenge(member, challenges)

    position_info = "*unranked*"
    ranked_leaderboard = get_ranked_leaderboard(ctx.guild)

    for rank, _, members in ranked_leaderboard:
        if member in members:
            # tied_members = [
            #     other.mention for other in members if other.id != member.id
            # ]
            position_info = f"**#{rank}**"
            # if tied_members:
            #     position_info += f" (tied with {', '.join(tied_members)})"
            break

    badge_strip = format_badge_strip(member.guild, challenges)


    title = f"# {member.mention}'s profile"
    if worn_challenge:
        title += (" " + get_challenge_emoji(member.guild, worn_challenge["name"], worn_challenge["points"]))

    response_lines = [title]

    first_appearance_at = Members.get_first_appearance_at(member.id)
    if first_appearance_at is not None:
        response_lines.append(f"-# first appearance: **<t:{first_appearance_at}:d>** _<t:{first_appearance_at}:R>_")
    else:
        response_lines.append(f"-# first appearance: *never")
    last_month_messages = Members.get_message_count(member.id, int(time.time()) - SECONDS_PER_MONTH)
    response_lines.append(f"-# messages last month: `{format_number(last_month_messages)}`")
    response_lines.append("")


    response_lines.append(badge_strip or "*no badges yet*")
    response_lines.append("")
    response_lines.append(f"total life savings: **`{total_points} pts`**")
    response_lines.append(f"leaderboard position: {position_info}")
    response_lines.append("")
    response_lines.append(f"## __top-3 hardest__")

    if challenges:
        for index, challenge in enumerate(challenges[:3], start=1):
            emoji = get_challenge_emoji(member.guild, challenge["name"], challenge["points"])
            worn_marker = " *(worn)*" if challenge is worn_challenge else ""
            response_lines.append(
                f"{index}. {emoji} **{challenge['name']}**  "
                f"*`{challenge['points']} pts`*{worn_marker}"
            )
    else:
        response_lines.append("*none*")

    if worn_challenge and worn_challenge not in challenges[:3]:
        worn_emoji = get_challenge_emoji(member.guild, worn_challenge["name"], worn_challenge["points"])
        response_lines.append(
            f"-# worn badge: {worn_emoji} **{worn_challenge['name']}**  "
            f"*`{worn_challenge['points']} pts`*"
        )

    response_lines.extend([f"-# total badges: **{len(challenges)}**"])

    total_messages = Members.get_message_count(member.id)
    last_month_messages = Members.get_message_count(member.id, int(time.time()) - SECONDS_PER_MONTH)
    last_message_at = Members.get_last_message_at(member.id)
    first_appearance_at = Members.get_first_appearance_at(member.id)

    # response_lines.extend(
    #     [
    #         #f"total messages: **`{format_number(total_messages)}`**",
    #         f"messages last month: `{format_number(last_month_messages)}`",
    #     ]
    # )

    # if last_message_at is not None:
    #     response_lines.append(
    #         f"last active: **<t:{last_message_at}:f> _<t:{last_message_at}:R>_**"
    #     )
    # else:
    #     response_lines.append("last active: *never*")



    await ctx.send(
        "\n".join(response_lines),
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def activity_checker(ctx, member: discord.Member = None):
    if not member:
        return ctx.send('u didnt specify who to check')
    total_messages = Members.get_message_count(member.id)
    last_month_messages = Members.get_message_count(member.id, int(time.time()) - SECONDS_PER_MONTH)
    last_message_at = Members.get_last_message_at(member.id)
    first_appearance_at = Members.get_first_appearance_at(member.id)
    return await ctx.send(f'## {member.mention}\'s activity\n- **first joined:** <t:{first_appearance_at}:f> or <t:{first_appearance_at}:R>\n'
                    f'- **last active:** <t:{last_message_at}:f> or <t:{last_message_at}:R>\n'
                    f'- **total messages:** `{format_number(total_messages)}`\n'
                    f'- **messages last month:** `{format_number(last_month_messages)}`\n', allowed_mentions=discord.AllowedMentions.none())

class PointsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(aliases=["pts", "stats", "profile"])
    @general.try_bot_perms
    async def points(self, ctx, member: discord.Member = None):
        await stat_checker(ctx, member)

    @commands.command()
    @general.try_bot_perms
    @general.has_perms("moderate_members")
    async def activity(self, ctx, member: discord.Member = None):
        await activity_checker(ctx, member)




async def setup(bot: commands.Bot):
    await bot.add_cog(PointsCog(bot))