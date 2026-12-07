"""Entry point for tcs-utils-dcbot.

Sets up logging, loads cog extensions, and starts the bot. All commands and
event handlers live in the ``cogs/`` package; ``modules/`` holds the business
logic.

``modules.verification`` is imported for its side-effect of self-registering
its own ``@bot.listen`` / ``@tasks.loop`` hooks at import time. That wiring
has not yet moved into a cog — see "Phase 2.5" in the refactor plan, which
will migrate it once Phase 5 lands the pure-logic test suite.
"""
import asyncio
import discord
import modules.verification  # noqa: F401 -- side-effect: registers @bot.listen / @tasks.loop
from pathlib import Path
from modules import config, logging_config
from modules.bot_init import bot
from database.controller import create_db
from modules.config.ids import channels
from scripts.build_member_db import build_member_db

logging_config.setup()
bot.pings = True

DB_PATH = Path(__file__).resolve().with_name("tcs.db")

EXTENSIONS: list[str] = [
    'cogs.core',
    'cogs.moderation',
    'cogs.activity',
    'cogs.points',
    'cogs.saves',
    'cogs.server_events',
    'cogs.challenges',
    'cogs.verification',
    'cogs.challenge_rules_diff'
]


async def bootstrap_member_db() -> None:
    """Build the initial database using a temporary, otherwise inactive client.

    The actual bot is not connected and none of its extensions are loaded while
    this runs, so commands and event handlers cannot react to server activity.
    """
    bootstrap = discord.Client(intents=bot.intents)
    build_succeeded = False

    @bootstrap.event
    async def on_ready():
        nonlocal build_succeeded

        try:
            channel = bootstrap.get_channel(channels['chat'])
            if channel is None:
                channel = await bootstrap.fetch_channel(channels['chat'])

            if not isinstance(channel, discord.TextChannel):
                raise TypeError(f"channel {channels['chat']} does not exist")

            await channel.send(
                ":orange_circle: creating the member db\n"
                "-# the bot will be unavailable and will not react to anything until the entire server history has been scanned so uh yeah idk survive without me for like an hour or two or something ig"
            )

            await build_member_db(bootstrap, channel.guild)
            build_succeeded = True

            await channel.send(":green_circle: member database created! Starting the bot...")
        except Exception:
            import traceback
            traceback.print_exc()
            print("member db build failed")
            try:
                await channel.send(":x: member db build failed. shutting down. check logs")
            except (discord.DiscordException, UnboundLocalError):
                pass
        finally:
            await bootstrap.close()

    await bootstrap.start(config.TOKEN)

    if not build_succeeded:
        raise RuntimeError("Initial member database build did not complete")


async def main():
    needs_db_build = not DB_PATH.is_file()
    create_db()

    if needs_db_build:
        try:
            await bootstrap_member_db()
        except Exception:
            DB_PATH.unlink(missing_ok=True)
            raise

    async with bot:
        for ext in EXTENSIONS:
            await bot.load_extension(ext)
        await bot.start(config.TOKEN)


if __name__ == '__main__':
    asyncio.run(main())
