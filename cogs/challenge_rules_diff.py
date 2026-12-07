import asyncio
import difflib
import discord
from discord.ext import commands
from modules.config.ids import channels

class ChallengeRulesDiff(commands.Cog):
    def __init__(self, bot):
        self.bot: commands.Bot = bot
        self.messages = {}
        self._history_loaded = False
        self._history_lock = asyncio.Lock()


    async def load_history(self) -> None:
        if self._history_loaded:
            return

        async with self._history_lock:
            if self._history_loaded:
                return

            channel = self.bot.get_channel(channels["challenge_rules"])
            if channel is None:
                channel = await self.bot.fetch_channel(
                    channels["challenge_rules"]
                )

            if not isinstance(channel, discord.TextChannel):
                raise TypeError("challenge_rules is not a text channel")

            messages: dict[int, str] = {} # build separately so a failed load does not destroy a good cache
            async for message in channel.history(
                    limit=None,
                    oldest_first=True,
            ):
                messages[message.id] = message.content

            self.messages = messages
            self._history_loaded = True

    @commands.Cog.listener()
    async def on_ready(self):
        await self.load_history()

    @staticmethod
    def parse_sections(content: str):
        sections = {}
        current_header = None
        current_lines = []

        for line in content.splitlines():
            if line == '-# ** **': continue

            if line.startswith('# '):
                if current_header is not None:
                    sections[current_header] = current_lines
                current_header = line
                current_lines = []

            elif current_header is not None: current_lines.append(line)

        if current_header is not None:
            sections[current_header] = current_lines

        return sections

    @staticmethod
    def format_messages(header, diff):
        opening = f"{header}\n```diff\n"
        closing = "\n```"
        available_space = 2000 - len(opening) - len(closing)
        remaining = diff.replace("```", "``\u200b`") # zero-width space to not close block
        chunks = []

        while remaining:
            if len(remaining) <= available_space:
                chunks.append(remaining)
                break

            split_at = remaining.rfind("\n", 0, available_space + 1)

            if split_at < available_space // 2:
                split_at = available_space
                chunks.append(remaining[:split_at])
                remaining = remaining[split_at:]
            else:
                chunks.append(remaining[:split_at])
                remaining = remaining[split_at + 1:]

        return [f"{opening}{chunk}{closing}" for chunk in chunks]

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.channel.id == channels['challenge_rules']:
            self.messages[message.id] = message.content

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        self.messages.pop(payload.message_id, None)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        if payload.channel_id != channels['challenge_rules'] or 'content' not in payload.data: return

        before_content: str | None = self.messages.get(payload.message_id)
        after_content: str = payload.data['content'] or ''

        if before_content is None:
            try:
                channel = self.bot.get_channel(channels['challenge_rules'])
                message = await channel.fetch_message(payload.message_id)
                self.messages[message.id] = after_content
            except discord.HTTPException: pass
            return
        before_content: str

        if before_content == after_content: return

        self.messages[payload.message_id] = after_content

        before_sections = self.parse_sections(before_content)
        after_sections = self.parse_sections(after_content)
        updates_channel = self.bot.get_channel(channels['challenge_rules_updates'])

        for header in dict.fromkeys([*before_sections, *after_sections]): # to clean up duplicates while saving order
            before_lines = before_sections.get(header, [])
            after_lines = after_sections.get(header, [])

            if before_lines == after_lines:
                continue

            diff = "\n".join(difflib.unified_diff(before_lines, after_lines, n=2, lineterm=""))

            for output in self.format_messages(header, diff):
                await updates_channel.send(output, allowed_mentions=discord.AllowedMentions.none())

async def setup(bot: commands.Bot):
    await bot.add_cog(ChallengeRulesDiff(bot))