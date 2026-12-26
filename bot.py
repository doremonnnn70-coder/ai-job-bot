import csv
import io
import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import openpyxl
from google import genai
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
RAW_KEYS = os.environ.get("GEMINI_API_KEYS", "")
KEYS = [k.strip() for k in RAW_KEYS.split(",") if k.strip()]
ALERT_CHAT_ID = os.environ.get("ALERT_CHAT_ID", "").strip()
PORT = int(os.environ.get("PORT", "10000"))

NOTES = {}
TODOS = {}
KEY_INDEX = 0

A_TO_Z_SYSTEM = (
    "तुम एक A-to-Z ऑलराउंडर वर्क-फ्रॉम-होम असिस्टेंट हो। "
    "जवाब तेज़, साफ, पूरा और तुरंत काम आने वाला दो। "
    "राइटिंग, रिसर्च, समरी, कोड, SQL, डेटा क्लीनिंग, Excel/CSV स्ट्रक्चर, "
    "जॉब ड्राफ्ट, प्रपोज़ल, रेज़्यूमे टिप्स, अनुवाद, मार्केट/लॉजिक एनालिसिस, प्लानिंग—सब करो। "
    "सिर्फ वीडियो एडिटिंग, क्लिपिंग और 2D/3D एनिमेशन का काम मत करो।"
)


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        return


def start_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()


def ask_gemini(prompt: str, system_instruction: str = A_TO_Z_SYSTEM) -> str:
    global KEY_INDEX
    if not KEYS:
        return "GEMINI_API_KEYS सेट नहीं है।"
    last_err = None
    for _ in range(len(KEYS)):
        key = KEYS[KEY_INDEX % len(KEYS)]
        KEY_INDEX += 1
        try:
            client = genai.Client(api_key=key)
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
                config={"system_instruction": system_instruction},
            )
            if resp and resp.text:
                return resp.text
        except Exception as e:
            last_err = e
    return f"AI कॉल फेल हुई: {last_err}"


async def send_long(update: Update, text: str):
    for i in range(0, len(text), 3800):
        await update.message.reply_text(text[i : i + 3800])


def parse_table(raw: str):
    rows = []
    for line in raw.split("|"):
        line = line.strip()
        if not line:
            continue
        rows.append([cell.strip() for cell in line.split(",")])
    return rows


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "A-to-Z ऑलराउंडर बोट तैयार (वीडियो/क्लिपिंग/2D-3D को छोड़कर):\n"
        "/ping | /status\n"
        "/all किसी भी काम का पूरा आउटपुट\n"
        "/excel Col1, Col2 | Val1, Val2\n"
        "/csv Col1, Col2 | Val1, Val2\n"
        "/sheet किसी भी विषय की Excel शीट\n"
        "/doc शीर्षक | कंटेंट\n"
        "/json डेटा\n"
        "/code भाषा | टास्क\n"
        "/rewrite टेक्स्ट\n"
        "/calc हिसाब\n"
        "/note, /notes, /clearnotes\n"
        "/todo, /todos, /done\n"
        "/jobrole रोल | अनुभव\n"
        "/alert मैसेज\n"
        "सीधा मैसेज भेजोगे तो भी A-to-Z जवाब मिलेगा।"
    )


async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("pong ✅")


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"OK | Keys: {len(KEYS)} | AlertSet: {bool(ALERT_CHAT_ID)}"
    )


async def all_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = " ".join(context.args).strip()
    if not q:
        await update.message.reply_text("इस्तेमाल: /all अपना काम लिखो")
        return
    await update.message.reply_chat_action("typing")
    reply = ask_gemini(f"इस काम का पूरा, सीधा और तैयार आउटपुट दो:\n{q}")
    await send_long(update, reply)


async def code_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = " ".join(context.args).strip()
    if not q:
        await update.message.reply_text("इस्तेमाल: /code python | CSV to Excel script")
        return
    await update.message.reply_chat_action("typing")
    reply = ask_gemini(f"साफ, चलने वाला कोड और छोटा इस्तेमाल नोट दो:\n{q}")
    await send_long(update, reply)


async def rewrite_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = " ".join(context.args).strip()
    if not q:
        await update.message.reply_text("इस्तेमाल: /rewrite अपना टेक्स्ट")
        return
    await update.message.reply_chat_action("typing")
    reply = ask_gemini(
        f"इसे साफ, असरदार और बिना गलती के दोबारा लिखो:\n{q}"
    )
    await send_long(update, reply)


async def sheet_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    topic = " ".join(context.args).strip()
    if not topic:
        await update.message.reply_text("इस्तेमाल: /sheet मंथली खर्च ट्रैकर")
        return
    await update.message.reply_chat_action("upload_document")
    prompt = (
        f"'{topic}' के लिए सिर्फ CSV फॉर्मेट में टेबल बनाओ (पहली लाइन हेडर, "
        f"कॉम से अलग, बिना ``` या एक्स्ट्रा टेक्स्ट के, कम से कम 6 rows)."
    )
    raw = ask_gemini(prompt).strip().strip("`")
    lines = [ln.strip() for ln in raw.splitlines() if "," in ln]
    if not lines:
        await update.message.reply_text("शीट नहीं बन पाई, दोबारा कोशिश करो।")
        return
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for ln in lines:
        ws.append([c.strip() for c in ln.split(",")])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    await update.message.reply_document(document=buf, filename="ai_sheet.xlsx")


async def calc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    expr = " ".join(context.args).strip()
    if not expr or not re.fullmatch(r"[0-9+\-*/().%\s]+", expr):
        await update.message.reply_text("इस्तेमाल: /calc (5000 + 1200) * 1.18")
        return
    try:
        res = eval(expr, {"__builtins__": {}}, {})
        await update.message.reply_text(f"{expr} = {res}")
    except Exception as e:
        await update.message.reply_text(f"एरर: {e}")


async def excel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = parse_table(" ".join(context.args).strip())
    if not rows:
        await update.message.reply_text("इस्तेमाल: /excel Name, Role | Raj, QA")
        return
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    await update.message.reply_document(document=buf, filename="sheet.xlsx")


async def csv_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = parse_table(" ".join(context.args).strip())
    if not rows:
        await update.message.reply_text("इस्तेमाल: /csv Name, Score | Aman, 88")
        return
    s = io.StringIO()
    csv.writer(s).writerows(rows)
    b = io.BytesIO(s.getvalue().encode("utf-8"))
    b.seek(0)
    await update.message.reply_document(document=b, filename="data.csv")


async def doc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(context.args).strip()
    title, body = [p.strip() for p in raw.split("|", 1)] if "|" in raw else ("doc", raw)
    if not body:
        await update.message.reply_text("इस्तेमाल: /doc शीर्षक | कंटेंट")
        return
    b = io.BytesIO(f"# {title}\n\n{body}\n".encode("utf-8"))
    b.seek(0)
    fname = re.sub(r"[^a-zA-Z0-9_-]+", "_", title)[:30] or "doc"
    await update.message.reply_document(document=b, filename=f"{fname}.md")


async def json_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(context.args).strip()
    try:
        pretty = json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
    except Exception:
        pretty = json.dumps({"raw": raw}, ensure_ascii=False, indent=2)
    b = io.BytesIO(pretty.encode("utf-8"))
    b.seek(0)
    await update.message.reply_document(document=b, filename="data.json")


async def note_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = " ".join(context.args).strip()
    if not t:
        await update.message.reply_text("इस्तेमाल: /note टेक्स्ट")
        return
    NOTES.setdefault(update.effective_user.id, []).append(t)
    await update.message.reply_text("सेव ✅")


async def notes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = NOTES.get(update.effective_user.id, [])
    await update.message.reply_text(
        "\n".join(f"{i+1}. {x}" for i, x in enumerate(items)) if items else "खाली है।"
    )


async def clearnotes_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    NOTES.pop(update.effective_user.id, None)
    await update.message.reply_text("साफ ✅")


async def todo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = " ".join(context.args).strip()
    if not t:
        await update.message.reply_text("इस्तेमाल: /todo काम")
        return
    TODOS.setdefault(update.effective_user.id, []).append(t)
    await update.message.reply_text("जुड़ गया ✅")


async def todos_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = TODOS.get(update.effective_user.id, [])
    await update.message.reply_text(
        "\n".join(f"{i+1}. [ ] {x}" for i, x in enumerate(items)) if items else "खाली है।"
    )


async def done_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = TODOS.get(update.effective_user.id, [])
    try:
        removed = items.pop(int(context.args[0]) - 1)
        await update.message.reply_text(f"पूरा ✅: {removed}")
    except Exception:
        await update.message.reply_text("इस्तेमाल: /done 1")


async def jobrole_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = " ".join(context.args).strip()
    if not raw:
        await update.message.reply_text("इस्तेमाल: /jobrole Data Analyst | 1 yr")
        return
    await update.message.reply_chat_action("typing")
    reply = ask_gemini(
        f"इसके लिए जॉब सर्च क्वेरी, स्किल लिस्ट, इंटरव्यू सवाल और शॉर्ट कवर मैसेज दो: {raw}"
    )
    await send_long(update, reply)


async def alert_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = " ".join(context.args).strip()
    if not ALERT_CHAT_ID or not msg:
        await update.message.reply_text("ALERT_CHAT_ID या मैसेज खाली है।")
        return
    await context.bot.send_message(chat_id=ALERT_CHAT_ID, text=f"🚨 {msg}")
    await update.message.reply_text("भेज दिया ✅")


async def chat_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    if not text:
        return
    await update.message.reply_chat_action("typing")
    await send_long(update, ask_gemini(text))


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN missing")
    start_health_server()
    app = ApplicationBuilder().token(BOT_TOKEN).build()
    for cmd, fn in [
        ("start", start_cmd),
        ("ping", ping_cmd),
        ("status", status_cmd),
        ("all", all_cmd),
        ("code", code_cmd),
        ("rewrite", rewrite_cmd),
        ("sheet", sheet_cmd),
        ("calc", calc_cmd),
        ("excel", excel_cmd),
        ("csv", csv_cmd),
        ("doc", doc_cmd),
        ("json", json_cmd),
        ("note", note_cmd),
        ("notes", notes_cmd),
        ("clearnotes", clearnotes_cmd),
        ("todo", todo_cmd),
        ("todos", todos_cmd),
        ("done", done_cmd),
        ("jobrole", jobrole_cmd),
        ("alert", alert_cmd),
    ]:
        app.add_handler(CommandHandler(cmd, fn))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat_msg))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
