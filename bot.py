import os
import json
import requests
from bs4 import BeautifulSoup
from google import genai

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
FREELANCER_TOKEN = os.environ.get("FREELANCER_TOKEN")

client = genai.Client(api_key=GEMINI_API_KEY)
SEEN_FILE = "seen_jobs.json"

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen)[-500:], f)

def send_telegram(msg):
    api_base = "https://" + "api.telegram.org"
    url = f"{api_base}/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": msg, "parse_mode": "HTML"})

def analyze_and_write_bid(title, desc):
    prompt = f"""
    Analyze this job:
    Title: {title}
    Description: {desc}
    
    Rule 1: If this job requires physical presence, local field travel, or on-site work, reply ONLY with: SKIP
    Rule 2: If it can be done 100% online/remotely from home (any digital task: video, reels, writing, data entry, design, AI, virtual assistant, social media, etc.), write a short, persuasive 4-line winning proposal/cover letter so the client hires me immediately. No placeholders.
    """
    try:
        res = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        return res.text.strip()
    except Exception:
        return "Hi! I am a full-time AI Digital Specialist. I can complete this remote work fast with 100% accuracy using modern AI workflows. Ready to start immediately!"

def place_freelancer_bid(project_id, amount, proposal):
    if not FREELANCER_TOKEN:
        return False
    domain = "https://" + "freelancer.com"
    headers = {"freelancer-oauth-v1": FREELANCER_TOKEN, "Content-Type": "application/json"}
    try:
        me = requests.get(f"{domain}/api/users/0.1/self/", headers=headers, timeout=10).json()
        bidder_id = me["result"]["id"]
        payload = {
            "project_id": project_id,
            "bidder_id": bidder_id,
            "amount": amount,
            "period": 2,
            "milestone_percentage": 100,
            "description": proposal
        }
        res = requests.post(f"{domain}/api/projects/0.1/bids/", headers=headers, json=payload, timeout=15)
        return res.status_code in (200, 201)
    except Exception:
        return False

def check_freelancer(seen):
    domain = "https://" + "freelancer.com"
    url = f"{domain}/api/projects/0.1/projects/active/?query=video%20editing%20shorts%20writing%20data%20entry&limit=5"
    try:
        data = requests.get(url, timeout=15).json()
        for p in data.get("result", {}).get("projects", []):
            pid = p["id"]
            jid = f"fl_{pid}"
            bid_count = p.get("bid_stats", {}).get("bid_count", 99)
            budget_min = p.get("budget", {}).get("minimum", 10)
            if jid not in seen and bid_count < 15 and budget_min >= 20:
                seen.add(jid)
                title = p.get("title", "Remote Project")
                desc = p.get("preview_description", "")
                proposal = analyze_and_write_bid(title, desc)
                if proposal != "SKIP":
                    success = place_freelancer_bid(pid, budget_min, proposal)
                    link = f"{domain}/projects/{p.get('seo_url', '')}"
                    if success:
                        send_telegram(f"✅ <b>AI ने खुद Bid लगा दी! (Freelancer)</b>\n📌 <b>{title}</b>\n💰 बजट: ${budget_min}\n🔗 {link}")
                    else:
                        send_telegram(f"🔥 <b>Freelancer काम मिला:</b>\n📌 <b>{title}</b>\n🔗 {link}\n\n✍️ <code>{proposal}</code>")
    except Exception as e:
        print("FL Error:", e)

def check_internshala_all(seen):
    domain = "https://" + "internshala.com"
    url = f"{domain}/internships/work-from-home-internships/"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        soup = BeautifulSoup(requests.get(url, headers=headers, timeout=15).text, "html.parser")
        for card in soup.select(".individual_internship")[:15]:
            iid = card.get("internshipid")
            if iid and f"is_{iid}" not in seen:
                seen.add(f"is_{iid}")
                title_el = card.select_one(".job-internship-name")
                title = title_el.text.strip() if title_el else "Work From Home Role"
                proposal = analyze_and_write_bid(title, "100% Work from home remote opportunity")
                if proposal != "SKIP":
                    link = domain + card.get("data-href", "")
                    send_telegram(f"🚀 <b>Internshala (अनलिमिटेड WFH)</b>\n📌 <b>{title}</b>\n🔗 {link}\n\n✍️ <b>तैयार Cover Letter:</b>\n<code>{proposal}</code>")
    except Exception as e:
        print("IS Error:", e)

def check_truelancer(seen):
    domain = "https://" + "truelancer.com"
    url = f"{domain}/freelance-jobs"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        soup = BeautifulSoup(requests.get(url, headers=headers, timeout=15).text, "html.parser")
        for a in soup.select("a[href*='/freelance-project/']")[:10]:
            href = a.get("href", "")
            title = a.text.strip()
            if href and len(title) > 10 and f"tl_{href}" not in seen:
                seen.add(f"tl_{href}")
                proposal = analyze_and_write_bid(title, "Remote freelance project")
                if proposal != "SKIP":
                    full_link = href if href.startswith("http") else domain + href
                    send_telegram(f"⚡ <b>Truelancer नया प्रोजेक्ट</b>\n📌 <b>{title}</b>\n🔗 {full_link}\n\n✍️ <b>तैयार Bid:</b>\n<code>{proposal}</code>")
    except Exception as e:
        print("TL Error:", e)

if __name__ == "__main__":
    seen = load_seen()
    check_freelancer(seen)
    check_internshala_all(seen)
    check_truelancer(seen)
    save_seen(seen)
