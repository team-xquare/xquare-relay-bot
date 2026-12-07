from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import discord


PageBuilder = Callable[[], Awaitable[list[discord.Embed]]]


class PagerView(discord.ui.View):
    def __init__(
        self,
        owner_id: int,
        pages: list[discord.Embed],
        refresh: PageBuilder | None = None,
        timeout: float = 300,
    ) -> None:
        super().__init__(timeout=timeout)
        self.owner_id = owner_id
        self.pages = pages or [discord.Embed(title="목록", description="표시할 항목이 없습니다.")]
        self.refresh_callback = refresh
        self.index = 0
        self.message: discord.Message | None = None
        self._sync()

    def _sync(self) -> None:
        self.previous.disabled = self.index <= 0
        self.next.disabled = self.index >= len(self.pages) - 1
        self.page.label = f"{self.index + 1} / {len(self.pages)}"
        self.refresh.disabled = self.refresh_callback is None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("이 목록은 명령어를 실행한 사람만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    async def reload(self) -> None:
        if self.refresh_callback is None:
            return
        pages = await self.refresh_callback()
        self.pages = pages or [discord.Embed(title="목록", description="표시할 항목이 없습니다.")]
        self.index = min(self.index, len(self.pages) - 1)
        self._sync()
        if self.message is not None:
            await self.message.edit(embed=self.pages[self.index], view=self)

    @discord.ui.button(label="이전", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        self.index = max(0, self.index - 1)
        self._sync()
        await interaction.response.edit_message(embed=self.pages[self.index], view=self)

    @discord.ui.button(label="1 / 1", style=discord.ButtonStyle.primary, disabled=True)
    async def page(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        await interaction.response.defer()

    @discord.ui.button(label="다음", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        self.index = min(len(self.pages) - 1, self.index + 1)
        self._sync()
        await interaction.response.edit_message(embed=self.pages[self.index], view=self)

    @discord.ui.button(label="새로고침", style=discord.ButtonStyle.success)
    async def refresh(self, interaction: discord.Interaction, _: discord.ui.Button[Any]) -> None:
        await interaction.response.defer()
        await self.reload()
