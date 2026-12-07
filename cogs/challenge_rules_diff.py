import difflib
import discord
from discord.ext import commands
from modules.config.ids import channels

class ChallengeRulesDiff(commands.Cog):
    def __init__(self, bot):
        self.bot: commands.Bot = bot
        self.messages = {}

    async def load(self):
        channel = self.bot.get_channel(channels['challenge_rules'])
        async for message in channel.history(limit=None, oldest_first=True):
            self.messages[message.id] = message.content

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
        opening = f'## {header}\n```diff\n'
        closing = '\n```'
        available_space = 2000-len(opening)-len(closing)
        remaining = diff.replace('```', '``\u200b`') # zero-width space to not close diff block
        chunks = []

        while remaining: # split into multiple messages if diff too long
            split_at = remaining.rfind('\n', 0, available_space)
            if split_at < available_space//2: split_at = available_space
            chunks.append(remaining)
            if remaining.startswith('\n'):
                remaining = remaining[1:]

        return [f'{opening}{chunk}{closing}' for chunk in chunks]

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