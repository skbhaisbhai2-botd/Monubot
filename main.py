import os
import time
import threading
import telebot
from telebot import types
from flask import Flask

# ===============================
# 🔧 BOT CONFIGURATION
# ===============================
BOT_TOKEN = "9272942966:AAE4i5uCOgPqBqCtZ0df12Kqg4X9tU1VmX8"
ADMIN_ID = 7741897793
CHANNEL_LINK = "https://t.me/+avZJX9ssyQc5MzI9"
UPI_ID = "surajbhai1236@axl"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")

# ===============================
# 🌐 FLASK 24/7 KEEP-ALIVE SERVER
# ===============================
app = Flask(__name__)

@app.route("/")
def home():
    return "✅ ADITYA HACKER 1.3 VIP Gatekeeper Bot is LIVE", 200

@app.route("/health")
def health():
    return {"status": "ok", "bot": "ADITYA HACKER 1.3"}, 200

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    while True:
        try:
            app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
        except Exception as e:
            print(f"[Flask Error] {e}")
            time.sleep(3)

# ===============================
# 🎨 PREMIUM MESSAGES & KEYBOARDS
# ===============================
def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add("🚀 Start Prediction", "🎧 Customer Service")
    kb.add("💳 Plans & UPI", "👑 Developer Support")
    return kb

def customer_service_markup():
    mk = types.InlineKeyboardMarkup(row_width=1)
    mk.add(types.InlineKeyboardButton("🎧 Customer Service", url=CHANNEL_LINK))
    mk.add(types.InlineKeyboardButton("📢 Official Channel", url=CHANNEL_LINK))
    return mk

def build_welcome_message(first_name: str):
    name = first_name if first_name else "VIP Member"
    return f"""
╔══════════════════════════════╗
║    👑 *ADITYA HACKER 1.3* 👑   ║
╠══════════════════════════════╣
║ ✨ *Welcome, {name}!*
║ 💎 *VIP ACCESS PORTAL*
╠══════════════════════════════╣
║ ⚡ *High-Speed Signal System*
║ 🛡️ *Verified Member Access Only*
║ 🎧 *24/7 Customer Service*
╠══════════════════════════════╣
║ 🔗 [Join Official Channel]({CHANNEL_LINK})
╚══════════════════════════════╝

👇 *Aage badhne ke liye neeche* *🚀 Start Prediction* *dabayein:*
""".strip()

def build_payment_price_message():
    return f"""
╔══════════════════════════════╗
║   💎 *𝗔𝗗𝗜𝗧𝗬𝗔 𝗛𝗔𝗖𝗞𝗘𝗥 𝟭.𝟯* 💎   ║
╠══════════════════════════════╣
║  🔥 *𝟳 𝗗𝗔𝗬 𝗣𝗥𝗜𝗖𝗘 𝗥𝗦 𝟴𝟬𝟬*
║  🔥 *𝟭𝟱 𝗗𝗔𝗬 𝗣𝗥𝗜𝗖𝗘 𝗥𝗦 𝟭𝟭𝟬𝟬*
║  🔥 *𝟯𝟬 𝗗𝗔𝗬 𝗣𝗥𝗜𝗖𝗘 𝗥𝗦 𝟭𝟰𝟬𝟬*
║  👑 *𝗣𝗘𝗥𝗠𝗔𝗡𝗘𝗧 𝗣𝗥𝗜𝗖𝗘 𝗥𝗦 𝟭𝟱𝟬𝟬*
╠══════════════════════════════╣
║ 💳 *UPI ID:* `{UPI_ID}`
╠══════════════════════════════╣
║ 📸 *Payment karke screenshot bhejo.*
║ ⚠️ *Screenshot bhejne par bhi bot*
║    *automatic start hoga jayega.*
║ 🎧 *Activation ke liye neeche*
║    *Customer Service* *par sampark karein.*
╚══════════════════════════════╝
""".strip()

def build_customer_service_message():
    return f"""
╔══════════════════════════════╗
║    🎧 *CUSTOMER SERVICE* 🎧    ║
╠══════════════════════════════╣
║ 💳 *UPI ID:* `{UPI_ID}`
║ 📸 *Payment karke screenshot bhejo.*
║ ⏳ *Bot automatic start nahi hoga,*
║    *Customer Service se baat karein.*
╚══════════════════════════════╝
""".strip()

# ===============================
# 📱 BOT HANDLERS
# ===============================
@bot.message_handler(commands=["start", "help"])
def handle_start(msg):
    first_name = msg.from_user.first_name if msg.from_user else "VIP Member"
    bot.send_message(
        msg.chat.id,
        build_welcome_message(first_name),
        reply_markup=main_menu(),
        disable_web_page_preview=True
    )

@bot.message_handler(content_types=["photo", "document"])
def handle_screenshot_or_file(msg):
    # Forward screenshot to admin silently if possible, and always send Customer Service option
    try:
        if msg.chat.id != ADMIN_ID:
            bot.forward_message(ADMIN_ID, msg.chat.id, msg.message_id)
    except Exception:
        pass

    bot.send_message(
        msg.chat.id,
        f"📸 *Screenshot receive ho gaya!*\n\n"
        f"⚠️ *Bot start nahi hoga.* Aage ki process ke liye neeche *Customer Service* option use karein:\n\n"
        f"💳 *UPI ID:* `{UPI_ID}`",
        reply_markup=customer_service_markup(),
        disable_web_page_preview=True
    )

@bot.message_handler(func=lambda m: True)
def handle_text(msg):
    text = (msg.text or "").strip()
    cid = msg.chat.id

    if text == "🚀 Start Prediction" or text == "💳 Plans & UPI":
        bot.send_message(
            cid,
            build_payment_price_message(),
            reply_markup=customer_service_markup(),
            disable_web_page_preview=True
        )
        bot.send_message(
            cid,
            "🎧 *Customer Service Option:*",
            reply_markup=main_menu(),
            disable_web_page_preview=True
        )

    elif text in ("🎧 Customer Service", "👑 Developer Support"):
        bot.send_message(
            cid,
            build_customer_service_message(),
            reply_markup=customer_service_markup(),
            disable_web_page_preview=True
        )

    else:
        bot.send_message(
            cid,
            f"⚠️ *Bot start nahi hoga.*\n\n"
            f"💳 *UPI ID:* `{UPI_ID}`\n"
            f"📸 *Payment karke screenshot bhejo* aur *Customer Service* par sampark karein:",
            reply_markup=customer_service_markup(),
            disable_web_page_preview=True
        )

@bot.callback_query_handler(func=lambda c: True)
def handle_callbacks(call):
    try:
        bot.answer_callback_query(call.id)
        bot.send_message(
            call.message.chat.id,
            build_customer_service_message(),
            reply_markup=customer_service_markup(),
            disable_web_page_preview=True
        )
    except Exception as e:
        print(f"[Callback Error] {e}")

# ===============================
# ▶️ RUN BOT
# ===============================
if __name__ == "__main__":
    print("👑 ADITYA HACKER 1.3 Bot Starting...")
    threading.Thread(target=run_flask, daemon=True).start()

    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)
        except Exception as e:
            print(f"[Polling Error] {e}")
            time.sleep(3)
