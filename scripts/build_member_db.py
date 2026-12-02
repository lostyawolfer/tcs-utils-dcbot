import re
from discord.ext.commands import Bot as DiscordBot
from discord import Guild as DiscordGuild
from database.controller import Members, db_cursor
db_members = Members()

async def build_member_db(bot: DiscordBot, guild: DiscordGuild) -> None:
    with db_cursor() as cur:
        for channel in guild.text_channels:
            async for msg in channel.history(limit=None, oldest_first=True):
                ts = int(msg.created_at.timestamp())

                if not msg.author.bot:
                    db_members.add_message(msg.author.id, ts, int(msg.author.joined_at.timestamp()), cur=cur)
                    author_perms = msg.author.guild_permissions
                    if getattr(author_perms, 'moderate_members', False):
                        if msg.content.startswith('.warn'):
                            try: user_id = int(re.findall(r'\d{17,19}', msg.content)[0])
                            except IndexError: continue
                            match = re.search(r"\d{17,19}", msg.content)
                            user_id = int(match.group())
                            reason = msg.content[match.end():].strip()
                            db_members.warn(user_id, msg.author.id, reason, ts, cur=cur)
                        elif msg.content.startswith('.clear_warns'):
                            user_id = int(re.findall(r'\d{17,19}', msg.content)[0])
                            db_members.clear_warns(user_id, cur=cur)

                elif msg.author == bot.user:
                    if '<:join:1436503008924926052>' in msg.content:
                        user_ids = [int(user_id) for user_id in re.findall(r"<@!?(\d{17,19})>", msg.content)]
                        for user_id in user_ids:
                            db_members.add_message(user_id, ts, int(guild.get_member(user_id).joined_at.timestamp()), cur=cur)