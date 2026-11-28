import os
import io
import json
import asyncio
import logging
import threading
import random
import string
import re
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.backends import default_backend
from telegram import Update, InputFile, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ======================== CONFIG ========================
# NEVER hard-code the token. Use environment variable.
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9171066496:AAGuz9EX2_6zdrMhPZSjh8zOn2BKDYdxERM")

# Customer service channel – replace with your real link
CUSTOMER_SERVICE_LINK = "https://t.me/YourChannelHere"

# Simple persistence files (Render ephemeral disk – resets on restart)
USERS_FILE = "bot_users.json"
HISTORY_FILE = "bot_history.json"
MAX_HISTORY = 100

# ======================== LOGGING ========================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ======================== STATE / STORAGE ========================
user_modes = {}          # user_id -> "encrypt" | "decrypt" | "crack"
known_users = set()
action_history = []

def load_data():
    global known_users, action_history
    try:
        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, "r") as f:
                known_users = set(json.load(f))
    except Exception:
        known_users = set()
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, "r") as f:
                action_history = json.load(f)
    except Exception:
        action_history = []

def save_users():
    try:
        with open(USERS_FILE, "w") as f:
            json.dump(list(known_users), f)
    except Exception as e:
        logger.warning(f"Could not save users: {e}")

def add_history(user_id: int, action: str):
    entry = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": user_id,
        "action": action
    }
    action_history.append(entry)
    if len(action_history) > MAX_HISTORY:
        action_history[:] = action_history[-MAX_HISTORY:]
    try:
        with open(HISTORY_FILE, "w") as f:
            json.dump(action_history, f, indent=2)
    except Exception:
        pass

# ======================== RENDER HEALTH ========================
class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is alive and running!")
    def log_message(self, format, *args):
        pass

def run_health_server():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthCheckHandler)
    server.serve_forever()

# ======================== EMOJI CIPHER ========================
EMOJI_MAP = {
    '0': '🍎', '1': '🍌', '2': '🍒', '3': '🍇',
    '4': '🍉', '5': '🍊', '6': '🍋', '7': '🍍',
    '8': '🍑', '9': '🥝', 'a': '🥥', 'b': '🍅',
    'c': '🍆', 'd': '🥑', 'e': '🥦', 'f': '🥕'
}
REVERSE_EMOJI = {v: k for k, v in EMOJI_MAP.items()}

def data_to_emojis(data: bytes) -> str:
    return ''.join(EMOJI_MAP[c] for c in data.hex())

def emojis_to_data(emoji_str: str) -> bytes:
    hex_str = ''.join(REVERSE_EMOJI.get(c, '') for c in emoji_str if c in REVERSE_EMOJI)
    if len(hex_str) % 2 != 0:
        raise ValueError("Invalid emoji payload length")
    return bytes.fromhex(hex_str)

# ======================== CRYPTO ========================
def derive_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100000,
        backend=default_backend()
    )
    return kdf.derive(password.encode("utf-8"))

def encrypt_data(plaintext: bytes, password: str) -> bytes:
    salt = os.urandom(16)
    key = derive_key(password, salt)
    nonce = os.urandom(12)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext, None)
    return salt + nonce + ciphertext

def decrypt_data(encrypted: bytes, password: str) -> bytes:
    if len(encrypted) < 28:
        raise ValueError("Data too short")
    salt = encrypted[:16]
    nonce = encrypted[16:28]
    ciphertext = encrypted[28:]
    key = derive_key(password, salt)
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ciphertext, None)

def generate_secure_password(length: int = 8) -> str:
    chars = string.ascii_letters + string.digits + "@#$%"
    return "".join(random.choice(chars) for _ in range(length))

# ======================== HTML WRAPPER (ENCRYPT) ========================
def create_encrypted_html(emoji_payload: str) -> str:
    dummy_padding = ''.join(random.choice(list(EMOJI_MAP.values())) for _ in range(8000))
    html_template = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>VIP Secured Protected Page</title>
    <style>
        body {{
            background: #050505; color: #00ffcc;
            font-family: 'Courier New', Courier, monospace;
            display: flex; justify-content: center; align-items: center;
            height: 100vh; margin: 0; overflow: hidden;
        }}
        .auth-container {{
            background: #111118; padding: 40px 30px; border-radius: 20px;
            box-shadow: 0 0 40px rgba(0, 255, 204, 0.3);
            text-align: center; width: 360px; border: 2px solid #00ffcc;
        }}
        h2 {{ margin-bottom: 10px; color: #00ffcc; font-size: 24px; text-shadow: 0 0 10px rgba(0,255,204,0.5); }}
        p {{ color: #a0aec0; font-size: 14px; margin-bottom: 20px; }}
        input {{
            width: 100%; padding: 12px 15px; margin-bottom: 15px;
            border: 1px solid #00ffcc; background: #000; color: #00ffcc;
            border-radius: 8px; box-sizing: border-box; font-size: 16px;
            outline: none; text-align: center; letter-spacing: 2px;
        }}
        button {{
            background: #00ffcc; color: #000; border: none; padding: 12px 20px;
            border-radius: 8px; cursor: pointer; width: 100%; font-size: 16px;
            font-weight: bold; transition: 0.3s;
        }}
        button:hover {{ background: #00b38f; box-shadow: 0 0 15px #00ffcc; }}
        #error {{ color: #ff3333; margin-top: 12px; font-size: 13px; font-weight: bold; }}
    </style>
</head>
<body oncontextmenu="return false;" onselectstart="return false;" ondragstart="return false;">
    <div class="auth-container">
        <h2>🔒 VIP SECURED VAULT</h2>
        <p>Enter Decryption Password:</p>
        <input type="password" id="passwordInput" placeholder="********" autofocus>
        <button onclick="unlockContent()">UNLOCK FILE</button>
        <div id="error"></div>
    </div>
    <div id="encryptedPayload" style="display:none;">{emoji_payload}</div>
    <div style="display:none; opacity:0; font-size:1px;">{dummy_padding}</div>
    <script>
        const emojiMap = {{
            '🍎': '0', '🍌': '1', '🍒': '2', '🍇': '3',
            '🍉': '4', '🍊': '5', '🍋': '6', '🍍': '7',
            '🍑': '8', '🥝': '9', '🥥': 'a', '🍅': 'b',
            '🍆': 'c', '🥑': 'd', '🥦': 'e', '🥕': 'f'
        }};
        function emojisToHex(emojiStr) {{
            let hex = '';
            for (const char of emojiStr) {{
                if (emojiMap[char] !== undefined) hex += emojiMap[char];
            }}
            return hex;
        }}
        function hexToBytes(hex) {{
            let bytes = new Uint8Array(hex.length / 2);
            for (let i = 0; i < hex.length; i += 2) {{
                bytes[i / 2] = parseInt(hex.substr(i, 2), 16);
            }}
            return bytes;
        }}
        document.addEventListener('keydown', function(e) {{
            if (e.key === 'F12' || (e.ctrlKey && e.shiftKey && (e.key === 'I' || e.key === 'C' || e.key === 'J')) || (e.ctrlKey && e.key === 'u')) {{
                e.preventDefault(); return false;
            }}
        }});
        async function unlockContent() {{
            const password = document.getElementById('passwordInput').value.trim();
            const errorDiv = document.getElementById('error');
            if (!password) {{ errorDiv.innerText = "⚠️ Please enter the password!"; return; }}
            try {{
                errorDiv.innerText = "⏳ Decrypting Vault...";
                const emojiPayload = document.getElementById('encryptedPayload').innerText.trim();
                const hexStr = emojisToHex(emojiPayload);
                const rawData = hexToBytes(hexStr);
                const salt = rawData.slice(0, 16);
                const iv = rawData.slice(16, 28);
                const ciphertext = rawData.slice(28);
                const enc = new TextEncoder();
                const keyMaterial = await window.crypto.subtle.importKey("raw", enc.encode(password), {{ name: "PBKDF2" }}, false, ["deriveKey"]);
                const key = await window.crypto.subtle.deriveKey(
                    {{ name: "PBKDF2", salt: salt, iterations: 100000, hash: "SHA-256" }},
                    keyMaterial, {{ name: "AES-GCM", length: 256 }}, false, ["decrypt"]
                );
                const decrypted = await window.crypto.subtle.decrypt({{ name: "AES-GCM", iv: iv }}, key, ciphertext);
                const decoder = new TextDecoder();
                const htmlContent = decoder.decode(decrypted);
                document.open(); document.write(htmlContent); document.close();
            }} catch (err) {{
                errorDiv.innerText = "❌ Incorrect Password!";
            }}
        }}
        document.getElementById('passwordInput').addEventListener('keypress', function(e) {{
            if (e.key === 'Enter') unlockContent();
        }});
    </script>
</body>
</html>"""
    return html_template

# ======================== CRACK HELPERS ========================
def extract_passwords(html: str) -> list:
    """Find common hardcoded passwords in JS"""
    patterns = [
        r'''(?:password|pass|pwd|key|secret|unlock|code)\s*[:=]\s*["']([^"']{4,40})["']''',
        r'''["']([A-Za-z0-9@#$%&*_\-]{6,20})["']\s*[;,]?\s*(?:\/\/.*password|\/\*.*pass)''',
        r'''if\s*\(\s*(?:password|pass|pwd)\s*===?\s*["']([^"']+)["']''',
        r'''\.value\s*===?\s*["']([^"']+)["']''',
    ]
    found = set()
    for pat in patterns:
        for m in re.finditer(pat, html, re.IGNORECASE):
            found.add(m.group(1))
    return list(found)

def strip_protections_and_firebase(html: str, new_password: str = "ADITYA") -> str:
    """Remove many common client-side locks + Firebase auth checks and inject a simple unlock"""
    # Remove common protection event handlers
    html = re.sub(r'oncontextmenu\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'onselectstart\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'ondragstart\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'onkeydown\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'onkeypress\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)

    # Comment out / neutralize DevTools detection & console clear loops
    html = re.sub(r'(debugger;?\s*)+', '/* debugger removed */', html, flags=re.I)
    html = re.sub(r'console\.(clear|log|warn|error)\s*\([^)]*\)\s*;?', '/* console blocked */', html, flags=re.I)

    # Very basic Firebase auth removal (common patterns)
    html = re.sub(r'firebase\.auth\(\)[^;]*;?', '/* firebase.auth removed */', html, flags=re.I)
    html = re.sub(r'onAuthStateChanged\s*\([^)]*\)', '/* onAuthStateChanged removed */', html, flags=re.I)

    # If it still has a password input, force a known password
    simple_unlock = f'''
<script>
// Auto-unlock injected by crack
window.addEventListener('DOMContentLoaded', function() {{
    var inputs = document.querySelectorAll('input[type="password"], input[id*="pass"], input[id*="key"]');
    inputs.forEach(function(inp) {{
        inp.value = "{new_password}";
        inp.dispatchEvent(new Event('input', {{bubbles:true}}));
    }});
    var btns = document.querySelectorAll('button, input[type="submit"]');
    btns.forEach(function(b) {{
        if (b.innerText.toLowerCase().includes('unlock') || b.innerText.toLowerCase().includes('open') || b.innerText.toLowerCase().includes('decrypt')) {{
            setTimeout(function(){{ b.click(); }}, 300);
        }}
    }});
}});
</script>
'''
    if "</body>" in html.lower():
        html = re.sub(r'</body>', simple_unlock + '</body>', html, count=1, flags=re.I)
    else:
        html += simple_unlock
    return html

# ======================== KEYBOARD ========================
def get_main_keyboard():
    keyboard = [
        [KeyboardButton("🔐 Encrypt File"), KeyboardButton("🔓 Decrypt File")],
        [KeyboardButton("⚡ Crack File"), KeyboardButton("📞 Customer Service")],
        [KeyboardButton("👥 Total Users"), KeyboardButton("📜 All History")],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

# ======================== HANDLERS ========================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    known_users.add(user.id)
    save_users()
    add_history(user.id, "start")

    text = (
        "╔══════════════════════════════╗\n"
        "   🌟 <b>VIP ENCRYPTOR + CRACKER</b> 🌟\n"
        "╚══════════════════════════════╝\n\n"
        "⚡ <b>Options:</b>\n"
        "1️⃣ 🔐 <b>Encrypt File</b> – HTML ko emoji + AES se lock karo\n"
        "2️⃣ 🔓 <b>Decrypt File</b> – Locked file + password se original wapas\n"
        "3️⃣ ⚡ <b>Crack File</b> – Password nikalna / Firebase hataana / protections soft karna\n"
        "4️⃣ 📞 <b>Customer Service</b>\n"
        "5️⃣ 👥 <b>Total Users</b>\n"
        "6️⃣ 📜 <b>All History</b>\n\n"
        "Pehle option select karo, phir file bhejo."
    )
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=get_main_keyboard())

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = (update.message.text or "").strip()
    known_users.add(user.id)
    save_users()

    if text == "🔐 Encrypt File":
        user_modes[user.id] = "encrypt"
        add_history(user.id, "mode:encrypt")
        await update.message.reply_text(
            "✅ <b>Encrypt mode ON</b>\nAb koi bhi HTML file bhejo. Bot turant lock kar dega.",
            parse_mode="HTML", reply_markup=get_main_keyboard()
        )
    elif text == "🔓 Decrypt File":
        user_modes[user.id] = "decrypt"
        add_history(user.id, "mode:decrypt")
        await update.message.reply_text(
            "✅ <b>Decrypt mode ON</b>\n"
            "Locked <code>_emoji_secured.html</code> file bhejo.\n"
            "Password caption mein likh do (ya alag message se bhej sakte ho).",
            parse_mode="HTML", reply_markup=get_main_keyboard()
        )
    elif text == "⚡ Crack File":
        user_modes[user.id] = "crack"
        add_history(user.id, "mode:crack")
        await update.message.reply_text(
            "✅ <b>Crack mode ON</b>\n"
            "Koi bhi protected HTML bhejo.\n"
            "Bot password nikalne ki koshish karega, Firebase/auth soft karega aur known password laga dega.",
            parse_mode="HTML", reply_markup=get_main_keyboard()
        )
    elif text == "📞 Customer Service":
        add_history(user.id, "customer_service")
        await update.message.reply_text(
            f"📞 <b>Customer Service</b>\n\nChannel: {CUSTOMER_SERVICE_LINK}\n\n"
            "Koi problem ho to yahan message karo.",
            parse_mode="HTML", reply_markup=get_main_keyboard()
        )
    elif text == "👥 Total Users":
        add_history(user.id, "total_users")
        await update.message.reply_text(
            f"👥 <b>Total Unique Users:</b> <code>{len(known_users)}</code>",
            parse_mode="HTML", reply_markup=get_main_keyboard()
        )
    elif text == "📜 All History":
        add_history(user.id, "view_history")
        if not action_history:
            await update.message.reply_text("Abhi koi history nahi hai.", reply_markup=get_main_keyboard())
            return
        lines = ["📜 <b>Recent History (last 20):</b>\n"]
        for entry in action_history[-20:][::-1]:
            lines.append(f"<code>{entry['time']}</code> | {entry['user_id']} → {entry['action']}")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=get_main_keyboard())
    else:
        # If user just typed password while in decrypt mode
        if user_modes.get(user.id) == "decrypt" and context.user_data.get("pending_decrypt"):
            # Will be handled after document
            pass
        else:
            await update.message.reply_text(
                "Upar se koi option choose karo 👆",
                reply_markup=get_main_keyboard()
            )

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not update.message.document:
        await update.message.reply_text("❌ Valid file bhejo.")
        return

    known_users.add(user.id)
    save_users()
    mode = user_modes.get(user.id, "encrypt")  # default encrypt

    file = await update.message.document.get_file()
    file_bytes = await file.download_as_bytearray()
    original_name = update.message.document.file_name or "file.html"
    caption = (update.message.caption or "").strip()

    try:
        if mode == "encrypt":
            password = generate_secure_password()
            encrypted_bytes = encrypt_data(bytes(file_bytes), password)
            emoji_payload = data_to_emojis(encrypted_bytes)
            html_wrapper = create_encrypted_html(emoji_payload)
            enc_name = original_name.rsplit(".", 1)[0] + "_emoji_secured.html"
            size_kb = len(html_wrapper.encode("utf-8")) / 1024

            await update.message.reply_document(
                document=InputFile(io.BytesIO(html_wrapper.encode("utf-8")), filename=enc_name),
                caption=(
                    f"✅ <b>Encryption Successful!</b>\n\n"
                    f"📁 <code>{enc_name}</code>\n"
                    f"📦 {size_kb:.1f} KB\n\n"
                    f"🔑 <b>Password:</b> <code>{password}</code>\n\n"
                    f"🛡️ Protected with:\n"
                    f"• AES-256-GCM + PBKDF2\n"
                    f"• 🍎 Emoji Cipher\n"
                    f"• Right-click / Keyboard / DevTools blocks\n\n"
                    f"<b>Made by ADITYA RAJPUT</b>"
                ),
                parse_mode="HTML"
            )
            add_history(user.id, f"encrypt:{original_name}")

        elif mode == "decrypt":
            # Password from caption or previous message
            password = caption
            if not password:
                await update.message.reply_text(
                    "❌ Password nahi mila.\nFile ke saath caption mein password likh ke bhejo.\n"
                    "Example: caption = <code>yourpassword</code>",
                    parse_mode="HTML"
                )
                return

            html_text = file_bytes.decode("utf-8", errors="ignore")
            # Extract emoji payload
            match = re.search(r'id=["\']encryptedPayload["\'][^>]*>(.*?)</div>', html_text, re.DOTALL | re.I)
            if not match:
                # Try alternative
                match = re.search(r'encryptedPayload.*?>([🍎🍌🍒🍇🍉🍊🍋🍍🍑🥝🥥🍅🍆🥑🥦🥕]+)', html_text, re.DOTALL)
            if not match:
                await update.message.reply_text("❌ Ye file is bot ke format ki nahi lagti (emoji payload nahi mila).")
                return

            emoji_payload = match.group(1).strip()
            encrypted_bytes = emojis_to_data(emoji_payload)
            original = decrypt_data(encrypted_bytes, password)

            out_name = original_name.replace("_emoji_secured", "").replace(".html", "") + "_decrypted.html"
            await update.message.reply_document(
                document=InputFile(io.BytesIO(original), filename=out_name),
                caption=f"✅ <b>Decrypted successfully!</b>\n📁 <code>{out_name}</code>",
                parse_mode="HTML"
            )
            add_history(user.id, f"decrypt:{original_name}")

        elif mode == "crack":
            html_text = file_bytes.decode("utf-8", errors="ignore")
            found_passwords = extract_passwords(html_text)
            new_pass = "ADITYA" if random.random() > 0.3 else generate_secure_password(6)

            cracked = strip_protections_and_firebase(html_text, new_pass)

            # Also try to recover original if it is our emoji format + password found
            recovered = None
            if found_passwords:
                try:
                    match = re.search(r'id=["\']encryptedPayload["\'][^>]*>(.*?)</div>', html_text, re.DOTALL | re.I)
                    if match:
                        emoji_payload = match.group(1).strip()
                        encrypted_bytes = emojis_to_data(emoji_payload)
                        for pw in found_passwords:
                            try:
                                recovered = decrypt_data(encrypted_bytes, pw)
                                new_pass = pw
                                break
                            except Exception:
                                continue
                except Exception:
                    pass

            out_name = original_name.rsplit(".", 1)[0] + "_cracked.html"
            caption_lines = [
                f"⚡ <b>Crack Result</b>\n",
                f"📁 <code>{out_name}</code>\n",
            ]
            if found_passwords:
                caption_lines.append(f"🔑 Possible passwords found:\n<code>{', '.join(found_passwords[:5])}</code>\n")
            caption_lines.append(f"🔓 Forced / injected password: <code>{new_pass}</code>\n")
            caption_lines.append("• Common right-click / keyboard / DevTools / console blocks soft kiye\n")
            caption_lines.append("• Firebase auth patterns soft kiye\n")
            if recovered:
                caption_lines.append("\n✅ Original content bhi recover ho gaya (password se)!")
                await update.message.reply_document(
                    document=InputFile(io.BytesIO(recovered), filename=out_name.replace("_cracked", "_recovered")),
                    caption="\n".join(caption_lines),
                    parse_mode="HTML"
                )
            else:
                await update.message.reply_document(
                    document=InputFile(io.BytesIO(cracked.encode("utf-8")), filename=out_name),
                    caption="\n".join(caption_lines),
                    parse_mode="HTML"
                )
            add_history(user.id, f"crack:{original_name}")

        else:
            await update.message.reply_text("Pehle mode select karo (Encrypt / Decrypt / Crack).")

    except Exception as e:
        logger.exception("Error processing file")
        await update.message.reply_text(f"❌ Error: <code>{str(e)}</code>", parse_mode="HTML")

# ======================== MAIN ========================
async def run_bot():
    load_data()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & \~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(filters.Document.ALL & \~filters.COMMAND, handle_document))

    print("🚀 ADITYA RAJPUT VIP Encryptor + Cracker Bot Started...")
    async with app:
        await app.initialize()
        await app.start()
        await app.updater.start_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
        try:
            while True:
                await asyncio.sleep(3600)
        finally:
            await app.updater.stop()
            await app.stop()
            await app.shutdown()

def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_NEW_TOKEN_HERE":
        print("❌ ERROR: BOT_TOKEN environment variable set karo!")
        return
    threading.Thread(target=run_health_server, daemon=True).start()
    asyncio.run(run_bot())

if __name__ == "__main__":
    main()
