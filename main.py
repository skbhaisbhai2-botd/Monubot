import os
import re
import json
import sqlite3
import time
import threading
import urllib.request
import urllib.parse
from datetime import datetime
from flask import Flask

# ======================== CONFIGURATION ========================
BOT_TOKEN = "9272942966:AAE4i5uCOgPqBqCtZ0df12Kqg4X9tU1VmX8"
CHANNEL_LINK = "https://t.me/+UemRGWr-B2wzMmFl"
BRAND_NAME = "ADITYA RAJPUT"
DB_FILE = "bot_database.db"
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}/"

# ======================== FLASK SERVER (24/7 UPTIME) ========================
flask_app = Flask(__name__)

@flask_app.route("/")
def home():
    return f"🚀 {BRAND_NAME} URL to HTML Bot is Alive & Running 24/7!", 200

@flask_app.route("/health")
def health():
    return "OK", 200

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    print(f"✅ Flask 24/7 server starting on port {port}...")
    flask_app.run(host="0.0.0.0", port=port, use_reloader=False)

# ======================== DATABASE SETUP ========================
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            joined_date TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action_type TEXT,
            detail TEXT,
            timestamp TEXT
        )
    """)
    conn.commit()
    conn.close()

def add_user(user_id: int, username: str, first_name: str):
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute(
            "INSERT OR IGNORE INTO users (user_id, username, first_name, joined_date) VALUES (?, ?, ?, ?)",
            (user_id, username or "", first_name or "User", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"DB add_user error: {e}")

def add_history(user_id: int, action_type: str, detail: str):
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute(
            "INSERT INTO history (user_id, action_type, detail, timestamp) VALUES (?, ?, ?, ?)",
            (user_id, action_type, detail, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"DB add_history error: {e}")

def get_total_users() -> int:
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        count = c.fetchone()[0]
        conn.close()
        return int(count)
    except Exception:
        return 0

def get_recent_history(limit: int = 15):
    try:
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute(
            "SELECT user_id, action_type, detail, timestamp FROM history ORDER BY id DESC LIMIT ?",
            (limit,)
        )
        rows = c.fetchall()
        conn.close()
        return rows
    except Exception:
        return []

# ======================== TELEGRAM API HELPER ========================
def send_api_request(method: str, data: dict = None, files: dict = None):
    url = API_URL + method
    try:
        if files:
            boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
            body_parts = []

            if data:
                for key, value in data.items():
                    body_parts.append(
                        f"--{boundary}\r\n"
                        f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                        f"{value}\r\n".encode("utf-8")
                    )

            for key, (filename, file_bytes) in files.items():
                if isinstance(file_bytes, str):
                    file_bytes = file_bytes.encode("utf-8")
                body_parts.append(
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{key}"; filename="{filename}"\r\n'
                    f"Content-Type: text/html; charset=utf-8\r\n\r\n".encode("utf-8")
                )
                body_parts.append(file_bytes)
                body_parts.append(b"\r\n")

            body_parts.append(f"--{boundary}--\r\n".encode("utf-8"))
            payload = b"".join(body_parts)
            headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
            req = urllib.request.Request(url, data=payload, headers=headers)
        else:
            payload = json.dumps(data).encode("utf-8") if data else None
            headers = {"Content-Type": "application/json"} if data else {}
            req = urllib.request.Request(url, data=payload, headers=headers)

        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8", errors="ignore"))
    except Exception as e:
        print(f"Telegram API Error ({method}): {e}")
        return None

# ======================== HTML EXTRACTOR ENGINE ========================
def clean_html_content(html_text: str) -> str:
    try:
        decoded = re.sub(r"\\x([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), html_text)
        decoded = re.sub(r"\\u([0-9A-Fa-f]{4})", lambda m: chr(int(m.group(1), 16)), decoded)
        return decoded
    except Exception:
        return html_text

def fetch_url_to_html(target_url: str) -> tuple[bool, str]:
    try:
        parsed = urllib.parse.urlparse(target_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return False, "Invalid URL format! Please send a valid http:// or https:// link."

        req = urllib.request.Request(
            target_url,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,hi;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw_bytes = resp.read()
            html_str = raw_bytes.decode("utf-8", errors="ignore")
            if not html_str.strip():
                html_str = raw_bytes.decode("latin-1", errors="ignore")
            return True, clean_html_content(html_str)
    except Exception as e:
        return False, f"Fetch error: {str(e)}"

# ======================== 4 BUTTONS KEYBOARD ========================
def get_main_keyboard():
    return {
        "keyboard": [
            [{"text": "🔗 URL to HTML"}, {"text": "👥 Total Users"}],
            [{"text": "📜 All History"}, {"text": "📞 Customer Service"}],
        ],
        "resize_keyboard": True,
    }

# ======================== MESSAGE HANDLER ========================
def handle_message(msg: dict):
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    if not chat_id:
        return

    text = (msg.get("text") or "").strip()
    user = msg.get("from", {})
    username = user.get("username", "")
    first_name = user.get("first_name", "User")

    add_user(chat_id, username, first_name)

    # 1. /start Premium Welcome Message
    if text == "/start":
        add_history(chat_id, "start", first_name)
        welcome_msg = (
            "╔══════════════════════════════╗\n"
            f"   👑 <b>{BRAND_NAME} VIP BOT</b> 👑\n"
            "╚══════════════════════════════╝\n\n"
            f"✨ <b>Swagat Hai, {first_name}!</b> ✨\n"
            "⚡ <i>Ultra-Premium URL to HTML Extractor</i>\n\n"
            "💎 <b>Features:</b>\n"
            "  • 🔗 <b>URL to HTML</b> (10s Premium Process)\n"
            "  • 👥 <b>Total Users</b> Live Counter\n"
            "  • 📜 <b>All History</b> Activity Logs\n"
            "  • 📞 <b>Customer Service</b> Support\n\n"
            f"📢 <b>Official Channel:</b> {CHANNEL_LINK}\n\n"
            "👇 <b>Neeche diye gaye buttons ya direct URL bhejein!</b>"
        )
        send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": welcome_msg,
                "parse_mode": "HTML",
                "reply_markup": get_main_keyboard(),
            },
        )
        return

    # Button 1: URL to HTML
    if text == "🔗 URL to HTML":
        add_history(chat_id, "button_url_to_html", "Clicked URL to HTML")
        prompt_text = (
            "╔══════════════════════════════╗\n"
            "      🔗 <b>URL TO HTML MODE</b> 🔗\n"
            "╚══════════════════════════════╝\n\n"
            "🌐 <b>Kisi bhi website ka link bhejein</b> (<code>https://...</code>)\n"
            "⏳ <i>10-second premium processing ke baad HTML file milegi.</i>\n\n"
            f"📢 <b>Channel:</b> {CHANNEL_LINK}"
        )
        send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": prompt_text,
                "parse_mode": "HTML",
                "reply_markup": get_main_keyboard(),
            },
        )
        return

    # Button 2: Total Users
    if text == "👥 Total Users":
        total_u = get_total_users()
        add_history(chat_id, "total_users", f"Count={total_u}")
        users_msg = (
            "╔══════════════════════════════╗\n"
            "       👥 <b>TOTAL USERS STATS</b> 👥\n"
            "╚══════════════════════════════╝\n\n"
            f"👤 <b>Total Registered Users:</b> <code>{total_u}</code>\n"
            f"👑 <b>Bot Owner:</b> <b>{BRAND_NAME}</b>\n"
            f"📢 <b>Channel:</b> {CHANNEL_LINK}"
        )
        send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": users_msg,
                "parse_mode": "HTML",
                "reply_markup": get_main_keyboard(),
            },
        )
        return

    # Button 3: All History
    if text == "📜 All History":
        add_history(chat_id, "all_history", "Viewed history")
        rows = get_recent_history(15)
        if not rows:
            hist_msg = (
                "📜 <b>ALL HISTORY</b>\n\n"
                "Abhi koi history record nahi hai.\n"
                f"📢 <b>Channel:</b> {CHANNEL_LINK}"
            )
        else:
            lines = [
                "╔══════════════════════════════╗",
                "        📜 <b>ALL HISTORY (LAST 15)</b> 📜",
                "╚══════════════════════════════╝\n",
            ]
            for u_id, act_type, detail, ts in rows:
                safe_detail = (detail[:35] + "...") if len(detail) > 35 else detail
                lines.append(f"🕒 <code>{ts}</code>\n🔹 <code>{u_id}</code> | <b>{act_type}</b> → <code>{safe_detail}</code>\n")
            lines.append(f"📢 <b>Channel:</b> {CHANNEL_LINK}")
            hist_msg = "\n".join(lines)

        send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": hist_msg,
                "parse_mode": "HTML",
                "reply_markup": get_main_keyboard(),
            },
        )
        return

    # Button 4: Customer Service
    if text == "📞 Customer Service":
        add_history(chat_id, "customer_service", CHANNEL_LINK)
        cs_msg = (
            "╔══════════════════════════════╗\n"
            "     📞 <b>CUSTOMER SERVICE</b> 📞\n"
            "╚══════════════════════════════╝\n\n"
            f"👑 <b>{BRAND_NAME} Official Support</b>\n"
            "Kisi bhi help, query ya update ke liye channel join karein:\n\n"
            f"👉 {CHANNEL_LINK}"
        )
        send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": cs_msg,
                "parse_mode": "HTML",
                "reply_markup": get_main_keyboard(),
            },
        )
        return

    # URL Processing (10 Seconds Premium Look)
    if text.startswith("http://") or text.startswith("https://"):
        add_history(chat_id, "url_to_html", text)

        proc_0 = (
            "╔══════════════════════════════╗\n"
            "   ⚡ <b>PREMIUM PROCESSING (10s)</b> ⚡\n"
            "╚══════════════════════════════╝\n\n"
            f"🔗 <b>Target:</b> <code>{text[:60]}</code>\n"
            "📊 <b>Progress:</b> <code>[░░░░░░░░░░] 0%</code>\n"
            "🔄 <i>Initializing VIP engine...</i>"
        )
        init_res = send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": proc_0,
                "parse_mode": "HTML",
            },
        )
        status_msg_id = (
            init_res.get("result", {}).get("message_id")
            if isinstance(init_res, dict) and init_res.get("ok")
            else None
        )

        # Fetch HTML while running 10-second premium progress animation
        fetch_result = {"ok": False, "data": ""}

        def _worker():
            ok, content = fetch_url_to_html(text)
            fetch_result["ok"] = ok
            fetch_result["data"] = content

        worker_thread = threading.Thread(target=_worker, daemon=True)
        worker_thread.start()

        # 5 steps * 2 seconds = 10 seconds total processing time
        stages = [
            ("20%", "[██░░░░░░░░]", "🌐 Connecting to server & establishing secure tunnel..."),
            ("45%", "[████░░░░░░]", "📥 Downloading page source & assets..."),
            ("70%", "[███████░░░]", "🧹 Cleaning & decoding HTML structure..."),
            ("90%", "[█████████░]", "📦 Packaging clean HTML file..."),
            ("100%", "[██████████]", "✅ 10-second processing complete!"),
        ]

        for pct, bar, desc in stages:
            time.sleep(2)
            if status_msg_id:
                stage_text = (
                    "╔══════════════════════════════╗\n"
                    "   ⚡ <b>PREMIUM PROCESSING (10s)</b> ⚡\n"
                    "╚══════════════════════════════╝\n\n"
                    f"🔗 <b>Target:</b> <code>{text[:60]}</code>\n"
                    f"📊 <b>Progress:</b> <code>{bar} {pct}</code>\n"
                    f"✨ <i>{desc}</i>"
                )
                send_api_request(
                    "editMessageText",
                    {
                        "chat_id": chat_id,
                        "message_id": status_msg_id,
                        "text": stage_text,
                        "parse_mode": "HTML",
                    },
                )

        worker_thread.join(timeout=5)

        if status_msg_id:
            send_api_request(
                "deleteMessage",
                {"chat_id": chat_id, "message_id": status_msg_id},
            )

        if not fetch_result["ok"]:
            err_msg = (
                "╔══════════════════════════════╗\n"
                "        ❌ <b>EXTRACTION FAILED</b> ❌\n"
                "╚══════════════════════════════╝\n\n"
                f"⚠️ <b>Error:</b> <code>{fetch_result['data']}</code>\n"
                f"📢 <b>Channel:</b> {CHANNEL_LINK}"
            )
            send_api_request(
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": err_msg,
                    "parse_mode": "HTML",
                    "reply_markup": get_main_keyboard(),
                },
            )
            return

        html_bytes = fetch_result["data"].encode("utf-8")
        safe_host = re.sub(r"[^A-Za-z0-9_-]", "_", urllib.parse.urlparse(text).netloc or "website")
        out_filename = f"{safe_host}_extracted.html"
        size_kb = round(len(html_bytes) / 1024, 2)

        caption = (
            "╔══════════════════════════════╗\n"
            "      ✅ <b>HTML READY (VIP)</b> ✅\n"
            "╚══════════════════════════════╝\n\n"
            f"📁 <b>File:</b> <code>{out_filename}</code>\n"
            f"📦 <b>Size:</b> <code>{size_kb} KB</code>\n"
            f"👑 <b>By:</b> <b>{BRAND_NAME}</b>\n"
            f"📢 <b>Channel:</b> {CHANNEL_LINK}"
        )

        send_api_request(
            "sendDocument",
            {
                "chat_id": chat_id,
                "caption": caption,
                "parse_mode": "HTML",
                "reply_markup": json.dumps(get_main_keyboard()),
            },
            files={"document": (out_filename, html_bytes)},
        )
        return

    # Fallback text response
    if text:
        send_api_request(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": (
                    "⚠️ <b>Kripya neeche diye gaye 4 buttons mein se chunein ya valid URL (https://...) bhejein.</b>\n"
                    f"📢 <b>Channel:</b> {CHANNEL_LINK}"
                ),
                "parse_mode": "HTML",
                "reply_markup": get_main_keyboard(),
            },
        )

# ======================== POLLING LOOP ========================
def run_polling_loop():
    print(f"🤖 {BRAND_NAME} Bot Polling Started...")
    offset = 0
    while True:
        try:
            updates = send_api_request("getUpdates", {"offset": offset, "timeout": 25})
            if updates and updates.get("ok") and updates.get("result"):
                for item in updates["result"]:
                    offset = item["update_id"] + 1
                    if "message" in item:
                        handle_message(item["message"])
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"Polling loop error: {e}")
        time.sleep(1)

def main():
    init_db()
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    run_polling_loop()

if __name__ == "__main__":
    main()
