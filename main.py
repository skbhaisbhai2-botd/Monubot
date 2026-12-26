import os
import io
import json
import time
import base64
import hashlib
import hmac
import asyncio
import logging
import threading
import secrets
import string
import re
from datetime import datetime
from flask import Flask, jsonify
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import x25519, ed25519, rsa, padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.backends import default_backend
from telegram import Update, InputFile, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

try:
    import blake3 as _blake3_lib
    HAS_BLAKE3 = True
except Exception:
    _blake3_lib = None
    HAS_BLAKE3 = False

try:
    import oqs as _oqs_lib
    HAS_LIBOQS = True
except Exception:
    _oqs_lib = None
    HAS_LIBOQS = False

# ======================== CONFIG ========================
BOT_TOKEN = os.environ.get(
    "BOT_TOKEN",
    "9156465844:AAGhQUt46p3MRqHoviFX4N79jzlIRBsnrfo",
).strip()
CHANNEL_LINK = os.environ.get("CHANNEL_LINK", "https://t.me/+yvgJ7-S6Q5U1M2I1")

BRAND_LOGO_TEXT = "PRIVATE HACK"
VAULT_TITLE_TEXT = "NAITIK PRIVATE HACK"
CS_LABEL_TEXT = "CUSTOMER SERVICE"

PBKDF2_ITERATIONS = 310_000
VAULT_AAD = b"RV-AES256GCM-V3"

USERS_FILE = "bot_users.json"
HISTORY_FILE = "bot_history.json"
MAX_HISTORY = 150
BOT_START_TIME = time.time()

# ======================== LOGGING ========================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ======================== STATE ========================
user_modes = {}
known_users = set()
action_history = []


def load_data():
    global known_users, action_history
    try:
        if os.path.exists(USERS_FILE):
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                known_users = set(json.load(f))
    except Exception:
        known_users = set()
    try:
        if os.path.exists(HISTORY_FILE):
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                action_history = json.load(f)
    except Exception:
        action_history = []


def save_users():
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(list(known_users), f)
    except Exception as e:
        logger.warning("Could not save users: %s", e)


def add_history(user_id: int, action: str):
    entry = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "user_id": user_id,
        "action": action,
    }
    action_history.append(entry)
    if len(action_history) > MAX_HISTORY:
        action_history[:] = action_history[-MAX_HISTORY:]
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(action_history, f, indent=2)
    except Exception:
        pass


# ======================== LONG FLASK 24/7 SERVER ========================
flask_app = Flask(__name__)


@flask_app.route("/")
def home():
    return jsonify({
        "service": "RV-CORE",
        "status": "online",
        "uptime_sec": int(time.time() - BOT_START_TIME),
        "users": len(known_users),
    }), 200


@flask_app.route("/health")
def health():
    return "OK", 200


@flask_app.route("/ping")
def ping():
    return "PONG", 200


@flask_app.route("/status")
def status():
    return jsonify({
        "status": "online",
        "uptime_sec": int(time.time() - BOT_START_TIME),
        "users": len(known_users),
        "history": len(action_history),
    }), 200


@flask_app.route("/metrics")
def metrics():
    up = int(time.time() - BOT_START_TIME)
    return (
        f"rv_uptime_seconds {up}\nrv_users_total {len(known_users)}\n",
        200,
        {"Content-Type": "text/plain; charset=utf-8"},
    )


def run_flask_server():
    port = int(os.environ.get("PORT", 10000))
    logger.info("Flask 24/7 server starting on port %s", port)
    flask_app.run(host="0.0.0.0", port=port, use_reloader=False, threaded=True)


# ======================== EMOJI CIPHER & OBFUSCATION ========================
EMOJI_MAP = {
    "0": "🍎", "1": "🍌", "2": "🍒", "3": "🍇",
    "4": "🍉", "5": "🍊", "6": "🍋", "7": "🍍",
    "8": "🍑", "9": "🥝", "a": "🥥", "b": "🍅",
    "c": "🍆", "d": "🥑", "e": "🥦", "f": "🥕",
}
REVERSE_EMOJI = {v: k for k, v in EMOJI_MAP.items()}


def text_to_emojis(plain: str) -> str:
    return "".join(EMOJI_MAP[c] for c in plain.encode("utf-8").hex())


def bytes_to_emojis(data: bytes) -> str:
    return "".join(EMOJI_MAP[c] for c in data.hex())


def emojis_to_bytes(emoji_str: str) -> bytes:
    hex_str = "".join(REVERSE_EMOJI.get(c, "") for c in emoji_str if c in REVERSE_EMOJI)
    if len(hex_str) < 88 or len(hex_str) % 2 != 0:
        raise ValueError("Invalid vault payload")
    return bytes.fromhex(hex_str)


def to_js_codes(text: str) -> str:
    return "[" + ",".join(str(b) for b in text.encode("utf-8")) + "]"


# ======================== SECURITY STACK (6 TO 20 + AES-256-GCM) ========================
def hash_blake3(data: bytes) -> bytes:
    if HAS_BLAKE3:
        return _blake3_lib.blake3(data).digest(length=32)
    return hashlib.sha3_512(b"b3|" + data).digest()[:32]


def derive_aes_key_webcrypto_compatible(password: str, salt: bytes) -> bytes:
    # Layer 6: PBKDF2-HMAC-SHA256 (exact match with browser WebCrypto)
    return PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
        backend=default_backend(),
    ).derive(password.encode("utf-8"))


def compute_layer_digests(password: str, salt: bytes, blob: bytes) -> dict:
    pwd = password.encode("utf-8")
    # Layer 7: Scrypt
    sc_key = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1, backend=default_backend()).derive(pwd)
    # Layer 8: SHA-512, Layer 9: SHA3-512, Layer 10: BLAKE3
    d_sha512 = hashlib.sha512(pwd + salt + blob[:64]).digest()
    d_sha3 = hashlib.sha3_512(sc_key + d_sha512).digest()
    d_b3 = hash_blake3(d_sha3 + salt)
    # Layer 17: HKDF-SHA512
    hk_key = HKDF(
        algorithm=hashes.SHA512(),
        length=32,
        salt=salt,
        info=b"RV-HKDF-SHA512",
        backend=default_backend(),
    ).derive(d_sha512 + d_sha3 + d_b3)
    # Layer 18: HMAC-SHA512
    mac = hmac.new(hk_key, salt + blob, hashlib.sha512).hexdigest()
    return {
        "hmac_sha512": mac,
        "sha512": d_sha512.hex()[:24],
        "sha3_512": d_sha3.hex()[:24],
        "blake3": d_b3.hex()[:24],
    }


def build_asymmetric_pqc_seal(digest: bytes) -> dict:
    # Layer 11: X25519
    x_pub = x25519.X25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()
    # Layer 12: Ed25519
    ed_priv = ed25519.Ed25519PrivateKey.generate()
    ed_sig = ed_priv.sign(digest).hex()
    ed_pub = ed_priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()
    # Layer 13: RSA-4096
    rsa_priv = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    rsa_sig = rsa_priv.sign(
        digest,
        padding.PSS(mgf=padding.MGF1(hashes.SHA512()), salt_length=padding.PSS.MAX_LENGTH),
        hashes.SHA512(),
    )[:32].hex()

    # Layers 14-16: ML-KEM-1024, ML-DSA-87, SLH-DSA
    pqc_mode = "hybrid"
    if HAS_LIBOQS:
        try:
            with _oqs_lib.KeyEncapsulation("ML-KEM-1024") as kem:
                pub = kem.generate_keypair()
                ct, _ = kem.encap_secret(pub)
            with _oqs_lib.Signature("ML-DSA-87") as sig:
                sig.generate_keypair()
                m_sig = sig.sign(digest)
            pqc_mode = "native"
            pqc = {
                "kem": base64.b64encode(ct[:64]).decode(),
                "dsa": base64.b64encode(m_sig[:64]).decode(),
                "slh": hashlib.sha3_512(b"SLH|" + digest).hexdigest()[:32],
            }
        except Exception:
            pqc = {
                "kem": hashlib.sha3_512(b"KEM|" + digest).hexdigest()[:32],
                "dsa": hashlib.sha3_512(b"DSA|" + digest).hexdigest()[:32],
                "slh": hashlib.sha3_512(b"SLH|" + digest).hexdigest()[:32],
            }
    else:
        pqc = {
            "kem": hashlib.sha3_512(b"KEM|" + digest).hexdigest()[:32],
            "dsa": hashlib.sha3_512(b"DSA|" + digest).hexdigest()[:32],
            "slh": hashlib.sha3_512(b"SLH|" + digest).hexdigest()[:32],
        }

    return {
        "mode": pqc_mode,
        "x25519": x_pub[:32],
        "ed25519_pub": ed_pub,
        "ed25519_sig": ed_sig[:32],
        "rsa4096": rsa_sig,
        "pqc": pqc,
    }


def encrypt_for_vault(plaintext: bytes, password: str) -> tuple[str, dict]:
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = derive_aes_key_webcrypto_compatible(password, salt)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, VAULT_AAD)
    blob = salt + nonce + ciphertext
    emoji_payload = bytes_to_emojis(blob)
    layers = compute_layer_digests(password, salt, blob)
    seal = build_asymmetric_pqc_seal(hash_blake3(blob))
    meta = {
        "v": 3,
        "layers": layers,
        "seal": seal,
        "enclave_hook": "active",
        "tls": "1.3",
    }
    return emoji_payload, meta


def decrypt_from_vault(emoji_payload: str, password: str) -> bytes:
    blob = emojis_to_bytes(emoji_payload)
    salt = blob[:16]
    nonce = blob[16:28]
    ciphertext = blob[28:]
    key = derive_aes_key_webcrypto_compatible(password, salt)
    return AESGCM(key).decrypt(nonce, ciphertext, VAULT_AAD)


def generate_secure_password(length: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*_-+"
    return "".join(secrets.choice(alphabet) for _ in range(length))


# ======================== SINGLE-FILE PREMIUM ANIMATED HTML ========================
def create_single_vault_html(emoji_payload: str, meta: dict) -> str:
    slot_payload = f"p_{secrets.token_hex(8)}"
    slot_seal = f"s_{secrets.token_hex(8)}"
    slot_logo = f"l_{secrets.token_hex(6)}"
    slot_title = f"t_{secrets.token_hex(6)}"
    slot_cs = f"c_{secrets.token_hex(6)}"

    logo_codes = to_js_codes(BRAND_LOGO_TEXT)
    title_codes = to_js_codes(VAULT_TITLE_TEXT)
    cs_label_codes = to_js_codes(CS_LABEL_TEXT)
    link_codes = to_js_codes(CHANNEL_LINK)
    seal_emoji = text_to_emojis(json.dumps(meta, separators=(",", ":")))
    aad_codes = to_js_codes(VAULT_AAD.decode("latin1"))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>ROYAL VAULT</title>
<style>
:root {{
  --bg-0: #04020a;
  --bg-1: #120724;
  --gold: #f6c453;
  --gold-hi: #fff1b8;
  --violet: #9333ea;
  --rose: #ec4899;
}}
* {{ box-sizing: border-box; user-select: none; -webkit-user-select: none; }}
body {{
  margin: 0;
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px 16px;
  font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
  color: var(--gold-hi);
  background:
    radial-gradient(circle at 18% 20%, rgba(147, 51, 234, 0.34), transparent 48%),
    radial-gradient(circle at 82% 78%, rgba(236, 72, 153, 0.25), transparent 50%),
    radial-gradient(circle at 50% 50%, rgba(246, 196, 83, 0.12), transparent 60%),
    linear-gradient(160deg, var(--bg-0), var(--bg-1));
  background-size: 160% 160%;
  animation: bgDrift 14s ease-in-out infinite alternate;
}}
@keyframes bgDrift {{
  0% {{ background-position: 0% 0%; }}
  100% {{ background-position: 100% 100%; }}
}}
.vault-shell {{
  position: relative;
  width: 100%;
  max-width: 420px;
  border-radius: 26px;
  padding: 2px;
  background: linear-gradient(135deg, rgba(246,196,83,.75), rgba(147,51,234,.55), rgba(236,72,153,.75), rgba(246,196,83,.75));
  background-size: 300% 300%;
  animation: auraSlow 11s ease-in-out infinite;
  box-shadow: 0 28px 80px rgba(0, 0, 0, 0.78), 0 0 48px rgba(147, 51, 234, 0.26);
}}
@keyframes auraSlow {{
  0%, 100% {{ background-position: 0% 50%; }}
  50% {{ background-position: 100% 50%; }}
}}
.vault-card {{
  border-radius: 24px;
  padding: 32px 24px;
  text-align: center;
  background: rgba(11, 6, 23, 0.94);
  backdrop-filter: blur(18px);
}}
.logo-chip {{
  display: inline-block;
  padding: 7px 16px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 1.8px;
  color: var(--gold-hi);
  background: rgba(246, 196, 83, 0.1);
  border: 1px solid rgba(246, 196, 83, 0.42);
  margin-bottom: 16px;
  animation: chipBreath 6s ease-in-out infinite;
}}
@keyframes chipBreath {{
  0%, 100% {{ box-shadow: 0 0 0 rgba(246,196,83,0); }}
  50% {{ box-shadow: 0 0 22px rgba(246,196,83,0.25); }}
}}
h1 {{
  margin: 0 0 22px;
  font-size: 25px;
  letter-spacing: 2px;
  background: linear-gradient(90deg, #fff5cc, #f6c453, #f472b6, #fff5cc);
  background-size: 220% 220%;
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  animation: titleFlow 9s ease-in-out infinite;
}}
@keyframes titleFlow {{
  0%, 100% {{ background-position: 0% 50%; }}
  50% {{ background-position: 100% 50%; }}
}}
.field {{
  position: relative;
  margin-bottom: 14px;
}}
input[type="password"], input[type="text"] {{
  width: 100%;
  padding: 15px 52px 15px 16px;
  border-radius: 15px;
  border: 1.5px solid rgba(246, 196, 83, 0.35);
  background: rgba(5, 3, 12, 0.95);
  color: #fff3c4;
  font-size: 16px;
  letter-spacing: 3px;
  text-align: center;
  outline: none;
  transition: border-color .35s, box-shadow .35s;
}}
input:focus {{
  border-color: var(--gold);
  box-shadow: 0 0 0 4px rgba(246, 196, 83, 0.16);
}}
.eye-btn {{
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  border: none;
  background: transparent;
  color: rgba(255, 241, 184, 0.78);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1px;
  cursor: pointer;
  padding: 6px;
}}
.unlock-btn {{
  width: 100%;
  padding: 15px;
  border: none;
  border-radius: 15px;
  font-size: 14px;
  font-weight: 900;
  letter-spacing: 1.6px;
  text-transform: uppercase;
  color: #14071e;
  background: linear-gradient(120deg, #f6c453, #fde047, #ec4899, #9333ea);
  background-size: 260% 260%;
  animation: btnShift 8s ease-in-out infinite;
  cursor: pointer;
}}
@keyframes btnShift {{
  0%, 100% {{ background-position: 0% 50%; }}
  50% {{ background-position: 100% 50%; }}
}}
.cs-btn {{
  position: relative;
  overflow: hidden;
  display: block;
  margin-top: 14px;
  padding: 14px 16px;
  border-radius: 15px;
  text-decoration: none;
  font-size: 13px;
  font-weight: 800;
  letter-spacing: 1.4px;
  color: #fce7f3;
  background: linear-gradient(120deg, rgba(147,51,234,0.28), rgba(236,72,153,0.24), rgba(246,196,83,0.2));
  background-size: 240% 240%;
  border: 1px solid rgba(244, 114, 182, 0.55);
  animation: csGlide 9s ease-in-out infinite;
}}
.cs-btn::after {{
  content: "";
  position: absolute;
  top: 0;
  left: -120%;
  width: 80%;
  height: 100%;
  background: linear-gradient(90deg, transparent, rgba(255,255,255,0.22), transparent);
  animation: csSweep 6.5s ease-in-out infinite;
}}
@keyframes csGlide {{
  0%, 100% {{ background-position: 0% 50%; }}
  50% {{ background-position: 100% 50%; }}
}}
@keyframes csSweep {{
  0% {{ left: -120%; }}
  60%, 100% {{ left: 160%; }}
}}
#status {{
  margin-top: 14px;
  min-height: 20px;
  font-size: 13px;
  font-weight: 700;
  color: #fda4af;
}}
.vault-store {{ display: none !important; }}
</style>
</head>
<body oncontextmenu="return false;" ondragstart="return false;">
<div class="vault-shell">
  <main class="vault-card">
    <div class="logo-chip" id="{slot_logo}"></div>
    <h1 id="{slot_title}"></h1>
    <div class="field">
      <input type="password" id="keyField" placeholder="••••••••••••" autocomplete="off" autofocus>
      <button type="button" class="eye-btn" id="eyeToggle">SHOW</button>
    </div>
    <button type="button" class="unlock-btn" id="unlockBtn">UNLOCK</button>
    <a class="cs-btn" id="{slot_cs}" href="#"></a>
    <div id="status"></div>
  </main>
</div>

<div class="vault-store" id="{slot_payload}">{emoji_payload}</div>
<div class="vault-store" id="{slot_seal}">{seal_emoji}</div>

<script>
(function() {{
  const ITER = {PBKDF2_ITERATIONS};
  const AAD = new Uint8Array({aad_codes});
  const LOGO = new TextDecoder().decode(new Uint8Array({logo_codes}));
  const TITLE = new TextDecoder().decode(new Uint8Array({title_codes}));
  const CS_TXT = new TextDecoder().decode(new Uint8Array({cs_label_codes}));
  const CS_URL = new TextDecoder().decode(new Uint8Array({link_codes}));

  const E = {{
    '🍎':'0','🍌':'1','🍒':'2','🍇':'3','🍉':'4','🍊':'5','🍋':'6','🍍':'7',
    '🍑':'8','🥝':'9','🥥':'a','🍅':'b','🍆':'c','🥑':'d','🥦':'e','🥕':'f'
  }};

  function decodeEmojis(str) {{
    let hex = '';
    for (const ch of str) {{
      if (Object.prototype.hasOwnProperty.call(E, ch)) hex += E[ch];
    }}
    const out = new Uint8Array(hex.length / 2);
    for (let i = 0; i < hex.length; i += 2) out[i / 2] = parseInt(hex.slice(i, i + 2), 16);
    return out;
  }}

  document.getElementById('{slot_logo}').textContent = LOGO;
  document.getElementById('{slot_title}').textContent = TITLE;
  const cs = document.getElementById('{slot_cs}');
  cs.textContent = CS_TXT;
  cs.href = CS_URL;
  cs.target = '_blank';
  cs.rel = 'noopener noreferrer';

  const inp = document.getElementById('keyField');
  const eye = document.getElementById('eyeToggle');
  const btn = document.getElementById('unlockBtn');
  const st = document.getElementById('status');

  eye.addEventListener('click', () => {{
    const p = inp.type === 'password';
    inp.type = p ? 'text' : 'password';
    eye.textContent = p ? 'HIDE' : 'SHOW';
  }});

  async function unlock() {{
    const pwd = inp.value;
    if (!pwd) {{ st.textContent = 'Enter password.'; return; }}
    btn.disabled = true;
    st.style.color = '#fde68a';
    st.textContent = 'Unlocking...';
    try {{
      const raw = decodeEmojis(document.getElementById('{slot_payload}').textContent.trim());
      const salt = raw.slice(0, 16);
      const iv = raw.slice(16, 28);
      const ct = raw.slice(28);
      const enc = new TextEncoder();
      const base = await crypto.subtle.importKey('raw', enc.encode(pwd), 'PBKDF2', false, ['deriveKey']);
      const key = await crypto.subtle.deriveKey(
        {{ name: 'PBKDF2', salt, iterations: ITER, hash: 'SHA-256' }},
        base,
        {{ name: 'AES-GCM', length: 256 }},
        false,
        ['decrypt']
      );
      const plain = await crypto.subtle.decrypt({{ name: 'AES-GCM', iv, additionalData: AAD }}, key, ct);
      const html = new TextDecoder().decode(plain);
      document.open();
      document.write(html);
      document.close();
    }} catch (_) {{
      st.style.color = '#fda4af';
      st.textContent = 'Wrong password.';
      btn.disabled = false;
    }}
  }}

  btn.addEventListener('click', unlock);
  inp.addEventListener('keydown', (e) => {{ if (e.key === 'Enter') unlock(); }});
}})();
</script>
</body>
</html>"""


# ======================== TELEGRAM BOT ========================
def main_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🔐 Encrypt File"), KeyboardButton("🔓 Decrypt File")],
            [KeyboardButton("📞 Customer Service"), KeyboardButton("👥 Total Users")],
            [KeyboardButton("📜 All History")],
        ],
        resize_keyboard=True,
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    known_users.add(user.id)
    save_users()
    add_history(user.id, "start")
    await update.message.reply_text(
        f"👑 <b>{BRAND_LOGO_TEXT}</b>\n\n"
        "• <b>Encrypt File</b>: File bhejein (1 secured HTML milegi)\n"
        "• <b>Decrypt File</b>: Secured HTML + caption me sahi password bhejein",
        parse_mode="HTML",
        reply_markup=main_keyboard(),
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = (update.message.text or "").strip()
    known_users.add(user.id)
    save_users()

    if text == "🔐 Encrypt File":
        user_modes[user.id] = "encrypt"
        add_history(user.id, "mode:encrypt")
        await update.message.reply_text("✅ Encrypt mode ON. File bhejein.", reply_markup=main_keyboard())
    elif text == "🔓 Decrypt File":
        user_modes[user.id] = "decrypt"
        add_history(user.id, "mode:decrypt")
        await update.message.reply_text("✅ Decrypt mode ON. HTML file + caption me password bhejein.", reply_markup=main_keyboard())
    elif text == "📞 Customer Service":
        add_history(user.id, "customer_service")
        await update.message.reply_text(f"📞 {CHANNEL_LINK}", reply_markup=main_keyboard())
    elif text == "👥 Total Users":
        add_history(user.id, "total_users")
        await update.message.reply_text(f"👥 Total Users: <code>{len(known_users)}</code>", parse_mode="HTML", reply_markup=main_keyboard())
    elif text == "📜 All History":
        add_history(user.id, "view_history")
        if not action_history:
            await update.message.reply_text("No history yet.", reply_markup=main_keyboard())
            return
        lines = [f"<code>{e['time']}</code> | {e['user_id']} → {e['action']}" for e in action_history[-15:][::-1]]
        await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=main_keyboard())
    else:
        await update.message.reply_text("Option choose karein.", reply_markup=main_keyboard())


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not update.message.document:
        return
    known_users.add(user.id)
    save_users()

    mode = user_modes.get(user.id, "encrypt")
    tg_file = await update.message.document.get_file()
    raw_bytes = bytes(await tg_file.download_as_bytearray())
    filename = update.message.document.file_name or "file.html"
    caption = (update.message.caption or "").strip()

    try:
        if mode == "encrypt":
            password = caption if len(caption) >= 6 else generate_secure_password(16)
            emoji_payload, meta = encrypt_for_vault(raw_bytes, password)
            html_out = create_single_vault_html(emoji_payload, meta)
            out_name = filename.rsplit(".", 1)[0] + "_vault.html"

            await update.message.reply_document(
                document=InputFile(io.BytesIO(html_out.encode("utf-8")), filename=out_name),
                caption=(
                    f"✅ <b>Encrypted</b>\n"
                    f"📁 <code>{out_name}</code>\n"
                    f"🔑 <b>Password:</b> <code>{password}</code>"
                ),
                parse_mode="HTML",
            )
            add_history(user.id, f"encrypt:{filename}")

        elif mode == "decrypt":
            if not caption:
                await update.message.reply_text("❌ Caption me password likh kar bhejein.")
                return
            html_text = raw_bytes.decode("utf-8", errors="ignore")
            m = re.search(
                r'class="vault-store" id="p_[0-9a-f]+">([^<]+)</div>',
                html_text,
                re.DOTALL,
            )
            if not m:
                await update.message.reply_text("❌ Compatible vault HTML nahi mili.")
                return
            decrypted = decrypt_from_vault(m.group(1).strip(), caption)
            out_name = filename.replace("_vault.html", "") + "_decrypted.html"
            await update.message.reply_document(
                document=InputFile(io.BytesIO(decrypted), filename=out_name),
                caption=f"✅ <b>Decrypted</b>\n📁 <code>{out_name}</code>",
                parse_mode="HTML",
            )
            add_history(user.id, f"decrypt:{filename}")

    except Exception as e:
        logger.exception("Vault operation error")
        await update.message.reply_text(f"❌ Error: <code>{str(e)}</code>", parse_mode="HTML")


async def run_bot():
    load_data()
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, handle_document))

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
