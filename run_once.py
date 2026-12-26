import asyncio
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from telegram.ext import Application
import bot as job_bot


async def run_once() -> None:
    if not job_bot.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN missing hai.")
    if not job_bot.CHAT_ID:
        raise RuntimeError("CHAT_ID missing hai.")

    job_bot.load_seen_ids()
    app = Application.builder().token(job_bot.BOT_TOKEN).build()

    async with app:
        sent, summary = await job_bot.run_job_cycle(app, force_send_sample=False)
        print(f"ROUND_DONE | {summary} | sent={sent}")


if __name__ == "__main__":
    asyncio.run(run_once())
