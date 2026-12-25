import os
import json
import subprocess
import urllib.parse
import requests
import feedparser
import pandas as pd
from bs4 import BeautifulSoup
from google import genai

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
STATE_FILE = "bot_state.json"

def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r") as f:
                data = json.load(f)
                return set(data.get("sent_jobs", [])), int(data.get("last_update_id", 0))
        except Exception:
            pass
    return set(), 0

def save_state(sent_jobs, last_update_id):
    with open(STATE_FILE, "w") as f:
        json.dump({
            "sent_jobs": list(sent_jobs)[-400:],
            "last_update_id": last_update_id
        }, f)

def send_telegram(text, target_chat_id=None):
    cid = target_chat_id or CHAT_ID
    if not TELEGRAM_TOKEN or not cid:
        return
    url = f"https://telegram.org{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code != 200:
            payload.pop("parse_mode")
            requests.post(url, json=payload, timeout=15)
    except Exception as e:
        print("Telegram send error:", e)

def send_telegram_file(file_path, caption, target_chat_id=None, is_video=False):
    cid = target_chat_id or CHAT_ID
    if not TELEGRAM_TOKEN or not cid or not os.path.exists(file_path):
        return
    endpoint = "sendVideo" if is_video else "sendDocument"
    field_name = "video" if is_video else "document"
    url = f"https://telegram.org{TELEGRAM_TOKEN}/{endpoint}"
    try:
        with open(file_path, "rb") as f:
            requests.post(
                url,
                data={"chat_id": cid, "caption": caption[:1000]},
                files={field_name: f},
                timeout=60
            )
    except Exception as e:
        print("File send error:", e)

def download_telegram_file(file_id, save_as):
    try:
        info_url = f"https://telegram.org{TELEGRAM_TOKEN}/getFile?file_id={file_id}"
        res = requests.get(info_url, timeout=15).json()
        file_path = res["result"]["file_path"]
        dl_url = f"https://telegram.org{TELEGRAM_TOKEN}/{file_path}"
        with requests.get(dl_url, stream=True, timeout=60) as r:
            with open(save_as, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)
        return True
    except Exception as e:
        print("Download error:", e)
        return False

def ask_gemini(prompt):
    if not client:
        return "GEMINI_API_KEY is missing in GitHub Secrets."
    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )
        return response.text.strip()
    except Exception as e:
        return f"AI Error: {e}"

def edit_video_clip(input_file, output_file):
    # वीडियो से शुरुआती 30 सेकंड काटकर 9:16 (Reels/Shorts) साइज में बदलना
    cmd = [
        "ffmpeg", "-y", "-i", input_file,
        "-ss", "00:00:00", "-t", "30",
        "-vf", "crop=ih*9/16:ih,scale=720:1280",
        "-c:v", "libx264", "-preset", "fast", "-crf", "26",
        "-c:a", "aac", "-b:a", "128k",
        output_file
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return os.path.exists(output_file)
    except Exception as e:
        print("FFmpeg error:", e)
        return False

def make_excel_from_text(raw_text, output_xlsx):
    prompt = (
        "Convert the following raw data into a clean JSON array of objects so it can be turned into an Excel sheet. "
        "Output ONLY valid JSON array, no markdown, no extra text.\n\n"
        f"Data:\n{raw_text}"
    )
    json_str = ask_gemini(prompt)
    json_str = json_str.replace("```json", "").replace("```", "").strip()
    try:
        rows = json.loads(json_str)
        df = pd.DataFrame(rows)
        df.to_excel(output_xlsx, index=False)
        return True
    except Exception as e:
        print("Excel error:", e)
        return False

def process_all_rounder_tasks(last_update_id):
    if not TELEGRAM_TOKEN:
        return last_update_id
    url = f"https://telegram.org{TELEGRAM_TOKEN}/getUpdates"
    params = {"offset": last_update_id + 1, "timeout": 5}
    try:
        r = requests.get(url, params=params, timeout=15).json()
        for item in r.get("result", []):
            last_update_id = max(last_update_id, int(item["update_id"]))
            msg = item.get("message", {})
            sender_id = str(msg.get("chat", {}).get("id", ""))

            if CHAT_ID and sender_id != str(CHAT_ID):
                continue

            # 1. अगर आपने कोई वीडियो फ़ाइल भेजी है -> ऑटो क्लिपिंग और 9:16 रील्स बनाना
            video_obj = msg.get("video") or msg.get("document")
            caption = (msg.get("caption") or "").lower()
            if video_obj and (msg.get("video") or str(video_obj.get("mime_type", "")).startswith("video/")):
                send_telegram("🎬 <b>Video mili hai!</b> Clipping aur 9:16 Shorts format mein edit kar raha hoon...", sender_id)
                if download_telegram_file(video_obj["file_id"], "input_vid.mp4"):
                    if edit_video_clip("input_vid.mp4", "output_reel.mp4"):
                        send_telegram_file("output_reel.mp4", "✅ Aapki 30-sec Reel/Short taiyar hai!", sender_id, is_video=True)
                    else:
                        send_telegram("⚠️ Video size bada hone ya format ki wajah se clip nahi ban payi.", sender_id)
                continue

            user_text = (msg.get("text") or "").strip()
            if not user_text:
                continue

            # 2. अगर आपने Excel / Data Entry का काम भेजा है
            if "excel" in user_text.lower() or "sheet" in user_text.lower() or "data entry" in user_text.lower():
                send_telegram("📊 <b>Data Entry shuru!</b> Excel file bana raha hoon...", sender_id)
                if make_excel_from_text(user_text, "data_entry_output.xlsx"):
                    send_telegram_file("data_entry_output.xlsx", "✅ Aapki Excel sheet taiyar hai! Download karke client ko bhej dein.", sender_id, is_video=False)
                    continue

            # 3. बाकी हर तरह का ऑलराउंडर काम (स्क्रिप्ट, क्लाइंट रिप्लाई, आर्टिकल, ट्रांसलेशन आदि)
            prompt = (
                "You are an All-Rounder Freelance Work Assistant. Complete the user's work-from-home task "
                "completely, accurately, and cleanly so they can immediately copy-paste and send it to their client:\n\n"
                f"{user_text}"
            )
            result = ask_gemini(prompt)
            safe_res = str(result).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            send_telegram(f"✅ <b>Kaam Taiyar Hai:</b>\n\n{safe_res}", sender_id)

    except Exception as e:
        print("Task processing error:", e)
    return last_update_id

def fetch_freelancer():
    jobs = []
    for q in ["video editing", "2d animation", "3d animation", "data entry"]:
        try:
            url = f"https://freelancer.com{urllib.parse.quote(q)}&limit=4&job_details=true"
            r = requests.get(url, timeout=15).json()
            for p in r.get("result", {}).get("projects", []):
                seo_url = p.get("seo_url", "")
                link = f"https://freelancer.com{seo_url}" if seo_url else f"https://freelancer.com{p.get('id')}"
                jobs.append({
                    "id": f"fl_{p.get('id')}",
                    "platform": "Freelancer",
                    "title": p.get("title", "Project"),
                    "desc": p.get("preview_description", ""),
                    "link": link
                })
        except Exception:
            pass
    return jobs

def fetch_upwork():
    jobs = []
    rss_urls = [
        "https://upwork.com",
        "https://upwork.com"
    ]
    for url in rss_urls:
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            feed = feedparser.parse(r.content)
            for entry in feed.entries[:4]:
                jobs.append({
                    "id": f"uw_{entry.link}",
                    "platform": "Upwork",
                    "title": entry.title,
                    "desc": BeautifulSoup(entry.summary, "html.parser").get_text()[:300],
                    "link": entry.link
                })
        except Exception:
            pass
    return jobs

def fetch_internshala():
    jobs = []
    urls = [
        "https://internshala.com",
        "https://internshala.com"
    ]
    for url in urls:
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            soup = BeautifulSoup(r.text, "html.parser")
            for c in soup.find_all("div", class_="individual_internship")[:4]:
                title_tag = c.find("h3", class_="job-internship-name")
                a_tag = c.find("a", class_="view_detail_button") or (title_tag.find("a") if title_tag else None)
                if title_tag and a_tag and a_tag.get("href"):
                    href = a_tag["href"]
                    full_link = href if href.startswith("http") else f"https://internshala.com{href}"
                    jobs.append({
                        "id": f"is_{full_link}",
                        "platform": "Internshala",
                        "title": title_tag.get_text(strip=True),
                        "desc": "Work from home opportunity on Internshala.",
                        "link": full_link
                    })
        except Exception:
            pass
    return jobs

def fetch_truelancer():
    jobs = []
    try:
        r = requests.get("https://truelancer.com", headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = a.get_text(strip=True)
            if "/freelance-project/" in href and len(text) > 12:
                full_link = href if href.startswith("http") else f"https://truelancer.com{href}"
                jobs.append({
                    "id": f"tl_{full_link}",
                    "platform": "Truelancer",
                    "title": text,
                    "desc": "Freelance project on Truelancer.",
                    "link": full_link
                })
                if len(jobs) >= 4:
                    break
    except Exception:
        pass
    return jobs

def main():
    sent_jobs, last_update_id = load_state()

    # 1. पहले Telegram par aapke bheje hue kisi bhi kaam (Video Clipping / Excel / Text) ko poora karein
    last_update_id = process_all_rounder_tasks(last_update_id)

    # 2. Charo websites se naye kaam ke direct links aur proposal bhejein
    all_jobs = fetch_freelancer() + fetch_upwork() + fetch_internshala() + fetch_truelancer()
    new_count = 0

    for job in all_jobs:
        if job["id"] in sent_jobs:
            continue
        sent_jobs.add(job["id"])
        new_count += 1

        prop_prompt = (
            f"Write a short, persuasive freelance bid proposal (under 65 words) for {job['platform']}. "
            f"Skills: Video Editing, Shorts/Reels Clipping, 2D/3D Animation, and Data Entry. "
            f"Job: {job['title']}. Details: {job['desc'][:250]}. No placeholders."
        )
        proposal = ask_gemini(prop_prompt)
        safe_title = str(job["title"]).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        safe_prop = str(proposal).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        msg = (
            f"🔥 <b>New {job['platform']} Job!</b>\n\n"
            f"📌 <b>Title:</b> {safe_title}\n"
            f"🔗 <b>Direct Link:</b> {job['link']}\n\n"
            f"✍️ <b>Proposal (Tap to Copy):</b>\n"
            f"<code>{safe_prop}</code>"
        )
        send_telegram(msg)
        if new_count >= 8:
            break

    save_state(sent_jobs, last_update_id)
    print(f"All-Rounder Bot finished. Sent {new_count} new jobs.")

if __name__ == "__main__":
    main()
