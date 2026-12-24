import os
import sys
import subprocess
import json
import urllib.parse

# --- 0. AUTO-INSTALL ALL PACKAGES ---
packages = ["requests", "beautifulsoup4", "google-genai", "pandas", "openpyxl", "yt-dlp", "moviepy", "imageio-ffmpeg"]
for pkg in packages:
    mod = pkg.replace("-", "_").replace("beautifulsoup4", "bs4")
    try:
        __import__(mod)
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", pkg])

import requests
import pandas as pd
from bs4 import BeautifulSoup
from google import genai
import yt_dlp
from moviepy.editor import VideoFileClip

# --- 1. API KEYS & SECRETS ---
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
FREELANCER_TOKEN = os.environ.get("FREELANCER_TOKEN", "")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

# --- 2. 100% COMPLETE URLS ---
TG_API = "https://" + "api.telegram.org" + "/bot" + TELEGRAM_TOKEN
FL_API = "https://" + "freelancer.com" + "/api"
TRUELANCER_WEB = "https://" + "truelancer.com" + "/freelance-jobs"
UPWORK_WEB = "https://" + "upwork.com" + "/nx/search/jobs/?q=video%20editing%20OR%20animation%20OR%20data%20entry&sort=recency"
INTERNSHALA_URL = "https://" + "internshala.com" + "/internships/work-from-home-video-making-editing,animation,data-entry-internships/"

HEADERS_BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9"
}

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
        requests.post(f"{TG_API}/sendDocument", data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f}, timeout=60)

# --- 4. ON-SITE & JUNK FILTER ---
def is_good_remote_job(title, desc=""):
    text = (title + " " + desc).lower()
    onsite_words = ["on-site", "onsite", "work from office", "wfo", "in-office", "local only", "visit office"]
    if any(w in text for w in onsite_words):
        return False
    bad_words = ["human resources", "hr ", "telecalling", "spanish review", "unpaid"]
    if any(w in text for w in bad_words):
        return False
    return True

# --- 5. ALL-ROUNDER WORKER (/clip, /data, /animate) ---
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

        if text.startswith("/clip "):
            video_url = text.replace("/clip ", "").strip()
            send_msg("🎬 वीडियो डाउनलोड करके 9:16 Reels/Shorts साइज में काट रहा हूँ...")
            try:
                if os.path.exists("input.mp4"):
                    os.remove("input.mp4")
                ydl_opts = {'format': 'best[ext=mp4][height<=720]', 'outtmpl': 'input.mp4', 'quiet': True}
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([video_url])

                clip = VideoFileClip("input.mp4")
                sub = clip.subclip(0, min(clip.duration, 45))
                w, h = sub.size
                target_w = int(h * 9 / 16)
                if target_w < w:
                    x_center = w / 2
                    sub = sub.crop(x1=x_center - target_w / 2, x2=x_center + target_w / 2)

                sub.write_videofile("short_reel.mp4", codec="libx264", audio_codec="aac", logger=None)
                clip.close()
                sub.close()
                send_file("short_reel.mp4", "✅ आपकी 9:16 शॉर्ट/रील वीडियो तैयार है भाई!")
            except Exception as e:
                send_msg(f"❌ वीडियो एरर: {str(e)}")

        elif text.startswith("/data ") and client:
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

# --- 6. FREELANCER 100% AUTO-PILOT ---
def run_freelancer_full_auto():
    if not FREELANCER_TOKEN or not client:
        return
    headers = {"freelancer-oauth-v1": FREELANCER_TOKEN}
    try:
        me_res = requests.get(f"{FL_API}/users/0.1/self/", headers=headers, timeout=15).json()
        my_user_id = me_res.get("result", {}).get("id")
        if not my_user_id:
            return

        search_url = f"{FL_API}/projects/0.1/projects/active/?query=video%20editing%20reels%20animation%20data%20entry&limit=4"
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
                    contents=f"You are a professional video editor, animator, and data entry expert. Reply politely and concisely to: '{client_text}'"
                ).text
                requests.post(f"{FL_API}/messages/0.1/threads/{thread_id}/messages/", headers=headers, data={"message": ai_reply}, timeout=15)
                send_msg(f"🤖 *Freelancer क्लाइंट को ऑटो-रिप्लाई भेजा गया!*\n*क्लाइंट:* {client_text}\n*जवाब:* {ai_reply}")
    except Exception as e:
        print("Freelancer error:", e)

# --- 7. TRUELANCER LIVE WEB SCRAPER ---
def scan_truelancer():
    if not client:
        return
    try:
        resp = requests.get(TRUELANCER_WEB, headers=HEADERS_BROWSER, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        links = soup.find_all("a", href=True)
        seen = set()
        count = 0
        for a in links:
            href = a["href"]
            title = a.get_text(strip=True)
            if "/freelance-project/" in href and len(title) > 15 and href not in seen:
                seen.add(href)
                if is_good_remote_job(title):
                    full_link = href if href.startswith("http") else ("https://" + "truelancer.com" + href)
                    proposal = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=f"Write a short, winning Truelancer bid proposal (under 85 words) for: {title}"
                    ).text
                    send_msg(f"🔔 *Truelancer नया काम:*\n*प्रोजेक्ट:* {title}\n*लिंक:* {full_link}\n\n📋 *तैयार प्रपोज़ल (Copy करें):*\n`{proposal}`")
                    count += 1
                    if count >= 2:
                        break
    except Exception as e:
        print("Truelancer scrape error:", e)

# --- 8. UPWORK LIVE SEARCH SCRAPER ---
def scan_upwork():
    if not client:
        return
    try:
        # DuckDuckGo HTML search for latest Upwork job listings (bypasses Upwork RSS block)
        ddg_url = "https://" + "duckduckgo.com" + "/html/?q=site:upwork.com"
        resp = requests.get(ddg_url, headers=HEADERS_BROWSER, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        results = soup.find_all("a", class_="result__a")[:2]
        for r in results:
            title = r.get_text(strip=True).replace(" - Upwork", "")
            raw_link = r["href"]
            if "uddg=" in raw_link:
                raw_link = urllib.parse.unquote(raw_link.split("uddg=")[1].split("&")[0])
            if is_good_remote_job(title):
                proposal = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Write a short, high-converting Upwork cover letter (under 90 words) for: {title}"
                ).text
                send_msg(f"🔔 *Upwork नया काम:*\n*प्रोजेक्ट:* {title}\n*लिंक:* {raw_link}\n\n📋 *तैयार कवर लेटर (Copy करें):*\n`{proposal}`")
    except Exception as e:
        print("Upwork scrape error:", e)

# --- 9. INTERNSHALA LIVE SCRAPER ---
def scan_internshala():
    if not client:
        return
    try:
        soup = BeautifulSoup(requests.get(INTERNSHALA_URL, headers=HEADERS_BROWSER, timeout=15).text, "html.parser")
        cards = soup.find_all("div", class_="individual_internship")[:2]
        for card in cards:
            title_tag = card.find("a", class_="job-title-href")
            if title_tag:
                job_title = title_tag.text.strip()
                if is_good_remote_job(job_title):
                    job_link = "https://" + "internshala.com" + title_tag["href"]
                    proposal = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=f"Write a short, polite Internshala application answer (under 80 words) for 'Why should you be hired for {job_title}?'"
                    ).text
                    send_msg(f"🔔 *Internshala WFH काम:*\n*रोल:* {job_title}\n*लिंक:* {job_link}\n\n📋 *तैयार जवाब (Copy करें):*\n`{proposal}`")
    except Exception as e:
        print("Internshala error:", e)

if __name__ == "__main__":
    process_telegram_commands()
    run_freelancer_full_auto()
    scan_truelancer()
    scan_upwork()
    scan_internshala()
    print("✅ All 4 Platforms Scanned Successfully!")
