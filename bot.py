import os
import json
import requests
from bs4 import BeautifulSoup
from google import genai

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

client = genai.Client(api_key=GEMINI_API_KEY)
SEEN_FILE = "seen_jobs.json"

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen)[-300:], f)

def send_telegram(msg):
    api_base = "https://" + "api.telegram.org"
    url = f"{api_base}/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "HTML"})

def is_remote_and_write_bid(title, desc):
    prompt = f"""
    Analyze this job:
    Title: {title}
    Description: {desc}
    
    Rule 1: If this job requires physical presence/on-site travel/field work, reply ONLY with: SKIP
    Rule 2: If it can be done 100% online/remotely (video editing, shorts, writing, data entry, AI, design, virtual assistant, etc.), write a persuasive 4-line winning bid proposal to get hired immediately.
    """
    try:
        res = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        return res.text.strip()
    except Exception:
        return "Hi! I am a full-time AI Digital Specialist. I can complete this remote project fast with 100% accuracy. Ready to start now!"

def check_freelancer(seen):
    domain = "https://" + "freelancer.com"
    url = f"{domain}/api/projects/0.1/projects/active/?query=video%20editing%20shorts%20data%20entry&limit=5"
    try:
        data = requests.get(url, timeout=15).json()
        for p in data.get("result", {}).get("projects", []):
            jid = f"fl_{p['id']}"
            if jid not in seen:
                seen.add(jid)
                title = p.get("title", "Remote Project")
                desc = p.get("preview_description", "")
                bid = is_remote_and_write_bid(title, desc)
                if bid != "SKIP":
                    link = f"{domain}/projects/{p.get('seo_url', '')}"
                    send_telegram(f"🔥 <b>Freelancer (ऑनलाइन काम)</b>\n📌 <b>{title}</b>\n🔗 {link}\n\n✍️ <b>तैयार Bid:</b>\n<code>{bid}</code>")
    except Exception as e:
        print("FL Error:", e)

def check_internshala(seen):
    domain = "https://" + "internshala.com"
    url = f"{domain}/internships/work-from-home-video-editing,content-writing,data-entry-internships/"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        soup = BeautifulSoup(requests.get(url, headers=headers, timeout=15).text, "html.parser")
        for card in soup.select(".individual_internship")[:5]:
            iid = card.get("internshipid")
            if iid and f"is_{iid}" not in seen:
                seen.add(f"is_{iid}")
                title_el = card.select_one(".job-internship-name")
                title = title_el.text.strip() if title_el else "Work From Home Role"
                bid = is_remote_and_write_bid(title, "100% Work from home remote opportunity")
                if bid != "SKIP":
                    link = domain + card.get("data-href", "")
                    send_telegram(f"🚀 <b>Internshala (WFH काम)</b>\n📌 <b>{title}</b>\n🔗 {link}\n\n✍️ <b>तैयार Cover Letter:</b>\n<code>{bid}</code>")
    except Exception as e:
        print("IS Error:", e)

if __name__ == "__main__":
    seen = load_seen()
    check_freelancer(seen)
    check_internshala(seen)
    save_seen(seen)
