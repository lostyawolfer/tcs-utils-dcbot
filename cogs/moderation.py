"""ModerationCog — kick/ban/mute/warn/etc., channel locks, message purge, jokes."""
import asyncio
import logging

import discord
from discord import activity
from discord.ext import commands
from discord.ui import View, button

from modules import config, general, moderation
from modules.general import timed_delete_msg
from modules.role_management import RoleSession

log = logging.getLogger(__name__)


class ConfirmDeleteView(View):
    def __init__(self, author: discord.User):
        super().__init__(timeout=30)
        self.author = author
        self.result = None

    async def interaction_check(self, interaction: discord.Interaction):
        if interaction.user.id != self.author.id:
            await interaction.response.defer(ephemeral=True)  # type: ignore
            await interaction.followup.send("this confirmation ain't for you pal", ephemeral=True)
            return False
        return True

    @button(label="proceed", style=discord.ButtonStyle.danger)  # type: ignore
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.result = True
        await interaction.message.edit(content=":wastebasket: proceeding with deletion...", view=None)
        self.stop()

    @button(label="cancel", style=discord.ButtonStyle.secondary)  # type: ignore
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.result = False
        await interaction.message.edit(content="❌ deletion canceled", view=None)
        self.stop()


class ModerationCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    # ── jokes ───────────────────────────────────────────────────────────────

    @commands.command()
    @general.try_bot_perms
    async def van(self, ctx, member: discord.Member = None, *, reason: str = None):
        try:
            msg = f'{member.mention} has been vanned :white_check_mark:'
            if reason:
                msg += f'\nreason: {reason}'
            await ctx.send(msg)
        except AttributeError:
            await ctx.send('you didnt specify who to van')

    @commands.command()
    @general.try_bot_perms
    async def war(self, ctx, member: discord.Member = None, *, reason: str = None):
        try:
            msg = f'{member.mention} has been warred :white_check_mark:'
            if reason:
                msg += f'\nreason: {reason}'
            await ctx.send(msg)
        except AttributeError:
            await ctx.send('you didnt specify who to war')

    @commands.command()
    @general.try_bot_perms
    async def moot(self, ctx, member: discord.Member = None, *, reason: str = None):
        try:
            msg = f'{member.mention} has been mooted :white_check_mark:'
            if reason:
                msg += f'\nreason: {reason}'
            await ctx.send(msg)
        except AttributeError:
            await ctx.send('you didnt specify who to moot')

    # ── pin / unpin ─────────────────────────────────────────────────────────

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('manage_messages')
    async def pin(self, ctx):
        if not ctx.message.reference or not ctx.message.reference.resolved:
            return await ctx.send("you have to reply to a message to pin it")
        msg = ctx.message.reference.resolved
        return await msg.pin()

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('manage_messages')
    async def unpin(self, ctx):
        if not ctx.message.reference or not ctx.message.reference.resolved:
            return await ctx.send("you have to reply to a message to unpin it")
        msg = ctx.message.reference.resolved
        return await msg.unpin()

    # ── kick / ban / mute / unmute ──────────────────────────────────────────

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('kick_members')
    @general.can_moderate_member
    async def kick(self, ctx, member: discord.Member = None, *, reason: str = None):
        try:
            await member.send(
                f'hey there! you got kicked from **these challenges suck** for the following reason:\n'
                f'> {reason}\n'
                f'\n'
                f"this isn't a ban. [you can freely reapply to the server at any point if you wish!](https://discord.gg/AU2yAuXJQ7)\n"
                f"-# (if the link isn't working, try contacting the mods - you can text to this bot and i will send the message to mod chat with your user mention so they could see your profile!)"
            )
            await ctx.send('-# sent the kicked guy a dm btw')
        except discord.HTTPException:
            log.warning("kick: failed to DM kicked member", exc_info=True)
            await ctx.send('-# couldnt send the guy a dm bc discord dumb asf')
        await member.kick(reason=reason)

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('ban_members')
    @general.can_moderate_member
    async def ban(self, ctx, member: discord.Member = None, *, reason: str = None):
        await member.ban(reason=reason, delete_message_seconds=0)

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('moderate_members')
    @general.can_moderate_member
    async def mute(self, ctx, member: discord.Member = None, duration: str = None, *, reason: str = None):
        if not duration:
            await ctx.send('u forgot to specify duration bro. i gotchu tho. default value is 5 min')
            duration = '5m'

        timeout_duration = moderation.get_timeout_duration(duration)
        await member.timeout(timeout_duration, reason=reason)

        formatted_duration = moderation.format_timedelta(timeout_duration)
        await ctx.send(f"muted the guy for {formatted_duration} :white_check_mark:")

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('moderate_members')
    @general.can_moderate_member
    async def unmute(self, ctx, member: discord.Member = None, *, reason: str = None):
        await moderation.unmute(ctx, member, reason)

    # ── warns ────────────────────────────────────────────────────────────---

    @commands.command()
    @general.try_bot_perms
    @general.has_perms('moderate_members')
    @general.can_moderate_member
    async def warn(self, ctx, member: discord.Member = None, *, reason: str = None):
        if member is None:
            return await ctx.send("you didnt specify who to warn")
        return await moderation.warn(ctx, member, reason)


    @commands.command()
    @general.try_bot_perms
    @general.has_perms('moderate_members')
    async def unwarn(self, ctx, member: discord.Member = None, warn_id: int = None):
        if member is None:
            return await ctx.send("you didnt specify who to unwarn and what warn to remove")
        if warn_id is None:
            return await ctx.send("you didn't specify warn id")
        return await moderation.unwarn(ctx, member, warn_id)


    @commands.command()
    @general.try_bot_perms
    async def warns(self, ctx, member: discord.Member = None):
        if member is None:
            return await ctx.send("you didnt specify whose warns to see")

        warns = moderation.DBWarns.get_warns(member.id)

        if not warns:
            return await ctx.send(
                "this guy doesn't have warns they're an outstanding citizen :white_check_mark:"
            )

        await moderation.sync_warn_roles(member)

        entries = []
        for index, warn in enumerate(warns, 1):
            (warn_id, user_id, moderator_id, message_id, channel_id, warned_at, warn_reason) = warn

            reason = warn_reason or "*no reason provided*"
            if len(reason) > 600:
                reason = f"{reason[:597]}..."

            jump_url = (
                f"https://discord.com/channels/{ctx.guild.id}/"
                f"{channel_id}/{message_id}"
            )

            entries.append(
                f"**{index}.** `id {warn_id}` - by <@{moderator_id}> for \"{reason}\" at <t:{warned_at}:d> *([jump to warn]({jump_url}))*"
            )

        header = f"## warns for {member.display_name}"
        output = header

        for entry in entries:
            if len(output) + len(entry) + 2 > 1900:
                await ctx.send(output, allowed_mentions=discord.AllowedMentions.none())
                output = entry
            else:
                output += f"\n{entry}"

        return await ctx.send(output, allowed_mentions=discord.AllowedMentions.none())

    @commands.command(aliases=["allwarns"])
    @general.try_bot_perms
    @general.has_perms("moderate_members")
    async def all_warns(self, ctx):
        await moderation.all_warns(ctx)

    @commands.command()
    @general.try_bot_perms
    @general.has_perms("moderate_members")
    async def clear_warns(self, ctx, member: discord.Member = None):
        moderation.DBWarns.clear_warns(member.id)
        await moderation.sync_warn_roles(member)
        await ctx.send("cleared all warns :white_check_mark:")

    # ── channel lock / unlock ───────────────────────────────────────────────

    @commands.command()
    @general.try_bot_perms
    @general.has_perms("manage_channels")
    async def lock(self, ctx):
        default_role = ctx.guild.default_role
        overwrite = ctx.channel.overwrites_for(default_role)
        overwrite.send_messages = False
    
        await ctx.channel.set_permissions(default_role, overwrite=overwrite)
        await ctx.send(config.message("channel_lock"))
    
    
    @commands.command()
    @general.try_bot_perms
    @general.has_perms("manage_channels")
    async def unlock(self, ctx):
        default_role = ctx.guild.default_role
        overwrite = ctx.channel.overwrites_for(default_role)
        overwrite.send_messages = None
    
        await ctx.channel.set_permissions(default_role, overwrite=overwrite)
        await ctx.send(config.message("channel_unlock"))

    # ── message purge ───────────────────────────────────────────────────────

    @commands.command()
    @general.has_perms('manage_messages')
    @general.try_bot_perms
    async def r(self, ctx, start_id: int, end_id: int = None):
        channel = ctx.channel
        await ctx.message.delete()

        res_msg = await ctx.send(':brain: finding messages to delete')

        if end_id is None:
            if start_id > 30:
                return await general.timed_delete_msg(res_msg, 'u tried to delete >30 msgs with recent deletion, make sure u doin the right thing. to delete more than 30 use message ids')

            messages = []
            async for msg in channel.history(limit=start_id + 1):  # +1 to skip the res_msg
                if msg.id != res_msg.id:
                    messages.append(msg)

            await channel.delete_messages(messages)
            return await timed_delete_msg(res_msg, f'deleted {len(messages)} recent messages', 5)

        else:
            try:
                start_message = await channel.fetch_message(start_id)
                end_message = await channel.fetch_message(end_id)
            except discord.NotFound:
                return await timed_delete_msg(res_msg, "one of the message ids wasn't found, make sure u doin the right thing", 10)
            except discord.HTTPException as e:
                return await timed_delete_msg(res_msg, f'unable to fetch msgs: {e}', 10)

            if start_message.created_at > end_message.created_at:
                start_message, end_message = end_message, start_message

            await res_msg.edit(content=':brain: selecting messages to delete')
            messages_to_delete = []
            async for message in channel.history(
                limit=None,
                before=end_message.created_at,
                after=start_message.created_at,
            ):
                messages_to_delete.append(message)

            if start_message not in messages_to_delete:
                messages_to_delete.append(start_message)
            if end_message not in messages_to_delete:
                messages_to_delete.append(end_message)

            await res_msg.edit(content=':brain: sorting messages to delete')
            messages_to_delete.sort(key=lambda m: m.created_at)

            if not messages_to_delete:
                return await timed_delete_msg(res_msg, 'there are no messages between those ids', 10)

            total_to_delete = len(messages_to_delete)
            if total_to_delete > 50:
                view = ConfirmDeleteView(ctx.author)
                await res_msg.edit(content=f'⚠️ ur about to delete **{total_to_delete} messages**. u sure?', view=view)
                await view.wait()

                if view.result is None or not view.result:
                    return await timed_delete_msg(res_msg, 'deletion cancelled', 10)

            total_deleted = 0
            message_chunks = [messages_to_delete[i:i + 100] for i in range(0, len(messages_to_delete), 100)]

            for chunk in message_chunks:
                await res_msg.edit(content=f':wastebasket: deleting {len(chunk)} messages (total so far: {total_deleted}) (total to delete: {len(messages_to_delete)})')
                await channel.delete_messages(chunk)
                total_deleted += len(chunk)
                await asyncio.sleep(1)

            return await timed_delete_msg(res_msg, f'deleted {total_deleted} messages', 10)




async def setup(bot: commands.Bot):
    await bot.add_cog(ModerationCog(bot))
