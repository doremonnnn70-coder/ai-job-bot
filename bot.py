import os
import re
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
                timeout=90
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
        print("TG download error:", e)
        return False

def download_from_link(url, save_as):
    try:
        if "google.com" in url:
            subprocess.run(["gdown", "--fuzzy", url, "-O", save_as], check=True)
        else:
            subprocess.run([
                "yt-dlp", "-f", "best[height<=720][ext=mp4]/best[ext=mp4]/best",
                "-o", save_as, url
            ], check=True)
        return os.path.exists(save_as)
    except Exception as e:
        print("Link download error:", e)
        return False

def get_video_duration(input_file):
    try:
        cmd = [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", input_file
        ]
        out = subprocess.check_output(cmd).decode().strip()
        return float(out)
    except Exception:
        return 60.0

def parse_clip_settings(text):
    # कितने सेकंड की क्लिप चाहिए (डिफ़ॉल्ट 30 सेकंड)
    sec_match = re.search(r'(\d+)\s*(sec|second|s\b|सेकंड)', text, re.IGNORECASE)
    if not sec_match:
        sec_match = re.search(r'clip\s*(\d+)', text, re.IGNORECASE)
    duration = int(sec_match.group(1)) if sec_match else 30
    duration = max(5, min(duration, 180))

    # कहाँ से शुरू करना है (जैसे from 01:30 या 90)
    start_sec = None
    time_match = re.search(r'(\d+):(\d+)', text)
    if time_match:
        start_sec = int(time_match.group(1)) * 60 + int(time_match.group(2))

    # कितनी क्लिप्स चाहिए (डिफ़ॉल्ट 3 अगर start_sec नहीं दिया)
    count_match = re.search(r'(\d+)\s*(clip|reel|short|part|क्लिप)', text, re.IGNORECASE)
    num_clips = int(count_match.group(1)) if count_match else (1 if start_sec is not None else 3)
    num_clips = max(1, min(num_clips, 5))

    return duration, start_sec, num_clips

def process_video_task(input_file, instruction, sender_id):
    total_dur = get_video_duration(input_file)

    # अगर यूज़र ने 'edit' या 'cut silence' लिखा है -> बोरिंग खाली हिस्से हटाकर एडिट करना
    if "edit" in instruction.lower() or "silence" in instruction.lower():
        out_edit = "edited_full.mp4"
        cmd = [
            "ffmpeg", "-y", "-i", input_file,
            "-af", "silenceremove=stop_periods=-1:stop_duration=0.8:stop_threshold=-35dB",
            "-c:v", "libx264", "-preset", "fast", "-crf", "26",
            "-c:a", "aac", "-b:a", "128k",
            out_edit
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if os.path.exists(out_edit):
                send_telegram_file(out_edit, "✅ Auto-Edited Video taiyar hai (silence removed)!", sender_id, is_video=True)
                return
        except Exception as e:
            print("Edit error:", e)

    # Adjustable Clipping (जितने सेकंड और जितने पार्ट्स कहे गए हैं)
    clip_dur, start_sec, num_clips = parse_clip_settings(instruction)
    starts = []
    if start_sec is not None:
        starts = [start_sec]
    else:
        step = max(clip_dur, int((total_dur - clip_dur) / max(1, num_clips)))
        for i in range(num_clips):
            s = i * step
            if s + 3 < total_dur:
                starts.append(s)

    for idx, s in enumerate(starts, 1):
        out_clip = f"clip_{idx}.mp4"
        cmd = [
            "ffmpeg", "-y", "-ss", str(s), "-i", input_file,
            "-t", str(clip_dur),
            "-vf", "crop=ih*9/16:ih,scale=720:1280",
            "-c:v", "libx264", "-preset", "fast", "-crf", "26",
            "-c:a", "aac", "-b:a", "128k",
            out_clip
        ]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if os.path.exists(out_clip):
                send_telegram_file(
                    out_clip,
                    f"✅ Clip {idx}/{len(starts)} ({clip_dur} sec Reel/Short) taiyar hai!",
                    sender_id,
                    is_video=True
                )
        except Exception as e:
            print(f"Clip {idx} error:", e)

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

def make_excel_from_text(raw_text, output_xlsx):
    prompt = (
        "Convert the following raw data into a clean JSON array of objects for an Excel spreadsheet. "
        "Output ONLY valid JSON array, no markdown, no extra explanation.\n\n"
        f"Data:\n{raw_text}"
    )
    json_str = ask_gemini(prompt).replace("```json", "").replace("```", "").strip()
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

            caption = (msg.get("caption") or "").strip()
            user_text = (msg.get("text") or "").strip()

            # Case 1: Telegram par direct video file bheji gayi hai
            video_obj = msg.get("video") or msg.get("document")
            if video_obj and (msg.get("video") or str(video_obj.get("mime_type", "")).startswith("video/")):
                send_telegram("🎬 <b>Video mil gayi!</b> Aapke hisaab se editing/clipping shuru kar raha hoon...", sender_id)
                if download_telegram_file(video_obj["file_id"], "input_vid.mp4"):
                    process_video_task("input_vid.mp4", caption, sender_id)
                else:
                    send_telegram("⚠️ File 20MB se badi hai. Isse Google Drive ya YouTube link ke roop mein bhejein!", sender_id)
                continue

            if not user_text:
                continue

            # Case 2: Badi video ke liye YouTube ya Google Drive link bheja gaya hai
            url_match = re.search(r'(https?://[^\s]+)', user_text)
            if url_match and any(d in url_match.group(1) for d in ["youtube.com", "youtu.be", "google.com"]):
                vid_url = url_match.group(1)
                send_telegram("📥 <b>Video Link mila hai!</b> Download karke clipping/editing shuru kar raha hoon...", sender_id)
                if download_from_link(vid_url, "link_vid.mp4"):
                    process_video_task("link_vid.mp4", user_text, sender_id)
                else:
                    send_telegram("⚠️ Link se video download nahi ho payi (check karein ki Drive link Public ho).", sender_id)
                continue

            # Case 3: Data Entry / Excel Sheet ka kaam
            if any(k in user_text.lower() for k in ["excel", "sheet", "data entry", "csv"]):
                send_telegram("📊 <b>Excel / Data Entry shuru!</b> File taiyar kar raha hoon...", sender_id)
                if make_excel_from_text(user_text, "work_output.xlsx"):
                    send_telegram_file("work_output.xlsx", "✅ Aapki Excel file taiyar hai! Download karke client ko bhejein.", sender_id, is_video=False)
                    continue

            # Case 4: Koi bhi All-Rounder WFH kaam (Script, Client Reply, Content, Translation, Code, Research)
            all_rounder_prompt = (
                "You are an All-Rounder Freelance Assistant. The user has given you a work-from-home task. "
                "Complete the ENTIRE task thoroughly, accurately, and cleanly so the user can immediately "
                "copy-paste and deliver it to their client without any extra work:\n\n"
                f"{user_text}"
            )
            result = ask_gemini(all_rounder_prompt)
            safe_res = str(result).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            send_telegram(f"✅ <b>Aapka Kaam Poora Ho Gaya:</b>\n\n{safe_res}", sender_id)

    except Exception as e:
        print("Task loop error:", e)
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

    # 1. Telegram par aapke bheje hue kisi bhi All-Rounder kaam ko poora karein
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
