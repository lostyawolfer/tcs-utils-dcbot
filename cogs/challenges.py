from typing import Optional

import discord
import database.controller
import logging
import re

from database import controller
from database.controller import Challenges, ChallengeCompletionsTemp, Members
from dataclasses import dataclass
from discord.ext import commands
from .points import format_number, get_regression_ranked_leaderboard, stat_checker
from modules import challenges, general
from modules.challenges import RNG_NAMES
from modules.completions import add_completion, remove_completion, sync_all_milestones
from sqlite3 import IntegrityError as SQLiteIntegrityError

log = logging.getLogger(__name__)






def _parse_role_relation_mentions(content: str) -> list[tuple[int, int]]:
    relations: list[tuple[int, int]] = []
    current_parent: int | None = None

    for line in content.splitlines():
        if match := re.match(r"^- <@&(\d+)>\s*$", line):
            current_parent = int(match.group(1))
        elif match := re.match(r"^\s+- <@&(\d+)>\s*$", line):
            if current_parent is not None:
                relations.append((current_parent, int(match.group(1))))
        elif line.strip():
            current_parent = None

    return relations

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
    linked_channel_id: int | None = None
    linked_base_name: str | None = None


_SPACING_LINES = {"", "-# ** **", "** **"}


IMPORT_ALL_OFFICIAL_CATEGORY_ID = 1439340742295294254
IMPORT_ALL_CUSTOM_CATEGORY_ID = 1468425269173026990
IMPORT_ALL_OTHER_CATEGORY_ID = 1571250434943754380
IMPORT_ALL_IGNORED_FORUM_ID = 1445971061853130812
IMPORT_ALL_JOKE_DIVIDER_ID = 1499194565196775536
IMPORT_ALL_LEGACY_DIVIDER_ID = 1571250555484115108


@dataclass
class _PendingImportAll:
    channel: discord.TextChannel
    imported_type: str
    entries: list[_ImportedChallenge]
    first_victor_ids: list[list[int]]


def _is_import_divider_channel(channel: discord.TextChannel) -> bool:
    return channel.name.lstrip("#").startswith("─")


async def _read_import_all_messages(channel: discord.TextChannel) -> list[discord.Message]:
    try:
        messages = [message async for message in channel.history(limit=5, oldest_first=True)]
    except (discord.Forbidden, discord.HTTPException) as error:
        raise ValueError(f"could not read {channel.mention}: {error}") from error

    if not messages:
        raise ValueError(f"{channel.mention} is empty")
    if len(messages) == 5:
        raise ValueError(f"found 5 or more messages in {channel.mention}; expected at most 4")

    return messages


def _standard_import_line_sections(contents: list[str]) -> list[list[str]]:
    sections = [contents[0].splitlines()]
    upgrade_lines = contents[1].splitlines()
    starts = [index for index, line in enumerate(upgrade_lines) if re.match(r"^##\s+<a?:", line)]

    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(upgrade_lines)
        sections.append(upgrade_lines[start:end])

    return sections


def _parse_imported_first_victor_ids(lines: list[str]) -> list[int]:
    victor_ids: list[int] = []

    for raw_line in lines:
        line = raw_line.strip()
        if not line.startswith("-# 🎉"):
            continue

        first_victor_match = re.search(r"first\s+victors?\s*:\s*(.+)$", line, re.IGNORECASE)
        victor_text = first_victor_match.group(1) if first_victor_match is not None else line

        for user_id_text in re.findall(r"<@!?(\d+)>", victor_text):
            user_id = int(user_id_text)
            if user_id not in victor_ids:
                victor_ids.append(user_id)

    return victor_ids


def _parse_import_all_channel(messages: list[discord.Message], imported_type: str) -> tuple[list[_ImportedChallenge], list[list[int]]]:
    contents = [message.content for message in messages]
    kind = _detect_challenge_channel_kind(contents)

    if imported_type in {"official", "custom"}:
        if kind != "standard":
            raise ValueError(f"expected a standard challenge channel, but found a {kind} channel")
        if len(messages) != 4:
            raise ValueError(f"expected exactly 4 messages, but found {len(messages)}")
        entries = _parse_challenge_channel(messages)

        sections = _standard_import_line_sections(contents)
        if len(sections) != len(entries):
            raise ValueError("could not match first victors to the upgrades")

        first_victor_ids = [_parse_imported_first_victor_ids(section) for section in sections]
        return entries, first_victor_ids

    if kind != imported_type:
        raise ValueError(f"the divider says this is a {imported_type} badge, but its contents look like a {kind} badge")

    if imported_type == "joke":
        if not 2 <= len(messages) <= 4:
            raise ValueError("a joke badge channel needs a badge message, a proof message, and optionally a requirements message")
        entries = _parse_joke_badge_channel(messages)
    else:
        if len(messages) != 3:
            raise ValueError(f"expected exactly 3 messages, but found {len(messages)}")
        entries = _parse_legacy_badge_channel(messages)

    return entries, [[] for _ in entries]


async def _build_import_all_plans(guild: discord.Guild) -> tuple[list[_PendingImportAll], dict[int, list[discord.Message]]]:
    plans: list[_PendingImportAll] = []
    message_cache: dict[int, list[discord.Message]] = {}

    for category_id, imported_type in ((IMPORT_ALL_OFFICIAL_CATEGORY_ID, "official"), (IMPORT_ALL_CUSTOM_CATEGORY_ID, "custom")):
        category = guild.get_channel(category_id)
        if not isinstance(category, discord.CategoryChannel):
            raise ValueError(f"could not find the {imported_type} challenge category `{category_id}`")

        for channel in sorted(category.channels, key=lambda item: (item.position, item.id)):
            if channel.id == IMPORT_ALL_IGNORED_FORUM_ID:
                continue
            if not isinstance(channel, discord.TextChannel):
                continue
            if _is_import_divider_channel(channel):
                continue

            messages = await _read_import_all_messages(channel)
            message_cache[channel.id] = messages

            try:
                entries, first_victor_ids = _parse_import_all_channel(messages, imported_type)
            except ValueError as error:
                raise ValueError(f"{channel.mention}: {error}") from error

            plans.append(_PendingImportAll(channel, imported_type, entries, first_victor_ids))

    other_category = guild.get_channel(IMPORT_ALL_OTHER_CATEGORY_ID)
    if not isinstance(other_category, discord.CategoryChannel):
        raise ValueError(f"could not find the other badges category `{IMPORT_ALL_OTHER_CATEGORY_ID}`")

    other_type: str | None = None

    for channel in sorted(other_category.channels, key=lambda item: (item.position, item.id)):
        if not isinstance(channel, discord.TextChannel):
            continue

        if channel.id == IMPORT_ALL_JOKE_DIVIDER_ID:
            other_type = "joke"
            continue
        if channel.id == IMPORT_ALL_LEGACY_DIVIDER_ID:
            other_type = "legacy"
            continue
        if _is_import_divider_channel(channel):
            other_type = None
            continue

        if other_type is None:
            raise ValueError(f"{channel.mention} is not below the joke-badges or legacy-badges divider")

        messages = await _read_import_all_messages(channel)
        message_cache[channel.id] = messages

        try:
            entries, first_victor_ids = _parse_import_all_channel(messages, other_type)
        except ValueError as error:
            raise ValueError(f"{channel.mention}: {error}") from error

        plans.append(_PendingImportAll(channel, other_type, entries, first_victor_ids))

    if not plans:
        raise ValueError("no challenge channels were found")

    return plans, message_cache


def _parse_challenge_role(role: discord.Role) -> Optional[dict]:
    if not role.name.startswith('🏆') and not role.name.startswith('💠'):
        return None

    pattern = r'^[🏆💠]([🟢⭐☄])\s+(.+?)\s+/\+(\d+)/$'
    match = re.match(pattern, role.name)

    if not match:
        return None

    tier_emoji, name, points = match.groups()
    return {
        'tier_emoji': tier_emoji,
        'name': name,
        'points': int(points),
        'role': role.id
    }


def _import_role_completions(guild: discord.Guild, cur, extra_challenges: dict[str, int] | None = None) -> tuple[int, int, int]:
    challenges_by_name = {challenge["name"].casefold(): challenge["id"] for challenge in Challenges.get_all()}
    if extra_challenges is not None:
        challenges_by_name.update(extra_challenges)

    pending_completions: set[tuple[int, int]] = set()
    unknown_role_names: set[str] = set()
    matched_role_count = 0

    for role in guild.roles:
        role_info = _parse_challenge_role(role)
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
    for user_id, challenge_id in sorted(pending_completions):
        if ChallengeCompletionsTemp.add(user_id, challenge_id, cur=cur):
            added += 1

    already_recorded = len(pending_completions) - added
    return added, already_recorded, matched_role_count

def _trim_spacing(lines: list[str]) -> list[str]:
    start = 0
    end = len(lines)

    while start < end and lines[start].strip() in _SPACING_LINES:
        start += 1
    while end > start and lines[end - 1].strip() in _SPACING_LINES:
        end -= 1

    return lines[start:end]


def _is_spacing_message(content: str) -> bool:
    return not _trim_spacing(content.splitlines())


def _parse_display_section(content: str, heading: str) -> str:
    lines = _trim_spacing(content.splitlines())
    if not lines or heading.casefold() not in lines[0].casefold():
        raise ValueError(f"expected a {heading!r} section")

    body = _trim_spacing(lines[1:])
    if not body:
        raise ValueError(f"the {heading!r} section is empty")

    return "\n".join(body).strip()


def _detect_challenge_channel_kind(contents: list[str]) -> str:
    first = contents[0]

    if "**joke badge**" in first.casefold():
        return "joke"

    if re.search(r"^-#\s+original challenge name:", first, re.IGNORECASE | re.MULTILINE):
        return "legacy"

    return "standard"


def _validate_special_import(fields: dict) -> None:
    name = fields["name"]
    if len(name) > 26:
        raise ValueError(f"{name!r} is {len(name)} characters long, but the database currently limits challenge names to 26")


def _parse_joke_badge_channel(messages: list[discord.Message]) -> list[_ImportedChallenge]:
    contents = [message.content for message in messages]
    fields = _parse_imported_challenge(contents[0].splitlines())

    if fields["points"] != 0:
        raise ValueError("a joke badge must have 0 points")

    # Joke badges never persist challenge rules, even if somebody manually
    # added rule emoji to the source heading.
    for key in tuple(fields):
        if key.startswith("rule_"):
            del fields[key]

    fields["how_to_prove_singleplayer"] = _parse_display_section(contents[1], "how to prove")
    fields["how_to_prove_multiplayer"] = ""
    fields["extra_rule_dying"] = ""
    fields["extra_rules_other"] = None

    if len(contents) >= 3 and not _is_spacing_message(contents[2]):
        fields["how_to_prove_multiplayer"] = _parse_display_section(contents[2], "specific requirements")

    for content in contents[3:]:
        if not _is_spacing_message(content):
            raise ValueError("joke badge channels may only contain a badge message, proof message, and optional requirements message")

    _validate_special_import(fields)
    return [_ImportedChallenge(fields)]


def _parse_legacy_badge_channel(messages: list[discord.Message]) -> list[_ImportedChallenge]:
    contents = [message.content for message in messages]
    lines = contents[0].splitlines()

    name = _imported_challenge_name(lines[0])
    original_name = None
    linked_channel_id = None
    linked_base_name = None

    for raw_line in lines[1:]:
        line = raw_line.strip()
        if line in _SPACING_LINES:
            continue

        if re.fullmatch(r"-#\s+associated role:\s*<@&\d+>", line, re.IGNORECASE):
            continue

        original_match = re.fullmatch(r"-#\s+original challenge name:\s*(.+)", line, re.IGNORECASE)
        if original_match is not None:
            value = original_match.group(1).strip()
            if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
                value = value[1:-1].strip()
            if value.startswith("**") and value.endswith("**"):
                value = value[2:-2].strip()
            original_name = value
            continue

        related_match = re.fullmatch(r"-#\s+related to challenge branch\s+(.+)", line, re.IGNORECASE)
        if related_match is not None:
            related = related_match.group(1).strip()
            channel_match = re.fullmatch(r"<#(\d+)>", related)
            name_match = re.fullmatch(r"\*\*(.+?)\*\*", related)

            if channel_match is not None:
                linked_channel_id = int(channel_match.group(1))
            elif name_match is not None:
                linked_base_name = name_match.group(1).strip()
            else:
                raise ValueError("the legacy badge's related branch must be a channel mention or bold challenge name")
            continue

        raise ValueError(f"could not parse this line in {name!r}: {line!r}")

    if not original_name:
        raise ValueError(f"{name!r} has no original challenge name")
    if linked_channel_id is None and not linked_base_name:
        raise ValueError(f"{name!r} has no related challenge branch")
    if "hall of fame" not in contents[1].casefold():
        raise ValueError("the legacy badge is missing its hall of fame message")

    history = _parse_display_section(contents[2], "history of this badge")
    fields = {
        "name": name,
        "description": original_name,
        "points": 0,
        "how_to_prove_singleplayer": history,
        "how_to_prove_multiplayer": "",
        "extra_rule_dying": "",
        "extra_rules_other": None,
        "is_unobtainable": 1,
    }

    _validate_special_import(fields)
    return [_ImportedChallenge(fields, linked_channel_id=linked_channel_id, linked_base_name=linked_base_name)]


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


def _parse_imported_upgrades(content: str) -> list[tuple[dict, bool]]:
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


async def _resolve_legacy_base(entry: _ImportedChallenge, guild: discord.Guild, *,
                               message_cache: dict[int, list[discord.Message]] | None = None, base_overrides: dict[str, dict] | None = None) -> None:
    base_name = entry.linked_base_name

    if entry.linked_channel_id is not None:
        linked_channel = guild.get_channel(entry.linked_channel_id)
        if linked_channel is None:
            raise ValueError(f"could not find the related challenge channel <#{entry.linked_channel_id}>")
        if not isinstance(linked_channel, discord.TextChannel):
            raise ValueError("the legacy badge's related branch is not a text channel")
        if linked_channel.guild.id != guild.id:
            raise ValueError("the legacy badge's related branch is not in this server")

        source_messages = message_cache.get(linked_channel.id) if message_cache is not None else None

        if source_messages is None:
            try:
                source_messages = [
                    message
                    async for message in linked_channel.history(
                        limit=1, oldest_first=True
                    )
                ]
            except (discord.Forbidden, discord.HTTPException) as error:
                raise ValueError(
                    f"could not read {linked_channel.mention}: {error}"
                ) from error

        if not source_messages:
            raise ValueError(
                f"{linked_channel.mention} has no base challenge message"
            )

        try:
            base_name = _parse_imported_challenge(
                source_messages[0].content.splitlines()
            )["name"]
        except ValueError as error:
            raise ValueError(
                f"could not read the base challenge in "
                f"{linked_channel.mention}: {error}"
            ) from error

    base = base_overrides.get(base_name.casefold()) if base_overrides is not None else None
    if base is None:
        base = Challenges.get_by_name(base_name)

    if base is None:
        raise ValueError(f"the base challenge {base_name!r} does not exist in the database; import it before importing this legacy badge")
    if base["challenge_type"] in (-2, -1, 0) or base.get("upgrade_of_id") is not None:
        raise ValueError(f"{base_name!r} is not a base challenge")

    entry.fields["upgrade_of_id"] = base["id"]




async def _parse_completion_targets(ctx: commands.Context, query: str, args: tuple[str, ...]) -> list[tuple[int, dict]]:
    tokens = (query, *args)
    usage = "usage: `<member> <challenges...>` or `<challenge> <members...>`"

    if len(tokens) < 2:
        raise ValueError(usage)

    first, *remaining = tokens

    # member challenges...
    try:
        member = await commands.MemberConverter().convert(ctx, first)
    except commands.MemberNotFound:
        member = None

    if member is not None:
        targets = []

        for arg in remaining:
            challenge = challenges.find_challenge(ctx.guild, arg)
            if challenge is None:
                raise ValueError(f"challenge not found: `{arg}`")
            targets.append((member.id, challenge))

        return targets

    # challenge members...
    challenge = challenges.find_challenge(ctx.guild, first)
    if challenge is None:
        raise ValueError(f"could not find a member or challenge matching `{first}`")

    targets = []

    for arg in remaining:
        try:
            member = await commands.MemberConverter().convert(ctx, arg)
        except commands.MemberNotFound:
            raise ValueError(f"couldn't find member: `{arg}`") from None

        targets.append((member.id, challenge))

    return targets





############################################################################################################################



_CHALLENGE_TYPE_NAMES = (
    "test",
    "legacy",
    "joke",
    "official",
    "custom",
    "giveaway",
)
_CHALLENGE_TYPE_IDS = {
    name: index - 2 for index, name in enumerate(_CHALLENGE_TYPE_NAMES)
}
_RULE_FIELDS = (
    "rule_rift",
    "rule_shop",
    "rule_stardust",
    "rule_revives",
    "rule_lotus",
    "rule_glitch_fragments",
    "rule_tanking",
    "rule_crucifix",
    "rule_saving",
    "rule_multiplayer",
    "rule_admin_panel",
)


def _new_challenge_editor_data(name: str) -> dict:
    return {
        "id": 0,
        "upgrade_of_id": None,
        "challenge_type": 2,
        "name": name,
        "description": "",
        "points": 0,
        "challenge_creator": None,
        **{field: -1 for field in _RULE_FIELDS},
        "multiplayer_range_min": 1,
        "multiplayer_range_max": -1,
        "extra_rule_dying": (
            "-# <:plain_multiplayer:1454944625050521610> one person dying "
            "invalidates **only their own run**"
        ),
        "extra_rules_other": None,
        "rng_type": -1,
        "rng_info": None,
        "how_to_prove_singleplayer": "requires a full recording of the run",
        "how_to_prove_multiplayer": (
            "requires a full recording of the run from **__everyone who wants "
            "to get the badge__** *(dead people may not submit their points "
            "of view)*"
        ),
        "is_unobtainable": 0,
        "special_notice": None,
    }


class _ChallengeEditorModal(discord.ui.Modal):
    def __init__(
        self,
        editor: "_ChallengeEditorView",
        title: str,
        inputs: list[tuple],
        apply_changes,
    ):
        super().__init__(title=title)
        self.editor = editor
        self.apply_changes = apply_changes
        self.inputs_by_key: dict[str, discord.ui.TextInput] = {}

        for (
            key,
            label,
            default,
            style,
            required,
            max_length,
            placeholder,
        ) in inputs:
            default_text = "" if default is None else str(default)
            text_input = discord.ui.TextInput(
                label=label,
                custom_id=key,
                default=default_text[:max_length],
                style=style,
                required=required,
                max_length=max_length,
                placeholder=placeholder,
            )
            self.inputs_by_key[key] = text_input
            self.add_item(text_input)

    async def on_submit(self, interaction: discord.Interaction):
        values = {
            key: text_input.value
            for key, text_input in self.inputs_by_key.items()
        }

        try:
            self.apply_changes(values)
            preview = self.editor.get_preview_contents()
        except ValueError as error:
            return await interaction.response.send_message(
                str(error),
                ephemeral=True,
            )

        await interaction.response.defer()
        await self.editor.refresh(
            f"unsaved changes: **{self.title}** updated",
            preview=preview,
        )


class _ChallengeEditorSelect(discord.ui.Select):
    def __init__(self, editor: "_ChallengeEditorView", field: str, title: str, choices: list[tuple[str, int]], row: int):
        self.editor = editor
        self.field = field
        self.title = title
        options = [discord.SelectOption(label=label, value=str(value), default=editor.data[field] == value) for label, value in choices]
        super().__init__(placeholder=title, options=options, min_values=1, max_values=1, row=row, disabled=editor.finished)


    async def callback(self, interaction: discord.Interaction):
        self.editor.data[self.field] = int(self.values[0])
        await interaction.response.defer()
        await self.editor.refresh(
            f"unsaved changes: **{self.title}** updated"
        )


class _ChallengeEditorView(discord.ui.View):
    def __init__(
        self, ctx: commands.Context, data: dict, challenge_id: int | None
    ):
        super().__init__(timeout=1800)
        self.ctx = ctx
        self.guild = ctx.guild
        self.owner_id = ctx.author.id
        self.data = data
        self.challenge_id = challenge_id
        self.preview_messages: list[discord.Message] = []
        self.control_message: discord.Message | None = None
        self.finished = False
        self._rebuild_choice_selects()

    async def interaction_check(
        self, interaction: discord.Interaction
    ) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "only the person who opened this editor can use it",
            ephemeral=True,
        )
        return False

    def get_preview_contents(self) -> list[str]:
        contents = challenges.format_single_challenge(self.guild, self.data)
        oversized = [
            f"message {index} ({len(content)} characters)"
            for index, content in enumerate(contents, start=1)
            if len(content) > 4000
        ]

        if oversized:
            raise ValueError(
                "the preview is too large: "
                + ", ".join(oversized)
                + " exceeds Discord's 4000-character limit"
            )

        return contents

    async def start(self):
        contents = self.get_preview_contents()
        for content in contents:
            self.preview_messages.append(
                await self.ctx.send(
                    content, allowed_mentions=discord.AllowedMentions.none()
                )
            )
        self.control_message = await self.ctx.send(
            content=self._control_text(
                "use the buttons below to edit the challenge, then save it"
            ),
            view=self,
        )

    def _control_text(self, note: str) -> str:
        action = (
            f"editing challenge id `{self.challenge_id}`"
            if self.challenge_id is not None
            else "creating a new challenge"
        )
        return (
            f"**{action}:** {self.data['name']}\n"
            f"{note}\n"
            f"for rules, paste the same emoji format used by the challenge channels. leave the rules box blank to keep the current rules"
        )

    async def refresh(
        self, note: str, preview: list[str] | None = None
    ):
        contents = (
            preview
            if preview is not None
            else self.get_preview_contents()
        )

        while len(self.preview_messages) < len(contents):
            self.preview_messages.append(
                await self.ctx.channel.send(
                    allowed_mentions=discord.AllowedMentions.none()
                )
            )

        for message, content in zip(
            self.preview_messages, contents, strict=False
        ):
            await message.edit(
                content=content,
                allowed_mentions=discord.AllowedMentions.none(),
            )

        while len(self.preview_messages) > len(contents):
            message = self.preview_messages.pop()
            try:
                await message.delete()
            except discord.HTTPException:
                pass

        if self.control_message is not None:
            self._rebuild_choice_selects()
            await self.control_message.edit(
                content=self._control_text(note), view=self
            )

    def database_values(self) -> dict:
        return {
            key: value for key, value in self.data.items() if key != "id"
        }

    async def show_modal(
        self,
        interaction: discord.Interaction,
        title: str,
        inputs: list[tuple],
        apply_changes,
    ):
        await interaction.response.send_modal(
            _ChallengeEditorModal(self, title, inputs, apply_changes)
        )

    def apply_basic(self, values: dict[str, str]):
        name = values["name"].strip()
        description = values["description"].strip()

        if not name:
            raise ValueError("the challenge name cannot be empty")
        if len(name) > 26:
            raise ValueError("challenge names can't be longer than 26 chars")
        if not description:
            raise ValueError("description can't be empty")

        try:
            points = int(values["points"].strip())
        except ValueError:
            raise ValueError("points must be an integer") from None

        self.data.update(
            name=name,
            description=description,
            points=points,
            challenge_creator=values["creator"].strip() or None,
        )

    def apply_rules(self, values: dict[str, str]):
        rules_text = values["rules"].strip()

        if rules_text.casefold() == "clear":
            self.data.update({field: -1 for field in _RULE_FIELDS})
        elif rules_text:
            self.data.update(parse_challenge_rules(rules_text))

        try:
            minimum = int(values["minimum"].strip())
            maximum = int(values["maximum"].strip())
        except ValueError:
            raise ValueError(
                "multiplayer minimum and maximum must be integers"
            ) from None

        if minimum < 1:
            raise ValueError("multiplayer minimum must be at least 1")
        if maximum != -1 and maximum < minimum:
            raise ValueError(
                "multiplayer maximum must be -1 or at least the minimum"
            )

        self.data.update(
            multiplayer_range_min=minimum,
            multiplayer_range_max=maximum,
            rng_info=values["rng_info"].strip() or None,
        )

    def apply_extra_rules(self, values: dict[str, str]):
        self.data.update(
            extra_rule_dying=values["dying"].strip(),
            extra_rules_other=values["other"].strip() or None,
        )

    def apply_proofs(self, values: dict[str, str]):
        singleplayer = values["singleplayer"].strip()
        multiplayer = values["multiplayer"].strip()

        if not singleplayer or not multiplayer:
            raise ValueError(
                'both singleplayer and multiplayer proof instructions are required; put "n/a" if not applicable'
            )

        self.data.update(
            how_to_prove_singleplayer=singleplayer,
            how_to_prove_multiplayer=multiplayer,
        )

    def apply_availability(self, values: dict[str, str]):
        self.data["special_notice"] = values["notice"].strip() or None

    def apply_upgrade(self, values: dict[str, str]):
        query = values["upgrade"].strip()

        if not query or query.casefold() in {"none", "clear", "0"}:
            self.data["upgrade_of_id"] = None
            return

        parent = Challenges.get_by_name(query)
        if parent is None:
            raise ValueError(f"challenge not found: `{query}`")

        seen: set[int] = set()
        candidate = parent

        while candidate is not None:
            candidate_id = candidate["id"]

            if (
                self.challenge_id is not None
                and candidate_id == self.challenge_id
            ):
                raise ValueError(
                    "that upgrade assignment would create an upgrade cycle"
                )
            if candidate_id in seen:
                raise ValueError(
                    "the selected challenge has an upgrade cycle"
                )

            seen.add(candidate_id)
            parent_id = candidate.get("upgrade_of_id")
            candidate = (
                Challenges.get(parent_id)
                if parent_id is not None
                else None
            )

        self.data["upgrade_of_id"] = parent["id"]

    def finish(self):
        self.finished = True
        for item in self.children:
            item.disabled = True

    async def on_timeout(self):
        if self.finished or self.control_message is None:
            return

        self.finish()
        try:
            await self.control_message.edit(
                content=self._control_text(
                    "the editor timed out, no further changes can be saved"
                ),
                view=self,
            )
        except discord.HTTPException:
            pass

    def _rebuild_choice_selects(self):
        for item in tuple(self.children):
            if isinstance(item, _ChallengeEditorSelect):
                self.remove_item(item)

        type_choices = [
            (name, value)
            for name, value in _CHALLENGE_TYPE_IDS.items()
        ]
        rng_choices = [
            ("unrated / unknown", -1),
            *[
                (RNG_NAMES.get(value, f"type {value}"), value)
                for value in range(6)
            ],
        ]
        availability_choices = [
            ("obtainable", 0),
            ("unobtainable", 1),
        ]

        self.add_item(_ChallengeEditorSelect(self, "challenge_type", "challenge type", type_choices, row=2))
        self.add_item(_ChallengeEditorSelect(self, "rng_type", "rng type", rng_choices, row=3))
        self.add_item(_ChallengeEditorSelect(self, "is_unobtainable", "availability", availability_choices, row=4))

    @discord.ui.button(label="basic information", style=discord.ButtonStyle.primary, row=0)
    async def basic_button(self, interaction: discord.Interaction, button):
        await self.show_modal(
            interaction,
            "basic information",
            [
                (
                    "name",
                    "name",
                    self.data["name"],
                    discord.TextStyle.short,
                    True,
                    26,
                    None,
                ),
                (
                    "description",
                    "description",
                    self.data["description"],
                    discord.TextStyle.paragraph,
                    True,
                    4000,
                    None,
                ),
                (
                    "points",
                    "points",
                    self.data["points"],
                    discord.TextStyle.short,
                    True,
                    10,
                    None,
                ),
                (
                    "creator",
                    "creator",
                    self.data["challenge_creator"],
                    discord.TextStyle.short,
                    False,
                    200,
                    None,
                ),
            ],
            self.apply_basic,
        )

    @discord.ui.button(
        label="rules & rng",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def rules_button(self, interaction: discord.Interaction, button):
        await self.show_modal(
            interaction,
            "rules & rng",
            [
                (
                    "rules",
                    "rule emoji (blank = unchanged)",
                    "",
                    discord.TextStyle.paragraph,
                    False,
                    1500,
                    "[:no_rift:...] [:required_crucifix:...]",
                ),
                (
                    "minimum",
                    "mp min",
                    self.data["multiplayer_range_min"],
                    discord.TextStyle.short,
                    True,
                    10,
                    None,
                ),
                (
                    "maximum",
                    "mp max (-1 = unlimited)",
                    self.data["multiplayer_range_max"],
                    discord.TextStyle.short,
                    True,
                    10,
                    None,
                ),
                (
                    "rng_info",
                    "rng info",
                    self.data["rng_info"],
                    discord.TextStyle.paragraph,
                    False,
                    1000,
                    None,
                ),
            ],
            self.apply_rules,
        )

    @discord.ui.button(
        label="extra rules",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def extra_rules_button(
        self, interaction: discord.Interaction, button
    ):
        await self.show_modal(
            interaction,
            "extra rules",
            [
                (
                    "dying",
                    "dying/multiplayer rule",
                    self.data["extra_rule_dying"],
                    discord.TextStyle.paragraph,
                    False,
                    4000,
                    None,
                ),
                (
                    "other",
                    "other extra rules",
                    self.data["extra_rules_other"],
                    discord.TextStyle.paragraph,
                    False,
                    4000,
                    None,
                ),
            ],
            self.apply_extra_rules,
        )

    @discord.ui.button(
        label="proof instructions",
        style=discord.ButtonStyle.primary,
        row=0,
    )
    async def proofs_button(
        self, interaction: discord.Interaction, button
    ):
        await self.show_modal(
            interaction,
            "proof instructions",
            [
                (
                    "singleplayer",
                    "singleplayer proof",
                    self.data["how_to_prove_singleplayer"],
                    discord.TextStyle.paragraph,
                    True,
                    4000,
                    None,
                ),
                (
                    "multiplayer",
                    "multiplayer proof",
                    self.data["how_to_prove_multiplayer"],
                    discord.TextStyle.paragraph,
                    True,
                    4000,
                    None,
                ),
            ],
            self.apply_proofs,
        )

    @discord.ui.button(
        label="special notice",
        style=discord.ButtonStyle.primary,
        row=1,
    )
    async def availability_button(
        self, interaction: discord.Interaction, button
    ):
        await self.show_modal(
            interaction,
            "special notice",
            [
                (
                    "notice",
                    "special notice",
                    self.data["special_notice"],
                    discord.TextStyle.paragraph,
                    False,
                    4000,
                    None,
                )
            ],
            self.apply_availability,
        )

    @discord.ui.button(
        label="upgrade of",
        style=discord.ButtonStyle.primary,
        row=1,
    )
    async def upgrade_button(
        self, interaction: discord.Interaction, button
    ):
        parent_id = self.data.get("upgrade_of_id")
        parent = (
            Challenges.get(parent_id) if parent_id is not None else None
        )
        default = parent["name"] if parent is not None else ""

        await self.show_modal(
            interaction,
            "upgrade parent",
            [
                (
                    "upgrade",
                    "parent challenge name (blank = none)",
                    default,
                    discord.TextStyle.short,
                    False,
                    200,
                    "exact challenge name",
                )
            ],
            self.apply_upgrade,
        )

    @discord.ui.button(
        label="save", style=discord.ButtonStyle.success, row=1
    )
    async def save_button(self, interaction: discord.Interaction, button):
        await interaction.response.defer()

        try:
            with database.controller.db_cursor() as cur:
                values = self.database_values()

                if self.challenge_id is None:
                    fields = dict(values)
                    name = fields.pop("name")
                    description = fields.pop("description")
                    points = fields.pop("points")
                    challenge_type = fields.pop("challenge_type")

                    self.challenge_id = Challenges.create(
                        name,
                        description,
                        points,
                        challenge_type,
                        cur=cur,
                        **fields,
                    )
                else:
                    updated = Challenges.update(
                        self.challenge_id,
                        cur=cur,
                        **values,
                    )
                    if not updated:
                        raise ValueError(
                            "the challenge no longer exists in the database"
                        )
        except (ValueError, SQLiteIntegrityError) as error:
            return await interaction.followup.send(
                f"could not save the challenge: {error}",
                ephemeral=True,
            )

        self.data["id"] = self.challenge_id
        self.finish()
        await self.refresh(
            f"saved successfully as challenge id `{self.challenge_id}`"
        )

    @discord.ui.button(
        label="cancel", style=discord.ButtonStyle.danger, row=1
    )
    async def cancel_button(
        self, interaction: discord.Interaction, button
    ):
        await interaction.response.defer()
        self.finish()
        await self.refresh("edit cancelled; no database changes were saved")

############################################################################################################################







class ChallengesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(aliases=["add_challenge", "create", "add"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def create_challenge(self, ctx: commands.Context, *, name: str):
        editor = _ChallengeEditorView(ctx, _new_challenge_editor_data(name.strip()), challenge_id=None)

        try:
            await editor.start()
        except ValueError as error:
            await ctx.send(f"could not open the challenge editor: {error}")


    @commands.command(aliases=["edit_ch", "che"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def edit_challenge(self, ctx: commands.Context, *, query: str):
        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        editor = _ChallengeEditorView(ctx, dict(challenge), challenge_id=challenge["id"])

        try:
            await editor.start()
        except ValueError as error:
            await ctx.send(f"could not open the challenge editor: {error}")


    @commands.command(aliases=["challenge", 'ch'])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def view_challenge(self, ctx: commands.Context, *, query: str):
        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        try:
            messages = challenges.format_challenge(ctx.guild, challenge)
        except ValueError as error:
            return await ctx.send(str(error))

        oversized = [
            f"message {index} ({len(content)} characters)"
            for index, content in enumerate(messages, start=1)
            if len(content) > 4000
        ]
        if oversized:
            return await ctx.send(
                "cannot post this challenge because "
                + ", ".join(oversized)
                + " exceeds Discord's 4000-character limit"
            )

        # check lengths before sending anything, avoiding partial channels when one of the four messages is too large
        for content in messages:
            await ctx.send(content, allowed_mentions=discord.AllowedMentions.none())


    @commands.command(aliases=["import", "chi"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def import_challenge(self, ctx: commands.Context, channel: discord.TextChannel, challenge_type: str = "auto"):
        requested_type = challenge_type.casefold()
        supported_types = {"auto", "official", "custom", "joke", "legacy"}
        if requested_type not in supported_types:
            return await ctx.send("challenge type must be `auto`, `official`, `custom`, `joke`, or `legacy`")
        if channel.guild.id != ctx.guild.id:
            return await ctx.send("that channel is not in this server")

        try:
            messages = [message async for message in channel.history(limit=5, oldest_first=True)]
        except (discord.Forbidden, discord.HTTPException) as error:
            return await ctx.send(f"could not read that channel: {error}")

        if not messages:
            return await ctx.send(f"{channel.mention} is empty")
        if len(messages) == 5:
            return await ctx.send(f"found 5 or more messages in {channel.mention}; expected at most 4")

        contents = [message.content for message in messages]
        kind = _detect_challenge_channel_kind(contents)

        if requested_type == "auto":
            imported_type = "custom" if kind == "standard" else kind
        elif kind == "standard" and requested_type in {"official", "custom"}:
            imported_type = requested_type
        elif requested_type == kind:
            imported_type = requested_type
        else:
            return await ctx.send(f"that channel looks like a {kind} channel, not a {requested_type} channel")

        if kind == "standard" and len(messages) != 4:
            return await ctx.send(f"expected exactly 4 messages in {channel.mention}, but found {len(messages)}")
        if kind == "joke" and not 2 <= len(messages) <= 4:
            return await ctx.send("a joke badge channel needs a badge message, a proof message, and optionally a requirements message")
        if kind == "legacy" and len(messages) != 3:
            return await ctx.send(f"expected exactly 3 messages in {channel.mention}, but found {len(messages)}")

        try:
            if kind == "joke":
                entries = _parse_joke_badge_channel(messages)
            elif kind == "legacy":
                entries = _parse_legacy_badge_channel(messages)
            else:
                entries = _parse_challenge_channel(messages)

            for entry in entries:
                if kind == "legacy":
                    await _resolve_legacy_base(entry, ctx.guild)
        except ValueError as error:
            return await ctx.send(f"import failed: {error}")

        type_ids = {"official": 1, "custom": 2, "joke": 0, "legacy": -1}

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

                    challenge_id = Challenges.create(name, description, points, type_ids[imported_type], cur=cur, **fields)
                    created_ids.append(challenge_id)
        except (ValueError, SQLiteIntegrityError) as error:
            return await ctx.send(f"import failed; nothing was saved: {error}")

        summary = "\n".join(f"- `{challenge_id}` {entry.fields['name']}" for challenge_id, entry in zip(created_ids, entries, strict=True))
        return await ctx.send(f"imported {len(created_ids)} challenges from {channel.mention} as **{imported_type}**:\n{summary}", allowed_mentions=discord.AllowedMentions.none())

    @commands.command(aliases=["ch1", "chs", "1ch"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def view_challenge_single(self, ctx: commands.Context, *, query: str):
        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None: return await ctx.send("challenge not found")

        try:
            messages = challenges.format_single_challenge(ctx.guild, challenge)
        except ValueError as error:
            return await ctx.send(str(error))

        oversized = [f"message {index} ({len(content)} characters)" for index, content in enumerate(messages, start=1) if len(content) > 4000]
        if oversized: return await ctx.send("cannot post this challenge because " + ", ".join(oversized) + " exceeds Discord's 4000-character limit")

        for content in messages: await ctx.send(content, allowed_mentions=discord.AllowedMentions.none())
        return None

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def import_completions(self, ctx: commands.Context):
        with database.controller.db_cursor() as cur:
            added, already_recorded, matched_role_count = _import_role_completions(ctx.guild, cur)

        await ctx.send(f"imported **{added}** new completions from {matched_role_count} known challenge roles; {already_recorded} were already recorded")

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def import_all(self, ctx: commands.Context, option: str = ""):
        option = option.casefold()
        if option not in {"", "with_channels"}:
            return await ctx.send("usage: `.import_all [with_channels]`")

        link_channels = option == "with_channels"

        try:
            plans, message_cache = await _build_import_all_plans(ctx.guild)

            seen_names: dict[str, str] = {}
            for plan in plans:
                for entry in plan.entries:
                    name = entry.fields["name"]
                    folded_name = name.casefold()
                    if folded_name in seen_names:
                        raise ValueError(f"duplicate challenge name {name!r}; it conflicts with {seen_names[folded_name]!r}")
                    seen_names[folded_name] = name
        except ValueError as error:
            return await ctx.send(f"import failed; nothing was saved: {error}")

        type_ids = {"official": 1, "custom": 2, "joke": 0, "legacy": -1}
        created_by_plan: list[list[int]] = []
        created_name_to_id: dict[str, int] = {}
        base_overrides: dict[str, dict] = {}
        first_victor_work: set[tuple[int, int]] = set()

        try:
            with database.controller.db_cursor() as cur:
                for plan in plans:
                    created_ids: list[int] = []

                    for entry in plan.entries:
                        name = entry.fields["name"]

                        if Challenges.get_by_name(name, cur=cur) is not None:
                            raise ValueError(f"a challenge named {name!r} already exists")

                        if plan.imported_type == "legacy":
                            await _resolve_legacy_base(entry, ctx.guild, message_cache=message_cache, base_overrides=base_overrides)

                        fields = dict(entry.fields)
                        name = fields.pop("name")
                        description = fields.pop("description")
                        points = fields.pop("points")

                        if entry.parent_index is not None:
                            fields["upgrade_of_id"] = created_ids[entry.parent_index]

                        if link_channels:
                            fields["linked_channel_id"] = plan.channel.id

                        challenge_id = Challenges.create(name, description, points, type_ids[plan.imported_type], cur=cur, **fields)
                        created_ids.append(challenge_id)
                        created_name_to_id[name.casefold()] = challenge_id

                        if plan.imported_type in {"official", "custom"} and entry.parent_index is None:
                            base_overrides[name.casefold()] = {"id": challenge_id, "challenge_type": type_ids[plan.imported_type], "upgrade_of_id": fields.get("upgrade_of_id")}

                    created_by_plan.append(created_ids)

                added, already_recorded, matched_role_count = _import_role_completions(ctx.guild, cur, extra_challenges=created_name_to_id)

                # Ensure first victors have completion rows even if their current roles were removed before this import.
                for plan, created_ids in zip(plans, created_by_plan, strict=True):
                    for challenge_id, victor_ids in zip(created_ids, plan.first_victor_ids, strict=True):
                        for user_id in victor_ids:
                            ChallengeCompletionsTemp.add(user_id, challenge_id, cur=cur)
                            first_victor_work.add((user_id, challenge_id))

        except (ValueError, SQLiteIntegrityError) as error:
            return await ctx.send(f"import failed; nothing was saved: {error}")

        for user_id, challenge_id in sorted(first_victor_work):
            ChallengeCompletionsTemp.mark_first(user_id, challenge_id)

        challenge_count = sum(len(ids) for ids in created_by_plan)
        link_summary = " channel links were saved" if link_channels else " no channel links were changed"

        return await ctx.send(
            f"imported **{challenge_count}** challenges from **{len(plans)}** channels. Imported **{added}** new role completions from {matched_role_count} known challenge roles; {already_recorded} were already recorded. Marked **{len(first_victor_work)}** first-victor records." + link_summary)

    @commands.command(aliases=["relink_challenge", "link_ch"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def link_challenge(self, ctx: commands.Context, channel: discord.TextChannel, *, query: str):
        if channel.guild.id != ctx.guild.id:
            return await ctx.send("that channel is not in this server")

        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        previous_channel_id = challenge.get("linked_channel_id")
        Challenges.update(challenge["id"], linked_channel_id=channel.id)
        try:
            await challenges.sync_linked_challenge(self.bot, {**challenge, "linked_channel_id": channel.id})
        except (ValueError, discord.DiscordException) as error:
            return await ctx.send(f"saved the channel link, but could not sync the messages: {error}")

        action = "relinked" if previous_channel_id is not None else "linked"
        previous = f" (previously <#{previous_channel_id}>)" if previous_channel_id is not None else ""
        return await ctx.send(f"{action} **{challenge['name']}** to {channel.mention}{previous}", allowed_mentions=discord.AllowedMentions.none())

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def mark_first(self, ctx: commands.Context, query: str, *args):
        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        with controller.db_cursor() as cur:
            for arg in args:
                try:
                    member = await commands.MemberConverter().convert(ctx, arg)
                    ChallengeCompletionsTemp.mark_first(member.id, challenge['id'], cur=cur)
                except commands.MemberNotFound:
                    return await ctx.send(f"couldn't find member: `{arg}`")

        return await ctx.send("done")

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def add_comp(self, ctx: commands.Context, query: str, *args):
        try:
            targets = await _parse_completion_targets(ctx, query, args)
        except ValueError as error:
            return await ctx.send(str(error))

        added = 0

        for member_id, challenge in targets:
            if await add_completion(self.bot, ctx.guild, member_id, challenge):
                added += 1

        return await ctx.send(f"done, added **{added}** completions; **{len(targets) - added}** were already recorded")

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def reject_comp(self, ctx: commands.Context, query: str, *args):
        try:
            targets = await _parse_completion_targets(ctx, query, args)
        except ValueError as error:
            return await ctx.send(str(error))

        for member_id, challenge in targets:
            await remove_completion(self.bot, ctx.guild, member_id, challenge)

        return await ctx.send(f"done, rejected **{len(targets)}** completions")

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def sync_ch(self, ctx: commands.Context, *query):
        challenge = challenges.find_challenge(ctx.guild, ' '.join(query))
        if challenge is None:
            return await ctx.send("challenge not found")

        await challenges.sync_linked_challenge(self.bot, challenge)
        return await ctx.send('done')

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def sync_all(self, ctx: commands.Context):
        await challenges.sync_all_linked_challenges(self.bot)
        return await ctx.send('done')

    @commands.command()
    @general.has_perms("owner")
    @general.try_bot_perms
    async def fix_inheritances(self, ctx: commands.Context):
        added = ChallengeCompletionsTemp.ensure_all_implied()
        return await ctx.send(f'done, added {added}')

    @commands.command(aliases=["import_relations", "import_inheritances"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def import_role_relations(self, ctx: commands.Context, channel: discord.TextChannel):
        """Import challenge inheritance from a role-relations channel."""
        if channel.guild.id != ctx.guild.id:
            return await ctx.send("that channel is not in this server")

        try:
            role_pairs = [
                pair
                async for message in channel.history(limit=None, oldest_first=True)
                for pair in _parse_role_relation_mentions(message.content)
            ]
        except (discord.Forbidden, discord.HTTPException) as error:
            return await ctx.send(f"could not read that channel: {error}")

        with database.controller.db_cursor() as cur:
            challenges_by_name = {challenge["name"].casefold(): challenge for challenge in Challenges.get_all(cur=cur)}
            challenges_by_id = {challenge["id"]: challenge for challenge in challenges_by_name.values()}
            challenge_id_by_role: dict[int, int | None] = {}

            for role_id in {role_id for pair in role_pairs for role_id in pair}:
                role = ctx.guild.get_role(role_id)
                if role is None:
                    return await ctx.send(
                        f"import failed; nothing was saved: could not find role `{role_id}`"
                    )

                role_info = _parse_challenge_role(role)
                if role_info is None:
                    # The relations channel may also contain unrelated roles.
                    challenge_id_by_role[role_id] = None
                    continue

                challenge = challenges_by_name.get(role_info["name"].casefold())
                if challenge is None:
                    return await ctx.send(
                        f"import failed; nothing was saved: role `{role.name}` "
                        "does not match a challenge in the database",
                        allowed_mentions=discord.AllowedMentions.none(),
                    )

                challenge_id_by_role[role_id] = challenge["id"]

            relations: set[tuple[int, int]] = set()
            ignored_upgrades = 0
            ignored_non_challenges = 0

            for parent_role_id, child_role_id in role_pairs:
                parent_id = challenge_id_by_role[parent_role_id]
                child_id = challenge_id_by_role[child_role_id]

                if parent_id is None or child_id is None:
                    ignored_non_challenges += 1
                    continue

                if parent_id == child_id:
                    continue

                parent = challenges_by_id[parent_id]
                if parent.get("upgrade_of_id") == child_id:
                    ignored_upgrades += 1
                    continue

                relations.add((parent_id, child_id))

            Challenges.replace_relations(relations, cur=cur)

        return await ctx.send(
            f"imported **{len(relations)}** challenge relations from {channel.mention}; "
            f"ignored **{ignored_upgrades}** upgrade relations and "
            f"**{ignored_non_challenges}** non-challenge relations"
        )

    @commands.command(aliases=["clear_completions", "clear_victors"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def clear_challenge_victors(self, ctx: commands.Context, *, query: str):
        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        with controller.db_cursor() as cur:
            victor_ids = ChallengeCompletionsTemp.get_for_challenge(challenge["id"], cur=cur)

            for user_id in victor_ids:
                ChallengeCompletionsTemp.remove(user_id, challenge["id"], cur=cur)

        if not victor_ids:
            return await ctx.send(f"**{challenge['name']}** has no recorded victors.", allowed_mentions=discord.AllowedMentions.none())

        lines = [f"cleared **{len(victor_ids)}** victors from **{challenge['name']}**:", *(f"- <@{user_id}>" for user_id in victor_ids)]
        message = ""

        for line in lines:
            if message and len(message) + len(line) + 1 > 1900:
                await ctx.send(message, allowed_mentions=discord.AllowedMentions.none())
                message = line
            else:
                message = f"{message}\n{line}" if message else line

        return await ctx.send(message, allowed_mentions=discord.AllowedMentions.none())

    @commands.command(aliases=["change_points", "ch_points"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def set_points(self, ctx: commands.Context, query: str, points: int):
        challenge = challenges.find_challenge(ctx.guild, query)
        if challenge is None:
            return await ctx.send("challenge not found")

        previous_points = challenge["points"]
        if not Challenges.update(challenge["id"], points=points):
            return await ctx.send("the challenge no longer exists in the database")

        sync_note = ""
        if challenge.get("linked_channel_id") is not None:
            try:
                await challenges.sync_linked_challenge(self.bot, {**challenge, "points": points})
                sync_note = " The linked channel was synchronized."
            except (ValueError, discord.DiscordException) as error:
                sync_note = f" The points were saved, but the linked channel could not be synchronized: {error}"

        return await ctx.send(f"changed **{challenge['name']}** from **{previous_points}** to **{points}** points.{sync_note}", allowed_mentions=discord.AllowedMentions.none())


    @commands.command(aliases=["pts_regression"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def debug_points_regression(self, ctx: commands.Context, member: discord.Member = None):
        await stat_checker(ctx, member, point_regression=True)


    @commands.command(aliases=["leaderboard_regression", "lb_regression"])
    @general.has_perms("owner")
    @general.try_bot_perms
    async def debug_leaderboard_regression(self, ctx: commands.Context):
        ranked_leaderboard = get_regression_ranked_leaderboard(ctx.guild)
        lines = [
            "# __LEADERBOARD WITH POINT REGRESSION__",
            "",
        ]

        if ranked_leaderboard:
            for rank, points, members in ranked_leaderboard:
                for member in members:
                    lines.append(f"**#{rank}** {member.mention} — **`{format_number(points)} pts`**")
        else:
            lines.append("*no ranked members*")

        pages = []
        current_page = ""

        for line in lines:
            candidate = f"{current_page}\n{line}" if current_page else line

            if current_page and len(candidate) > 1900:
                pages.append(current_page)
                current_page = line
            else:
                current_page = candidate

        if current_page:
            pages.append(current_page)

        for index, page in enumerate(pages):
            if index == 0:
                await ctx.reply(page, allowed_mentions=discord.AllowedMentions.none(), mention_author=False)
            else:
                await ctx.send(page, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot: commands.Bot):
    await bot.add_cog(ChallengesCog(bot))
