import os
import json
import urllib.parse
import requests
import feedparser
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
        print("Missing TELEGRAM_TOKEN or TELEGRAM_CHAT_ID")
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

def ask_gemini(prompt):
    if not client:
        return "Error: GEMINI_API_KEY is missing in GitHub Secrets."
    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )
        return response.text.strip()
    except Exception as e:
        return f"AI Error: {e}"

def process_user_tasks(last_update_id):
    if not TELEGRAM_TOKEN:
        return last_update_id
    url = f"https://telegram.org{TELEGRAM_TOKEN}/getUpdates"
    params = {"offset": last_update_id + 1, "timeout": 5}
    try:
        r = requests.get(url, params=params, timeout=15).json()
        for item in r.get("result", []):
            last_update_id = max(last_update_id, int(item["update_id"]))
            msg = item.get("message", {})
            user_text = msg.get("text", "").strip()
            sender_id = str(msg.get("chat", {}).get("id", ""))

            if not user_text:
                continue
            if CHAT_ID and sender_id != str(CHAT_ID):
                continue

            all_rounder_prompt = (
                "You are an expert All-Rounder Freelance Work Assistant. "
                "The user will give you ANY freelance task—such as Data Entry, Data Formatting, "
                "Video Clipping/Shorts Script & Timestamp planning, 2D/3D Animation concepts, "
                "Client Reply messages, Copywriting, Translation, or Research. "
                "Complete the entire task accurately, cleanly, and directly so the user can "
                "immediately copy-paste and deliver it to the client without extra editing.\n\n"
                f"User's Task:\n{user_text}"
            )
            result = ask_gemini(all_rounder_prompt)
            safe_result = str(result).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            send_telegram(f"✅ <b>Aapka Kaam Taiyar Hai:</b>\n\n{safe_result}", sender_id)
    except Exception as e:
        print("Task check error:", e)
    return last_update_id

def fetch_freelancer():
    jobs = []
    queries = ["video editing", "2d animation", "3d animation", "data entry"]
    for q in queries:
        try:
            url = f"https://freelancer.com{urllib.parse.quote(q)}&limit=4&job_details=true"
            r = requests.get(url, timeout=15).json()
            for p in r.get("result", {}).get("projects", []):
                seo_url = p.get("seo_url", "")
                link = f"https://freelancer.com{seo_url}" if seo_url else f"https://freelancer.com{p.get('id')}"
                jobs.append({
                    "id": f"fl_{p.get('id')}",
                    "platform": "Freelancer",
                    "title": p.get("title", "Freelance Project"),
                    "desc": p.get("preview_description", ""),
                    "link": link
                })
        except Exception as e:
            print("Freelancer fetch error:", e)
    return jobs

def fetch_upwork():
    jobs = []
    rss_urls = [
        "https://upwork.com",
        "https://upwork.com"
    ]
    headers = {"User-Agent": "Mozilla/5.0"}
    for url in rss_urls:
        try:
            r = requests.get(url, headers=headers, timeout=15)
            feed = feedparser.parse(r.content)
            for entry in feed.entries[:4]:
                clean_desc = BeautifulSoup(entry.summary, "html.parser").get_text()[:300]
                jobs.append({
                    "id": f"uw_{entry.link}",
                    "platform": "Upwork",
                    "title": entry.title,
                    "desc": clean_desc,
                    "link": entry.link
                })
        except Exception as e:
            print("Upwork fetch error:", e)
    return jobs

def fetch_internshala():
    jobs = []
    urls = [
        "https://internshala.com",
        "https://internshala.com"
    ]
    headers = {"User-Agent": "Mozilla/5.0"}
    for url in urls:
        try:
            r = requests.get(url, headers=headers, timeout=15)
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.find_all("div", class_="individual_internship")[:4]
            for c in cards:
                title_tag = c.find("h3", class_="job-internship-name")
                a_tag = c.find("a", class_="view_detail_button") or (title_tag.find("a") if title_tag else None)
                if title_tag and a_tag and a_tag.get("href"):
                    href = a_tag["href"]
                    full_link = href if href.startswith("http") else f"https://internshala.com{href}"
                    jobs.append({
                        "id": f"is_{full_link}",
                        "platform": "Internshala",
                        "title": title_tag.get_text(strip=True),
                        "desc": "Internship / Work opportunity on Internshala.",
                        "link": full_link
                    })
        except Exception as e:
            print("Internshala fetch error:", e)
    return jobs

def fetch_truelancer():
    jobs = []
    url = "https://truelancer.com"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        r = requests.get(url, headers=headers, timeout=15)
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
    except Exception as e:
        print("Truelancer fetch error:", e)
    return jobs

def escape_html(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

def main():
    sent_jobs, last_update_id = load_state()

    # Step 1: Telegram par aapke bheje hue kisi bhi kaam ko poora karke bhejna
    last_update_id = process_user_tasks(last_update_id)

    # Step 2: Charo websites se naye kaam dhoondh kar direct link aur proposal bhejna
    all_jobs = fetch_freelancer() + fetch_upwork() + fetch_internshala() + fetch_truelancer()
    new_count = 0

    for job in all_jobs:
        if job["id"] in sent_jobs:
            continue
        sent_jobs.add(job["id"])
        new_count += 1

        prop_prompt = (
            f"Write a short, high-converting freelance proposal (under 65 words) for {job['platform']}. "
            f"Skills: 2D/3D Animation, Short-form Video Editing (Reels/Shorts), Long-to-short Clipping, and Data Tasks. "
            f"Job Title: {job['title']}. Details: {job['desc'][:250]}. "
            f"Write ready-to-paste text without any placeholders like [Your Name]."
        )
        proposal = ask_gemini(prop_prompt)
        safe_title = escape_html(job["title"])
        safe_prop = escape_html(proposal)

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
    print(f"Round completed. Sent {new_count} new jobs.")

if __name__ == "__main__":
    main()
