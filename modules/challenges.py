from __future__ import annotations

import asyncio
import re
import discord
from dataclasses import dataclass

from discord.ext import commands

from database.controller import Challenges, ChallengeCompletionsTemp
from . import emoji


@dataclass(frozen=True)
class Difficulty:
    index: int
    maximum_points: int | None
    key: str
    label: str
    placeholder_name: str

    @property
    def emoji_name(self) -> str:
        return f"difficulty_{self.index}_{self.key}"


DIFFICULTIES = (
    Difficulty(0, 0, "npc", "NPC", "badge_placeholder_custom_npc"),
    Difficulty(1, 2, "normal", "normal", "badge_placeholder_custom_normal"),
    Difficulty(2, 4, "hard", "hard", "badge_placeholder_custom_hard"),
    Difficulty(3, 7, "insane", "insane", "badge_placeholder_custom_insane"),
    Difficulty(4, 10, "extreme", "extreme", "badge_placeholder_custom_extreme"),
    Difficulty(5, 13, "brutal", "brutal", "badge_placeholder_custom_brutal"),
    Difficulty(6, 17, "masochistic", "masochistic", "badge_placeholder_custom_maso"),
    Difficulty(7, 23, "legendary", "legendary", "badge_placeholder_custom_leg"),
    Difficulty(8, None, "godlike", "godlike", "badge_placeholder_custom_godlike")
)

RULE_DIVIDER = "<:rule_divider:1571680748463726652>"

RULE_PREFIXES = {
    -1: "plain",
    0: "n_a",
    1: "no",
    2: "restricted",
    3: "yes",
    4: "required",
}

RNG_EMOJIS = {
    -1: "<:rng:1574948860021702869>",
    0: "<:rng_0_minimal:1575958032053968987>",
    1: "<:rng_1_low:1575958034214031440>",
    2: "<:rng_2_medium:1575958037825462283>",
    3: "<:rng_3_high:1575958040320938234>",
    4: "<:rng_4_very_high:1575966835571171488>",
    5: "<:rng_5_absurd:1575966864557740223>",
}

RNG_NAMES = {
    -1: "unknown",
    0: "minimal",
    1: "low",
    2: "medium",
    3: "high",
    4: "very high",
    5: "absurd",
}


_LINKED_MESSAGE_COLUMNS = [f"linked_channel_message_id_{index}" for index in range(1, 7)]
_linked_sync_locks: dict[int, asyncio.Lock] = {}



def get_challenge_emoji(guild: discord.Guild, challenge_name: str, points: int | None = None) -> emoji.EmojiObject:
    """
    Resolve badge -> point-appropriate placeholder.

    Passing points avoids a database query. Without points, the database is read
    only after both guild and application badge lookup miss. Unknown names use
    the NPC placeholder rather than failing for a non-emoji reason.
    """
    badge = badge_emoji_for_name(guild, challenge_name)
    if badge is not None:
        return badge

    if points is None:
        challenge = Challenges.get_by_name(challenge_name)
        points = challenge["points"] if challenge is not None else 0

    return placeholder_emoji(guild, points)


def _rule_emoji(guild: discord.Guild, rule_name: str, value: int) -> str:
    prefix = RULE_PREFIXES.get(value, "plain")
    return str(emoji.require(guild, f"{prefix}_{rule_name}"))


def _format_rules(guild: discord.Guild, challenge: dict) -> str:
    parts = [
        _rule_emoji(guild, "rift", challenge["rule_rift"]),
        _rule_emoji(guild, "prerun_shop", challenge["rule_shop"]),
        _rule_emoji(guild, "stardust_shop", challenge["rule_stardust"]),
        RULE_DIVIDER,
        _rule_emoji(guild, "glitch_fragment", challenge["rule_glitch_fragments"]),
        _rule_emoji(guild, "tanking", challenge["rule_tanking"]),
        _rule_emoji(guild, "crucifix", challenge["rule_crucifix"]),
        _rule_emoji(guild, "revive", challenge["rule_revives"]),
    ]

    # Restricted lotus rules use the more specific lotus-doors icon.
    lotus_name = "lotus_doors" if challenge["rule_lotus"] == 2 else "lotus"
    parts.append(_rule_emoji(guild, lotus_name, challenge["rule_lotus"]))

    parts.extend(
        [
            RULE_DIVIDER,
            _rule_emoji(guild, "saving", challenge["rule_saving"]),
            _rule_emoji(guild, "multiplayer", challenge["rule_multiplayer"]),
        ]
    )

    admin_panel = challenge["rule_admin_panel"]
    if admin_panel in (3, 4):
        parts.extend([RULE_DIVIDER, _rule_emoji(guild, "admin_panel", admin_panel)])

    return "".join(parts)


def _format_rule_overrides(guild: discord.Guild, challenge: dict, base_challenge: dict) -> str:
    rule_order = (("rift", "rule_rift"), ("prerun_shop", "rule_shop"), ("stardust_shop", "rule_stardust"), ("glitch_fragment", "rule_glitch_fragments"), ("tanking", "rule_tanking"), ("crucifix", "rule_crucifix"), ("revive", "rule_revives"), ("lotus", "rule_lotus"), ("saving", "rule_saving"), ("multiplayer", "rule_multiplayer"), ("admin_panel", "rule_admin_panel"))
    parts = []

    for rule_name, column in rule_order:
        if challenge.get(column) == base_challenge.get(column):
            continue

        if column == "rule_lotus":
            rule_name = "lotus_doors" if challenge["rule_lotus"] == 2 else "lotus"

        parts.append(_rule_emoji(guild, rule_name, challenge[column]))

    return "".join(parts)


def _inherited_challenges(challenge: dict) -> list[dict]:
    inherited_challenges: list[dict] = []
    visited_branch_ids: set[int] = set()
    seen_inheritance_ids: set[int] = set()
    current = challenge

    while True:
        current_id = current["id"]
        if current_id in visited_branch_ids:
            raise ValueError("a cycle was detected in the upgrade links")

        visited_branch_ids.add(current_id)

        for inherited in Challenges.get_direct_children(current_id):
            if inherited["id"] in seen_inheritance_ids:
                continue

            seen_inheritance_ids.add(inherited["id"])
            inherited_challenges.append(inherited)

        parent_id = current.get("upgrade_of_id")
        if parent_id is None:
            break

        parent = Challenges.get(parent_id)
        if parent is None:
            raise ValueError(f"challenge {current['name']!r} links to missing challenge id `{parent_id}`")

        current = parent

    return inherited_challenges


def _format_difficulty(guild: discord.Guild, challenge: dict) -> str:
    challenge_type = challenge["challenge_type"]
    display_points: int | str = challenge["points"]

    if challenge_type == 0:
        icon = emoji.require(guild, "difficulty_0_npc")
        name = "joke badge"
    elif challenge_type in (-1, -2):
        icon = emoji.require(guild, "difficulty_1_legacy")
        name = "legacy badge" if challenge_type == -1 else "test challenge"
    else:
        difficulty = difficulty_for_points(challenge["points"])
        icon = emoji.require(guild, difficulty.emoji_name)
        name = difficulty.label

    point_label = "pt" if display_points == 1 else "pts"
    line = f"-# {icon} {display_points}{point_label} **{name}**"

    inherited_challenges = _inherited_challenges(challenge)
    if inherited_challenges:
        labels = [challenge_role_label(guild, inherited) for inherited in inherited_challenges]
        line += f" 〃 inherits {' '.join(labels)}"

    return line



def _get_challenge_branch(challenge: dict) -> tuple[dict, list[tuple[dict, int]], list[dict]]:
    # a directly requested legacy badge is intentionally standalone
    if challenge["challenge_type"] == -1:
        return challenge, [], []

    all_challenges = Challenges.get_all()
    by_id = {candidate["id"]: candidate for candidate in all_challenges}

    # asking for any upgrade behaves as though the base was requested
    root = challenge
    root_id: int = root["id"]
    seen: set[int] = set()

    while root.get("upgrade_of_id") is not None:
        if root["id"] in seen:
            raise ValueError("a cycle was detected in the upgrade links")

        seen.add(root_id)
        parent_id: int = root["upgrade_of_id"]
        parent = by_id.get(parent_id)

        if parent is None:
            raise ValueError(f"challenge `{root['name']}` links to missing challenge id `{parent_id}`")

        root = parent

    root_id: int = root["id"]
    children: dict[int, list[dict]] = {}
    for candidate in all_challenges:
        parent_id = candidate.get("upgrade_of_id")
        if parent_id is not None:
            children.setdefault(parent_id, []).append(candidate)

    for siblings in children.values():
        siblings.sort(key=lambda item: (item["points"], item["name"].casefold(), item["id"]))

    upgrades: list[tuple[dict, int]] = []
    legacy_badges: list[dict] = []
    visited = {root_id}

    def visit(parent: dict, depth: int) -> None:
        for child in children.get(parent["id"], []):
            if child["id"] in visited:
                raise ValueError("a cycle was detected in the upgrade links")

            visited.add(child["id"])

            if child["challenge_type"] == -1:
                legacy_badges.append(child)
                continue

            # appending before recursing guarantees parents appear first
            upgrades.append((child, depth))
            visit(child, depth + 1)

    visit(root, 1)
    legacy_badges.sort(key=lambda item: item["name"].casefold())

    return root, upgrades, legacy_badges


def _format_joke_badge_messages(guild: discord.Guild, challenge: dict) -> list[str]:
    proof = challenge["how_to_prove_singleplayer"].replace(r"\n", "\n").strip()
    requirements = (challenge.get("how_to_prove_multiplayer") or "").replace(r"\n", "\n").strip()

    messages = [
        _format_challenge_message(guild, challenge),
        "\n".join([
            "-# ** **",
            "## **        ** 🛡️ how to prove",
            proof or "*no proof instructions provided.*",
            "** **",
        ]),
    ]

    if requirements:
        messages.append("\n".join([
            "-# ** **",
            "## **        ** 🤏 specific requirements",
            requirements,
            "** **",
        ]))

    return messages


def _legacy_base_challenge(challenge: dict) -> dict:
    parent_id = challenge.get("upgrade_of_id")
    if parent_id is None:
        raise ValueError(f"legacy badge {challenge['name']!r} is not linked to a base challenge")

    base = Challenges.get(parent_id)
    if base is None:
        raise ValueError(f"legacy badge {challenge['name']!r} links to missing challenge id `{parent_id}`")

    visited = {challenge["id"]}
    while base.get("upgrade_of_id") is not None:
        if base["id"] in visited:
            raise ValueError("a cycle was detected in the upgrade links")

        visited.add(base["id"])
        parent_id = base["upgrade_of_id"]
        parent = Challenges.get(parent_id)
        if parent is None:
            raise ValueError(f"challenge {base['name']!r} links to missing challenge id `{parent_id}`")
        base = parent

    return base


def _format_legacy_badge_messages(guild: discord.Guild, challenge: dict) -> list[str]:
    base = _legacy_base_challenge(challenge)
    icon = challenge_icon(guild, challenge)
    original_name = challenge["description"].strip()
    base_label = challenge_role_label(guild, base)

    information = "\n".join([
        f"# {icon} {challenge['name']}",
        f"-# original challenge name: \"**{original_name}**\"",
        f"-# related to challenge branch {base_label}",
    ])

    owner_ids = ChallengeCompletionsTemp.get_for_challenge(challenge["id"])
    hall_lines = ["-# ** **", "# 🎉 hall of fame"]

    if owner_ids:
        if len(owner_ids) == 1:
            summary = "**only 1 person owns this legacy badge.**"
        else:
            summary = f"**only {len(owner_ids)} people own this legacy badge.**"

        hall_lines.append(f"{summary} list of owners:")
        hall_lines.append(" ".join(f"<@{user_id}>" for user_id in owner_ids))
    else:
        hall_lines.append("**no owners are recorded for this legacy badge.**")

    hall_lines.append("** **")

    history = challenge["how_to_prove_singleplayer"].replace(r"\n", "\n").strip()
    history_lines = ["-# ** **", "# 📚 history of this badge"]
    history_lines.extend((history or "*no history recorded.*").splitlines())

    return [information, "\n".join(hall_lines), "\n".join(history_lines)]


def _format_challenge_message(guild: discord.Guild, challenge: dict, *, upgrade_depth: int | None = None, base_challenge: dict | None = None) -> str:
    icon = challenge_icon(guild, challenge)
    heading = "##" if upgrade_depth is not None else "#"
    is_joke = challenge["challenge_type"] == 0
    is_upgrade = upgrade_depth is not None

    if is_upgrade and base_challenge is None:
        raise ValueError("an upgrade needs its base challenge for rule comparisons")

    heading_line = f"{heading} {icon} {challenge['name']}"
    if challenge.get("is_unobtainable") == 1:
        status_icon = str(emoji.require(guild, "no_warning"))
    elif challenge.get("special_notice") is not None:
        status_icon = str(emoji.require(guild, "restricted"))
    else:
        status_icon = None

    rule_overrides = ""
    if is_upgrade and not is_joke:
        rule_overrides = _format_rule_overrides(guild, challenge, base_challenge)

    if rule_overrides:
        heading_line += f" {rule_overrides}"
        if status_icon is not None:
            heading_line += f"{RULE_DIVIDER}{status_icon}"
            status_icon = None

    if status_icon is not None:
        heading_line += f" {status_icon}"

    description_text = challenge["description"].replace(r"\n", "\n")
    description = "\n".join(f"> {line}" for line in description_text.splitlines())

    lines = [heading_line]
    if description:
        lines.append(description)

    creator = challenge.get("challenge_creator")
    if creator:
        lines.append(f"-# by {creator}")

    if not is_joke and not is_upgrade:
        lines.append(f"# {_format_rules(guild, challenge)}")

        for field in ("extra_rule_dying", "extra_rules_other"):
            extra_rules = challenge.get(field)
            if extra_rules:
                extra_rules = extra_rules.replace(r"\n", "\n")
                lines.extend(extra_rules.splitlines())

        if challenge.get("extra_rule_dying"):
            lines.append("-# ** **")
    elif not is_joke:
        show_dying = challenge.get("extra_rule_dying") != base_challenge.get("extra_rule_dying")
        show_other = challenge.get("extra_rules_other") != base_challenge.get("extra_rules_other")

        if show_dying:
            extra_rules = challenge.get("extra_rule_dying")
            if extra_rules:
                lines.extend(extra_rules.replace(r"\n", "\n").splitlines())

        if show_other:
            extra_rules = challenge.get("extra_rules_other")
            if extra_rules:
                lines.extend(extra_rules.replace(r"\n", "\n").splitlines())

        # Without a displayed extra_rule_dying, the RNG section follows the
        # description/creator directly, with no additional spacing message.
        if show_dying and challenge.get("extra_rule_dying"):
            lines.append("-# ** **")

    if not is_joke:
        rng_type = challenge["rng_type"]
        rng_icon = RNG_EMOJIS.get(rng_type, RNG_EMOJIS[-1])
        rng_name = "unrated" if rng_type == -1 else RNG_NAMES.get(rng_type, "unknown")
        rng_line = f"-# {rng_icon} rng impact: **{rng_name}**"

        if challenge.get("rng_info"):
            rng_line += f" ({challenge['rng_info']})"

        lines.append(rng_line)
        lines.append(_format_difficulty(guild, challenge))
    else:
        npc_icon = emoji.require(guild, "difficulty_0_npc")
        joke_line = f"-# {npc_icon} 0pts **joke badge**"
        role = _find_challenge_role(guild, challenge)
        if role is not None:
            joke_line += f" 〃 {role.mention}"
        lines.append(joke_line)

    victor_count = len(ChallengeCompletionsTemp.get_for_challenge(challenge["id"]))

    if is_joke:
        completion_label = "badge owner" if victor_count == 1 else "badge owners"
    else:
        completion_label = "victor" if victor_count == 1 else "victors"

    if victor_count > 0:
        if is_joke:
            lines.append(f"-# 🎉 **{victor_count}** {completion_label}")
        else:
            first_victors = ChallengeCompletionsTemp.get_first_for_challenge(challenge["id"])

            if first_victors:
                first_label = "first victor" if len(first_victors) == 1 else "first victors"
                first_victor_text = " ".join(f"<@{row['user_id']}>" for row in first_victors)
            else:
                first_label = "first victor"
                first_victor_text = "*unknown*"

            lines.append(f"-# 🎉 **{victor_count}** {completion_label} 〃 {first_label}: {first_victor_text}")
    else:
        lines.append(f"-# 🎉 ***no** {completion_label} yet!*")
    return "\n".join(lines)


def _format_upgrades_messages(guild: discord.Guild, base_challenge: dict, upgrades: list[tuple[dict, int]], legacy_badges: list[dict]) -> list[str]:
    header_lines = ["-# ** **", "## **        ** ⬆️ upgrades"]

    def legacy_badge_label(legacy: dict) -> str:
        channel_id = legacy.get("linked_channel_id")
        channel = guild.get_channel(channel_id) if channel_id is not None else None
        return channel.mention if channel is not None else legacy["name"]

    if len(legacy_badges) == 1:
        header_lines.append(f"-# *this challenge has a legacy badge: **{legacy_badge_label(legacy_badges[0])}***")
    elif legacy_badges:
        labels = " ".join(legacy_badge_label(legacy) for legacy in legacy_badges)
        header_lines.append(f"-# *this challenge has legacy badges: {labels}*")

    if not upgrades:
        if not legacy_badges:
            header_lines.append("### *this challenge doesn't have any upgrades!*")

        header_lines.append("** **")
        return ["\n".join(header_lines), "** **", "** **"]

    star_lines = ["-# ** **"]
    later_lines: list[str] = []

    for upgrade, depth in upgrades:
        if depth == 1:
            star_lines.append("-# <:star_completion:1453452694592159925> ***STAR UPGRADE***")
            star_lines.append(_format_challenge_message(guild, upgrade, upgrade_depth=depth, base_challenge=base_challenge))
            star_lines.append("** **")
            continue

        if depth == 2:
            later_lines.append("-# ** **")
            later_lines.append("-# <:star_pure_completion:1453452636618752214> ***ULTIMATE UPGRADE***")
        else:
            later_lines.pop()
            later_lines.append("-# ** **")
            later_lines.append("-# <:leaderboard_top_1:1469760932950573117> ***WHAT THE FUCK IS THIS SHIT UPGRADE***")

        later_lines.append(_format_challenge_message(guild, upgrade, upgrade_depth=depth, base_challenge=base_challenge))
        later_lines.append("** **")

    later_message = "\n".join(later_lines) if later_lines else "** **"

    return ["\n".join(header_lines), "\n".join(star_lines), later_message]


def _find_challenge_role(guild: discord.Guild, challenge: dict) -> discord.Role | None:
    role_pattern = rf"{re.escape(challenge['name'])}\s*/\+?\d+/💠?"
    return next((candidate for candidate in guild.roles if re.fullmatch(role_pattern, candidate.name, flags=re.IGNORECASE)), None)


def challenge_role_label(guild: discord.Guild, challenge: dict) -> str:
    role = _find_challenge_role(guild, challenge)
    return role.mention if role is not None else f"**{challenge['name']}**"

def _format_proof_message(guild: discord.Guild, challenges: list[dict]) -> str:
    lines = [
        "-# ** **",
        "## **        ** 🛡️ how to prove",
    ]

    # Identical proof requirements are combined into one section.
    groups: dict[tuple[str, str], list[dict]] = {}

    for challenge in challenges:
        singleplayer = challenge["how_to_prove_singleplayer"]
        multiplayer = challenge["how_to_prove_multiplayer"]
        singleplayer = singleplayer.replace(r"\n", "\n").strip()
        multiplayer = multiplayer.replace(r"\n", "\n").strip()

        key = (singleplayer, multiplayer)
        groups.setdefault(key, []).append(challenge)

    # Names are only necessary when different proof sections exist.
    show_names = len(groups) > 1

    for (singleplayer, multiplayer), grouped_challenges in groups.items():
        if show_names:
            labels = [challenge_role_label(guild, challenge) for challenge in grouped_challenges]
            lines.append(f"- {', '.join(labels)}")

        lines.append(f"**singleplayer:** {singleplayer}")
        lines.append(f"**multiplayer:** {multiplayer}")
        lines.append("-# exceptions can be made in certain situations if the partial or incorrect proof provided is good enough to verify legitimacy of the completion")

    return "\n".join(lines)

def _format_special_notice_message(guild: discord.Guild, challenges: list[dict]) -> str:
    notices = []
    for challenge in challenges:
        notice = challenge.get("special_notice")
        if notice is not None:
            notice = notice.replace(r"\n", "\n")
            notices.append(notice)

    if all(notice is None for notice in notices):
        return "** **"

    lines = ["-# ** **", "# -----------------------------", "-# ** **"]
    first_notice = notices[0]

    # No challenge labels are needed when every challenge in the branch has
    # exactly the same notice.
    if first_notice is not None and all(notice == first_notice for notice in notices):
        lines.append(first_notice)
        return "\n".join(lines)

    groups: dict[str, list[dict]] = {}
    for challenge, notice in zip(challenges, notices, strict=True):
        if notice is not None:
            groups.setdefault(notice, []).append(challenge)

    for index, (notice, grouped_challenges) in enumerate(groups.items()):
        if index:
            lines.append("-# ** **")

        labels = [challenge_role_label(guild, challenge) for challenge in grouped_challenges]
        lines.append(f"# [[ {', '.join(labels)} ]]")
        lines.append(notice)

    return "\n".join(lines)











def difficulty_for_points(points: int) -> Difficulty:
    return next(difficulty for difficulty in DIFFICULTIES if difficulty.maximum_points is None or points <= difficulty.maximum_points)


def points_to_difficulty(points: int) -> int:
    """Compatibility helper for existing wardrobe code."""
    return difficulty_for_points(points).index


def badge_emoji_name(challenge_name: str) -> str:
    clean = (
        challenge_name.lower()
        .replace("'", "")
        .replace(",", "")
        .replace("!", "")
        .replace("?", "")
        .replace(" ", "_")
        .replace("-", "_")
    )
    return f"badge_{clean}"


def badge_emoji_for_name(guild: discord.Guild, challenge_name: str) -> emoji.EmojiObject | None:
    return emoji.find(guild, badge_emoji_name(challenge_name))

def placeholder_emoji(guild: discord.Guild, points: int) -> emoji.EmojiObject:
    difficulty = difficulty_for_points(points)
    return emoji.require(guild, difficulty.placeholder_name)

def challenge_icon(guild: discord.Guild, challenge: dict) -> emoji.EmojiObject:
    """Resolve an icon for an already-loaded challenge row."""
    badge = badge_emoji_for_name(guild, challenge["name"])
    if badge is not None:
        return badge

    stored_icon = challenge.get("icon_emoji")
    if stored_icon:
        try:
            return emoji.from_reference(guild, stored_icon)
        except emoji.EmojiNotFoundError:
            pass

    return placeholder_emoji(guild, challenge["points"])


def find_challenge(guild: discord.Guild, query: str) -> dict | None:
    query = query.strip()

    if query.isdigit():
        challenge = Challenges.get(int(query))
        if challenge is not None:
            return challenge

    challenge = Challenges.get_by_name(query)
    if challenge is not None:
        return challenge

    role_mention = re.fullmatch(r"<@&(\d+)>", query)
    if role_mention:
        role = guild.get_role(int(role_mention.group(1)))
    else:
        role = next((candidate for candidate in guild.roles if candidate.name.casefold() == query.casefold()), None)

    role_name = role.name if role is not None else query
    folded_role_name = role_name.casefold()

    # prefer the longest matching challenge name in case one challenge's name is contained within another challenge's name
    matches = [candidate for candidate in Challenges.get_all() if candidate["name"].casefold() in folded_role_name]
    return max(matches, key=lambda candidate: len(candidate["name"]), default=None)


def format_challenge(guild: discord.Guild, challenge: dict) -> list[str]:
    if challenge["challenge_type"] == 0:
        return _format_joke_badge_messages(guild, challenge)
    if challenge["challenge_type"] == -1:
        return _format_legacy_badge_messages(guild, challenge)

    root, upgrades, legacy_badges = _get_challenge_branch(challenge)
    branch = [root, *(upgrade for upgrade, _ in upgrades)]
    upgrade_messages = _format_upgrades_messages(guild, root, upgrades, legacy_badges)

    return [_format_challenge_message(guild, root), *upgrade_messages, _format_proof_message(guild, branch), _format_special_notice_message(guild, branch)]


def format_single_challenge(guild: discord.Guild, challenge: dict) -> list[str]:
    if challenge["challenge_type"] == 0:
        return _format_joke_badge_messages(guild, challenge)
    if challenge["challenge_type"] == -1:
        return _format_legacy_badge_messages(guild, challenge)

    return [_format_challenge_message(guild, challenge), _format_proof_message(guild, [challenge]), _format_special_notice_message(guild, [challenge])]





async def sync_linked_challenge(bot: commands.Bot, challenge: dict) -> str:
    challenge_id = challenge["id"]
    challenge = Challenges.get(challenge_id)
    if challenge is None:
        raise ValueError(f"challenge id {challenge_id} no longer exists")

    initial_channel_id = challenge.get("linked_channel_id")
    if initial_channel_id is None:
        return "unlinked"

    lock = _linked_sync_locks.setdefault(initial_channel_id, asyncio.Lock())


    async with lock:
        # Never rely on message IDs from a potentially stale function argument.
        challenge = Challenges.get(challenge_id)
        if challenge is None:
            raise ValueError(f"challenge id {challenge_id} no longer exists")

        channel_id = challenge.get("linked_channel_id")
        if channel_id is None:
            return "unlinked"
        if channel_id != initial_channel_id:
            return await sync_linked_challenge(bot, challenge)

        if bot.user is None:
            raise RuntimeError("the bot user is not available yet")

        channel = bot.get_channel(channel_id)
        if channel is None:
            channel = await bot.fetch_channel(channel_id)

        if not isinstance(channel, discord.TextChannel):
            raise ValueError(f"linked channel {channel_id} is not an accessible text channel")

        linked_challenges = [candidate for candidate in Challenges.get_all() if candidate.get("linked_channel_id") == channel_id]

        def save_message_ids(message_ids: list[int | None]) -> None:
            values = dict(zip(_LINKED_MESSAGE_COLUMNS, message_ids))
            for linked_challenge in linked_challenges:
                Challenges.update(linked_challenge["id"], **values)

        contents = format_challenge(channel.guild, challenge)
        if not 1 <= len(contents) <= 6:
            raise ValueError(f"{challenge['name']!r} formatted into {len(contents)} messages; expected between 1 and 6")

        oversized = [index for index, content in enumerate(contents, start=1) if len(content) > 4000]
        if oversized:
            raise ValueError(f"cannot sync {challenge['name']!r}; message(s) {', '.join(map(str, oversized))} exceed Discord's 4000-character limit")

        stored_id_sets = [[linked_challenge.get(column) for column in _LINKED_MESSAGE_COLUMNS] for linked_challenge in linked_challenges]
        stored_ids = max(stored_id_sets, key=lambda ids: max((message_id or 0 for message_id in ids), default=0), default=[None] * 6)

        save_message_ids(stored_ids)

        expected_ids = stored_ids[:len(contents)]
        tracked_ids = [message_id for message_id in stored_ids if message_id is not None]
        fetched: dict[int, discord.Message] = {}
        missing = any(message_id is None for message_id in expected_ids)

        for message_id in tracked_ids:
            try:
                message = await channel.fetch_message(message_id)
            except discord.NotFound:
                missing = True
                continue

            # Never modify somebody else's message, even if its ID somehow ended
            # up in this challenge's database row.
            if message.author.id != bot.user.id:
                raise ValueError(f"refusing to modify tracked message {message_id} in {channel.mention}: it was not sent by this bot")

            fetched[message_id] = message

        async def repost() -> str:
            # Collect before deleting so iteration over channel history is not affected
            # by deletion. Only messages authored by this bot are included.
            owned_messages = [message async for message in channel.history(limit=None, oldest_first=True) if message.author.id == bot.user.id]

            for message in owned_messages:
                try:
                    await message.delete()
                except discord.NotFound:
                    print(f"{message.id} in {message.channel.name} not found for deletion")

            # Permission or API errors intentionally propagate: do not post replacements
            # if old messages could not be removed.
            new_ids = [None, None, None, None, None, None]

            for index, content in enumerate(contents):
                message = await channel.send(content, allowed_mentions=discord.AllowedMentions.none())
                new_ids[index] = message.id

                # Save after every post so an interrupted sync can recover.
                save_message_ids(new_ids)

            return "posted"

        if missing:
            return await repost()

        try:
            for message_id, content in zip(expected_ids, contents):
                await fetched[message_id].edit(content=content, allowed_mentions=discord.AllowedMentions.none())
        except discord.NotFound:
            return await repost()

        for stale_id in stored_ids[len(contents):]:
            if stale_id is not None and stale_id in fetched:
                try:
                    await fetched[stale_id].delete()
                except discord.NotFound:
                    pass

        final_ids = expected_ids + [None] * (6 - len(expected_ids))
        save_message_ids(final_ids)
        return "updated"


async def sync_all_linked_challenges(bot: commands.Bot) -> dict[str, int]:
    results = {"posted": 0, "updated": 0, "failed": 0}
    synced_channel_ids: set[int] = set()

    for challenge in Challenges.get_all():
        channel_id = challenge.get("linked_channel_id")
        if channel_id is None or channel_id in synced_channel_ids:
            continue

        synced_channel_ids.add(channel_id)

        try:
            status = await sync_linked_challenge(bot, challenge)
        except Exception:
            results["failed"] += 1
            print("failed to sync linked challenge", challenge.get("name"), challenge.get("id"))
            raise
        else:
            results[status] = results.get(status, 0) + 1

    return results
