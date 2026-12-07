import re
from sys import stdout
from discord import Client as DiscordClient
from discord import Guild as DiscordGuild
from database.controller import Members, db_cursor
db_members = Members()

def clear_and_print(text):
    stdout.write('\033[F\033[2K')
    stdout.flush()
    print(text)

async def build_member_db(bot: DiscordClient, guild: DiscordGuild) -> None:
    print('--- BUILDING MEMBER DB ---')
    with db_cursor() as cur:
        main_channel = guild.get_channel(1426972811293098014)
        channels = [main_channel] + [
            channel
            for channel in guild.text_channels
            if channel.id != main_channel.id
        ]

        print(f'got da channels / {len(channels)} channels')
        for channel in channels:
            print(f'// doing channel {channel.name} //')
            print()
            _msg_cnt = 0
            async for msg in channel.history(limit=None, oldest_first=True):
                ts = int(msg.created_at.timestamp())

                if _msg_cnt%50==0: clear_and_print(f'did {_msg_cnt} messages in {channel.name}... [{msg.created_at.date().strftime('%d %b %Y')}]')
                _msg_cnt+=1

                if not msg.author.bot:
                    db_members.add_member(msg.author.id, cur=cur)
                    db_members.add_message(msg.id, msg.channel.id, msg.author.id, ts, cur=cur)

                elif msg.author == bot.user and channel.id == 1426972811293098014:
                    if '<:join:1436503008924926052>' in msg.content or '<:join:1434612824067408003>' in msg.content:
                        user_id = [int(user_id) for user_id in re.findall(r"<@!?(\d{17,19})>", msg.content)][0]
                        db_members.add_member(user_id, cur=cur)
                        db_members.add_message(msg.id, 0, user_id, ts, cur=cur)