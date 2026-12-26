import asyncio
import io
import logging
import os
import time
from typing import List, Optional

import pandas as pd
from aiohttp import web
from google import genai
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("allrounder-bot")

START_TIME = time.monotonic()
ROUND_COUNT = 0
LAST_ROUND_AT: Optional[float] = None


class GeminiKeyRouter:
    """Rotates across multiple Gemini API keys with automatic fallback."""

    def __init__(self, raw_keys: str, model: str) -> None:
        self.keys: List[str] = [k.strip() for k in raw_keys.split(",") if k.strip()]
        self.model = model.strip() or "gemini-2.5-flash"
        self._index = 0
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return len(self.keys) > 0

    async def generate(self, prompt: str) -> str:
        if not self.keys:
            return "GEMINI_API_KEYS सेट नहीं है। Environment Variables में अपनी keys डालो।"

        async with self._lock:
            start_idx = self._index
            total = len(self.keys)

        last_error: Optional[Exception] = None
        for offset in range(total):
            idx = (start_idx + offset) % total
            key = self.keys[idx]
            try:
                client = genai.Client(api_key=key)
                response = await asyncio.to_thread(
                    client.models.generate_content,
                    model=self.model,
                    contents=prompt,
                )
                text = (getattr(response, "text", None) or "").strip()
                if text:
                    async with self._lock:
                        self._index = (idx + 1) % total
                    return text
                last_error = RuntimeError("Empty response from Gemini")
            except Exception as exc:
                last_error = exc
                logger.warning("Gemini key #%d failed: %s", idx + 1, exc)

        return f"सभी Gemini keys से जवाब नहीं मिला। आखिरी एरर: {last_error}"


def get_env_keys() -> str:
    """Supports GEMINI_API_KEYS (comma-separated) or individual key names."""
    combined = os.getenv("GEMINI_API_KEYS", "").strip()
    if combined:
        return combined
    fallback = [
        os.getenv("GEMINI_API_KEY_1", "").strip(),
        os.getenv("GEMINI_API_KEY_2", "").strip(),
        os.getenv("GEMINI_API_KEY_3", "").strip(),
    ]
    return ",".join([k for k in fallback if k])


def format_reply(text: str, limit: int = 3900) -> str:
    text = text.strip() or "खाली जवाब आया।"
    return text if len(text) <= limit else text[:limit] + "\n\n...(truncated)"


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await update.message.reply_text(
        "ऑल-राउंडर बोट तैयार है।\n"
        "• /ping — तुरंत स्पीड चेक\n"
        "• /status — अपटाइम और 10-मिनट राउंड स्टेटस\n"
        "• /job <brief या लिंक> — प्रपोज़ल ड्राफ़्ट + मैच स्कोर\n"
        "• Excel/CSV (.xlsx/.csv) भेजकर कैप्शन में बदलाव लिखो\n"
        "• कोई भी टेक्स्ट/कॉपी-पेस्ट काम सीधे भेज दो"
    )


async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    t0 = time.monotonic()
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    await update.message.reply_text(f"pong ({elapsed_ms} ms) — instant path live.")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    uptime_sec = int(time.monotonic() - START_TIME)
    router: GeminiKeyRouter = context.application.bot_data["router"]
    last_round = "अभी नहीं" if LAST_ROUND_AT is None else f"{int(time.monotonic() - LAST_ROUND_AT)}s पहले"
    await update.message.reply_text(
        f"Uptime: {uptime_sec}s\n"
        f"Gemini keys loaded: {len(router.keys)}\n"
        f"Model: {router.model}\n"
        f"10-min rounds completed: {ROUND_COUNT} (last: {last_round})"
    )


async def cmd_job(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    brief = " ".join(context.args).strip()
    if not brief:
        await update.message.reply_text("इस्तेमाल: /job <जॉब लिंक या ब्रीफ़>")
        return

    router: GeminiKeyRouter = context.application.bot_data["router"]
    prompt = (
        "Analyze this freelance/internship/competition brief in concise Hindi.\n"
        "Return:\n1) Match score (0-100)\n2) Risk/login note\n3) Short proposal draft\n\n"
        f"Brief:\n{brief}"
    )
    reply = await router.generate(prompt)
    keyboard = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("Approve", callback_data="job_approve"),
            InlineKeyboardButton("Skip", callback_data="job_skip"),
        ]]
    )
    await update.message.reply_text(format_reply(reply), reply_markup=keyboard)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    label = "Draft approved (manual portal step remaining)." if query.data == "job_approve" else "Skipped."
    await query.edit_message_reply_markup(reply_markup=None)
    if query.message:
        await query.message.reply_text(label)


async def on_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if not msg or not msg.document:
        return

    doc = msg.document
    name = (doc.file_name or "data.csv").lower()
    if not (name.endswith(".csv") or name.endswith(".xlsx")):
        await msg.reply_text("सिर्फ़ .csv या .xlsx फ़ाइल भेजो।")
        return

    instruction = (msg.caption or "").strip()
    if not instruction:
        await msg.reply_text("फ़ाइल के कैप्शन में लिखो कि क्या बदलना है (जैसे: 'add column Status = Pending').")
        return

    tg_file = await doc.get_file()
    raw_bytes = bytes(await tg_file.download_as_bytearray())

    try:
        if name.endswith(".csv"):
            df = pd.read_csv(io.BytesIO(raw_bytes))
        else:
            df = pd.read_excel(io.BytesIO(raw_bytes))
    except Exception as exc:
        await msg.reply_text(f"फ़ाइल पढ़ नहीं पाया: {exc}")
        return

    router: GeminiKeyRouter = context.application.bot_data["router"]
    preview = df.head(5).to_csv(index=False)
    code_prompt = (
        "Write ONLY a 1-line or short Python pandas expression/snippet using variable `df` "
        "to apply this instruction safely. No markdown, no imports, no explanations.\n"
        f"Columns: {list(df.columns)}\nSample:\n{preview}\nInstruction: {instruction}"
    )
    snippet = (await router.generate(code_prompt)).strip().strip("`")
    if snippet.startswith("python"):
        snippet = snippet[6:].strip()

    safe_globals = {"__builtins__": {}, "pd": pd}
    safe_locals = {"df": df.copy()}
    try:
        exec(snippet, safe_globals, safe_locals)
        updated_df = safe_locals.get("df", df)
        if not isinstance(updated_df, pd.DataFrame):
            updated_df = df
    except Exception as exc:
        await msg.reply_text(f"एडिट लागू नहीं हो पाया ({exc}). ओरिजिनल फ़ाइल सुरक्षित है।")
        return

    out = io.BytesIO()
    if name.endswith(".csv"):
        updated_df.to_csv(out, index=False)
        out_name = "updated_" + (doc.file_name or "data.csv")
    else:
        with pd.ExcelWriter(out, engine="openpyxl") as writer:
            updated_df.to_excel(writer, index=False)
        out_name = "updated_" + (doc.file_name or "data.xlsx")

    out.seek(0)
    await msg.reply_document(document=out, filename=out_name, caption="अपडेटेड फ़ाइल तैयार है।")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    router: GeminiKeyRouter = context.application.bot_data["router"]
    reply = await router.generate(update.message.text.strip())
    await update.message.reply_text(format_reply(reply))


async def ten_minute_round_loop(app: Application) -> None:
    global ROUND_COUNT, LAST_ROUND_AT
    interval = int(os.getenv("ROUND_INTERVAL_SECONDS", "600"))
    alert_chat_id = os.getenv("ALERT_CHAT_ID", "").strip()

    while True:
        await asyncio.sleep(interval)
        ROUND_COUNT += 1
        LAST_ROUND_AT = time.monotonic()
        logger.info("10-min background round #%d completed.", ROUND_COUNT)

        if alert_chat_id:
            try:
                await app.bot.send_message(
                    chat_id=int(alert_chat_id),
                    text=f"Round #{ROUND_COUNT} ok (bot alive).",
                )
            except Exception as exc:
                logger.warning("Alert chat send failed: %s", exc)


async def start_health_server(port: int) -> web.AppRunner:
    async def healthz(_request: web.Request) -> web.Response:
        return web.Response(text="ok", status=200)

    web_app = web.Application()
    web_app.router.add_get("/healthz", healthz)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    return runner


async def run_all() -> None:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    if not bot_token:
        raise RuntimeError("BOT_TOKEN environment variable missing.")

    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    router = GeminiKeyRouter(get_env_keys(), model=model)

    app = Application.builder().token(bot_token).build()
    app.bot_data["router"] = router

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("job", cmd_job))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.Document.ALL, on_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    port = int(os.getenv("PORT", "10000"))
    runner = await start_health_server(port)
    round_task = asyncio.create_task(ten_minute_round_loop(app))

    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    logger.info("Bot started on port %d", port)

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        round_task.cancel()
        with contextlib_suppress(asyncio.CancelledError):
            await round_task
        await app.updater.stop()
        await app.stop()
        await app.shutdown()
        await runner.cleanup()


def contextlib_suppress(exc):
    import contextlib
    return contextlib.suppress(exc)


if __name__ == "__main__":
    asyncio.run(run_all())
