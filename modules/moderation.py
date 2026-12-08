import datetime
import logging

import discord
from modules import config
from modules.role_management import RoleSession

from collections import defaultdict

from database.controller import Members as DBMembers
from database.controller import Warns as DBWarns

log = logging.getLogger(__name__)


def get_timeout_duration(duration: str) -> datetime.timedelta:
    timeout_duration: datetime.timedelta
    if duration.endswith('s'):
        seconds = int(duration[:-1])
        timeout_duration = datetime.timedelta(seconds=seconds)
    elif duration.endswith('m'):
        minutes = int(duration[:-1])
        timeout_duration = datetime.timedelta(minutes=minutes)
    elif duration.endswith('h'):
        hours = int(duration[:-1])
        timeout_duration = datetime.timedelta(hours=hours)
    elif duration.endswith('d'):
        days = int(duration[:-1])
        timeout_duration = datetime.timedelta(days=days)
    elif duration.endswith('w'):
        weeks = int(duration[:-1])
        timeout_duration = datetime.timedelta(weeks=weeks)
    elif duration == 'max':
        timeout_duration = datetime.timedelta(days=28)
    else:
        raise ValueError("wrong duration format you moron")

    if not timeout_duration:
        raise ValueError("wrong duration format you moron")

    if timeout_duration > datetime.timedelta(days=28):
        raise ValueError("you can't mute for more than 28 days because discord is a moron sorry")

    return timeout_duration

def format_timedelta(timedelta: datetime.timedelta) -> str:
    parts = []
    if timedelta.days > 0:
        parts.append(f"{timedelta.days} day{'s' if timedelta.days != 1 else ''}")
    seconds_total = timedelta.seconds
    hours, seconds_total = divmod(seconds_total, 3600)
    minutes, seconds = divmod(seconds_total, 60)
    if hours > 0:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes > 0:
        parts.append(f"{minutes} min")
    if seconds > 0:
        parts.append(f"{seconds} sec")

    formatted_timedelta = ", ".join(parts) if parts else "0 sec"
    return formatted_timedelta


async def unmute(ctx, member: discord.Member, reason: str = None):
    await member.timeout(None, reason=reason) # Setting duration to None removes timeout
    await ctx.send("unmuted :white_check_mark:")
    log.info('unmuted %s (ID: %s) by %s for: %s', member.display_name, member.id, ctx.author.display_name, reason)


async def sync_warn_roles(member: discord.Member) -> int:
    """Synchronize cosmetic warn roles with the database."""
    warn_count = len(DBWarns.get_warns(member.id))

    async with RoleSession(member) as rs:
        rs.remove(config.roles["warn_1"])
        rs.remove(config.roles["warn_2"])
        rs.remove(config.roles["warn_3"])

        if warn_count >= 3:
            rs.add(config.roles["warn_3"])
        elif warn_count == 2:
            rs.add(config.roles["warn_2"])
        elif warn_count == 1:
            rs.add(config.roles["warn_1"])

    return warn_count


async def warn(ctx, member: discord.Member, reason: str = None):
    # Required because warns.user_id references members.user_id.
    DBMembers.add_member(member.id)

    DBWarns.warn(
        user_id=member.id,
        moderator_id=ctx.author.id,
        message_id=ctx.message.id,
        channel_id=ctx.channel.id,
        reason=reason,
    )

    warn_count = await sync_warn_roles(member)

    if warn_count >= 4:
        await member.ban(reason=reason)
        await ctx.send(
            "warned the guy :white_check_mark:\n"
            "warn 4/3 - banned"
        )
    else:
        await ctx.send(
            "warned the guy :white_check_mark:\n"
            f"warn {warn_count}/3"
            + (
                "\nnext warn will autoban them btw"
                if warn_count == 3
                else ""
            )
        )

from collections import defaultdict


async def all_warns(ctx):
    page_content_limit = 1800  # Leaves room for the page footer.
    max_total_characters = 20000
    max_pages = max_total_characters // 2000

    rows = DBWarns.get_all_warns()
    grouped = defaultdict(list)

    for row in rows:
        grouped[row[1]].append(row)

    text_lines = ["# __ALL WARNS LIST__"]

    for user_id, warns in grouped.items():
        text_lines.append(f"-# ** **\n**warns for <@{user_id}>**")

        for warn in warns:
            (
                warn_id,
                user_id,
                moderator_id,
                message_id,
                channel_id,
                warned_at,
                warn_reason,
            ) = warn

            reason = warn_reason or "*no reason provided*"
            if len(reason) > 50:
                reason = f"{reason[:47]}..."

            jump_url = (
                f"https://discord.com/channels/{ctx.guild.id}/{channel_id}/{message_id}"
            )

            text_lines.append(
                f"> -# `id {warn_id}` - by <@{moderator_id}> "
                f'for "{reason}" at <t:{warned_at}:d> '
                f"*([jump to warn]({jump_url}))*"
            )

    # Build pages without splitting individual lines.
    pages = []
    current_page = ""

    for line in text_lines:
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
        #footer = f"\n\n*Page {page_number}/{len(pages_to_send)}"

        #if was_truncated and page_number == len(pages_to_send):
            #footer += " — further output omitted; 10,000-character limit reached"

        #footer += "*"
        #message = page + footer
        message = page

        # Defensive check in case the limits above are changed later.
        if total_characters + len(message) > max_total_characters:
            break

        messages.append(await ctx.send(message, allowed_mentions=discord.AllowedMentions.none()))
        total_characters += len(message)
    return messages

async def unwarn(ctx, member: discord.Member, warn_id: int):
    DBWarns.unwarn(user_id=member.id, warn_id=warn_id)
    warn_count = await sync_warn_roles(member)

    await ctx.send(
        "unwarned :white_check_mark:\n"
        f"warn {warn_count}/3"
    )
    log.info(
        "removed warn %s from %s (ID: %s) by %s",
        warn_id,
        member.display_name,
        member.id,
        ctx.author.display_name,
    )