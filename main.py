import os
import io
import re
import json
import asyncio
import hashlib
import logging
import threading
import random
import string
from datetime import datetime, timedelta
from flask import Flask
from PIL import Image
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
BOT_TOKEN = "9171066496:AAGuz9EX2_6zdrMhPZSjh8zOn2BKDYdxERM"
CUSTOMER_SERVICE_LINK = "https://t.me/+UemRGWr-B2wzMmFl"
COPY_MESSAGE_TEXT = "PLEASE ADITYA BHAI PAYMENT KAR DIYA CHEK KARO"
QR_IMAGE_PATH = "qr_scanner.png"

# Apni Telegram numeric User ID yahan daalein (admin approval ke liye)
# Example: ADMIN_IDS = {123456789}
ADMIN_IDS = set()

USERS_FILE = "bot_users.json"
PREMIUM_FILE = "bot_premium.json"
HISTORY_FILE = "bot_history.json"
USED_HASHES_FILE = "used_screenshots.json"
USED_UTRS_FILE = "used_utrs.json"
MAX_HISTORY = 100

# ======================== LOGGING ========================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ======================== STATE ========================
user_modes = {}          # {user_id: "encrypt" | "decrypt" | "crack"}
awaiting_payment = {}    # {user_id: {"plan": "7d" | "lifetime", "amount": int}}
awaiting_utr = {}        # {user_id: {"plan": str, "amount": int, "img_bytes": bytes, "img_hash": str}}
known_users = set()
premium_users = {}       # {str(user_id): {"plan": str, "expires_at": str | None}}
action_history = []
used_image_hashes = set()
used_utrs = set()

def load_json_safe(path, default):
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return default

def save_json_safe(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        logger.warning(f"Could not save {path}: {e}")

def load_data():
    global known_users, premium_users, action_history, used_image_hashes, used_utrs
    known_users = set(load_json_safe(USERS_FILE, []))
    premium_users = load_json_safe(PREMIUM_FILE, {})
    action_history = load_json_safe(HISTORY_FILE, [])
    used_image_hashes = set(load_json_safe(USED_HASHES_FILE, []))
    used_utrs = set(load_json_safe(USED_UTRS_FILE, []))

def save_users():
    save_json_safe(USERS_FILE, list(known_users))

def save_premium():
    save_json_safe(PREMIUM_FILE, premium_users)

def save_used_hashes():
    save_json_safe(USED_HASHES_FILE, list(used_image_hashes))

def save_used_utrs():
    save_json_safe(USED_UTRS_FILE, list(used_utrs))

def add_history(user_id: int, action: str):
    action_history.append({
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": user_id,
        "action": action
    })
    if len(action_history) > MAX_HISTORY:
        action_history[:] = action_history[-MAX_HISTORY:]
    save_json_safe(HISTORY_FILE, action_history)

def is_premium_active(user_id: int) -> tuple[bool, str]:
    if user_id in ADMIN_IDS:
        return True, "ADMIN LIFETIME"
    uid = str(user_id)
    info = premium_users.get(uid)
    if not info:
        return False, "NONE"
    if info.get("plan") == "lifetime" or not info.get("expires_at"):
        return True, "PERMANENT LIFETIME"
    try:
        exp = datetime.fromisoformat(info["expires_at"])
        if datetime.now() < exp:
            rem_days = max(1, (exp - datetime.now()).days)
            return True, f"7 DAY ({rem_days}d left)"
        del premium_users[uid]
        save_premium()
        return False, "EXPIRED"
    except Exception:
        return False, "NONE"

def grant_premium(user_id: int, plan: str) -> str:
    uid = str(user_id)
    if plan == "lifetime":
        premium_users[uid] = {"plan": "lifetime", "expires_at": None}
        save_premium()
        return "PERMANENT LIFETIME (RS 999)"
    expires = datetime.now() + timedelta(days=7)
    premium_users[uid] = {"plan": "7d", "expires_at": expires.isoformat()}
    save_premium()
    return f"7 DAY (RS 499) — Valid till {expires.strftime('%Y-%m-%d %H:%M')}"

# ======================== FLASK SERVER (24/7 UPTIME) ========================
flask_app = Flask(__name__)

@flask_app.route("/")
def home():
    return "VIP Encryptor Bot is alive 24/7!", 200

@flask_app.route("/health")
def health():
    return "OK", 200

def run_flask_server():
    port = int(os.environ.get("PORT", 10000))
    print(f"✅ Flask server running on port {port}")
    flask_app.run(host="0.0.0.0", port=port, use_reloader=False)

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
        raise ValueError("Invalid emoji payload")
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

# ======================== HTML WRAPPER ========================
def create_encrypted_html(emoji_payload: str) -> str:
    dummy_padding = ''.join(random.choice(list(EMOJI_MAP.values())) for _ in range(6000))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>VIP Secured Protected Page</title>
<style>
body{{background:#050505;color:#00ffcc;font-family:'Courier New',monospace;display:flex;justify-content:center;align-items:center;height:100vh;margin:0;overflow:hidden}}
.auth-container{{background:#111118;padding:40px 30px;border-radius:20px;box-shadow:0 0 40px rgba(0,255,204,0.3);text-align:center;width:360px;border:2px solid #00ffcc}}
h2{{margin-bottom:10px;color:#00ffcc;font-size:24px;text-shadow:0 0 10px rgba(0,255,204,0.5)}}
p{{color:#a0aec0;font-size:14px;margin-bottom:20px}}
input{{width:100%;padding:12px 15px;margin-bottom:15px;border:1px solid #00ffcc;background:#000;color:#00ffcc;border-radius:8px;box-sizing:border-box;font-size:16px;outline:none;text-align:center;letter-spacing:2px}}
button{{background:#00ffcc;color:#000;border:none;padding:12px 20px;border-radius:8px;cursor:pointer;width:100%;font-size:16px;font-weight:bold;transition:0.3s}}
button:hover{{background:#00b38f;box-shadow:0 0 15px #00ffcc}}
#error{{color:#ff3333;margin-top:12px;font-size:13px;font-weight:bold}}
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
<div style="display:none;opacity:0;font-size:1px;">{dummy_padding}</div>
<script>
const emojiMap={{'🍎':'0','🍌':'1','🍒':'2','🍇':'3','🍉':'4','🍊':'5','🍋':'6','🍍':'7','🍑':'8','🥝':'9','🥥':'a','🍅':'b','🍆':'c','🥑':'d','🥦':'e','🥕':'f'}};
function emojisToHex(s){{let h='';for(const c of s)if(emojiMap[c]!==undefined)h+=emojiMap[c];return h}}
function hexToBytes(hex){{let b=new Uint8Array(hex.length/2);for(let i=0;i<hex.length;i+=2)b[i/2]=parseInt(hex.substr(i,2),16);return b}}
document.addEventListener('keydown',function(e){{if(e.key==='F12'||(e.ctrlKey&&e.shiftKey&&(e.key==='I'||e.key==='C'||e.key==='J'))||(e.ctrlKey&&e.key==='u')){{e.preventDefault();return false}}}});
async function unlockContent(){{
const password=document.getElementById('passwordInput').value.trim();
const errorDiv=document.getElementById('error');
if(!password){{errorDiv.innerText="⚠️ Please enter the password!";return}}
try{{
errorDiv.innerText="⏳ Decrypting Vault...";
const emojiPayload=document.getElementById('encryptedPayload').innerText.trim();
const rawData=hexToBytes(emojisToHex(emojiPayload));
const salt=rawData.slice(0,16);
const iv=rawData.slice(16,28);
const ciphertext=rawData.slice(28);
const enc=new TextEncoder();
const keyMaterial=await window.crypto.subtle.importKey("raw",enc.encode(password),{{name:"PBKDF2"}},false,["deriveKey"]);
const key=await window.crypto.subtle.deriveKey({{name:"PBKDF2",salt:salt,iterations:100000,hash:"SHA-256"}},keyMaterial,{{name:"AES-GCM",length:256}},false,["decrypt"]);
const decrypted=await window.crypto.subtle.decrypt({{name:"AES-GCM",iv:iv}},key,ciphertext);
document.open();document.write(new TextDecoder().decode(decrypted));document.close();
}}catch(err){{errorDiv.innerText="❌ Incorrect Password!"}}
}}
document.getElementById('passwordInput').addEventListener('keypress',function(e){{if(e.key==='Enter')unlockContent()}});
</script>
</body>
</html>"""

# ======================== CRACK HELPERS ========================
def extract_passwords(html: str) -> list:
    patterns = [
        r'(?:password|pass|pwd|key|secret|unlock|code)\s*[:=]\s*["\']([^"\']{4,40})["\']',
        r'if\s*\(\s*(?:password|pass|pwd)\s*===?\s*["\']([^"\']+)["\']',
        r'\.value\s*===?\s*["\']([^"\']+)["\']',
    ]
    found = set()
    for pat in patterns:
        for m in re.finditer(pat, html, re.IGNORECASE):
            found.add(m.group(1))
    return list(found)

def strip_protections_and_firebase(html: str, new_password: str = "ADITYA") -> str:
    html = re.sub(r'oncontextmenu\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'onselectstart\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'ondragstart\s*=\s*["\'][^"\']*["\']', '', html, flags=re.I)
    html = re.sub(r'(debugger;?\s*)+', '/* debugger removed */', html, flags=re.I)
    html = re.sub(r'console\.(clear|log|warn|error)\s*\([^)]*\)\s*;?', '/* console blocked */', html, flags=re.I)
    html = re.sub(r'firebase\.auth\(\)[^;]*;?', '/* firebase.auth removed */', html, flags=re.I)
    html = re.sub(r'onAuthStateChanged\s*\([^)]*\)', '/* onAuthStateChanged removed */', html, flags=re.I)

    simple_unlock = f'''
<script>
window.addEventListener('DOMContentLoaded',function(){{
var inputs=document.querySelectorAll('input[type="password"],input[id*="pass"],input[id*="key"]');
inputs.forEach(function(inp){{inp.value="{new_password}";inp.dispatchEvent(new Event('input',{{bubbles:true}}));}});
var btns=document.querySelectorAll('button,input[type="submit"]');
btns.forEach(function(b){{
if(b.innerText.toLowerCase().includes('unlock')||b.innerText.toLowerCase().includes('open')||b.innerText.toLowerCase().includes('decrypt')){{
setTimeout(function(){{b.click();}},400);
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

# ======================== PAYMENT & UTR SECURITY CHECK ========================
def validate_screenshot_basic(img_bytes: bytes) -> tuple[bool, str, str]:
    img_hash = hashlib.sha256(img_bytes).hexdigest()
    if img_hash in used_image_hashes:
        return False, "Yeh screenshot pehle bhi use ho chuka hai (Duplicate / Fake proof).", img_hash

    try:
        im = Image.open(io.BytesIO(img_bytes))
        im.verify()
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        w, h = im.size
        if w < 200 or h < 200:
            return False, "Screenshot bahut chhota ya cropped hai.", img_hash

        extrema = im.getextrema()
        color_spread = sum((hi - lo) for lo, hi in extrema)
        if color_spread < 40:
            return False, "Screenshot blank ya invalid lag raha hai.", img_hash

        return True, "Screenshot valid lag raha hai — ab 12-digit UTR number bhejein.", img_hash
    except Exception:
        return False, "Image file corrupt ya invalid hai.", img_hash

def validate_utr_number(utr_text: str) -> tuple[bool, str, str]:
    cleaned = re.sub(r'\D', '', utr_text or "")
    if len(cleaned) != 12:
        return False, "Valid 12-digit UTR / Transaction ID enter karein (jaise 412345678901).", cleaned
    if len(set(cleaned)) <= 2 or cleaned == "123456789012" or cleaned == "000000000000":
        return False, "Yeh UTR number fake / dummy lag raha hai.", cleaned
    if cleaned in used_utrs:
        return False, "Yeh UTR number pehle hi submit/use ho chuka hai (Fake / Duplicate UTR).", cleaned
    return True, "UTR format verified", cleaned

# ======================== KEYBOARDS ========================
def get_main_keyboard():
    keyboard = [
        [KeyboardButton("🔐 Encrypt File"), KeyboardButton("🔓 Decrypt File")],
        [KeyboardButton("⚡ Crack File"), KeyboardButton("💎 Buy Premium")],
        [KeyboardButton("📞 Customer Service"), KeyboardButton("👤 My Plan")],
        [KeyboardButton("👥 Total Users"), KeyboardButton("📜 All History")],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_plan_keyboard():
    keyboard = [
        [KeyboardButton("📅 7 DAY — RS 499"), KeyboardButton("👑 LIFETIME — RS 999")],
        [KeyboardButton("🔙 Back to Menu")],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

# ======================== MESSAGES ========================
async def send_paywall_and_scanner(update: Update, context: ContextTypes.DEFAULT_TYPE, user_name: str):
    warning_text = (
        "🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨\n"
        "⛔ <b>WARNING: AAP PREMIUM MEMBER NAHI HO!</b> ⛔\n"
        "🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨\n\n"
        f"Namaste <b>{user_name}</b>, is feature ko use karne ke liye aapko pehle <b>PREMIUM</b> lena hoga!\n\n"
        "╔════════════════════════════════════╗\n"
        "💎 <b>VIP PREMIUM PLANS</b> 💎\n"
        "╠════════════════════════════════════╣\n"
        "🔥 <b>7 DAY — RS 499</b>\n"
        "👑 <b>PERMANENT LIFETIME — RS 999</b>\n"
        "╚════════════════════════════════════╝\n\n"
        f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n"
        "👇 Neeche se apna plan chuniye:"
    )
    await update.message.reply_text(warning_text, parse_mode="HTML", reply_markup=get_plan_keyboard())

async def send_scanner_for_plan(update: Update, plan_key: str, amount: int, label: str):
    uid = update.effective_user.id
    awaiting_payment[uid] = {"plan": plan_key, "amount": amount}

    caption = (
        f"💳 <b>SELECTED PLAN: {label}</b>\n"
        f"💰 <b>AMOUNT TO PAY: ₹{amount}</b>\n\n"
        "📸 Upar diye gaye <b>QR SCANNER</b> par payment karke pehle <b>Payment Screenshot</b> bhejein, "
        "uske baad bot aapse <b>UTR Number</b> maangega.\n"
        f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n\n"
        "⚠️ <i>Fake ya galat screenshot/UTR bhejne par turant reject kar diya jayega!</i>"
    )

    if os.path.exists(QR_IMAGE_PATH):
        with open(QR_IMAGE_PATH, "rb") as qr_file:
            await update.message.reply_photo(
                photo=InputFile(qr_file, filename="qr_scanner.png"),
                caption=caption,
                parse_mode="HTML",
                reply_markup=get_plan_keyboard()
            )
    else:
        await update.message.reply_text(
            caption + "\n\n⚠️ <i>(QR image file 'qr_scanner.png' repo mein upload karein)</i>",
            parse_mode="HTML",
            reply_markup=get_plan_keyboard()
        )

# ======================== HANDLERS ========================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    known_users.add(user.id)
    save_users()
    add_history(user.id, "start")

    welcome_text = (
        "╔══════════════════════════════════════╗\n"
        "   👑 <b>WELCOME TO ADITYA RAJPUT BHAI KE BOT ME</b> 👑\n"
        "╚══════════════════════════════════════╝\n\n"
        f"✨ <b>Swagat Hai, {user.first_name}!</b> ✨\n"
        "🛡️ <i>Ultra-Fast VIP Encryptor • Decryptor • Cracker Vault</i>\n"
        f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n\n"
        "👇 Neeche diye gaye sabhi buttons se apna kaam shuru karein:"
    )
    await update.message.reply_text(welcome_text, parse_mode="HTML", reply_markup=get_main_keyboard())

async def approve_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("❌ Sirf Admin hi yeh command use kar sakta hai.")
        return
    if len(context.args) < 2:
        await update.message.reply_text("Usage: `/approve <user_id> <7d|lifetime>`", parse_mode="Markdown")
        return
    try:
        target_id = int(context.args[0])
        plan = context.args[1].lower()
        if plan not in ("7d", "lifetime"):
            await update.message.reply_text("Plan `7d` ya `lifetime` hona chahiye.", parse_mode="Markdown")
            return
        status_str = grant_premium(target_id, plan)
        awaiting_payment.pop(target_id, None)
        awaiting_utr.pop(target_id, None)
        add_history(target_id, f"premium_approved:{plan}")
        await update.message.reply_text(f"✅ User `{target_id}` ka premium activate ho gaya: *{status_str}*", parse_mode="Markdown")
        try:
            await context.bot.send_message(
                chat_id=target_id,
                text=(
                    "🎉🎉🎉 <b>CONGRATULATIONS! PAYMENT VERIFIED!</b> 🎉🎉🎉\n\n"
                    f"👑 Aapka <b>{status_str}</b> plan activate ho chuka hai!\n"
                    f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n"
                    "Ab aap bina kisi rok-tok ke file bhej kar use kar sakte hain."
                ),
                parse_mode="HTML",
                reply_markup=get_main_keyboard()
            )
        except Exception:
            pass
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}")

async def reject_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("❌ Sirf Admin hi yeh command use kar sakta hai.")
        return
    if not context.args:
        await update.message.reply_text("Usage: `/reject <user_id>`", parse_mode="Markdown")
        return
    try:
        target_id = int(context.args[0])
        awaiting_payment.pop(target_id, None)
        awaiting_utr.pop(target_id, None)
        add_history(target_id, "payment_rejected_fake")
        await update.message.reply_text(f"🚫 User `{target_id}` ka payment fake mark kar diya gaya.", parse_mode="Markdown")
        try:
            await context.bot.send_message(
                chat_id=target_id,
                text=(
                    "🚫🚨 <b>AAPNE PAYMENT FAKE KIYA HAI!</b> 🚨🚫\n\n"
                    "❌ Aapka payment verify nahi ho paya hai.\n"
                    f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n"
                    "Kripya asli payment karke valid UTR ke saath screenshot bhejein."
                ),
                parse_mode="HTML",
                reply_markup=get_main_keyboard()
            )
        except Exception:
            pass
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = (update.message.text or "").strip()
    known_users.add(user.id)
    save_users()

    if text == "🔙 Back to Menu":
        awaiting_payment.pop(user.id, None)
        awaiting_utr.pop(user.id, None)
        await update.message.reply_text(
            f"🏠 <b>Main Menu</b>\n📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )
        return

    # Agar user screenshot bhej chuka hai aur bot UTR ka intezar kar raha hai
    if user.id in awaiting_utr and text not in (
        "💎 Buy Premium", "📅 7 DAY — RS 499", "👑 LIFETIME — RS 999",
        "📞 Customer Service", "👤 My Plan", "👥 Total Users", "📜 All History",
        "🔐 Encrypt File", "🔓 Decrypt File", "⚡ Crack File"
    ):
        utr_ok, utr_msg, utr_clean = validate_utr_number(text)
        pending = awaiting_utr[user.id]

        if not utr_ok:
            add_history(user.id, f"fake_utr:{text[:20]}")
            await update.message.reply_text(
                "🚫🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚫\n"
                "❌ <b>AAPNE PAYMENT FAKE KIYA HAI!</b> ❌\n"
                "🚫🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚫\n\n"
                f"⚠️ <b>Reason:</b> {utr_msg}\n"
                f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n\n"
                "👉 Kripya sahi <b>12-digit UTR number</b> bhejein:",
                parse_mode="HTML",
                reply_markup=get_plan_keyboard()
            )
            return

        # UTR valid format & non-duplicate -> mark used & prompt user to message ADITYA BHAI on channel
        used_utrs.add(utr_clean)
        save_used_utrs()
        awaiting_utr.pop(user.id, None)
        awaiting_payment.pop(user.id, None)
        add_history(user.id, f"utr_submitted:{utr_clean}")

        await update.message.reply_text(
            "✅ <b>UTR NUMBER RECEIVED & LOGGED!</b>\n"
            f"🔢 <b>UTR:</b> <code>{utr_clean}</code>\n"
            f"💎 <b>Plan:</b> <b>{pending['plan']}</b> (₹{pending['amount']})\n\n"
            f"📢 <b>Please Customer Service Channel open karein:</b>\n"
            f"{CUSTOMER_SERVICE_LINK}\n\n"
            "👑 <b>ADITYA BHAI</b> ko message karein!\n"
            "📋 <b>Copy karne ke liye yeh message bhejein:</b>\n"
            f"<code>{COPY_MESSAGE_TEXT}</code>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )

        for admin_id in ADMIN_IDS:
            try:
                await context.bot.send_photo(
                    chat_id=admin_id,
                    photo=InputFile(io.BytesIO(pending["img_bytes"]), filename="proof.jpg"),
                    caption=(
                        "💳 <b>NEW PAYMENT + UTR SUBMITTED</b>\n\n"
                        f"👤 User: <b>{user.first_name}</b> (<code>{user.id}</code>)\n"
                        f"💎 Plan: <b>{pending['plan']}</b> (₹{pending['amount']})\n"
                        f"🔢 UTR: <code>{utr_clean}</code>\n"
                        f"📞 Channel: {CUSTOMER_SERVICE_LINK}\n\n"
                        f"✅ Approve: <code>/approve {user.id} {pending['plan']}</code>\n"
                        f"❌ Fake Mark: <code>/reject {user.id}</code>"
                    ),
                    parse_mode="HTML"
                )
            except Exception:
                pass
        return

    if text == "💎 Buy Premium":
        add_history(user.id, "view_plans")
        await send_paywall_and_scanner(update, context, user.first_name)
        return

    if text == "📅 7 DAY — RS 499":
        add_history(user.id, "select_plan:7d_499")
        await send_scanner_for_plan(update, "7d", 499, "7 DAY — RS 499")
        return

    if text == "👑 LIFETIME — RS 999":
        add_history(user.id, "select_plan:lifetime_999")
        await send_scanner_for_plan(update, "lifetime", 999, "PERMANENT LIFETIME — RS 999")
        return

    if text == "👤 My Plan":
        active, label = is_premium_active(user.id)
        await update.message.reply_text(
            f"👤 <b>User:</b> {user.first_name} (<code>{user.id}</code>)\n"
            f"💎 <b>Membership Status:</b> <code>{label if active else 'NOT PREMIUM'}</code>\n"
            f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )
        return

    if text in ("🔐 Encrypt File", "🔓 Decrypt File", "⚡ Crack File"):
        mode_map = {
            "🔐 Encrypt File": "encrypt",
            "🔓 Decrypt File": "decrypt",
            "⚡ Crack File": "crack",
        }
        user_modes[user.id] = mode_map[text]
        add_history(user.id, f"prompt_file:{mode_map[text]}")
        await update.message.reply_text(
            f"✅ <b>{text}</b> select ho gaya hai!\n\n"
            "📂 <b>Ab apni file yahan bhejein.</b>\n"
            "<i>(Note: Decrypt ke liye file ke caption mein password likhein)</i>\n"
            f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )

    elif text == "📞 Customer Service":
        add_history(user.id, "customer_service")
        await update.message.reply_text(
            f"📞 <b>Customer Service Channel</b>\n\n{CUSTOMER_SERVICE_LINK}\n\n"
            "👑 <b>ADITYA BHAI</b> ko message karne ke liye copy karein:\n"
            f"<code>{COPY_MESSAGE_TEXT}</code>",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )

    elif text == "👥 Total Users":
        add_history(user.id, "total_users")
        await update.message.reply_text(
            f"👥 <b>Total Unique Users:</b> <code>{len(known_users)}</code>\n"
            f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )

    elif text == "📜 All History":
        add_history(user.id, "view_history")
        if not action_history:
            await update.message.reply_text("Abhi koi history nahi hai.", reply_markup=get_main_keyboard())
            return
        lines = ["📜 <b>Recent History (last 15):</b>\n"]
        for entry in action_history[-15:][::-1]:
            lines.append(f"<code>{entry['time']}</code> | {entry['user_id']} → {entry['action']}")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=get_main_keyboard())

    else:
        await update.message.reply_text(
            f"Upar se koi option choose karo 👆\n📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}",
            parse_mode="HTML",
            reply_markup=get_main_keyboard()
        )

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not update.message.photo:
        return

    photo = update.message.photo[-1]
    tg_file = await photo.get_file()
    img_bytes = bytes(await tg_file.download_as_bytearray())

    is_valid, reason, img_hash = validate_screenshot_basic(img_bytes)
    used_image_hashes.add(img_hash)
    save_used_hashes()

    if not is_valid:
        add_history(user.id, f"fake_payment:{reason}")
        await update.message.reply_text(
            "🚫🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚫\n"
            "❌ <b>AAPNE PAYMENT FAKE KIYA HAI!</b> ❌\n"
            "🚫🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚨🚫\n\n"
            f"⚠️ <b>Reason:</b> {reason}\n"
            f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}\n\n"
            "👉 Asli payment ka clear screenshot bhejein.",
            parse_mode="HTML",
            reply_markup=get_plan_keyboard()
        )
        return

    plan_info = awaiting_payment.get(user.id, {"plan": "7d", "amount": 499})
    awaiting_utr[user.id] = {
        "plan": plan_info["plan"],
        "amount": plan_info["amount"],
        "img_bytes": img_bytes,
        "img_hash": img_hash,
    }
    add_history(user.id, f"screenshot_received:{plan_info['plan']}")

    await update.message.reply_text(
        "✅ <b>SCREENSHOT RECEIVE HO GAYA!</b>\n\n"
        f"🔍 <i>{reason}</i>\n"
        "🔢 <b>Ab apna 12-digit UTR / Transaction Number likh kar bhejein:</b>\n"
        f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}",
        parse_mode="HTML",
        reply_markup=get_plan_keyboard()
    )

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not update.message.document:
        await update.message.reply_text("❌ Valid file bhejo.")
        return

    known_users.add(user.id)
    save_users()

    # Non-premium user gets immediate BIG WARNING + Plans + QR Scanner
    active, _ = is_premium_active(user.id)
    if not active:
        add_history(user.id, "blocked_non_premium_file")
        await send_paywall_and_scanner(update, context, user.first_name)
        await send_scanner_for_plan(update, "7d", 499, "7 DAY — RS 499 / LIFETIME — RS 999")
        return

    mode = user_modes.get(user.id, "encrypt")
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
                    f"🛡️ Protected with AES-256-GCM + Emoji Cipher\n"
                    f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}"
                ),
                parse_mode="HTML"
            )
            add_history(user.id, f"encrypt:{original_name}")

        elif mode == "decrypt":
            password = caption
            if not password:
                await update.message.reply_text("❌ Password caption mein likh ke bhejo.")
                return

            html_text = file_bytes.decode("utf-8", errors="ignore")
            match = re.search(r'id=["\']encryptedPayload["\'][^>]*>(.*?)</div>', html_text, re.DOTALL | re.I)
            if not match:
                await update.message.reply_text("❌ Ye file is bot ke format ki nahi lagti.")
                return

            emoji_payload = match.group(1).strip()
            encrypted_bytes = emojis_to_data(emoji_payload)
            original = decrypt_data(encrypted_bytes, password)

            out_name = original_name.replace("_emoji_secured", "").replace(".html", "") + "_decrypted.html"
            await update.message.reply_document(
                document=InputFile(io.BytesIO(original), filename=out_name),
                caption=(
                    f"✅ <b>Decrypted!</b>\n📁 <code>{out_name}</code>\n"
                    f"📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}"
                ),
                parse_mode="HTML"
            )
            add_history(user.id, f"decrypt:{original_name}")

        elif mode == "crack":
            html_text = file_bytes.decode("utf-8", errors="ignore")
            found_passwords = extract_passwords(html_text)
            new_pass = "ADITYA" if random.random() > 0.3 else generate_secure_password(6)
            cracked = strip_protections_and_firebase(html_text, new_pass)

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
            caption_lines = [f"⚡ <b>Crack Result</b>\n📁 <code>{out_name}</code>\n"]
            if found_passwords:
                caption_lines.append(f"🔑 Found: <code>{', '.join(found_passwords[:5])}</code>\n")
            caption_lines.append(f"🔓 Injected password: <code>{new_pass}</code>")
            caption_lines.append(f"\n📞 <b>Customer Service Channel:</b> {CUSTOMER_SERVICE_LINK}")

            if recovered:
                await update.message.reply_document(
                    document=InputFile(io.BytesIO(recovered), filename=out_name.replace("_cracked", "_recovered")),
                    caption="\n".join(caption_lines) + "\n\n✅ Original recover ho gaya!",
                    parse_mode="HTML"
                )
            else:
                await update.message.reply_document(
                    document=InputFile(io.BytesIO(cracked.encode("utf-8")), filename=out_name),
                    caption="\n".join(caption_lines),
                    parse_mode="HTML"
                )
            add_history(user.id, f"crack:{original_name}")

    except Exception as e:
        logger.exception("Error")
        await update.message.reply_text(f"❌ Error: <code>{str(e)}</code>", parse_mode="HTML")

# ======================== MAIN ========================
async def run_bot():
    load_data()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("approve", approve_cmd))
    app.add_handler(CommandHandler("reject", reject_cmd))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, handle_document))

    print("🚀 ADITYA RAJPUT VIP Bot Started...")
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
    threading.Thread(target=run_flask_server, daemon=True).start()
    asyncio.run(run_bot())

if __name__ == "__main__":
    main()
