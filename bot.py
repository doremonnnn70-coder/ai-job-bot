import os
import sys
import subprocess
import json
import urllib.request
import urllib.parse

# --- 0. AUTO-INSTALL PACKAGES (बिना किसी झंझट के) ---
for pkg in ["requests", "feedparser", "beautifulsoup4", "google-genai", "pandas", "openpyxl"]:
    try:
        __import__(pkg.replace("-", "_").replace("beautifulsoup4", "bs4"))
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pkg])

import requests
import feedparser
import pandas as pd
from bs4 import BeautifulSoup
from google import genai

# --- 1. API KEYS & SECRETS ---
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
FREELANCER_TOKEN = os.environ.get("FREELANCER_TOKEN", "")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# --- 2. 100% COMPLETE URLS ---
TG_API = "https://" + "api.telegram.org" + "/bot" + TELEGRAM_TOKEN
FL_API = "https://" + "freelancer.com" + "/api"
UPWORK_RSS = "https://" + "upwork.com" + "/ab/feed/jobs/rss?q=video+editing+OR+animation+OR+data+entry&sort=recency"
TRUELANCER_RSS = "https://" + "truelancer.com" + "/freelance-jobs-rss"
INTERNSHALA_URL = "https://" + "internshala.com" + "/internships/work-from-home-video-making-editing,animation,data-entry-internships/"

# --- 3. TELEGRAM HELPERS ---
def send_msg(text):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return
    try:
        requests.post(f"{TG_API}/sendMessage", data={"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"}, timeout=15)
    except Exception:
        requests.post(f"{TG_API}/sendMessage", data={"chat_id": CHAT_ID, "text": text}, timeout=15)

def send_file(file_path, caption=""):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return
    with open(file_path, "rb") as f:
        requests.post(f"{TG_API}/sendDocument", data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f}, timeout=30)

# --- 4. ON-SITE FILTER ---
def is_remote_job(title, desc):
    text = (title + " " + desc).lower()
    onsite_words = ["on-site", "onsite", "work from office", "wfo", "in-office", "local only", "visit office"]
    return not any(word in text for word in onsite_words)

# --- 5. TELEGRAM COMMANDS (/data, /animate) ---
def process_telegram_commands():
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return
    try:
        res = requests.get(f"{TG_API}/getUpdates", timeout=15).json()
    except Exception:
        return

    if not res.get("ok") or not res.get("result"):
        return

    last_update_id = 0
    for update in res["result"]:
        last_update_id = update["update_id"]
        msg = update.get("message", {})
        if str(msg.get("chat", {}).get("id")) != str(CHAT_ID):
            continue

        text = msg.get("text", "").strip()

        if text.startswith("/data ") and client:
            prompt_data = text.replace("/data ", "").strip()
            send_msg("📊 डेटा प्रोसेस करके Excel फाइल बना रहा हूँ...")
            try:
                ai_res = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Convert this into a clean JSON array of objects for Excel. Only raw JSON, no markdown: {prompt_data}"
                )
                clean_json = ai_res.text.replace("```json", "").replace("```", "").strip()
                df = pd.DataFrame(json.loads(clean_json))
                df.to_excel("data_output.xlsx", index=False)
                send_file("data_output.xlsx", "✅ आपकी Excel फाइल तैयार है भाई!")
            except Exception as e:
                send_msg(f"❌ डेटा एरर: {str(e)}")

        elif text.startswith("/animate ") and client:
            anim_prompt = text.replace("/animate ", "").strip()
            send_msg("🎨 2D/3D एनिमेशन सीन और प्रॉम्प्ट्स तैयार कर रहा हूँ...")
            try:
                ai_res = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Create a scene-by-scene 2D/3D animation storyboard, voiceover script, and AI generation prompts for: {anim_prompt}"
                )
                send_msg(f"🎬 *एनिमेशन प्लान तैयार है:*\n\n{ai_res.text[:3500]}")
            except Exception as e:
                send_msg(f"❌ एनिमेशन एरर: {str(e)}")

    if last_update_id > 0:
        requests.get(f"{TG_API}/getUpdates?offset={last_update_id + 1}", timeout=10)

# --- 6. FREELANCER (100% AUTO BID) ---
def run_freelancer_auto():
    if not FREELANCER_TOKEN or not client:
        return
    headers = {"freelancer-oauth-v1": FREELANCER_TOKEN}
    try:
        me_res = requests.get(f"{FL_API}/users/0.1/self/", headers=headers, timeout=15).json()
        my_user_id = me_res.get("result", {}).get("id")
        if not my_user_id:
            return

        search_url = f"{FL_API}/projects/0.1/projects/active/?query=video%20editing%20OR%20animation%20OR%20data%20entry&limit=3"
        projects = requests.get(search_url, headers=headers, timeout=15).json().get("result", {}).get("projects", [])

        for proj in projects:
            title = proj.get("title", "")
            desc = proj.get("preview_description", "")
            proj_id = proj.get("id")
            budget_min = proj.get("budget", {}).get("minimum", 15)

            if is_remote_job(title, desc):
                proposal = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Write a short, confident freelance bid proposal (under 90 words) for: {title} - {desc}"
                ).text

                bid_data = {
                    "project_id": proj_id,
                    "bidder_id": my_user_id,
                    "amount": max(budget_min, 10),
                    "period": 3,
                    "milestone_percentage": 100,
                    "description": proposal
                }
                bid_res = requests.post(f"{FL_API}/projects/0.1/bids/", headers=headers, json=bid_data, timeout=15)
                if bid_res.status_code in [200, 201]:
                    proj_link = "https://" + "freelancer.com" + "/projects/" + str(proj.get("seo_url", ""))
                    send_msg(f"🚀 *Freelancer पर ऑटो-बिड लग गई!*\n*काम:* {title}\n*बोली:* ${max(budget_min, 10)}\n*लिंक:* {proj_link}")
    except Exception as e:
        print("Freelancer error:", e)

# --- 7. UPWORK, INTERNSHALA & TRUELANCER (ALERTS) ---
def scan_other_sites():
    if not client:
        return
    for site, feed_url in [("Upwork", UPWORK_RSS), ("Truelancer", TRUELANCER_RSS)]:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:2]:
                if is_remote_job(entry.title, entry.get("summary", "")):
                    proposal = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=f"Write a short, ready-to-paste cover letter (under 90 words) for {site} job: {entry.title}"
                    ).text
                    send_msg(f"🔔 *{site} नया काम (खुद सबमिट करें):*\n*टॉपिक:* {entry.title}\n*लिंक:* {entry.link}\n\n📋 *तैयार प्रपोज़ल (Copy करें):*\n`{proposal}`")
        except Exception as e:
            print(site, "error:", e)

    try:
        soup = BeautifulSoup(requests.get(INTERNSHALA_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=15).text, "html.parser")
        cards = soup.find_all("div", class_="individual_internship")[:2]
        for card in cards:
            title_tag = card.find("a", class_="job-title-href")
            if title_tag:
                job_title = title_tag.text.strip()
                job_link = "https://" + "internshala.com" + title_tag["href"]
                proposal = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Write a short, polite Internshala application answer (under 80 words) for 'Why should you be hired for {job_title}?'"
                ).text
                send_msg(f"🔔 *Internshala WFH काम (खुद सबमिट करें):*\n*रोल:* {job_title}\n*लिंक:* {job_link}\n\n📋 *तैयार जवाब (Copy करें):*\n`{proposal}`")
    except Exception as e:
        print("Internshala error:", e)

if __name__ == "__main__":
    process_telegram_commands()
    run_freelancer_auto()
    scan_other_sites()
    print("✅ All tasks completed successfully!")
