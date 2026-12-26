import asyncio
import hashlib
import html
import logging
import os
import re
from typing import Dict, List, Optional, Tuple

import feedparser
import httpx
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("wfh-allrounder-bot")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()

GEMINI_KEYS = [
    k.strip()
    for k in os.environ.get("GEMINI_API_KEYS", os.environ.get("GEMINI_API_KEY", "")).split(",")
    if k.strip()
]

# Work-From-Home / Remote sources (A-Z mix: dev, design, marketing, support, writing, ops)
DEFAULT_FEEDS = [
    "https://remotive.com/api/remote-jobs",
    "https://jobicy.com/api/v2/remote-jobs",
    "https://remoteok.com/api",
    "https://www.arbeitnow.com/api/job-board-api",
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-design-jobs.rss",
    "https://weworkremotely.com/categories/remote-marketing-jobs.rss",
    "https://weworkremotely.com/categories/remote-customer-support-jobs.rss",
]

FEED_URLS = [
    u.strip()
    for u in os.environ.get("FEED_URLS", ",".join(DEFAULT_FEEDS)).split(",")
    if u.strip()
]

POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "600"))  # 10 min
MAX_ITEMS_PER_CYCLE = int(os.environ.get("MAX_ITEMS_PER_CYCLE", "5"))
STATE_FILE = os.environ.get("STATE_FILE", "seen_jobs.txt")

SEEN_IDS = set()
KEY_INDEX = 0
LAST_RUN_SUMMARY = "Abhi run nahi hua"


def load_seen_ids() -> None:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            for line in f:
                val = line.strip()
                if val:
                    SEEN_IDS.add(val)


def save_seen_id(job_id: str) -> None:
    SEEN_IDS.add(job_id)
    items = list(SEEN_IDS)[-3000:]
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(items) + "\n")


def clean_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def make_job_id(source: str, link: str, title: str) -> str:
    raw = f"{source}|{link}|{title}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def normalize_json_jobs(url: str, data: object) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []

    if "remotive.com" in url and isinstance(data, dict):
        for item in data.get("jobs", [])[:15]:
            title = clean_text(item.get("title", ""))
            link = (item.get("url") or "").strip()
            company = clean_text(item.get("company_name", "Remote"))
            category = clean_text(item.get("category", "WFH"))
            desc = clean_text(item.get("description", ""))[:650]
            if title and link:
                out.append({"source": f"Remotive ({company} | {category})", "title": title, "link": link, "summary": desc})

    elif "jobicy.com" in url and isinstance(data, dict):
        for item in data.get("jobs", [])[:15]:
            title = clean_text(item.get("jobTitle", ""))
            link = (item.get("url") or "").strip()
            company = clean_text(item.get("companyName", "Remote"))
            industry = clean_text(", ".join(item.get("jobIndustry") or ["WFH"]))
            desc = clean_text(item.get("jobExcerpt", item.get("jobDescription", "")))[:650]
            if title and link:
                out.append({"source": f"Jobicy ({company} | {industry})", "title": title, "link": link, "summary": desc})

    elif "remoteok.com" in url and isinstance(data, list):
        for item in data[1:16]:
            if not isinstance(item, dict):
                continue
            title = clean_text(item.get("position", ""))
            link = (item.get("url") or "").strip()
            company = clean_text(item.get("company", "Remote"))
            tags = clean_text(", ".join((item.get("tags") or [])[:4]))
            desc = clean_text(item.get("description", ""))[:650]
            if title and link:
                out.append({"source": f"RemoteOK ({company} | {tags})", "title": title, "link": link, "summary": desc})

    elif "arbeitnow.com" in url and isinstance(data, dict):
        for item in data.get("data", [])[:15]:
            title = clean_text(item.get("title", ""))
            link = (item.get("url") or "").strip()
            company = clean_text(item.get("company_name", "Remote"))
            desc = clean_text(item.get("description", ""))[:650]
            if title and link:
                out.append({"source": f"Arbeitnow ({company})", "title": title, "link": link, "summary": desc})

    return out


async def fetch_jobs_from_feeds(client: httpx.AsyncClient) -> List[Dict[str, str]]:
    jobs: List[Dict[str, str]] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; WFHJobBot/1.0)"}

    for url in FEED_URLS:
        try:
            resp = await client.get(url, headers=headers, timeout=25.0, follow_redirects=True)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").lower()

            if "application/json" in ctype or "/api" in url:
                data = resp.json()
                jobs.extend(normalize_json_jobs(url, data))
                continue

            parsed = feedparser.parse(resp.text)
            source_name = clean_text(parsed.feed.get("title", "")) or url.split("/")[2]
            for entry in parsed.entries[:15]:
                title = clean_text(entry.get("title", ""))
                link = (entry.get("link") or "").strip()
                desc = clean_text(entry.get("summary", entry.get("description", "")))[:650]
                if title and link:
                    jobs.append({
                        "source": f"{source_name} (WFH)",
                        "title": title,
                        "link": link,
                        "summary": desc,
                    })
        except Exception as e:
            logger.warning("Feed failed (%s): %s", url, e)

    return jobs


async def generate_proposal_gemini(client: httpx.AsyncClient, job: Dict[str, str]) -> str:
    global KEY_INDEX

    fallback = (
        f"Hi, I'm interested in the '{job['title']}' work-from-home role. "
        f"I can start immediately, communicate clearly, and deliver quality work on schedule. "
        f"Happy to share a quick sample or discuss milestones."
    )

    if not GEMINI_KEYS:
        return fallback

    prompt = (
        "Write a crisp, client-ready work-from-home application/proposal (110-170 words) "
        "for this role. Include opening hook, how I will deliver, and a short closing line.\n\n"
        f"Source: {job['source']}\n"
        f"Role: {job['title']}\n"
        f"Summary: {job['summary']}"
    )

    for _ in range(len(GEMINI_KEYS)):
        key = GEMINI_KEYS[KEY_INDEX % len(GEMINI_KEYS)]
        KEY_INDEX += 1
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"gemini-2.0-flash:generateContent?key={key}"
        )
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.6, "maxOutputTokens": 400},
        }
        try:
            resp = await client.post(endpoint, json=payload, timeout=30.0)
            if resp.status_code == 200:
                data = resp.json()
                cands = data.get("candidates", [])
                if cands:
                    parts = cands[0].get("content", {}).get("parts", [])
                    text = "".join(p.get("text", "") for p in parts).strip()
                    if text:
                        return text
        except Exception as e:
            logger.warning("Gemini error: %s", e)

    return fallback


def format_job_message(job: Dict[str, str], proposal: str) -> str:
    return (
        f"<b>Naya WFH Kaam Aaya</b>\n"
        f"<b>Role:</b> {html.escape(job['title'])}\n"
        f"<b>Source:</b> {html.escape(job['source'])}\n"
        f"<b>Link:</b> {html.escape(job['link'])}\n\n"
        f"<b>Proposal:</b>\n{html.escape(proposal)}"
    )


async def run_job_cycle(
    app: Application,
    target_chat_id: Optional[str] = None,
    force_send_sample: bool = False,
) -> Tuple[int, str]:
    global LAST_RUN_SUMMARY
    chat = (target_chat_id or CHAT_ID).strip()
    if not chat:
        LAST_RUN_SUMMARY = "CHAT_ID set nahi hai"
        return 0, LAST_RUN_SUMMARY

    sent_count = 0
    async with httpx.AsyncClient() as client:
        jobs = await fetch_jobs_from_feeds(client)
        unseen = []
        for j in jobs:
            jid = make_job_id(j["source"], j["link"], j["title"])
            if jid not in SEEN_IDS:
                unseen.append((jid, j))

        if not unseen and force_send_sample and jobs:
            sample = jobs[0]
            proposal = await generate_proposal_gemini(client, sample)
            await app.bot.send_message(
                chat_id=chat,
                text=format_job_message(sample, proposal),
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=False,
            )
            LAST_RUN_SUMMARY = f"Sample bheja ({len(jobs)} WFH jobs mile)"
            return 1, LAST_RUN_SUMMARY

        for jid, job in unseen[:MAX_ITEMS_PER_CYCLE]:
            proposal = await generate_proposal_gemini(client, job)
            try:
                await app.bot.send_message(
                    chat_id=chat,
                    text=format_job_message(job, proposal),
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=False,
                )
                save_seen_id(jid)
                sent_count += 1
                await asyncio.sleep(1.2)
            except Exception as e:
                logger.error("Telegram send error: %s", e)

    LAST_RUN_SUMMARY = f"Fetched: {len(jobs)} | New Sent: {sent_count}"
    return sent_count, LAST_RUN_SUMMARY


async def scheduled_round(context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info("10-min WFH round started")
    sent, summary = await run_job_cycle(context.application)
    logger.info("10-min round done: %s (sent=%d)", summary, sent)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"WFH All-Rounder Bot LIVE hai.\n"
        f"Chat ID: {update.effective_chat.id}\n"
        f"Round: har {POLL_INTERVAL_SECONDS // 60} min\n"
        f"Commands: /ping, /check, /status, /feeds"
    )


async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("pong — WFH bot active hai.")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        f"Status: LIVE\n"
        f"Last round: {LAST_RUN_SUMMARY}\n"
        f"Seen jobs: {len(SEEN_IDS)}\n"
        f"Sources: {len(FEED_URLS)}"
    )


async def cmd_feeds(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    lines = "\n".join(f"- {u}" for u in FEED_URLS)
    await update.message.reply_text(f"Active WFH Sources:\n{lines}")


async def cmd_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("WFH round check ho raha hai...")
    sent, summary = await run_job_cycle(
        context.application,
        target_chat_id=str(update.effective_chat.id),
        force_send_sample=True,
    )
    await update.message.reply_text(f"Done ({summary}, sent={sent}).")


def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN missing hai.")

    load_seen_ids()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("feeds", cmd_feeds))
    app.add_handler(CommandHandler("check", cmd_check))

    if app.job_queue is not None:
        app.job_queue.run_repeating(scheduled_round, interval=POLL_INTERVAL_SECONDS, first=15)
    else:
        raise RuntimeError("job-queue install nahi hua; requirements.txt check karo.")

    logger.info("Starting WFH polling (%ds interval)...", POLL_INTERVAL_SECONDS)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
