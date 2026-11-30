from __future__ import annotations

import asyncio
import logging

from dotenv import load_dotenv

from bot.admins import AdminStore
from bot.client import RelayBot
from bot.config import Config


async def main() -> None:
    load_dotenv()
    config = Config.from_env()
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    store = AdminStore(config.db_path)
    store.init(config.default_admin_id)
    bot = RelayBot(config, store)
    async with bot:
        await bot.start(config.discord_token)


if __name__ == "__main__":
    asyncio.run(main())
