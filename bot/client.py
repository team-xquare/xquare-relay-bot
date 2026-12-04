from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from .admins import AdminStore
from .commands import register_commands, reply
from .config import Config
from .proxmox import ProxmoxClient, ProxmoxError
from .relay import RelayClient, RelayError


log = logging.getLogger("xquare.bot")


class RelayBot(commands.Bot):
    def __init__(self, config: Config, admin_store: AdminStore):
        super().__init__(command_prefix="!", intents=discord.Intents.default())
        self.config = config
        self.admin_store = admin_store
        self.relay = RelayClient(config.relay_url, config.relay_api_key)
        self.proxmox = ProxmoxClient(config)
        self.tree.error(self.on_tree_error)

    async def setup_hook(self) -> None:
        await self.relay.start()
        register_commands(self)
        try:
            if self.config.guild_id is not None:
                guild = discord.Object(id=self.config.guild_id)
                self.tree.copy_global_to(guild=guild)
                await self.tree.sync(guild=guild)
                log.info("commands synced to guild %s", self.config.guild_id)
            else:
                await self.tree.sync()
                log.info("commands synced globally")
        except discord.HTTPException as exc:
            log.warning("command sync failed: %s", exc)

    async def close(self) -> None:
        await self.relay.close()
        await self.proxmox.close()
        await super().close()

    async def on_ready(self) -> None:
        log.info("logged in as %s (%s)", self.user, self.user.id if self.user else "?")

    async def on_tree_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        name = interaction.command.qualified_name if interaction.command else "unknown"
        if isinstance(error, app_commands.CheckFailure):
            return
        original = error.original if isinstance(error, app_commands.CommandInvokeError) else error
        if isinstance(original, discord.NotFound) and original.code == 10062:
            log.debug("ignored expired interaction for %s", name)
            return
        if isinstance(original, RelayError):
            await reply(interaction, f"릴레이 API 오류\n```\n{original}\n```")
            log.warning("command %s relay error: %s", name, original)
            return
        if isinstance(original, ProxmoxError):
            await reply(interaction, f"Proxmox 오류\n```\n{original}\n```")
            log.warning("command %s proxmox error: %s", name, original)
            return
        await reply(interaction, f"명령어 실행 실패\n```\n{type(original).__name__}: {original}\n```")
        log.warning("command %s failed: %s: %s", name, type(original).__name__, original)
