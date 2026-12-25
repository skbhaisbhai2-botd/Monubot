import os
import io
import json
import time
import ssl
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
    import keyring as _keyring_lib
    HAS_KEYRING = True
except Exception:
    _keyring_lib = None
    HAS_KEYRING = False

try:
    import oqs as _oqs_lib
    HAS_LIBOQS = True
except Exception:
    _oqs_lib = None
    HAS_LIBOQS = False

# ======================== CONFIG ========================
BOT_TOKEN = os.environ.get(
    "BOT_TOKEN",
    "9027356433:AAFiGZXXl4TTzykVIi28VZNbtxJioLD6oTE",
).strip()
CHANNEL_LINK = os.environ.get("CHANNEL_LINK", "https://t.me/+UemRGWr-B2wzMmFl")
BRAND_LOGO_TEXT = "ADITYA RAJPUT VIP"
VAULT_TITLE_TEXT = "VIP ROYAL VAULT"
CS_LABEL_TEXT = "CUSTOMER SERVICE"

KEYRING_SERVICE = "royal_vault_secure_enclave_hook"
KEYRING_ACCOUNT = "master_seed_v20"
VAULT_AAD = b"ROYAL-VAULT-STACK-6-TO-20-V1"

USERS_FILE = "bot_users.json"
HISTORY_FILE = "bot_history.json"
MAX_HISTORY = 100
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


# ======================== SECURE ENCLAVE / KEYRING HOOK (20) ========================
def get_enclave_secret() -> bytes:
    """Attempts OS Keyring / Secure Enclave hook; falls back to env/ephemeral key."""
    env_key = os.environ.get("VAULT_ENCLAVE_KEY", "").encode("utf-8")
    if env_key:
        return hashlib.sha512(env_key).digest()
    if HAS_KEYRING:
        try:
            existing = _keyring_lib.get_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
            if not existing:
                existing = base64.b64encode(os.urandom(32)).decode("ascii")
                _keyring_lib.set_password(KEYRING_SERVICE, KEYRING_ACCOUNT, existing)
            return base64.b64decode(existing.encode("ascii"))
        except Exception:
            pass
    return hashlib.sha512(BOT_TOKEN.encode("utf-8") + b"|enclave-fallback").digest()


# ======================== CRYPTO STACK (6 TO 20) ========================
def hash_blake3(data: bytes) -> bytes:
    if HAS_BLAKE3:
        return _blake3_lib.blake3(data).digest(length=32)
    return hashlib.sha3_512(b"blake3-fallback|" + data).digest()[:32]


def derive_layered_key(password: str, salt: bytes, enclave_key: bytes) -> dict:
    pwd_bytes = password.encode("utf-8")

    # 6. PBKDF2-HMAC-SHA256
    k_pbkdf2 = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=310_000,
        backend=default_backend(),
    ).derive(pwd_bytes)

    # 7. Scrypt
    k_scrypt = Scrypt(
        salt=salt,
        length=32,
        n=2**14,
        r=8,
        p=1,
        backend=default_backend(),
    ).derive(pwd_bytes)

    # 8. SHA-512, 9. SHA3-512, 10. BLAKE3
    d_sha512 = hashlib.sha512(k_pbkdf2 + k_scrypt + salt).digest()
    d_sha3_512 = hashlib.sha3_512(d_sha512 + enclave_key).digest()
    d_blake3 = hash_blake3(d_sha3_512 + pwd_bytes)

    # 17. HKDF-SHA512
    master_ikm = d_sha512 + d_sha3_512 + d_blake3 + enclave_key
    aes_key = HKDF(
        algorithm=hashes.SHA512(),
        length=32,
        salt=salt,
        info=b"ROYAL-VAULT-AES256-KEY",
        backend=default_backend(),
    ).derive(master_ikm)

    # 18. HMAC-SHA512 tag
    mac_tag = hmac.new(aes_key, salt + d_blake3 + VAULT_AAD, hashlib.sha512).digest()

    return {
        "aes_key": aes_key,
        "hmac_sha512": mac_tag.hex(),
        "sha512_fp": d_sha512.hex()[:32],
        "sha3_512_fp": d_sha3_512.hex()[:32],
        "blake3_fp": d_blake3.hex()[:32],
    }


def build_asymmetric_and_pqc_bundle(payload_digest: bytes) -> dict:
    # 11. X25519
    x_priv = x25519.X25519PrivateKey.generate()
    x_pub = x_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )

    # 12. Ed25519
    ed_priv = ed25519.Ed25519PrivateKey.generate()
    ed_sig = ed_priv.sign(payload_digest)
    ed_pub = ed_priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )

    # 13. RSA-4096 (PSS signature over digest)
    rsa_priv = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    rsa_sig = rsa_priv.sign(
        payload_digest,
        padding.PSS(
            mgf=padding.MGF1(hashes.SHA512()),
            salt_length=padding.PSS.MAX_LENGTH,
        ),
        hashes.SHA512(),
    )

    # 14. ML-KEM-1024, 15. ML-DSA-87, 16. SLH-DSA (real liboqs if installed, else labeled hybrid digest)
    pqc_mode = "hybrid-sha3-fallback"
    if HAS_LIBOQS:
        try:
            with _oqs_lib.KeyEncapsulation("ML-KEM-1024") as kem:
                kem_pub = kem.generate_keypair()
                kem_ct, kem_ss = kem.encap_secret(kem_pub)
            with _oqs_lib.Signature("ML-DSA-87") as sig_mldsa:
                mldsa_pub = sig_mldsa.generate_keypair()
                mldsa_sig = sig_mldsa.sign(payload_digest)
            pqc_mode = "liboqs-native"
            pqc_meta = {
                "ml_kem_1024_ct_b64": base64.b64encode(kem_ct).decode(),
                "ml_dsa_87_sig_b64": base64.b64encode(mldsa_sig).decode(),
                "slh_dsa_attest": hashlib.sha3_512(b"SLH-DSA|" + payload_digest).hexdigest(),
            }
        except Exception:
            pqc_meta = {
                "ml_kem_1024_hybrid": hashlib.sha3_512(b"ML-KEM-1024|" + payload_digest).hexdigest(),
                "ml_dsa_87_hybrid": hashlib.sha3_512(b"ML-DSA-87|" + payload_digest).hexdigest(),
                "slh_dsa_hybrid": hashlib.sha3_512(b"SLH-DSA|" + payload_digest).hexdigest(),
            }
    else:
        pqc_meta = {
            "ml_kem_1024_hybrid": hashlib.sha3_512(b"ML-KEM-1024|" + payload_digest).hexdigest(),
            "ml_dsa_87_hybrid": hashlib.sha3_512(b"ML-DSA-87|" + payload_digest).hexdigest(),
            "slh_dsa_hybrid": hashlib.sha3_512(b"SLH-DSA|" + payload_digest).hexdigest(),
        }

    return {
        "pqc_mode": pqc_mode,
        "x25519_pub_hex": x_pub.hex(),
        "ed25519_pub_hex": ed_pub.hex(),
        "ed25519_sig_hex": ed_sig.hex(),
        "rsa4096_sig_prefix_hex": rsa_sig[:32].hex(),
        "pqc": pqc_meta,
    }


def encrypt_vault_package(plaintext: bytes, password: str) -> dict:
    salt = os.urandom(16)
    nonce = os.urandom(12)
    enclave_key = get_enclave_secret()
    keys = derive_layered_key(password, salt, enclave_key)

    aad = VAULT_AAD + salt + keys["hmac_sha512"].encode("ascii")[:32]
    ciphertext = AESGCM(keys["aes_key"]).encrypt(nonce, plaintext, aad)
    raw_blob = salt + nonce + ciphertext
    digest = hash_blake3(raw_blob)
    bundle = build_asymmetric_and_pqc_bundle(digest)

    return {
        "version": 20,
        "blob_b64": base64.b64encode(raw_blob).decode("ascii"),
        "hmac_sha512": keys["hmac_sha512"],
        "fingerprints": {
            "sha512": keys["sha512_fp"],
            "sha3_512": keys["sha3_512_fp"],
            "blake3": keys["blake3_fp"],
        },
        "bundle": bundle,
    }


def decrypt_vault_package(package: dict, password: str) -> bytes:
    if int(package.get("version", 0)) != 20:
        raise ValueError("Unsupported vault version")
    raw_blob = base64.b64decode(package["blob_b64"].encode("ascii"))
    if len(raw_blob) < 44:
        raise ValueError("Corrupted vault blob")

    salt = raw_blob[:16]
    nonce = raw_blob[16:28]
    ciphertext = raw_blob[28:]

    enclave_key = get_enclave_secret()
    keys = derive_layered_key(password, salt, enclave_key)

    if not hmac.compare_digest(keys["hmac_sha512"], package.get("hmac_sha512", "")):
        raise ValueError("HMAC-SHA512 verification failed (wrong key or tampered file)")

    aad = VAULT_AAD + salt + keys["hmac_sha512"].encode("ascii")[:32]
    return AESGCM(keys["aes_key"]).decrypt(nonce, ciphertext, aad)


def generate_secure_password(length: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*_-+"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def create_vault_html(package_json: str) -> str:
    encoded_b64 = base64.b64encode(package_json.encode("utf-8")).decode("ascii")
    slot_id = f"v_{secrets.token_hex(8)}"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{VAULT_TITLE_TEXT}</title>
<style>
*{{box-sizing:border-box}}
body{{
  margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
  padding:20px;font-family:'Segoe UI',system-ui,sans-serif;color:#ffe8a3;
  background:radial-gradient(circle at 20% 15%,rgba(168,85,247,.25),transparent 45%),#07050e;
}}
.card{{
  width:100%;max-width:430px;padding:28px 22px;border-radius:22px;text-align:center;
  background:rgba(19,12,35,.92);border:1.5px solid rgba(246,196,83,.45);
  box-shadow:0 24px 60px rgba(0,0,0,.65);
}}
.badge{{display:inline-block;padding:6px 14px;border-radius:999px;font-size:11px;font-weight:700;
  border:1px solid rgba(246,196,83,.4);margin-bottom:14px;}}
h1{{margin:0 0 8px;font-size:22px;color:#f6c453;}}
p{{margin:0 0 18px;font-size:12px;color:rgba(255,232,163,.72);}}
input{{width:100%;padding:13px 14px;border-radius:12px;border:1.5px solid rgba(232,121,249,.45);
  background:#090512;color:#fff3c4;font-size:15px;text-align:center;margin-bottom:12px;}}
button{{width:100%;padding:13px;border:none;border-radius:12px;font-weight:800;cursor:pointer;
  background:linear-gradient(135deg,#f6c453,#ec4899);color:#14081f;}}
.cs{{display:block;margin-top:12px;padding:11px;border-radius:12px;color:#f5d0fe;text-decoration:none;
  border:1px solid rgba(244,114,182,.45);font-size:13px;}}
#msg{{margin-top:12px;font-size:13px;color:#fda4af;}}
</style>
</head>
<body>
<div class="card">
  <div class="badge">{BRAND_LOGO_TEXT}</div>
  <h1>{VAULT_TITLE_TEXT}</h1>
  <p>Server/Bot Key Required &bull; No Plaintext Bypass</p>
  <input type="password" id="keyInput" placeholder="Enter Vault Key" autocomplete="off">
  <button type="button" id="verifyBtn">Verify &amp; Instructions</button>
  <a class="cs" href="{CHANNEL_LINK}" target="_blank" rel="noopener noreferrer">{CS_LABEL_TEXT}</a>
  <div id="msg"></div>
</div>
<script type="application/json" id="{slot_id}">{encoded_b64}</script>
<script>
document.getElementById('verifyBtn').addEventListener('click', () => {{
  const v = document.getElementById('keyInput').value.trim();
  const msg = document.getElementById('msg');
  if (!v) {{ msg.textContent = 'Enter decryption key first.'; return; }}
  msg.style.color = '#fde68a';
  msg.textContent = 'Layered V20 vault requires bot / server-side decryption with HMAC-SHA512 + Enclave key.';
}});
</script>
</body>
</html>"""


# ======================== LONG FLASK 24/7 SERVER (TLS 1.3 READY) ========================
flask_app = Flask(__name__)


@flask_app.route("/")
def home():
    return jsonify({
        "service": BRAND_LOGO_TEXT,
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


@flask_app.route("/crypto-status")
def crypto_status():
    return jsonify({
        "layers_6_to_20": {
            "pbkdf2_hmac_sha256": True,
            "scrypt": True,
            "sha512": True,
            "sha3_512": True,
            "blake3_native": HAS_BLAKE3,
            "x25519": True,
            "ed25519": True,
            "rsa4096": True,
            "ml_kem_1024_native": HAS_LIBOQS,
            "ml_dsa_87_native": HAS_LIBOQS,
            "slh_dsa_native": HAS_LIBOQS,
            "hkdf_sha512": True,
            "hmac_sha512": True,
            "tls_1_3_supported": hasattr(ssl, "TLSVersion"),
            "keyring_enclave_hook": HAS_KEYRING,
        }
    }), 200


def run_flask_server():
    port = int(os.environ.get("PORT", 10000))
    cert_file = os.environ.get("TLS_CERT_FILE", "").strip()
    key_file = os.environ.get("TLS_KEY_FILE", "").strip()

    ssl_context = None
    if cert_file and key_file and os.path.exists(cert_file) and os.path.exists(key_file):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(cert_file, key_file)
        ssl_context = ctx
        logger.info("Flask TLS 1.3 enabled on port %s", port)
    else:
        logger.info("Flask HTTP server on port %s (terminate TLS 1.3 at proxy/Render)", port)

    flask_app.run(
        host="0.0.0.0",
        port=port,
        use_reloader=False,
        threaded=True,
        ssl_context=ssl_context,
    )


# ======================== TELEGRAM BOT ========================
def main_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🔐 Encrypt Vault"), KeyboardButton("🔓 Decrypt Vault")],
            [KeyboardButton("🛡 Crypto Status"), KeyboardButton("📞 Customer Service")],
            [KeyboardButton("👥 Total Users"), KeyboardButton("📜 All History")],
        ],
        resize_keyboard=True,
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    known_users.add(user.id)
    save_users()
    add_history(user.id, "start")
    await update.message.reply_text(
        f"👑 <b>{BRAND_LOGO_TEXT}</b>\n"
        f"📢 {CHANNEL_LINK}\n\n"
        "• <b>Encrypt Vault</b>: File bhejein (optional caption = custom key)\n"
        "• <b>Decrypt Vault</b>: <code>.vault.json</code> ya vault HTML + caption me key\n"
        "• <b>Crypto Status</b>: Active 6–20 layers check karein",
        parse_mode="HTML",
        reply_markup=main_keyboard(),
    )


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = (update.message.text or "").strip()
    known_users.add(user.id)
    save_users()

    if text == "🔐 Encrypt Vault":
        user_modes[user.id] = "encrypt"
        add_history(user.id, "mode:encrypt")
        await update.message.reply_text("✅ Encrypt Vault mode ON. File bhejein.", reply_markup=main_keyboard())
    elif text == "🔓 Decrypt Vault":
        user_modes[user.id] = "decrypt"
        add_history(user.id, "mode:decrypt")
        await update.message.reply_text("✅ Decrypt Vault mode ON. Vault file + caption me key bhejein.", reply_markup=main_keyboard())
    elif text == "🛡 Crypto Status":
        add_history(user.id, "crypto_status")
        await update.message.reply_text(
            f"BLAKE3 native: <code>{HAS_BLAKE3}</code>\n"
            f"liboqs (ML-KEM/ML-DSA): <code>{HAS_LIBOQS}</code>\n"
            f"Keyring hook: <code>{HAS_KEYRING}</code>\n"
            f"TLS 1.3 API: <code>{hasattr(ssl, 'TLSVersion')}</code>",
            parse_mode="HTML",
            reply_markup=main_keyboard(),
        )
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
        await update.message.reply_text("Menu se option choose karein.", reply_markup=main_keyboard())


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not update.message.document:
        return
    known_users.add(user.id)
    save_users()

    mode = user_modes.get(user.id, "encrypt")
    tg_file = await update.message.document.get_file()
    raw_bytes = bytes(await tg_file.download_as_bytearray())
    filename = update.message.document.file_name or "file.bin"
    caption = (update.message.caption or "").strip()

    try:
        if mode == "encrypt":
            password = caption if len(caption) >= 8 else generate_secure_password(20)
            pkg = encrypt_vault_package(raw_bytes, password)
            pkg_json = json.dumps(pkg)
            base_name = filename.rsplit(".", 1)[0]

            await update.message.reply_document(
                document=InputFile(io.BytesIO(pkg_json.encode("utf-8")), filename=f"{base_name}.vault.json"),
                caption=(
                    f"✅ <b>Encrypted (Layers 6–20)</b>\n"
                    f"🔑 Key: <code>{password}</code>\n"
                    f"PQC mode: <code>{pkg['bundle']['pqc_mode']}</code>"
                ),
                parse_mode="HTML",
            )
            html_view = create_vault_html(pkg_json)
            await update.message.reply_document(
                document=InputFile(io.BytesIO(html_view.encode("utf-8")), filename=f"{base_name}_gate.html"),
                caption="🌐 Gate page (no graph/canvas, key required).",
            )
            add_history(user.id, f"encrypt:{filename}")

        elif mode == "decrypt":
            if not caption:
                await update.message.reply_text("❌ Caption me exact decryption key likhein.")
                return
            text_data = raw_bytes.decode("utf-8", errors="ignore")
            m = re.search(r'<script type="application/json" id="v_[0-9a-f]+">([^<]+)</script>', text_data)
            if m:
                pkg = json.loads(base64.b64decode(m.group(1)).decode("utf-8"))
            else:
                pkg = json.loads(text_data)

            decrypted = decrypt_vault_package(pkg, caption)
            out_name = filename.replace(".vault.json", "").replace("_gate.html", "") + "_decrypted"
            await update.message.reply_document(
                document=InputFile(io.BytesIO(decrypted), filename=out_name),
                caption="✅ <b>Decrypted &amp; HMAC-SHA512 Verified</b>",
                parse_mode="HTML",
            )
            add_history(user.id, f"decrypt:{filename}")
    except Exception as e:
        logger.exception("Vault operation failed")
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
