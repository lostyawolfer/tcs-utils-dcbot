import logging

import discord
from discord.ext import commands

from database.controller import ChallengeCompletionsTemp, Challenges
from modules import config, general
from modules.challenges import get_challenge_emoji, sync_linked_challenge
from modules.points import get_ranked_leaderboard, update_leaderboard_message
from modules.role_management import RoleSession

log = logging.getLogger(__name__)

BASE_DISPLAY_NAME = "👁 challenge completion star"
ULTIMATE_DISPLAY_NAME = "👁 pure challenge completion star"


def get_official_milestones(user_id: int) -> tuple[bool, bool]:
    official = [challenge for challenge in Challenges.get_all(challenge_types=(1,)) if challenge["points"] > 0]
    base = [challenge for challenge in official if challenge["upgrade_of_id"] is None]
    completed_ids = {challenge["id"] for challenge in ChallengeCompletionsTemp.get_for_user(user_id)}

    has_base = bool(base) and all(challenge["id"] in completed_ids for challenge in base)
    has_all = bool(official) and all(challenge["id"] in completed_ids for challenge in official)
    return has_base, has_all


async def sync_member_milestones(member: discord.Member, *, announce: bool = False) -> None:
    has_base, has_all = get_official_milestones(member.id)
    milestones = ((has_base, config.roles["completion_all_base"], BASE_DISPLAY_NAME, config.emoji["star_completion"], "all base challenges"), (has_all, config.roles["completion_all_ultimate"], ULTIMATE_DISPLAY_NAME, config.emoji["star_pure_completion"], "all ultimate challenges"))
    announcements = []

    async with RoleSession(member) as session:
        for earned, role_id, display_name, icon, label in milestones:
            role = member.guild.get_role(role_id)
            display_role = discord.utils.get(member.guild.roles, name=display_name)

            if earned:
                if role is not None and role not in member.roles:
                    session.add(role_id)
                    announcements.append(f"{icon} {member.mention} beat **{label}**!")
            else:
                if role is not None:
                    session.remove(role_id)
                if display_role is not None:
                    session.remove(display_role.id)

    if announce:
        for text in announcements:
            await general.send(text)


async def sync_all_milestones(guild: discord.Guild) -> None:
    for member in guild.members:
        if not member.bot:
            await sync_member_milestones(member)


def _get_user_rank(guild: discord.Guild, user_id: int) -> int | None:
    for rank, _, members in get_ranked_leaderboard(guild):
        if any(member.id == user_id for member in members):
            return rank
    return None


async def _sync_challenge_channel(bot, challenge: dict) -> None:
    try:
        await sync_linked_challenge(bot, challenge)
    except (ValueError, discord.DiscordException):
        log.exception("could not sync linked channel for challenge %s", challenge["id"])


async def add_completion(bot: commands.Bot, guild: discord.Guild, user_id: int, challenge: dict) -> bool:
    added_ids = ChallengeCompletionsTemp.add(user_id, challenge["id"])

    if not added_ids:
        log.warning(f"duplicate challenge completion {guild.get_member(user_id)}-{challenge['name']}, skipping")
        return False

    added_challenges = []
    for challenge_id in added_ids:
        added_challenge = challenge if challenge_id == challenge["id"] else Challenges.get(challenge_id)
        if added_challenge is not None:
            added_challenges.append(added_challenge)

    mention = f"<@{user_id}>"
    announcement_lines = []

    for added_challenge in added_challenges:
        await _sync_challenge_channel(bot, added_challenge)

        icon = get_challenge_emoji(guild, added_challenge["name"], added_challenge["points"])
        announcement = "completed" if added_challenge["challenge_type"] == 1 else "completed"
        announcement_lines.append(f"{icon} {mention} {announcement} **{added_challenge['name']}** ({added_challenge['points']} pts)")

    await general.send("\n".join(announcement_lines))

    await update_leaderboard_message(bot, guild)
    points = ChallengeCompletionsTemp.get_user_points(user_id)
    rank = _get_user_rank(guild, user_id)
    gained_points = sum(added_challenge["points"] for added_challenge in added_challenges)
    log_thread = guild.get_thread(config.channels["challenge_log_thread"])

    if log_thread:
        log_lines = []

        for added_challenge in added_challenges:
            icon = get_challenge_emoji(guild, added_challenge["name"], added_challenge["points"])
            log_lines.append(f"{icon} {mention} got **{added_challenge['name']}** [`+{added_challenge['points']} pts`]")

        log_lines.append(f"{mention} gained `{gained_points} pts` total from this submission - `{points} pts` total; #{rank} on leaderboard")
        await log_thread.send("\n".join(log_lines), allowed_mentions=discord.AllowedMentions.none())

    member = guild.get_member(user_id)
    if member is not None:
        await sync_member_milestones(member, announce=True)

    return True

async def remove_completion(bot, guild: discord.Guild, user_id: int, challenge: dict) -> bool:
    if not ChallengeCompletionsTemp.remove(user_id, challenge["id"]):
        return False

    await _sync_challenge_channel(bot, challenge)

    mention = f"<@{user_id}>"
    custom = "" if challenge["challenge_type"] == 1 else "(custom challenge) "
    await general.send(f"<:no:1454950318042255410> {mention}'s **{challenge['name']}** {custom}completion was taken")

    await update_leaderboard_message(bot, guild)
    points = ChallengeCompletionsTemp.get_user_points(user_id)
    rank = _get_user_rank(guild, user_id)
    log_thread = guild.get_thread(config.channels["challenge_log_thread"])

    if log_thread:
        await log_thread.send(f"<:no:1454950318042255410> {mention}'s completion of **{challenge['name']}** was revoked [`-{challenge['points']} pts`] - `{points} pts` total; #{rank} on leaderboard", allowed_mentions=discord.AllowedMentions.none())

    member = guild.get_member(user_id)
    if member is not None:
        await sync_member_milestones(member)

    return True