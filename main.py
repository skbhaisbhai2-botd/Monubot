import re
import os
import json
import sqlite3
import time
from datetime import datetime
import urllib.request
import urllib.parse

# 🛠️ CONFIGURATION
BOT_TOKEN = "9128093030:AAGI68B9uzrat70vQl6jl2r5Vyx4nqM8_4k"
ADMIN_ID = 64865898
API_URL = f"https://api.telegram.org/bot{BOT_TOKEN}/"

# --- DATABASE SETUP ---
def init_db():
    conn = sqlite3.connect("bot_database.db")
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users 
                 (user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, joined_date TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS usage 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, url TEXT, timestamp TEXT)''')
    conn.commit()
    conn.close()

init_db()

def add_user(user_id, username, first_name):
    try:
        conn = sqlite3.connect("bot_database.db")
        c = conn.cursor()
        c.execute("INSERT OR IGNORE INTO users (user_id, username, first_name, joined_date) VALUES (?, ?, ?, ?)",
                  (user_id, username, first_name, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
    except:
        pass

def log_usage(user_id, url):
    try:
        conn = sqlite3.connect("bot_database.db")
        c = conn.cursor()
        c.execute("INSERT INTO usage (user_id, url, timestamp) VALUES (?, ?, ?)",
                  (user_id, url, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()
        conn.close()
    except:
        pass

# --- TELEGRAM API REQUESTS (NO LIBRARIES) ---
def send_api_request(method, data=None, files=None):
    url = API_URL + method
    try:
        if files:
            boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
            body = []
            if data:
                for key, value in data.items():
                    body.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n')
            for key, (filename, file_bytes) in files.items():
                body.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n')
                if isinstance(file_bytes, str):
                    file_bytes = file_bytes.encode('utf-8')
                body = [b.encode('utf-8') if isinstance(b, str) else b for b in body]
                body.append(file_bytes)
                body.append(b'\r\n')
            body.append(f'--{boundary}--\r\n'.encode('utf-8'))
            
            payload = b''
            for part in body:
                payload += part if isinstance(part, bytes) else part.encode('utf-8')
                
            headers = {'Content-Type': f'multipart/form-data; boundary={boundary}'}
            req = urllib.request.Request(url, data=payload, headers=headers)
        else:
            payload = json.dumps(data).encode('utf-8') if data else None
            headers = {'Content-Type': 'application/json'} if data else {}
            req = urllib.request.Request(url, data=payload, headers=headers)
        
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode())
    except Exception as e:
        print(f"API Error ({method}): {e}")
        return None

# ==========================================
# 🛑 CORE ENGINE (BUILT-IN VERSION) 🛑
# ==========================================
def remove_obfuscation(html_text: str) -> str:
    try:
        decoded_html = re.sub(r'\\x([0-9A-Fa-f]{2})', lambda m: chr(int(m.group(1), 16)), html_text)
        decoded_html = re.sub(r'\\u([0-9A-Fa-f]{4})', lambda m: chr(int(m.group(1), 16)), decoded_html)
        decoded_html = re.sub(r'base64,([A-Za-z0-9+/=]+)', lambda m: 'base64,' + m.group(1), decoded_html)
        eval_match = re.search(r'eval\(["\'](.+?)["\']\)', decoded_html, re.DOTALL)
        if eval_match:
            decoded_html = eval_match.group(1)
        return decoded_html  
    except Exception as e:
        return f"❌ Failed to decode: {str(e)}"

def fetch_and_decode(url: str) -> str:
    try:
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            raw_html = response.read().decode('utf-8', errors='ignore')
            return remove_obfuscation(raw_html)
    except Exception as e:
        return f"❌ Fetch error: {str(e)}"
# ==========================================

def get_keyboard(is_admin=False):
    buttons = [[{"text": "🔗 𝗨𝗥𝗟 𝘁𝗼 𝗛𝗧𝗠𝗟"}, {"text": "📊 𝗦𝘁𝗮𝘁𝘀"}]]
    if is_admin:
        buttons.append([{"text": "👥 𝗔𝗱𝗺𝗶𝗻 𝗣𝗮𝗻𝗲𝗹"}, {"text": "📢 𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁"}])
    return {"keyboard": buttons, "resize_keyboard": True}

def get_file_size_kb(filepath):
    if os.path.exists(filepath):
        return round(os.path.getsize(filepath) / 1024, 1)
    return 0

admin_states = {}

def handle_message(msg):
    chat_id = msg['chat']['id']
    text = msg.get('text', '').strip()
    user = msg.get('from', {})
    username = user.get('username', '')
    first_name = user.get('first_name', 'User')
    is_admin = (chat_id == ADMIN_ID)

    add_user(chat_id, username, first_name)

    if text == "/start":
        welcome = (
            "╔════════════════════╗\n"
            "   🌐 𝗨𝗥𝗟 𝗧𝗢 𝗛𝗧𝗠𝗟 𝗕𝗢𝗧\n"
            "╚════════════════════╝\n\n"
            "✨ 𝗙𝗘𝗔𝗧𝗨𝗥𝗘𝗦:\n"
            "• 🌍 𝗙𝗮𝘀𝘁 𝗨𝗥𝗟 𝗙𝗲𝘁𝗰𝗵\n"
            "• 📄 𝗖𝗹𝗲𝗮𝗻 𝗛𝗧𝗠𝗟 𝗘𝘅𝗽𝗼𝗿𝘁\n"
            "• ⚡ 𝗜𝗻𝘀𝘁𝗮𝗻𝘁 𝗣𝗿𝗼𝗰𝗲𝘀𝘀𝗶𝗻𝗴\n"
            "• 🔒 𝗦𝗲𝗰𝘂𝗿𝗲 𝗘𝘅𝘁𝗿𝗮𝗰𝘁𝗶𝗼𝗻\n\n"
            "📌 𝗦𝗘𝗡𝗗 𝗔 𝗪𝗘𝗕𝗦𝗜𝗧𝗘 𝗨𝗥𝗟 𝗧𝗢 𝗦𝗧𝗔𝗥𝗧!\n\n"
            "🔗 𝗘𝘅𝗮𝗺𝗽𝗹𝗲:\n"
            "https://example.com"
        )
        send_api_request("sendMessage", {"chat_id": chat_id, "text": welcome, "parse_mode": "HTML", "reply_markup": get_keyboard(is_admin)})
        return

    if text == "🔗 𝗨𝗥𝗟 𝘁𝗼 𝗛𝗧𝗠𝗟":
        send_api_request("sendMessage", {"chat_id": chat_id, "text": "🌐 <b>𝗦𝗲𝗻𝗱 𝗮 𝘄𝗲𝗯𝘀𝗶𝘁𝗲 𝗹𝗶𝗻𝗸 𝘀𝘁𝗮𝗿𝘁𝗶𝗻𝗴 𝘄𝗶𝘁𝗵 𝗵𝘁𝘁𝗽:// 𝗼𝗿 𝗵𝘁𝘁𝗽𝘀://</b>", "parse_mode": "HTML"})
        return

    if text == "📊 𝗦𝘁𝗮𝘁𝘀":
        conn = sqlite3.connect("bot_database.db")
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users")
        u_count = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM usage")
        m_count = c.fetchone()[0]
        conn.close()
        send_api_request("sendMessage", {"chat_id": chat_id, "text": f"📊 <b>𝗕𝗼𝘁 𝗦𝘁𝗮𝘁𝗶𝘀𝘁𝗶𝗰𝘀:</b>\n\n👥 𝗨𝘀𝗲𝗿𝘀: {u_count}\n⚡ 𝗧𝗼𝘁𝗮𝗹 𝗨𝘀𝗮𝗴𝗲: {m_count}", "parse_mode": "HTML"})
        return

    if text == "👥 𝗔𝗱𝗺𝗶𝗻 𝗣𝗮𝗻𝗲𝗹" and is_admin:
        send_api_request("sendMessage", {"chat_id": chat_id, "text": "👥 <b>𝗔𝗱𝗺𝗶𝗻 𝗣𝗮𝗻𝗲𝗹 𝗔𝗰𝘁𝗶𝘃𝗲</b>", "parse_mode": "HTML"})
        return

    if text == "📢 𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁" and is_admin:
        admin_states[chat_id] = "BROADCAST"
        send_api_request("sendMessage", {"chat_id": chat_id, "text": "📢 <b>𝗦𝗲𝗻𝗱 𝘁𝗵𝗲 𝗺𝗲𝘀𝘀𝗮𝗴𝗲 𝘁𝗲𝘅𝘁 𝘁𝗼 𝗯𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁.</b>", "parse_mode": "HTML"})
        return

    if admin_states.get(chat_id) == "BROADCAST" and is_admin:
        admin_states.pop(chat_id, None)
        conn = sqlite3.connect("bot_database.db")
        c = conn.cursor()
        c.execute("SELECT user_id FROM users")
        users = c.fetchall()
        conn.close()
        for (u_id,) in users:
            send_api_request("sendMessage", {"chat_id": u_id, "text": text})
        send_api_request("sendMessage", {"chat_id": chat_id, "text": "✅ <b>𝗕𝗿𝗼𝗮𝗱𝗰𝗮𝘀𝘁 𝗖𝗼𝗺𝗽𝗹𝗲𝘁𝗲!</b>", "parse_mode": "HTML"})
        return

    # URL Processor 
    if text.startswith("http://") or text.startswith("https://"):
        log_usage(chat_id, text)
        
        # Initial 0% message
        status_msg = send_api_request("sendMessage", {
            "chat_id": chat_id, 
            "text": "⏳ 𝗜𝗻𝗶𝘁𝗶𝗮𝗹𝗶𝘇𝗶𝗻𝗴... [𝟬%]\n[░░░░░░░░░░]", 
            "parse_mode": "HTML"
        })
        status_id = status_msg['result']['message_id'] if status_msg else None

        # Simulated Progress Bar sequence
        progress_steps = [
            "🔍 𝗙𝗲𝘁𝗰𝗵𝗶𝗻𝗴 𝗨𝗥𝗟... [𝟯𝟬%]\n[███░░░░░░░]",
            "⚙️ 𝗣𝗿𝗼𝗰𝗲𝘀𝘀𝗶𝗻𝗴 𝗛𝗧𝗠𝗟... [𝟲𝟬%]\n[██████░░░░]"
        ]
        
        for step in progress_steps:
            if status_id:
                send_api_request("editMessageText", {
                    "chat_id": chat_id,
                    "message_id": status_id,
                    "text": step,
                    "parse_mode": "HTML"
                })
                time.sleep(0.5)

        # Fetch Action
        html_data = fetch_and_decode(text)
        
        # Updating Progress after Fetch
        post_progress_steps = [
            "🛡️ 𝗕𝘆𝗽𝗮𝘀𝘀𝗶𝗻𝗴 𝗢𝗯𝗳𝘂𝘀𝗰𝗮𝘁𝗶𝗼𝗻... [𝟴𝟱%]\n[████████░░]",
            "✅ 𝗙𝗶𝗻𝗮𝗹𝗶𝘇𝗶𝗻𝗴... [𝟭𝟬𝟬%]\n[██████████]"
        ]
        
        for step in post_progress_steps:
            if status_id:
                send_api_request("editMessageText", {
                    "chat_id": chat_id,
                    "message_id": status_id,
                    "text": step,
                    "parse_mode": "HTML"
                })
                time.sleep(0.5)
        
        # Handle Error
        if html_data.startswith("❌"):
            if status_id: 
                send_api_request("deleteMessage", {"chat_id": chat_id, "message_id": status_id})
            
            error_text = (
                "❌ 𝗘𝗥𝗥𝗢𝗥 𝗘𝗫𝗧𝗥𝗔𝗖𝗧𝗜𝗡𝗚 𝗛𝗧𝗠𝗟!\n\n"
                f"⚠️ <b>𝗗𝗲𝘁𝗮𝗶𝗹𝘀:</b>\n<code>{html_data.replace('❌ ', '')}</code>\n\n"
                "🔄 𝗣𝗹𝗲𝗮𝘀𝗲 𝘁𝗿𝘆 𝗮𝗴𝗮𝗶𝗻 𝘄𝗶𝘁𝗵 𝗮 𝘃𝗮𝗹𝗶𝗱 𝗨𝗥𝗟."
            )
            send_api_request("sendMessage", {"chat_id": chat_id, "text": error_text, "parse_mode": "HTML"})
            return

        # Save File
        file_name = f"pramodpapa.html"
        with open(file_name, "w", encoding="utf-8") as f:
            f.write(html_data)

        # Get File Size
        file_size = get_file_size_kb(file_name)

        # Upload File with Premium Caption
        with open(file_name, "rb") as f:
            success_caption = (
                "✅ 𝗛𝗧𝗠𝗟 𝗘𝗫𝗧𝗥𝗔𝗖𝗧𝗜𝗢𝗡 𝗖𝗢𝗠𝗣𝗟𝗘𝗧𝗘!\n\n"
                "📁 𝗙𝗶𝗹𝗲 𝗡𝗮𝗺𝗲:\n"
                f"<code>{file_name}</code>\n\n"
                "📦 𝗙𝗶𝗹𝗲 𝗦𝗶𝘇𝗲:\n"
                f"<code>{file_size} KB</code>\n\n"
                "⚡ 𝗘𝘅𝘁𝗿𝗮𝗰𝘁𝗲𝗱 𝗙𝗲𝗮𝘁𝘂𝗿𝗲𝘀:\n\n"
                "  • 🌍 𝗟𝗶𝘃𝗲 𝗨𝗥𝗟 𝗙𝗲𝘁𝗰𝗵\n"
                "  • 📄 𝗖𝗹𝗲𝗮𝗻 𝗛𝗧𝗠𝗟 𝗘𝘅𝗽𝗼𝗿𝘁\n"
                "  • ⚡ 𝗙𝗮𝘀𝘁 𝗣𝗿𝗼𝗰𝗲𝘀𝘀𝗶𝗻𝗴\n"
                "  • 🔒 𝗦𝗲𝗰𝘂𝗿𝗲 𝗘𝘅𝘁𝗿𝗮𝗰𝘁𝗶𝗼𝗻\n"
                "  • 🛡️ 𝗔𝗻𝘁𝗶 𝗗𝗲𝗰𝗼𝗱𝗲 𝗦𝘆𝘀𝘁𝗲𝗺\n\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "✅ 𝗬𝗼𝘂𝗿 𝗛𝗧𝗠𝗟 𝗳𝗶𝗹𝗲 𝗶𝘀 𝗿𝗲𝗮𝗱𝘆!\n"
                "━━━━━━━━━━━━━━━━━━"
            )
            send_api_request("sendDocument", {"chat_id": chat_id, "caption": success_caption, "parse_mode": "HTML"}, {"document": (file_name, f.read())})

        # Cleanup
        if status_id: 
            send_api_request("deleteMessage", {"chat_id": chat_id, "message_id": status_id})
        if os.path.exists(file_name): 
            os.remove(file_name)
    else:
        if text: 
            send_api_request("sendMessage", {"chat_id": chat_id, "text": "❌ <b>𝗜𝗻𝘃𝗮𝗹𝗶𝗱 𝗖𝗼𝗺𝗺𝗮𝗻𝗱 𝗼𝗿 𝗨𝗥𝗟.</b>", "parse_mode": "HTML"})

# --- POLLING LOOP ---
def main():
    print("🤖 Pure Python Bot is RUNNING! (Stylish Terminal Theme Added)")
    offset = 0
    while True:
        try:
            updates = send_api_request("getUpdates", {"offset": offset, "timeout": 20})
            if updates and updates.get("ok") and updates.get("result"):
                for update in updates["result"]:
                    offset = update["update_id"] + 1
                    if "message" in update:
                        handle_message(update["message"])
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"Loop Error: {e}")
        time.sleep(1)

if __name__ == "__main__":
    main()
