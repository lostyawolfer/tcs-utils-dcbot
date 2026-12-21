"""ChallengesCog — the .create_challenge admin command.

Hosts the role-creation flow that spawns the three roles for a new challenge
(badge, display badge, pingable) and slots them into their server categories.
"""
import logging
import re
from dataclasses import dataclass
import discord
from discord.ext import commands
import time
from modules.badges import badge_emoji_for_name, get_challenge_emoji
from .points import SECONDS_PER_MONTH, format_badge_embed, format_number, get_worn_challenge
import database.controller
from database.controller import Challenges, ChallengeCompletionsTemp, Members
from modules import general
from modules.badges import badge_emoji_for_name
from modules.points import parse_challenge_role
from database.controller import Challenges, ChallengeCompletionsTemp
from sqlite3 import IntegrityError as SQLiteIntegrityError

log = logging.getLogger(__name__)


# ── legacy / unused helpers (preserved for parity with pre-refactor code) ───

CHALLENGE_ROLE_CATEGORIES = {
    "badge":     "badges",       # fragment of your badges category name
    "display":   "display",      # fragment of your display badge category name
    "pingable":  "pingable",     # fragment of your pingable/interested category name
}


def _find_category_role(
    guild: discord.Guild, name_fragment: str
) -> discord.Role | None:
    """Find a category role whose name contains name_fragment (case-insensitive)."""
    for role in guild.roles:
        if role.name.startswith("──╱") and name_fragment.lower() in role.name.lower():
            return role
    return None


def _get_category_bottom_position(
    guild: discord.Guild, category_role: discord.Role
) -> int:
    """
    Return the position a new role should be placed at — just above the
    'none' role in the category, or just above the next category/floor.
    Roles are ordered lowest position = bottom in Discord's hierarchy.
    """
    sorted_roles = sorted(guild.roles, key=lambda r: r.position, reverse=True)

    in_category = False
    last_position = category_role.position

    for role in sorted_roles:
        if role.id == category_role.id:
            in_category = True
            continue

        if not in_category:
            continue

        # hit another category or @everyone → stop
        if role.name.startswith("──╱") or role.is_default():
            break

        last_position = role.position

    # place at the very bottom of this category (lowest position within it)
    return max(last_position - 1, 1)


# ── constants + active helpers ──────────────────────────────────────────────

CATEGORY_BADGES = "──╱ badges ╱"
CATEGORY_DISPLAY = "──╱ display badge ╱"
CATEGORY_PINGABLE = "──╱ pingable challenge list ╱"

HEADER_PREFIX = "──╱"
EMPTY_DIVIDER_NAME = ""

POINTS_RE = re.compile(r"/\+?(\d+)(?:/|$)")


@dataclass(frozen=True)
class ChallengeVisuals:
    badge_prefix: str
    pingable_suffix: str
    icon_emoji_name: str
    primary: int | None = None
    secondary: int | None = None
    tertiary: int | None = None


def _visuals_for_points(points: int) -> ChallengeVisuals:
    # always assume base challenge -> green circle
    if points == 0:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_npc",
            primary=0x3498DB,
        )
    if 1 <= points <= 2:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_normal",
            primary=0x42AC6E,
        )
    if 3 <= points <= 4:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_hard",
            primary=0x37B86D,
            secondary=0x8CD450,
        )
    if 5 <= points <= 7:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_insane",
            primary=0xBE7A3A,
            secondary=0xF5C34F,
        )
    if 8 <= points <= 10:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_extreme",
            primary=0xAA3B3B,
            secondary=0xFF4848,
        )
    if 11 <= points <= 13:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_brutal",
            primary=0x7D5FCF,
            secondary=0xCB62F5,
        )
    if 14 <= points <= 17:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_maso",
            primary=0x51F37C,
            secondary=0x8943F5,
        )
    if 18 <= points <= 23:
        return ChallengeVisuals(
            badge_prefix="💠🟢",
            pingable_suffix="💠",
            icon_emoji_name="badge_placeholder_custom_leg",
            primary=0x69ADFF,
            secondary=0xEC97FF,
        )

    # 24+: holographic preset
    return ChallengeVisuals(
        badge_prefix="💠🟢",
        pingable_suffix="💠",
        icon_emoji_name="badge_placeholder_custom_godlike",
        primary=11127295,
        secondary=16759788,
        tertiary=16761760,
    )


def _roles_top_to_bottom(guild: discord.Guild) -> list[discord.Role]:
    return sorted(guild.roles, key=lambda r: r.position, reverse=True)


def _is_header_role(role: discord.Role) -> bool:
    return role.name.startswith(HEADER_PREFIX)


def _find_header_role(guild: discord.Guild, fragment: str) -> discord.Role | None:
    for role in _roles_top_to_bottom(guild):
        if fragment in role.name:
            return role
    return None


def _block_bounds(guild: discord.Guild, header: discord.Role) -> tuple[int, int]:
    """
    Returns:
        (upper_exclusive, lower_exclusive)

    Roles visually inside the section satisfy:
        lower_exclusive < role.position < upper_exclusive
    """
    headers = [r for r in _roles_top_to_bottom(guild) if _is_header_role(r)]
    index = headers.index(header)

    next_header = headers[index + 1] if index + 1 < len(headers) else None
    upper_exclusive = header.position
    lower_exclusive = next_header.position if next_header else 0
    return upper_exclusive, lower_exclusive


def _roles_in_block(guild: discord.Guild, header: discord.Role) -> list[discord.Role]:
    upper_exclusive, lower_exclusive = _block_bounds(guild, header)
    return [
        role
        for role in _roles_top_to_bottom(guild)
        if lower_exclusive < role.position < upper_exclusive
    ]


def _custom_divider_and_roles(
    guild: discord.Guild, header: discord.Role
) -> tuple[discord.Role | None, list[discord.Role]]:
    """
    Returns:
        (divider_role, custom_roles_top_to_bottom)

    Assumes the section layout is:
        official roles
        empty divider role
        custom roles
    """
    roles = _roles_in_block(guild, header)

    divider_index = None
    for i, role in enumerate(roles):
        if role.name == EMPTY_DIVIDER_NAME:
            divider_index = i
            break

    if divider_index is None:
        return None, []

    divider = roles[divider_index]
    custom_roles = roles[divider_index + 1 :]
    return divider, custom_roles


def _extract_points(role_name: str) -> int:
    match = POINTS_RE.search(role_name)
    if not match:
        return -1
    return int(match.group(1))


def _custom_sort_key(role: discord.Role) -> tuple[int, str]:
    return (-_extract_points(role.name), role.name.casefold())


async def _emoji_bytes_by_name(guild: discord.Guild, emoji_name: str) -> bytes | None:
    emoji = discord.utils.get(guild.emojis, name=emoji_name)
    if emoji is None:
        return None

    try:
        return await emoji.read()
    except discord.HTTPException:
        return None


async def _apply_visuals_to_role(
    role: discord.Role,
    visuals: ChallengeVisuals,
    *,
    reason: str,
) -> None:
    kwargs = {
        "colour": discord.Colour(visuals.primary) if visuals.primary is not None else None,
        "secondary_colour": (
            discord.Colour(visuals.secondary)
            if visuals.secondary is not None
            else None
        ),
        "tertiary_colour": (
            discord.Colour(visuals.tertiary)
            if visuals.tertiary is not None
            else None
        ),
        "reason": reason,
    }

    # remove None values except reason
    kwargs = {k: v for k, v in kwargs.items() if v is not None or k == "reason"}
    await role.edit(**kwargs)


async def _place_custom_roles(
    guild: discord.Guild,
    header: discord.Role,
    final_custom_roles_top_to_bottom: list[discord.Role],
    *,
    reason: str,
) -> None:
    """
    Rebuild the custom subsection under `header`.

    This version does not assume there is a pre-existing free slot.
    It assigns the final custom roles to the positions immediately below
    the divider, pushing whatever needs to move.
    """
    divider, existing_custom = _custom_divider_and_roles(guild, header)
    if divider is None:
        raise RuntimeError(
            f"Could not find empty divider in section `{header.name}`"
        )

    # The current custom subsection already occupies these positions.
    # We reuse those positions, and if one of the roles is new/outside the block,
    # Discord will shift positions accordingly when applying the map.
    current_positions_top_to_bottom = [role.position for role in existing_custom]

    if len(final_custom_roles_top_to_bottom) != len(current_positions_top_to_bottom) + 1:
        raise RuntimeError(
            "Internal mismatch while rebuilding custom subsection"
        )

    # Insert the new role by using the divider-adjacent top position and then
    # the remaining existing custom positions below it.
    target_positions_top_to_bottom = [divider.position - 1] + current_positions_top_to_bottom

    position_map = {
        role: pos
        for role, pos in zip(
            final_custom_roles_top_to_bottom,
            target_positions_top_to_bottom,
            strict=True,
        )
    }

    await guild.edit_role_positions(position_map, reason=reason)




RULE_DIVIDER = "<:rule_divider:1571680748463726652>"

RULE_PREFIXES = {
    -1: "plain",
    0: "n_a",
    1: "no",
    2: "restricted",
    3: "yes",
    4: "required",
}

DIFFICULTY_EMOJIS = {
    "npc": "<:difficulty_0_npc:1493380457935667340>",
    "normal": "<:difficulty_1_normal:1574371177554640956>",
    "hard": "<:difficulty_2_hard:1574371181165809694>",
    "insane": "<:difficulty_3_insane:1574371184747872457>",
    "extreme": "<:difficulty_4_extreme:1578499557455560745>",
    "brutal": "<:difficulty_5_brutal:1574371200447029318>",
    "masochistic": "<:difficulty_6_masochistic:1574371204188606594>",
    "legendary": "<:difficulty_7_legendary:1574371208093245530>",
    "godlike": "<:difficulty_8_godlike:1574371210941308928>",
    "legacy": "<:difficulty_1_legacy:1574449183547728002>",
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


def _guild_emoji(guild: discord.Guild, name: str) -> str:
    emoji = discord.utils.get(guild.emojis, name=name)
    if emoji is None:
        raise ValueError(f"missing server emoji: `{name}`")
    return str(emoji)


def _challenge_icon(guild: discord.Guild, challenge_name: str, stored_icon: str | None) -> str | None:
    badge_emoji = badge_emoji_for_name(guild, challenge_name)
    if badge_emoji is not None:
        return str(badge_emoji)
    if not stored_icon:
        return _guild_emoji(guild, "badge_placeholder_custom_npc")

    stored_icon = stored_icon.strip()
    if re.fullmatch(r"<a?:[A-Za-z0-9_]+:\d+>", stored_icon):
        return stored_icon

    if stored_icon.isdigit():
        emoji = discord.utils.get(guild.emojis, id=int(stored_icon))
        if emoji is not None:
            return str(emoji)

    return _guild_emoji(guild, stored_icon)


def _rule_emoji(guild: discord.Guild, rule_name: str, value: int) -> str:
    prefix = RULE_PREFIXES.get(value, "plain")
    return _guild_emoji(guild, f"{prefix}_{rule_name}")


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


def _difficulty(points: int) -> tuple[str, str, str]:
    if points <= 0:
        return DIFFICULTY_EMOJIS["npc"], "0", "NPC"
    if points <= 2:
        return DIFFICULTY_EMOJIS["normal"], str(points), "normal"
    if points <= 4:
        return DIFFICULTY_EMOJIS["hard"], str(points), "hard"
    if points <= 7:
        return DIFFICULTY_EMOJIS["insane"], str(points), "insane"
    if points <= 10:
        return DIFFICULTY_EMOJIS["extreme"], str(points), "extreme"
    if points <= 13:
        return DIFFICULTY_EMOJIS["brutal"], str(points), "brutal"
    if points <= 17:
        return DIFFICULTY_EMOJIS["masochistic"], str(points), "masochistic"
    if points <= 23:
        return DIFFICULTY_EMOJIS["legendary"], str(points), "legendary"
    return DIFFICULTY_EMOJIS["godlike"], "24+", "godlike"


def _format_difficulty(
    challenge: dict, *, show_upgrade: bool = True
) -> str:
    challenge_type = challenge["challenge_type"]
    points = challenge["points"]

    if challenge_type == 0:
        emoji, name = DIFFICULTY_EMOJIS["npc"], "joke badge"
    elif challenge_type == -1:
        emoji, name = DIFFICULTY_EMOJIS["legacy"], "legacy badge"
    elif challenge_type == -2:
        emoji, name = DIFFICULTY_EMOJIS["legacy"], "test challenge"
    else:
        emoji, points, name = _difficulty(points)

    point_label = "pt" if points == 1 else "pts"
    line = f"-# {emoji} {points}{point_label} **{name}**"

    upgrade_of_id = challenge.get("upgrade_of_id")
    if show_upgrade and upgrade_of_id is not None:
        parent = Challenges.get(upgrade_of_id)
        if parent is not None:
            line += f" 〃 upgrade of **{parent['name']}**"

    return line


PROOF_FOOTER = "-# exceptions can be made in certain situations if the partial or incorrect proof provided is good enough to verify legitimacy of the completion"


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

            # Appending before recursing guarantees parents appear first.
            upgrades.append((child, depth))
            visit(child, depth + 1)

    visit(root, 1)
    legacy_badges.sort(key=lambda item: item["name"].casefold())

    return root, upgrades, legacy_badges


def _format_challenge_message(guild: discord.Guild, challenge: dict, *, upgrade_depth: int | None = None, base_challenge: dict | None = None) -> str:
    icon = _challenge_icon(guild, challenge["name"], challenge.get("icon_emoji"))
    heading = "##" if upgrade_depth is not None else "#"
    is_joke = challenge["challenge_type"] == 0
    is_upgrade = upgrade_depth is not None

    if is_upgrade and base_challenge is None:
        raise ValueError("an upgrade needs its base challenge for rule comparisons")

    heading_line = f"{heading} {icon} {challenge['name']}"
    if challenge.get("is_unobtainable") == 1:
        status_icon = _guild_emoji(guild, "no_warning")
    elif challenge.get("special_notice") is not None:
        status_icon = _guild_emoji(guild, "restricted")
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
        lines.append(_format_difficulty(challenge, show_upgrade=False))
    else:
        lines.append(f"-# {DIFFICULTY_EMOJIS['npc']} 0pts **joke badge**")

    victor_count = len(ChallengeCompletionsTemp.get_for_challenge(challenge["id"]))

    if is_joke:
        completion_label = "badge owner" if victor_count == 1 else "badge owners"
    else:
        completion_label = "victor" if victor_count == 1 else "victors"

    if victor_count > 0:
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


def _format_upgrades_message(guild: discord.Guild, base_challenge: dict, upgrades: list[tuple[dict, int]], legacy_badges: list[dict]) -> str:
    lines = ["-# ** **", "## **        ** ⬆️ upgrades"]

    if len(legacy_badges) == 1:
        lines.append(f"-# *this challenge has a legacy badge: {legacy_badges[0]['name']}*")
    elif legacy_badges:
        names = ", ".join(legacy["name"] for legacy in legacy_badges)
        lines.append(f"-# *this challenge has legacy badges: {names}*")

    if not upgrades and not legacy_badges:
        lines.append("### *this challenge doesn't have any upgrades!*")

    lines.append("-# ** **")

    for upgrade, depth in upgrades:
        if depth == 1:
            lines.append("-# <:star_completion:1453452694592159925> ***STAR UPGRADE***")
        elif depth == 2:
            lines.append("** **")
            lines.append("-# <:star_pure_completion:1453452636618752214> ***ULTIMATE UPGRADE***")
        else:
            lines.append("** **")
            lines.append("-# <:leaderboard_top_1:1469760932950573117> ***WHAT THE FUCK IS THIS SHIT UPGRADE***")
        lines.append(_format_challenge_message(guild, upgrade, upgrade_depth=depth, base_challenge=base_challenge))

    return "\n".join(lines)


def _challenge_role_label(guild: discord.Guild, challenge: dict) -> str:
    role_pattern = rf"{re.escape(challenge['name'])}\s*/\d+/"
    role = next((candidate for candidate in guild.roles if re.fullmatch(role_pattern, candidate.name, flags=re.IGNORECASE)), None)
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
            labels = [_challenge_role_label(guild, challenge) for challenge in grouped_challenges]
            lines.append(f"- {', '.join(labels)}")

        lines.append(f"**singleplayer:** {singleplayer}")
        lines.append(f"**multiplayer:** {multiplayer}")
        lines.append(PROOF_FOOTER)

    return "\n".join(lines)


def _format_special_notice_message(guild: discord.Guild, challenges: list[dict]) -> str:
    notices = [challenge.get("special_notice") for challenge in challenges]

    if all(notice is None for notice in notices):
        return "-# ** **"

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

        labels = [_challenge_role_label(guild, challenge) for challenge in grouped_challenges]
        lines.append(f"# [[ {', '.join(labels)} ]]")
        lines.append(notice)

    return "\n".join(lines)


def _format_challenge(guild: discord.Guild, challenge: dict) -> list[str]:
    root, upgrades, legacy_badges = _get_challenge_branch(challenge)
    branch = [root, *(upgrade for upgrade, _ in upgrades)]

    return [_format_challenge_message(guild, root), _format_upgrades_message(guild, root, upgrades, legacy_badges), _format_proof_message(guild, branch), _format_special_notice_message(guild, branch)]

def _find_challenge(guild: discord.Guild, query: str) -> dict | None:
    query = query.strip()

    if query.isdigit():
        challenge = Challenges.get(int(query))
        if challenge is not None:
            return challenge

    challenge = Challenges.get_by_name(query)
    if challenge is not None:
        return challenge

    role = None
    role_mention = re.fullmatch(r"<@&(\d+)>", query)
    if role_mention:
        role = guild.get_role(int(role_mention.group(1)))
    else:
        role = next((candidate for candidate in guild.roles if candidate.name.casefold() == query.casefold()), None)

    role_name = role.name if role is not None else query
    folded_role_name = role_name.casefold()

    # Prefer the longest matching challenge name in case one challenge's name
    # is contained within another challenge's name.
    matches = [candidate for candidate in Challenges.get_all() if candidate["name"].casefold() in folded_role_name]
    return max(matches, key=lambda candidate: len(candidate["name"]), default=None)




def parse_challenge_rules(rules: str) -> dict[str, int]:
    _rule_emoji_pattern = re.compile(r"<:([A-Za-z0-9_]+):(\d+)>")
    _rule_divider_pattern = re.compile(r"<:rule_divider:\d+>")

    _rule_prefixes = {
        "n_a": 0,
        "no": 1,
        "restricted": 2,
        "yes": 3,
        "required": 4,
    }

    _rule_columns = {
        "rift": "rule_rift",
        "prerun_shop": "rule_shop",
        "stardust_shop": "rule_stardust",
        "revive": "rule_revives",
        "lotus": "rule_lotus",
        "lotus_doors": "rule_lotus",
        "glitch_fragment": "rule_glitch_fragments",
        "tanking": "rule_tanking",
        "crucifix": "rule_crucifix",
        "saving": "rule_saving",
        "multiplayer": "rule_multiplayer",
        "admin_panel": "rule_admin_panel",
    }

    remaining = _rule_divider_pattern.sub("", rules)
    fields: dict[str, int] = {}
    position = 0
    found_emoji = False

    for match in _rule_emoji_pattern.finditer(remaining):
        # Reject arbitrary text between emoji, but allow whitespace.
        if remaining[position : match.start()].strip():
            raise ValueError("rules may only contain rule emoji and dividers")

        found_emoji = True
        emoji_name = match.group(1)

        for prefix, value in _rule_prefixes.items():
            rule_prefix = f"{prefix}_"
            if emoji_name.startswith(rule_prefix):
                rule_name = emoji_name[len(rule_prefix) :]
                break
        else:
            position = match.end()
            continue
            #raise ValueError(f"unknown rule emoji: `{emoji_name}`")

        column = _rule_columns.get(rule_name)
        if column is None:
            raise ValueError(f"unsupported challenge rule: `{emoji_name}`")

        previous_value = fields.get(column)
        if previous_value is not None and previous_value != value:
            raise ValueError(f"conflicting emoji were provided for `{column}`")

        fields[column] = value
        position = match.end()

    if remaining[position:].strip():
        raise ValueError("rules may only contain rule emoji and dividers")

    if not found_emoji:
        raise ValueError("provide at least one rule emoji")

    return fields








#############################################################






@dataclass
class _ImportedChallenge:
    fields: dict
    parent_index: int | None = None


def _imported_challenge_name(heading: str) -> str:
    match = re.match(
        r"^##?\s+(?:<a?:[A-Za-z0-9_]+:\d+>\s+)?(.+?)\s*$",
        heading,
    )
    if match is None:
        raise ValueError(f"invalid challenge heading: {heading!r}")

    name = re.sub(
        r"(?:\s*<a?:[A-Za-z0-9_]+:\d+>)+\s*$",
        "",
        match.group(1),
    ).strip()

    if name.startswith("**") and name.endswith("**"):
        name = name[2:-2].strip()

    if not name:
        raise ValueError("encountered a challenge with an empty name")

    return name


def _parse_imported_challenge(lines: list[str]) -> dict:
    fields = {"name": _imported_challenge_name(lines[0])}
    trailing_rule_emojis = re.search(r"((?:\s*<a?:[A-Za-z0-9_]+:\d+>)+)\s*$", lines[0])
    if trailing_rule_emojis is not None:
        rule_text = re.sub(r"<a?:(?:restricted|no_warning):\d+>", "", trailing_rule_emojis.group(1))
        if rule_text.strip():
            try:
                fields.update(parse_challenge_rules(rule_text))
            except ValueError as error:
                    raise ValueError(f"{fields['name']!r}: {error}") from error

    description_lines = []
    extra_rules = []

    rng_names = {
        name.casefold(): value for value, name in RNG_NAMES.items()
    }
    rng_names.update({"unrated": -1, "unknown": -1})

    for raw_line in lines[1:]:
        line = raw_line.strip()

        if not line or line in {"-# ** **", "** **"}:
            continue

        if "STAR UPGRADE" in line or "ULTIMATE UPGRADE" in line:
            continue

        if raw_line.startswith(">"):
            description_lines.append(raw_line[1:].lstrip())
            continue

        if line.startswith("-# by "):
            fields["challenge_creator"] = line[6:].strip()
            continue

        if line.startswith("# "):
            try:
                fields.update(parse_challenge_rules(line[2:]))
            except ValueError as error:
                raise ValueError(
                    f"{fields['name']!r}: {error}"
                ) from error
            continue

        rng_match = re.search(r"rng impact:\s+\*\*([^*]+)\*\*(?:\s+\((.*)\))?\s*$", line, re.IGNORECASE)

        if rng_match is not None:
            rng_name = rng_match.group(1).strip().casefold()
            if rng_name not in rng_names:
                raise ValueError(
                    f"{fields['name']!r} has unknown RNG impact "
                    f"{rng_match.group(1)!r}"
                )

            fields["rng_type"] = rng_names[rng_name]
            if rng_match.group(2):
                fields["rng_info"] = rng_match.group(2).strip()
            continue

        difficulty_match = re.match(r"^-#\s+<a?:difficulty_[^>]+>\s+(\d+)\+?pts?\b", line, re.IGNORECASE)
        if difficulty_match is not None:
            fields["points"] = int(difficulty_match.group(1))
            continue

        if line.startswith("-# 🎉"):
            # Completion counts and first victors are display data, not
            # fields on the challenges table.
            continue

        if line.startswith("<:info:"):
            # There is no dedicated column for notes such as average run
            # time, so retain them as part of the description.
            description_lines.append(line)
            continue

        if line.startswith("-#"):
            extra_rules.append(line)
            continue

        raise ValueError(
            f"could not parse this line in {fields['name']!r}: {line!r}"
        )

    if not description_lines:
        raise ValueError(f"{fields['name']!r} has no description")

    if "points" not in fields:
        raise ValueError(f"{fields['name']!r} has no difficulty line")

    fields["description"] = "\n".join(description_lines)

    if extra_rules:
        fields["extra_rule_dying"] = extra_rules[0]
        if len(extra_rules) > 1:
            fields["extra_rules_other"] = "\n".join(extra_rules[1:])

    return fields


def _parse_imported_upgrades(
    content: str,
) -> list[tuple[dict, bool]]:
    lines = content.splitlines()
    starts = [
        index
        for index, line in enumerate(lines)
        if re.match(r"^##\s+<a?:", line)
    ]

    upgrades = []

    for position, start in enumerate(starts):
        end = (
            starts[position + 1]
            if position + 1 < len(starts)
            else len(lines)
        )
        fields = _parse_imported_challenge(lines[start:end])

        is_ultimate = False
        for previous_line in reversed(lines[:start]):
            if "ULTIMATE UPGRADE" in previous_line:
                is_ultimate = True
                break
            if "STAR UPGRADE" in previous_line:
                break

        upgrades.append((fields, is_ultimate))

    return upgrades


def _parse_imported_proofs(content: str, count: int) -> list[dict]:
    lines = content.splitlines()
    starts = [
        index
        for index, line in enumerate(lines)
        if line.strip().startswith("###")
    ]

    if not starts:
        starts = [0]

    sections = []

    for position, start in enumerate(starts):
        end = (
            starts[position + 1]
            if position + 1 < len(starts)
            else len(lines)
        )
        chunk = lines[start:end]
        heading = chunk[0].strip() if chunk[0].strip().startswith("###") else ""

        singleplayer_lines = []
        multiplayer_lines = []
        target = None

        for raw_line in chunk:
            line = raw_line.strip()

            if line.startswith("**singleplayer:**"):
                target = singleplayer_lines
                target.append(line[len("**singleplayer:**") :].strip())
            elif line.startswith("**multiplayer:**"):
                target = multiplayer_lines
                target.append(line[len("**multiplayer:**") :].strip())
            elif line.startswith("-# exceptions"):
                target = None
            elif (
                target is not None
                and line
                and not line.startswith("###")
            ):
                target.append(line)

        singleplayer = "\n".join(singleplayer_lines).strip()
        multiplayer = "\n".join(multiplayer_lines).strip()

        if not singleplayer or not multiplayer:
            raise ValueError("a proof section is missing single/multiplayer")

        # In the existing channel format, each role or bold challenge name
        # in a proof heading represents one challenge covered by that section.
        section_size = len(re.findall(r"<@&\d+>", heading))
        if section_size == 0 and heading:
            section_size = len(re.findall(r"\*\*.+?\*\*", heading))

        sections.append(
            {
                "how_to_prove_singleplayer": singleplayer,
                "how_to_prove_multiplayer": multiplayer,
                "size": section_size,
            }
        )

    if len(sections) == 1:
        section = sections[0]
        return [
            {
                "how_to_prove_singleplayer": section[
                    "how_to_prove_singleplayer"
                ],
                "how_to_prove_multiplayer": section[
                    "how_to_prove_multiplayer"
                ],
            }
            for _ in range(count)
        ]

    section_sizes = [section["size"] for section in sections]
    if 0 in section_sizes or sum(section_sizes) != count:
        raise ValueError(
            "could not match the proof sections to the challenges; "
            "each proof heading must contain one role or bold name "
            "per challenge it covers"
        )

    proofs = []
    for section in sections:
        proof = {
            "how_to_prove_singleplayer": section[
                "how_to_prove_singleplayer"
            ],
            "how_to_prove_multiplayer": section[
                "how_to_prove_multiplayer"
            ],
        }
        proofs.extend(proof.copy() for _ in range(section["size"]))

    return proofs


def _parse_imported_special_notices(content: str, entries: list[_ImportedChallenge], guild: discord.Guild) -> list[str | None]:
    notices: list[str | None] = [None] * len(entries)
    lines = content.splitlines()

    def trim_spacing(section_lines: list[str]) -> list[str]:
        start = 0
        end = len(section_lines)
        spacing_lines = {"", "-# ** **", "** **"}

        while start < end and section_lines[start].strip() in spacing_lines:
            start += 1
        while end > start and section_lines[end - 1].strip() in spacing_lines:
            end -= 1

        return section_lines[start:end]

    headings = []
    for index, line in enumerate(lines):
        match = re.fullmatch(r"#\s*\[\[\s*(.*?)\s*\]\]\s*", line.strip())
        if match is not None:
            headings.append((index, match.group(1)))

    # A notice without challenge labels applies to the entire branch.
    if not headings:
        if not trim_spacing(lines):
            return notices

        separator_index = next((index for index, line in enumerate(lines) if re.fullmatch(r"#\s*-{3,}", line.strip())), None)
        if separator_index is None:
            raise ValueError("the special notice is missing its separator line")

        notice_lines = trim_spacing(lines[separator_index + 1 :])
        if not notice_lines:
            return notices

        notice = "\n".join(notice_lines).strip()
        return [notice] * len(entries)

    first_heading_index = headings[0][0]
    if not any(re.fullmatch(r"#\s*-{3,}", line.strip()) for line in lines[:first_heading_index]):
        raise ValueError("the special notice is missing its separator line")

    def entry_index_for_label(label: str) -> int:
        role_mention = re.fullmatch(r"<@&(\d+)>", label)
        if role_mention is not None:
            role = guild.get_role(int(role_mention.group(1)))
            if role is None:
                raise ValueError(f"could not find role {label} from the special notice")

            matches = []
            for index, entry in enumerate(entries):
                role_pattern = rf"{re.escape(entry.fields['name'])}\s*/\+?\d+/"
                if re.fullmatch(role_pattern, role.name, flags=re.IGNORECASE):
                    matches.append(index)

            if len(matches) != 1:
                raise ValueError(f"could not match role {role.mention} to one imported challenge")

            return matches[0]

        bold_name = re.fullmatch(r"\*\*(.+?)\*\*", label)
        if bold_name is not None:
            folded_name = bold_name.group(1).strip().casefold()
            matches = [index for index, entry in enumerate(entries) if entry.fields["name"].casefold() == folded_name]
            if len(matches) == 1:
                return matches[0]

        raise ValueError(f"could not match special notice label {label!r} to an imported challenge")

    for position, (start, labels_text) in enumerate(headings):
        end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        notice_lines = trim_spacing(lines[start + 1 : end])
        if not notice_lines:
            raise ValueError("a labelled special notice section is empty")

        notice = "\n".join(notice_lines).strip()
        labels = [label.strip() for label in labels_text.split(",") if label.strip()]
        if not labels:
            raise ValueError("a labelled special notice section has no challenges")

        for label in labels:
            entry_index = entry_index_for_label(label)
            if notices[entry_index] is not None:
                raise ValueError(f"{entries[entry_index].fields['name']!r} appears in multiple special notice sections")
            notices[entry_index] = notice

    return notices


def _parse_challenge_channel(messages: list[discord.Message]):
    contents = [message.content for message in messages]

    base = _parse_imported_challenge(contents[0].splitlines())
    if not any(key.startswith("rule_") for key in base):
        raise ValueError("the base challenge has no rule emoji line")

    entries = [_ImportedChallenge(base)]

    for fields, is_ultimate in _parse_imported_upgrades(contents[1]):
        # Star upgrades branch from the base. Ultimate upgrades continue
        # from the immediately preceding upgrade.
        parent_index = len(entries) - 1 if is_ultimate else 0
        entries.append(_ImportedChallenge(fields, parent_index))

    inherited_fields = {key: value for key, value in base.items() if key.startswith("rule_") or key in {"extra_rule_dying", "extra_rules_other"}}

    notices = _parse_imported_special_notices(contents[3], entries, messages[0].guild)

    for entry, notice in zip(entries, notices, strict=True):
        if notice is not None:
            entry.fields["special_notice"] = notice
        inherited_fields = {key: value for key, value in base.items() if key.startswith("rule_") or key in {"extra_rule_dying", "extra_rules_other", "special_notice"}}

    for entry in entries[1:]:
        for key, value in inherited_fields.items():
            entry.fields.setdefault(key, value)

    proofs = _parse_imported_proofs(contents[2], len(entries))
    for entry, proof in zip(entries, proofs, strict=True):
        entry.fields.update(proof)

    is_unobtainable = "unobtainable" in contents[3].casefold()
    if is_unobtainable:
        for entry in entries:
            entry.fields["is_unobtainable"] = 1

    folded_names = set()
    for entry in entries:
        name = entry.fields["name"]

        if len(name) > 26:
            raise ValueError(
                f"{name!r} is {len(name)} characters long, but the "
                "database currently limits challenge names to 26"
            )

        folded_name = name.casefold()
        if folded_name in folded_names:
            raise ValueError(f"duplicate challenge name: {name!r}")
        folded_names.add(folded_name)

    return entries




def _get_db_ranked_leaderboard(guild: discord.Guild) -> list[tuple[int, int, list[discord.Member]]]:
    totals: dict[int, int] = {}

    for completion in ChallengeCompletionsTemp.get_all():
        user_id = completion["user_id"]
        if guild.get_member(user_id) is None:
            continue

        totals[user_id] = totals.get(user_id, 0) + completion["points"]

    ranked = []
    rank = 1

    for points in sorted(set(totals.values()), reverse=True):
        members = [guild.get_member(user_id) for user_id, user_points in totals.items() if user_points == points]
        members = [member for member in members if member is not None]
        ranked.append((rank, points, members))
        rank += len(members)

    return ranked

##############################################################



class ChallengesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(aliases=['add_challenge', 'create', 'add'])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def create_challenge(self, ctx: commands.Context, challenge_type: str, name: str, points: int, description: str, rules: str, rng: int, rng_info: str, author: str):
        challenge_types = ('test', 'legacy', 'joke', 'official', 'custom', 'giveaway')
        if not challenge_type in challenge_types: return await ctx.send(f"challenge type must be in {challenge_types}")
        try:
            rule_fields = parse_challenge_rules(rules)
        except ValueError as e:
            return await ctx.send(f'{e}')
        real_challenge_type = challenge_types.index(challenge_type) - 2
        with database.controller.db_cursor() as cur:
            ch_id = Challenges.create(name, description, points, real_challenge_type, **rule_fields, cur=cur)
            Challenges.update(ch_id, cur=cur, challenge_creator=author, rng_type=rng, rng_info=rng_info)
        return await ctx.send(f'added {challenge_type} challenge id `{ch_id}` called "{name}"')

    @commands.command(aliases=["challenge", 'ch'])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def view_challenge(self, ctx: commands.Context, *, query: str):
        challenge = _find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        try:
            messages = _format_challenge(ctx.guild, challenge)
        except ValueError as error:
            return await ctx.send(str(error))

        oversized = [
            f"message {index} ({len(content)} characters)"
            for index, content in enumerate(messages, start=1)
            if len(content) > 2000
        ]
        if oversized:
            return await ctx.send(
                "cannot post this challenge because "
                + ", ".join(oversized)
                + " exceeds Discord's 2000-character limit"
            )

        # Check lengths before sending anything, avoiding partial channels
        # when one of the four messages is too large.
        for content in messages:
            await ctx.send(content, allowed_mentions=discord.AllowedMentions.none())


    @commands.command(aliases=["import", "chi"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def import_challenge(self, ctx: commands.Context, channel: discord.TextChannel, challenge_type: str = "custom"):
        challenge_type = challenge_type.casefold()
        type_ids = {"official": 1, "custom": 2}

        if challenge_type not in type_ids: return await ctx.send("challenge type must be `official` or `custom`")
        if channel.guild.id != ctx.guild.id: return await ctx.send("that channel is not in this server")

        try:
            messages = [message async for message in channel.history(limit=5, oldest_first=True)]
        except (discord.Forbidden, discord.HTTPException) as e:
            return await ctx.send(f"could not read that channel: {e}")

        if len(messages) != 4:
            return await ctx.send(f"expected exactly 4 messages in {channel.mention}, but found {len(messages)}" + (" or more" if len(messages) == 5 else ""))

        try:
            entries = _parse_challenge_channel(messages)
        except ValueError as e:
            return await ctx.send(f"import failed: {e}")

        try:
            with database.controller.db_cursor() as cur:
                for entry in entries:
                    name = entry.fields["name"]
                    if Challenges.get_by_name(name, cur=cur) is not None:
                        raise ValueError(f"a challenge named {name!r} already exists")

                created_ids = []

                for entry in entries:
                    fields = dict(entry.fields)
                    name = fields.pop("name")
                    description = fields.pop("description")
                    points = fields.pop("points")

                    if entry.parent_index is not None:
                        fields["upgrade_of_id"] = created_ids[entry.parent_index]

                    challenge_id = Challenges.create(name, description, points, type_ids[challenge_type], cur=cur, **fields)
                    created_ids.append(challenge_id)
        except (ValueError, SQLiteIntegrityError) as e:
            return await ctx.send(f"import failed; nothing was saved: {e}")

        summary = "\n".join(f"- `{challenge_id}` {entry.fields['name']}" for challenge_id, entry in zip(created_ids, entries, strict=True))
        return await ctx.send(f"imported {len(created_ids)} challenges from {channel.mention} as **{challenge_type}**:\n{summary}", allowed_mentions=discord.AllowedMentions.none())


    @commands.command(aliases=["ch1", "chs", "1ch"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def view_challenge_single(self, ctx: commands.Context, *, query: str):
        challenge = _find_challenge(ctx.guild, query)
        if challenge is None: return await ctx.send("challenge not found")

        try:
            # Passing the challenge directly treats it as the base: all of its own rules and extra rules are shown, without branch resolution.
            messages = [_format_challenge_message(ctx.guild, challenge), _format_proof_message(ctx.guild, [challenge]), _format_special_notice_message(ctx.guild, [challenge])]
        except ValueError as error:
            return await ctx.send(str(error))

        oversized = [f"message {index} ({len(content)} characters)" for index, content in enumerate(messages, start=1) if len(content) > 2000]
        if oversized: return await ctx.send("cannot post this challenge because " + ", ".join(oversized) + " exceeds Discord's 2000-character limit")

        for content in messages: await ctx.send(content, allowed_mentions=discord.AllowedMentions.none())
        return None


    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def import_completions(self, ctx: commands.Context):
        challenges_by_name = {challenge["name"].casefold(): challenge["id"] for challenge in Challenges.get_all()}
        pending_completions: set[tuple[int, int]] = set()
        unknown_role_names: set[str] = set()
        matched_role_count = 0

        for role in ctx.guild.roles:
            role_info = parse_challenge_role(role)
            if role_info is None:
                continue

            challenge_id = challenges_by_name.get(role_info["name"].casefold())
            if challenge_id is None:
                unknown_role_names.add(role.name)
                continue

            matched_role_count += 1
            for member in role.members:
                if not member.bot:
                    pending_completions.add((member.id, challenge_id))

        if unknown_role_names:
            log.info("Completion import ignored roles with unknown challenge names: %s", ", ".join(sorted(unknown_role_names, key=str.casefold)))

        added = 0
        with database.controller.db_cursor() as cur:
            for user_id, challenge_id in sorted(pending_completions):
                if ChallengeCompletionsTemp.add(user_id, challenge_id, cur=cur):
                    added += 1

        already_recorded = len(pending_completions) - added
        await ctx.send(f"imported **{added}** new completions from {matched_role_count} known challenge roles; {already_recorded} were already recorded")


    @commands.command(aliases=["dbpoints", "dbpts"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def debug_points_db(self, ctx: commands.Context, member: discord.Member = None):
        member = member or ctx.author
        challenges = ChallengeCompletionsTemp.get_for_user(member.id)
        total_points = sum(challenge["points"] for challenge in challenges)
        worn_challenge = get_worn_challenge(member, challenges)

        position_info = "*unranked*"
        for rank, _, members in _get_db_ranked_leaderboard(ctx.guild):
            if member in members:
                position_info = f"**#{rank}**"
                break

        badge_embed = format_badge_embed(member.guild, challenges)
        title = f"# {member.mention}'s profile"

        if worn_challenge:
            title += " " + get_challenge_emoji(member.guild, worn_challenge["name"], worn_challenge["points"])

        response_lines = [title]
        first_appearance_at = Members.get_first_appearance_at(member.id)

        if first_appearance_at is not None:
            response_lines.append(f"-# first appearance: **<t:{first_appearance_at}:d>** _<t:{first_appearance_at}:R>_")
        else:
            response_lines.append("-# first appearance: *never*")

        last_month_messages = Members.get_message_count(member.id, int(time.time()) - SECONDS_PER_MONTH)
        response_lines.append(f"-# messages last month: `{format_number(last_month_messages)}`")
        response_lines.append("")
        response_lines.append(f"total life savings: **`{total_points} pts`**")
        response_lines.append(f"leaderboard position: {position_info}")
        response_lines.append("## __top-3 hardest__")

        if challenges:
            for index, challenge in enumerate(challenges[:3], start=1):
                emoji = get_challenge_emoji(member.guild, challenge["name"], challenge["points"])
                worn_marker = " *(worn)*" if challenge is worn_challenge else ""
                response_lines.append(f"{index}. {emoji} **{challenge['name']}**  *`{challenge['points']} pts`*{worn_marker}")
        else:
            response_lines.append("*none*")

        if worn_challenge and worn_challenge not in challenges[:3]:
            worn_emoji = get_challenge_emoji(member.guild, worn_challenge["name"], worn_challenge["points"])
            response_lines.append(f"-# worn badge: {worn_emoji} **{worn_challenge['name']}**  *`{worn_challenge['points']} pts`*")

        response_lines.append(f"-# total badges: **{len(challenges)}**")

        await ctx.send("\n".join(response_lines), allowed_mentions=discord.AllowedMentions.none(), embed=badge_embed)


    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def mark_first(self, ctx: commands.Context, query: str, *args):
        challenge = _find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        for arg in args:
            try:
                member = await commands.MemberConverter().convert(ctx, arg)
                ChallengeCompletionsTemp.mark_first(member.id, challenge['id'])
            except commands.MemberNotFound:
                return await ctx.send(f"couldn't find member: `{arg}`")

        return await ctx.send("done")


async def setup(bot: commands.Bot):
    await bot.add_cog(ChallengesCog(bot))
