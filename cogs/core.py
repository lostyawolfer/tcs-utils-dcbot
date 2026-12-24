"""CoreCog — bot lifecycle, error handling, and admin commands.

Owns the `on_ready` orchestrator (single sequence that build cache, restore
state, and prime the bot, in the right order), the periodic `member_checker`
task loop (which depends on the cache being built first), the global
`on_command_error` handler, and the small set of owner/admin commands.
"""
import logging
import subprocess
import sys
from database.controller import custom_cmd as db_custom_cmd

import discord
from discord.ext import commands, tasks

from modules import activity, badges, general, role_management, verification
from modules.emoji import load_app_emoji
from modules.challenges import sync_all_linked_challenges

log = logging.getLogger(__name__)

VERSION = 'v6.2.8'

CHANGELOG = f"""
# ROAD TO TCS+ part 1 | step 1
-# {VERSION}
- ahh almost almost rttcs+p1 step 2
- like fr fr it's almost done
- also <#1502768684085678200> design changes i hope you like them (also actually for real fixed the adding everyone who completed the challenge to the thread for real this time)
"""


class CoreCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def cog_unload(self):
        # Stop the task loop if the cog is unloaded (e.g. during reload).
        if self.member_checker.is_running():
            self.member_checker.cancel()

    # ── periodic checks ─────────────────────────────────────────────────────

    @tasks.loop(minutes=15)
    async def member_checker(self):
        await activity.run_activity_checks()

    @member_checker.error
    async def _member_checker_error(self, error: Exception):
        print('! member checker error!')
        self.member_checker.restart()
        # await general.send(
        #     f'-# :warning: member_checker crashed :/ ```{error}```\n\n'
        #     '-# restarted it, but if you need to restart it manually use '
        #     '.force_check_all (available to mods too btw)',
        #     'mod_chat',
        # )

    # ── events ──────────────────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_ready(self):
        await load_app_emoji(self.bot)
        await general.send('-# bot started', 'mod_chat')

        msg = await general.send(f':radio_button: bot connected... {VERSION}')
        await general.set_status('starting up...', status=discord.Status.idle)  # type: ignore
        await self.bot.wait_until_ready()
        self.bot.add_view(badges.WardrobeOpenView())
        await msg.edit(content=':radio_button: connecting to badge wardrobe...')
        await badges.ensure_wardrobe_message(self.bot)
        await msg.edit(content=':radio_button: syncing host ping reactions...')
        await activity.sync_interested_reactions()
        await msg.edit(content=':radio_button: fetching role relations...')
        await role_management.load_role_relations(self.bot)
        await msg.edit(content=':radio_button: restoring verification sessions...')
        await verification.restore_sessions(self.bot)
        await msg.edit(content=f':green_circle: restart complete!{CHANGELOG}')
        await sync_all_linked_challenges(self.bot)

        if not self.member_checker.is_running():
            self.member_checker.start()

    @commands.Cog.listener()
    async def on_command_error(self, ctx: commands.Context, error: Exception):
        if isinstance(error, commands.MissingRequiredArgument):
            await ctx.send(f'missing argument: `{error.param.name}`')
        elif isinstance(error, commands.MemberNotFound):
            await ctx.send(f"couldn't find member: `{error.argument}`")
        elif isinstance(error, commands.BadArgument):
            await ctx.send(f'bad argument: {error}')
        elif isinstance(error, commands.CommandNotFound):
            pass  # silently ignore unknown commands
        elif not isinstance(error, commands.CommandInvokeError):
            # CommandInvokeError means it was already handled by try_bot_perms
            await ctx.send(f'something went wrong: ```{error}```')

    # ── commands ────────────────────────────────────────────────────────────

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('owner')
    async def load_role_relations(self, ctx):
        await role_management.load_role_relations(self.bot)
        await ctx.message.add_reaction("✅")

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('owner')
    async def p(self, ctx):
        if self.bot.pings:
            await ctx.message.add_reaction("🪫")
            self.bot.pings = False
        else:
            await ctx.message.add_reaction("🔋")
            self.bot.pings = True

    @commands.command(aliases=['check_all', 'checkall'])
    @general.try_bot_perms
    @general.has_perms('manage_roles')
    async def force_check_all(self, ctx):
        self.member_checker.restart()
        await ctx.message.add_reaction("✅")

    @commands.command()
    @general.try_bot_perms
    async def test(self, ctx):
        await ctx.send(f'test pass\n-# {VERSION}')

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('owner')
    async def force_reactions(self, ctx):
        await activity.sync_interested_reactions()
        await ctx.message.add_reaction("✅")

    @commands.command()
    @general.try_bot_perms
    @general.has_perms("owner")
    async def reread_channel(self, ctx, channel: discord.abc.GuildChannel, messages: int | None):
        from scripts.build_member_db import clear_and_print
        from database.controller import db_cursor, Members
        import re

        if isinstance(channel, discord.ForumChannel):
            # Active threads visible to the bot.
            threads = {thread.id: thread for thread in channel.threads}

            # Publicly archived threads, followed by private archived threads if accessible.
            async for thread in channel.archived_threads(limit=None):
                threads[thread.id] = thread

            sources = list(threads.values())
        elif isinstance(channel, (discord.TextChannel, discord.Thread)):
            sources = [channel]
        else:
            raise commands.BadArgument("provide a text channel, forum channel, or thread")

        print(f"// rereading channel {channel.name} //")
        _msg_cnt = 0

        with db_cursor() as cur:
            for source in sources:
                print()
                async for msg in source.history(limit=messages, oldest_first=True):
                    ts = int(msg.created_at.timestamp())
                    clear_and_print(f"did {_msg_cnt} messages in {source.name}... [{msg.created_at.date().strftime('%d %b %Y')}]")
                    _msg_cnt += 1

                    if not msg.author.bot:
                        Members.add_member(msg.author.id, cur=cur)
                        Members.add_message(msg.id, msg.channel.id, msg.author.id, ts, cur=cur)
                    elif msg.author == self.bot.user and msg.channel.id == 1426972811293098014:
                        if "<:join:1436503008924926052>" in msg.content or "<:join:1434612824067408003>" in msg.content:
                            user_ids = re.findall(r"<@!?(\d{17,20})>", msg.content)
                            if user_ids:
                                user_id = int(user_ids[0])
                                Members.add_member(user_id, cur=cur)
                                Members.add_message(msg.id, 0, user_id, ts, cur=cur)

        await ctx.send(f"finished rereading {channel.mention}: {_msg_cnt} messages processed.")

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('owner')
    async def db(self, ctx, fetch: str, *, cmd: str = None):
        if fetch not in ('fetchone', 'fetchall', 'none', 'backup', 'restore'): return await ctx.send('fetch can be "fetchone", "fetchall", or "none"')
        elif fetch == 'none': fetch: None = None
        elif fetch == 'backup':
            from database.controller import create_backup
            try: create_backup()
            except Exception as e: return await ctx.send(f'backup failed\n```\n{e}\n```')
            return await ctx.send('backed up')
        elif fetch == 'restore':
            from database.controller import restore_backup
            try: backup = restore_backup()
            except Exception as e: return await ctx.send(f'restore failed\n```\n{e}\n```')
            if not backup: return await ctx.send('theres no backup')
            return await ctx.send('backup restored')

        if cmd is None: return await ctx.send(f'give me a command to execute')

        try: result = db_custom_cmd(cmd, fetch)
        except Exception as e: return await ctx.send(f'error!\n-# --------------\n{e}')

        return await ctx.send(f'{result}')

    @commands.command(aliases=['say', 'msg', 'message'])
    @general.try_bot_perms
    @general.has_perms('owner')
    async def send(self, ctx, channel: discord.TextChannel, *, msg: str):
        return await channel.send(msg)

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('owner')
    async def update(self, ctx):
        msg = await ctx.send(':radio_button: pulling from git...')
        try:
            result = subprocess.run(
                ['git', 'pull'],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode != 0:
                return await ctx.send(content=f':warning: git pull failed\n```{result.stderr}```')
            res = result.stdout.splitlines()
            text = ''
            for line in res:
                text = f'{text}\n-# {line}'
            await msg.edit(content=f':radio_button: pulled from git!{text}')

            # Refresh dependencies before restarting. Uses sys.executable so we
            # always hit the same venv the bot is currently running in. pip is
            # fast when everything is already at the pinned version; skipping
            # this can leave the bot in an uninstallable state after a
            # requirements.txt change.
            await msg.edit(content=f':radio_button: syncing dependencies...{text}')
            pip_result = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', '-r', 'requirements.txt', '--quiet'],
                capture_output=True,
                text=True,
                timeout=180,
            )
            if pip_result.returncode != 0:
                err_tail = pip_result.stderr[-1500:] if pip_result.stderr else '(no stderr)'
                return await ctx.send(
                    content=(
                        ':warning: pip install failed — NOT restarting\n'
                        f'```{err_tail}```'
                    )
                )
            await msg.edit(content=f':radio_button: dependencies in sync!{text}')

            await msg.edit(content=f':radio_button: restarting...{text}')
            subprocess.Popen(['systemctl', 'restart', '--user', 'tcs-utils-dcbot'])

        except subprocess.TimeoutExpired:
            await ctx.send(content=':x: git pull or pip install timed out')
        except Exception as e:
            await ctx.send(content=f':x: error: ```{e}```')


async def setup(bot: commands.Bot):
    await bot.add_cog(CoreCog(bot))
