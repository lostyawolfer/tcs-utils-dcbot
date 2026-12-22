from __future__ import annotations

import re
import discord
from typing import TypeAlias

EmojiObject: TypeAlias = discord.Emoji | discord.PartialEmoji
_EMOJI_REFERENCE_RE = re.compile(r"<a?:[A-Za-z0-9_]+:\d+>")

class EmojiNotFoundError(LookupError):
    ...

class ApplicationEmojiCache:
    def __init__(self) -> None:
        self._by_id: dict[int, EmojiObject] = {}
        self._by_name: dict[str, EmojiObject] = {}

    async def load(self, bot: discord.Client) -> None:
        emojis = await bot.fetch_application_emojis()
        self._by_id = {emoji.id: emoji for emoji in emojis}
        self._by_name = {emoji.name: emoji for emoji in emojis}

    def add(self, emoji: EmojiObject) -> None:
        if emoji.id is None or emoji.name is None:
            raise ValueError("cached emoji must have both an ID and a name")

        previous_id = self._by_id.get(emoji.id)
        if previous_id is not None:
            self._by_name.pop(previous_id.name, None)

        previous_name = self._by_name.get(emoji.name)
        if previous_name is not None and previous_name.id != emoji.id:
            self._by_id.pop(previous_name.id, None)

        self._by_id[emoji.id] = emoji
        self._by_name[emoji.name] = emoji

    def remove(self, key: int | str | EmojiObject) -> EmojiObject | None:
        if isinstance(key, (discord.Emoji, discord.PartialEmoji)):
            key = key.id if key.id is not None else key.name

        if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
            emoji = self._by_id.pop(int(key), None)
        else:
            emoji = self._by_name.pop(str(key), None)

        if emoji is None:
            return None

        self._by_id.pop(emoji.id, None)
        self._by_name.pop(emoji.name, None)
        return emoji

    def by_name(self, name: str) -> EmojiObject | None:
        return self._by_name.get(name)

    def by_id(self, emoji_id: int) -> EmojiObject | None:
        return self._by_id.get(emoji_id)


_application_emoji = ApplicationEmojiCache()


##########################################


async def load_app_emoji(bot: discord.Client) -> None:
    await _application_emoji.load(bot)


def cache_app_emoji(emoji: EmojiObject) -> None:
    _application_emoji.add(emoji)


def uncache_application_emoji(key: int | str | EmojiObject) -> EmojiObject | None:
    return _application_emoji.remove(key)


def find(guild: discord.Guild, name: str) -> EmojiObject | None:
    guild_emoji = discord.utils.get(guild.emojis, name=name)
    if guild_emoji is not None:
        return guild_emoji
    return _application_emoji.by_name(name)


def find_by_id(guild: discord.Guild, emoji_id: int) -> EmojiObject | None:
    guild_emoji = discord.utils.get(guild.emojis, id=emoji_id)
    if guild_emoji is not None:
        return guild_emoji
    return _application_emoji.by_id(emoji_id)


def require(guild: discord.Guild, name: str) -> EmojiObject:
    emoji = find(guild, name)
    if emoji is None:
        raise EmojiNotFoundError(f"missing guild/application emoji: `{name}`")
    return emoji


def from_reference(guild: discord.Guild, reference: str) -> EmojiObject:
    """Resolve a stored emoji name, ID, or Discord emoji reference."""
    reference = reference.strip()

    if _EMOJI_REFERENCE_RE.fullmatch(reference):
        partial = discord.PartialEmoji.from_str(reference)
        return find_by_id(guild, partial.id) or partial

    if reference.isdigit():
        emoji = find_by_id(guild, int(reference))
        if emoji is None:
            raise EmojiNotFoundError(f"missing emoji ID: `{reference}`")
        return emoji

    return require(guild, reference)