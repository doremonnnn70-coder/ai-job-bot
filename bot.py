import os
import json
import requests
import feedparser
import pandas as pd
from bs4 import BeautifulSoup
from google import genai
import yt_dlp
from moviepy.editor import VideoFileClip

# --- 1. API KEYS & SECRETS ---
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
FREELANCER_TOKEN = os.environ.get("FREELANCER_TOKEN")

client = genai.Client(api_key=GEMINI_API_KEY)

# --- 2. FULL API BASE URLS ---
TG_BASE = "https://telegram.org" + str(TELEGRAM_TOKEN)
FL_API_BASE = "https://freelancer.com"

# --- 3. TELEGRAM HELPER FUNCTIONS ---
def send_msg(text):
    requests.post(f"{TG_BASE}/sendMessage", data={"chat_id": CHAT_ID, "text": text, "parse_mode": "Markdown"})

def send_file(file_path, caption=""):
    with open(file_path, "rb") as f:
        requests.post(f"{TG_BASE}/sendDocument", data={"chat_id": CHAT_ID, "caption": caption}, files={"document": f})

# --- 4. ON-SITE FILTER (सिर्फ रिमोट काम पकड़ेगा) ---
def is_remote_job(title, desc):
    text = (title + " " + desc).lower()
    onsite_words = ["on-site", "onsite", "work from office", "wfo", "in-office", "local only", "visit office"]
    return not any(word in text for word in onsite_words)

# --- 5. AUTO-WORK EXECUTOR (TELEGRAM COMMANDS) ---
def process_telegram_commands():
    res = requests.get(f"{TG_BASE}/getUpdates").json()
    if not res.get("ok") or not res.get("result"):
        return

    last_update_id = 0
    for update in res["result"]:
        last_update_id = update["update_id"]
        msg = update.get("message", {})
        if str(msg.get("chat", {}).get("id")) != str(CHAT_ID):
            continue

        text = msg.get("text", "").strip()
        
        # COMMAND 1: VIDEO TO SHORTS (/clip URL)
        if text.startswith("/clip "):
            video_url = text.replace("/clip ", "").strip()
            send_msg("🎬 वीडियो डाउनलोड और शॉर्ट्स कटिंग शुरू हो गई है भाई...")
            try:
                ydl_opts = {'format': 'best[ext=mp4][height<=720]', 'outtmpl': 'input.mp4', 'quiet': True}
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    ydl.download([video_url])
                
                clip = VideoFileClip("input.mp4")
                duration = min(clip.duration, 45)
                short_clip = clip.subclip(0, duration)
                short_clip.write_videofile("short_output.mp4", codec="libx264", audio_codec="aac", logger=None)
                clip.close()
                
                send_file("short_output.mp4", "✅ आपका शॉर्ट वीडियो तैयार है भाई!")
            except Exception as e:
                send_msg(f"❌ वीडियो एरर: {str(e)}")

        # COMMAND 2: DATA ENTRY / EXCEL (/data details)
        elif text.startswith("/data "):
            prompt_data = text.replace("/data ", "").strip()
            send_msg("📊 डेटा प्रोसेस करके Excel फाइल बना रहा हूँ...")
            try:
                ai_res = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Convert this data/task into a clean JSON list of objects for Excel table. Only output raw JSON array, no markdown: {prompt_data}"
                )
                clean_json = ai_res.text.replace("```json", "").replace("```", "").strip()
                df = pd.DataFrame(json.loads(clean_json))
                df.to_excel("data_output.xlsx", index=False)
                send_file("data_output.xlsx", "✅ आपकी Excel फाइल तैयार है भाई!")
            except Exception as e:
                send_msg(f"❌ डेटा एरर: {str(e)}")

        # COMMAND 3: 2D/3D ANIMATION SCRIPT (/animate details)
        elif text.startswith("/animate "):
            anim_prompt = text.replace("/animate ", "").strip()
            send_msg("🎨 2D/3D एनिमेशन सीन और प्रॉम्प्ट्स तैयार कर रहा हूँ...")
            ai_res = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"Create a scene-by-scene 2D/3D animation storyboard, voiceover script, and AI generation prompts for: {anim_prompt}"
            )
            send_msg(f"🎬 *एनिमेशन प्लान तैयार है:*\n\n{ai_res.text[:3500]}")

    if last_update_id > 0:
        requests.get(f"{TG_BASE}/getUpdates?offset={last_update_id + 1}")

# --- 6. FREELANCER (100% AUTO BIDDING) ---
def run_freelancer_auto():
    if not FREELANCER_TOKEN:
        return
    headers = {"freelancer-oauth-v1": FREELANCER_TOKEN}
    
    # आपकी असली Bidder ID निकालना
    me_res = requests.get(f"{FL_API_BASE}/users/0.1/self/", headers=headers).json()
    my_user_id = me_res.get("result", {}).get("id")
    if not my_user_id:
        return

    # नए प्रोजेक्ट्स ढूँढना
    search_url = f"{FL_API_BASE}/projects/0.1/projects/active/?query=video%20editing%20animation%20data%20entry&limit=5"
    projects = requests.get(search_url, headers=headers).json().get("result", {}).get("projects", [])

    for proj in projects:
        title = proj.get("title", "")
        desc = proj.get("preview_description", "")
        proj_id = proj.get("id")
        budget_min = proj.get("budget", {}).get("minimum", 15)

        if is_remote_job(title, desc):
            proposal = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"Write a short, confident freelance bid proposal (under 90 words) for: {title} - {desc}. Mention fast delivery and high quality."
            ).text

            bid_data = {
                "project_id": proj_id,
                "bidder_id": my_user_id,
                "amount": max(budget_min, 10),
                "period": 3,
                "milestone_percentage": 100,
                "description": proposal
            }
            bid_res = requests.post(f"{FL_API_BASE}/projects/0.1/bids/", headers=headers, json=bid_data)
            if bid_res.status_code in [200, 201]:
                proj_link = "https://freelancer.com" + str(proj.get("seo_url", ""))
                send_msg(f"🚀 *Freelancer पर ऑटो-बिड लग गई!*\n*काम:* {title}\n*बोली:* ${max(budget_min, 10)}\n*लिंक:* {proj_link}")

# --- 7. UPWORK, INTERNSHALA & TRUELANCER (MANUAL SUBMIT ALERTS) ---
def scan_other_sites():
    rss_feeds = {
        "Upwork": "https://upwork.com",
        "Truelancer": "https://truelancer.com"
    }
    for site, feed_url in rss_feeds.items():
        feed = feedparser.parse(feed_url)
        for entry in feed.entries[:2]:
            if is_remote_job(entry.title, entry.get("summary", "")):
                proposal = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Write a short, ready-to-paste cover letter (under 90 words) for {site} job: {entry.title}"
                ).text
                send_msg(f"🔔 *{site} नया काम (खुद सबमिट करें):*\n*टॉपिक:* {entry.title}\n*लिंक:* {entry.link}\n\n📋 *तैयार प्रपोज़ल (Copy करें):*\n`{proposal}`")

    try:
        ishala_url = "https://internshala.com"
        soup = BeautifulSoup(requests.get(ishala_url, headers={"User-Agent": "Mozilla/5.0"}).text, "html.parser")
        cards = soup.find_all("div", class_="individual_internship")[:2]
        for card in cards:
            title_tag = card.find("a", class_="job-title-href")
            if title_tag:
                job_title = title_tag.text.strip()
                job_link = "https://internshala.com" + title_tag["href"]
                proposal = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=f"Write a short, polite Internshala application answer (under 80 words) for 'Why should you be hired for {job_title}?' focusing on reliability and fast work."
                ).text
                send_msg(f"🔔 *Internshala WFH काम (खुद सबमिट करें):*\n*रोल:* {job_title}\n*लिंक:* {job_link}\n\n📋 *तैयार जवाब (Copy करें):*\n`{proposal}`")
    except Exception:
        pass

if __name__ == "__main__":
    process_telegram_commands()
    run_freelancer_auto()
    scan_other_sites()
