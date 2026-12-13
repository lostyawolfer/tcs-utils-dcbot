"""PointsCog — profile, stats, and leaderboard display commands."""

import logging
import time
from modules import config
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


BADGES_PER_ROW = 9
EMBED_DESCRIPTION_LIMIT = 4096


def render_badge_rows(emojis: list[str]) -> str:
    lines = []

    for start in range(0, len(emojis), BADGES_PER_ROW):
        line_number = start // BADGES_PER_ROW + 1
        indent = "\u200b \u200b \u200b \u200b " if line_number % 2 == 0 else ""
        row = emojis[start : start + BADGES_PER_ROW]
        lines.append(indent + " ".join(row))

    return "\n".join(lines)


def format_badge_embed(guild: discord.Guild, challenges: list[dict]) -> discord.Embed:
    challenges = sorted(challenges, key=lambda challenge: "legacy" in challenge["name"].casefold())
    emojis = [get_challenge_emoji(guild, challenge["name"], challenge["points"]) for challenge in challenges]

    description = render_badge_rows(emojis)
    hidden_count = 0

    if len(description) > EMBED_DESCRIPTION_LIMIT:
        rows_before = 0
        rows_after = 0

        def truncated_description(before: int, after: int) -> str:
            prefix = emojis[: before * BADGES_PER_ROW + 4]
            suffix = emojis[-(after * BADGES_PER_ROW + 4) :]
            return render_badge_rows(prefix + ["(...)"] + suffix)

        while True:
            added_row = False

            candidate = truncated_description(rows_before + 1, rows_after)
            if len(candidate) <= EMBED_DESCRIPTION_LIMIT:
                rows_before += 1
                added_row = True

            candidate = truncated_description(rows_before, rows_after + 1)
            if len(candidate) <= EMBED_DESCRIPTION_LIMIT:
                rows_after += 1
                added_row = True

            if not added_row:
                break

        description = truncated_description(rows_before, rows_after)
        shown_count = (rows_before + rows_after) * BADGES_PER_ROW + 8
        hidden_count = len(emojis) - shown_count

    embed = discord.Embed(
        description=description or "*no badges yet*",
        color=discord.Color.blurple(),
    )

    if hidden_count:
        embed.set_footer(
            text=f"{hidden_count} badges not shown due to character limit"
        )

    return embed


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

    badge_embed = format_badge_embed(member.guild, challenges)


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

    response_lines.append(f"total life savings: **`{total_points} pts`**")
    response_lines.append(f"leaderboard position: {position_info}")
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

    # total_messages = Members.get_message_count(member.id)
    # last_month_messages = Members.get_message_count(member.id, int(time.time()) - SECONDS_PER_MONTH)
    # last_message_at = Members.get_last_message_at(member.id)
    # first_appearance_at = Members.get_first_appearance_at(member.id)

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


    await ctx.send("\n".join(response_lines), allowed_mentions=discord.AllowedMentions.none(), embed=badge_embed)


async def activity_checker(ctx, member: discord.Member = None):
    if not member:
        return ctx.send('u didnt specify who to check')
    total_messages = Members.get_message_count(member.id)
    last_month_messages = Members.get_message_count(member.id, int(time.time()) - SECONDS_PER_MONTH)
    last_message_at = Members.get_last_message_at(member.id)
    first_appearance_at = Members.get_first_appearance_at(member.id)

    total_points, _ = calculate_points(member)
    challenges = get_sorted_challenges(member)

    position_info = "*unranked*"
    ranked_leaderboard = get_ranked_leaderboard(ctx.guild)

    for rank, _, members in ranked_leaderboard:
        if member in members:
            position_info = f"**#{rank}**"
            break

    return await ctx.send(f'## {member.mention}\'s activity\n- **first joined:** <t:{first_appearance_at}:f> or <t:{first_appearance_at}:R>\n'
                    f'- **last active:** <t:{last_message_at}:f> or <t:{last_message_at}:R>\n'
                    f'- **total messages:** `{format_number(total_messages)}`\n'
                    f'- **messages last month:** `{format_number(last_month_messages)}`\n'
                    f'- **badge info:** {len(challenges)} badges | {total_points} pts | {position_info} on lb',
                          allowed_mentions=discord.AllowedMentions.none())



async def inactive_checker(ctx: discord.ext.commands.Context):
    page_content_limit = 1800
    max_total_characters = 20000
    max_pages = max_total_characters // 2000

    inactive_role = ctx.guild.get_role(config.roles["inactive"])
    explained_role = ctx.guild.get_role(config.roles["explained_inactive"])

    members = [member for member in inactive_role.members if explained_role not in member.roles]
    members.sort(key=lambda member: Members.get_last_message_at(member.id) or 0)  # Longest inactive first.

    lines = ["# __LIST OF INACTIVE PEOPLE__", f"-# this excludes everyone who has {explained_role.mention}", "-# aliases of this command: .inactive_summary, .inactive_list, .is, .il"]

    for member in members:
        total_messages = Members.get_message_count(member.id)
        last_message_at = Members.get_last_message_at(member.id)
        total_points, _ = calculate_points(member)

        last_active = f"<t:{int(last_message_at)}:R>" if last_message_at else "an eternity ago"

        lines.append(f"- {member.mention} - last active {last_active} • `{format_number(total_messages)}` total messages • `{total_points}` pts")

    # Build pages without splitting individual lines.
    pages = []
    current_page = ""

    for line in lines:
        candidate = f"{current_page}\n{line}" if current_page else line

        if current_page and len(candidate) > page_content_limit:
            pages.append(current_page)
            current_page = line
        else:
            current_page = candidate

    if current_page:
        pages.append(current_page)

    was_truncated = len(pages) > max_pages
    pages_to_send = pages[:max_pages]

    messages = []
    total_characters = 0

    for page_number, page in enumerate(pages_to_send, start=1):
        message = page
        if total_characters + len(message) > max_total_characters:
            break

        messages.append(await ctx.send(message, allowed_mentions=discord.AllowedMentions.none()))
        total_characters += len(message)

    return messages

class PointsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(aliases=["pts", "stats", "profile"])
    @general.try_bot_perms
    async def points(self, ctx, member: discord.Member = None):
        await stat_checker(ctx, member)

    @commands.command(aliases=['a'])
    @general.try_bot_perms
    @general.has_perms("moderate_members")
    async def activity(self, ctx, member: discord.Member = None):
        await activity_checker(ctx, member)

    @commands.command(aliases=['inactive_list', 'il', 'is'])
    @general.try_bot_perms
    @general.has_perms("moderate_members")
    async def inactive_summary(self, ctx):
        await inactive_checker(ctx)



async def setup(bot: commands.Bot):
    await bot.add_cog(PointsCog(bot))