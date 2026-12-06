import re
from discord.ext.commands import Bot as DiscordBot
from discord import Guild as DiscordGuild
from database.controller import Members, db_cursor
db_members = Members()

async def build_member_db(bot: DiscordBot, guild: DiscordGuild) -> None:
    with db_cursor() as cur:
        main_channel = guild.get_channel(1426972811293098014)
        channels = [main_channel] + [
            channel
            for channel in guild.text_channels
            if channel.id != main_channel.id
        ]

        for channel in channels:
            async for msg in channel.history(limit=None, oldest_first=True):
                ts = int(msg.created_at.timestamp())

                if not msg.author.bot:
                    db_members.add_member(msg.author.id, cur=cur)
                    db_members.add_message(msg.id, msg.channel.id, msg.author.id, ts, cur=cur)

                elif msg.author == bot.user and channel.id == 1426972811293098014:
                    if '<:join:1436503008924926052>' in msg.content or '<:join:1434612824067408003>' in msg.content:
                        user_id = [int(user_id) for user_id in re.findall(r"<@!?(\d{17,19})>", msg.content)][0]
                        db_members.add_member(user_id, cur=cur)
                        db_members.add_message(msg.id, 0, user_id, ts, cur=cur)