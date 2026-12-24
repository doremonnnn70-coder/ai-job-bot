import os
import sys
import subprocess
import json
import urllib.parse

# --- 0. FAST & SAFE PACKAGE INSTALL ---
for pkg, mod in [("requests", "requests"), ("beautifulsoup4", "bs4"), ("feedparser", "feedparser"), ("google-genai", "google.genai")]:
    try:
        __import__(mod)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pkg])

import requests
import feedparser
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
INTERNSHALA_URL = "https://" + "internshala.com" + "/internships/work-from-home-video-making-editing,animation,data-entry-internships/"

HEADERS_BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
}

# --- 3. TELEGRAM HELPER ---
def send_msg(text):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        return
    try:
        requests.post(f"{TG_API}/sendMessage", data={"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"}, timeout=15)
    except Exception:
        requests.post(f"{TG_API}/sendMessage", data={"chat_id": CHAT_ID, "text": text}, timeout=15)

# --- 4. ON-SITE FILTER ---
def is_good_remote_job(title, desc=""):
    text = (title + " " + desc).lower()
    onsite_words = ["on-site", "onsite", "work from office", "wfo", "in-office", "local only", "visit office"]
    return not any(w in text for w in onsite_words)

# --- 5. ALL-ROUNDER AI WORKER (TELEGRAM COMMANDS) ---
def process_telegram_commands():
    if not TELEGRAM_TOKEN or not CHAT_ID or not client:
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
        if text and not text.startswith("/start"):
            send_msg("⚙️ आपका काम AI बोट को मिल गया है, अभी तैयार कर रहा हूँ...")
            try:
                ai_res = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"You are an all-rounder freelance assistant (web design, coding, video scripts, animation prompts, data entry tables, content writing). Complete this task completely and professionally:\n\n{text}"
                )
                reply = ai_res.text or "काम पूरा हो गया है।"
                for i in range(0, len(reply), 3500):
                    send_msg(reply[i:i+3500])
            except Exception as e:
                send_msg(f"❌ एरर: {str(e)}")

    if last_update_id > 0:
        requests.get(f"{TG_API}/getUpdates?offset={last_update_id + 1}", timeout=10)

# --- 6. FREELANCER 100% AUTO-PILOT ---
def run_freelancer_full_auto():
    if not FREELANCER_TOKEN or not client:
        return "Token Missing"
    headers = {"freelancer-oauth-v1": FREELANCER_TOKEN}
    bids_placed = 0
    try:
        me_res = requests.get(f"{FL_API}/users/0.1/self/", headers=headers, timeout=15).json()
        my_user_id = me_res.get("result", {}).get("id")
        if not my_user_id:
            return "Invalid Token"

        search_url = f"{FL_API}/projects/0.1/projects/active/?query=video%20editing%20OR%20animation%20OR%20data%20entry%20OR%20website&limit=5"
        projects = requests.get(search_url, headers=headers, timeout=15).json().get("result", {}).get("projects", [])
        
        for proj in projects:
            title = proj.get("title", "")
            desc = proj.get("preview_description", "")
            proj_id = proj.get("id")
            budget_min = proj.get("budget", {}).get("minimum", 15)

            if is_good_remote_job(title, desc):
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
                    bids_placed += 1
                    proj_link = "https://" + "freelancer.com" + "/projects/" + str(proj.get("seo_url", ""))
                    send_msg(f"🚀 *Freelancer पर ऑटो-बिड लग गई!*\n*काम:* {title}\n*बोली:* ${max(budget_min, 10)}\n*लिंक:* {proj_link}")

        # Auto-reply in client messages
        threads_url = f"{FL_API}/messages/0.1/threads/?unread_only=true"
        threads = requests.get(threads_url, headers=headers, timeout=15).json().get("result", {}).get("threads", [])
        for th in threads:
            thread_id = th.get("id")
            msgs_url = f"{FL_API}/messages/0.1/messages/?threads[]={thread_id}&limit=1"
            msgs = requests.get(msgs_url, headers=headers, timeout=15).json().get("result", {}).get("messages", [])
            if msgs and msgs[0].get("from_user") != my_user_id:
                client_text = msgs[0].get("message", "")
                ai_reply = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"You are a professional freelance expert. Reply politely and concisely to: '{client_text}'"
                ).text
                requests.post(f"{FL_API}/messages/0.1/threads/{thread_id}/messages/", headers=headers, data={"message": ai_reply}, timeout=15)
                send_msg(f"🤖 *Freelancer क्लाइंट को ऑटो-रिप्लाई भेजा गया!*\n*क्लाइंट:* {client_text}\n*जवाब:* {ai_reply}")

        return f"{bids_placed} बिड लगीं ({len(projects)} प्रोजेक्ट्स मिले)"
    except Exception as e:
        return f"Error: {str(e)}"

# --- 7. UPWORK, TRUELANCER & INTERNSHALA (100% FIXED RSS & SCRAPE) ---
def scan_other_sites():
    if not client:
        return 0
    found = 0

    # A. Upwork & Truelancer via Bing RSS Feed (&format=rss जुड़ा हुआ है)
    upwork_q = urllib.parse.quote("site:upwork.com (video editing OR animation OR data entry)")
    truelancer_q = urllib.parse.quote("site:truelancer.com (video editing OR animation OR data entry)")
    
    live_feeds = {
        "Upwork": "https://" + "bing.com" + f"/search?q={upwork_q}&format=rss",
        "Truelancer": "https://" + "bing.com" + f"/search?q={truelancer_q}&format=rss"
    }
    for site, rss_url in live_feeds.items():
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:2]:
                title = entry.title.replace(" - Upwork", "").replace(" - Truelancer", "")
                if is_good_remote_job(title):
                    found += 1
                    proposal = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=f"Write a short, winning cover letter (under 90 words) for {site} job: {title}"
                    ).text
                    send_msg(f"🔔 *{site} नया काम:*\n*प्रोजेक्ट:* {title}\n*लिंक:* {entry.link}\n\n📋 *तैयार प्रपोज़ल (Copy करें):*\n`{proposal}`")
        except Exception as e:
            print(site, "error:", e)

    # B. Internshala Live Scrape
    try:
        soup = BeautifulSoup(requests.get(INTERNSHALA_URL, headers=HEADERS_BROWSER, timeout=15).text, "html.parser")
        for card in soup.find_all("div", class_="individual_internship")[:2]:
            title_tag = card.find("a", class_="job-title-href")
            if title_tag:
                job_title = title_tag.text.strip()
                if is_good_remote_job(job_title):
                    found += 1
                    job_link = "https://" + "internshala.com" + title_tag["href"]
                    proposal = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=f"Write a short, polite Internshala application answer (under 80 words) for 'Why should you be hired for {job_title}?'"
                    ).text
                    send_msg(f"🔔 *Internshala WFH काम:*\n*रोल:* {job_title}\n*लिंक:* {job_link}\n\n📋 *तैयार जवाब (Copy करें):*\n`{proposal}`")
    except Exception as e:
        print("Internshala error:", e)

    return found

if __name__ == "__main__":
    process_telegram_commands()
    fl_status = run_freelancer_full_auto()
    other_count = scan_other_sites()
    send_msg(f"📊 *बोट राउंड रिपोर्ट:*\n• Freelancer: {fl_status}\n• Upwork/Truelancer/Internshala: {other_count} नए काम मिले")
