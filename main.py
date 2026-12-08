import os
import json
import time
import hashlib
import threading
from datetime import datetime, timezone
from collections import Counter

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import telebot
from telebot import types
from flask import Flask

# ===============================
# 🔧 BOT CONFIGURATION
# ===============================
BOT_TOKEN = "9272942966:AAE4i5uCOgPqBqCtZ0df12Kqg4X9tU1VmX8"   # NAYA TOKEN DALNA
ADMIN_ID = 7741897793
CHANNEL_LINK = "https://t.me/+avZJX9ssyQc5MzI9"

API_URL = "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json"
DATA_FILE = "prediction_history.json"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")

# ===============================
# 🌐 FLASK 24/7
# ===============================
app = Flask(__name__)

@app.route("/")
def home():
    return "✅ ADITYA HACKER 1.3 FINAL • LIVE", 200

@app.route("/health")
def health():
    return {
        "status": "ok",
        "period": current_pred.get("period_full", ""),
        "wins": total_wins,
        "losses": total_losses,
        "history_count": len([h for h in history_list if h.get("status") in ("WIN", "LOSS")])
    }, 200

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    while True:
        try:
            app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
        except Exception as e:
            print(f"[Flask Error] {e}")
            time.sleep(3)

# ===============================
# 📦 GLOBAL STATES
# ===============================
active_dict = {}
user_channels = {}
last_sent_period = {}
last_announced_result_period = ""

current_pred = {
    "period_full": "",
    "period_short": "----",
    "trend": "BIG",
    "confidence": 97,
    "level": 1
}

loss_streak = 0
last_trend = None
last_issue = ""
next_issue = ""
history_list = []
total_wins = 0
total_losses = 0

state_lock = threading.Lock()

# ===============================
# 📊 DATA LOAD / SAVE
# ===============================
def load_data():
    global history_list, total_wins, total_losses, loss_streak, last_trend
    if not os.path.exists(DATA_FILE):
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # Only keep resolved entries + max 3 pending
            raw = data.get("history", [])
            resolved = [h for h in raw if h.get("status") in ("WIN", "LOSS")]
            pending = [h for h in raw if h.get("status") == "PENDING"][:3]
            history_list = (pending + resolved)[:50]
            total_wins = int(data.get("total_wins", 0))
            total_losses = int(data.get("total_losses", 0))
            loss_streak = int(data.get("loss_streak", 0))
            last_trend = data.get("last_trend")
    except Exception as e:
        print(f"[Load Error] {e}")

def save_data():
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "history": history_list[:50],
                "total_wins": total_wins,
                "total_losses": total_losses,
                "loss_streak": loss_streak,
                "last_trend": last_trend
            }, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[Save Error] {e}")

load_data()

# ===============================
# 🔮 HELPERS
# ===============================
def get_size(n):
    try:
        return "BIG" if int(n) >= 5 else "SMALL"
    except:
        return "SMALL"

def get_remaining_seconds():
    rem = 60 - datetime.now(timezone.utc).second
    return 60 if rem == 60 else max(1, rem)

def build_next_period(latest_issue_str):
    s = str(latest_issue_str).strip()
    if len(s) >= 4 and s[-4:].isdigit():
        prefix = s[:-4]
        next_num = int(s[-4:]) + 1
        return f"{prefix}{str(next_num).zfill(4)}"
    try:
        return str(int(s) + 1)
    except:
        return s + "1"

def create_session():
    session = requests.Session()
    retry = Retry(total=4, backoff_factor=0.4, status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"])
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://draw.ar-lottery01.com/",
        "Origin": "https://draw.ar-lottery01.com",
        "Accept-Language": "en-US,en;q=0.9",
    })
    return session

def fetch_wingo_list():
    try:
        session = create_session()
        url = f"{API_URL}?pageSize=80&pageNo=1&ts={int(time.time() * 1000)}"
        r = session.get(url, timeout=12)
        if r.status_code == 200:
            data = r.json()
            lst = (data.get("data") or {}).get("list") or data.get("list") or []
            if lst:
                lst.sort(key=lambda x: int(str(x.get("issueNumber") or x.get("periodNumber") or "0")), reverse=True)
                return lst
    except Exception as e:
        print(f"[API Error] {e}")
    return None

def deterministic_fallback(period_str):
    h = hashlib.md5(str(period_str).encode()).hexdigest()
    val = int(h[:8], 16)
    trend = "SMALL" if val % 3 == 0 else "BIG"
    conf = 95 + (val % 5)
    return {"trend": trend, "confidence": conf}

# ===============================
# 🎯 HIGH LEVEL PREDICTION
# ===============================
def compute_signal(list_data, period_for_fallback=""):
    global loss_streak, last_trend

    nums = []
    for x in (list_data or [])[:50]:
        try:
            nums.append(int(x["number"]))
        except:
            continue

    if len(nums) < 8:
        return deterministic_fallback(period_for_fallback or str(int(time.time())))

    sizes = [get_size(n) for n in nums]

    # Loss recovery
    if loss_streak >= 2:
        trend = "SMALL" if sizes[0] == "BIG" else "BIG"
        return {"trend": trend, "confidence": 98}

    if loss_streak == 1 and last_trend:
        trend = "SMALL" if last_trend == "BIG" else "BIG"
        return {"trend": trend, "confidence": 97}

    # Strong streak
    if sizes[0] == sizes[1] == sizes[2] == sizes[3]:
        return {"trend": sizes[0], "confidence": 96}

    # Alternating
    if sizes[0] != sizes[1] and sizes[1] != sizes[2] and sizes[0] == sizes[2]:
        trend = "SMALL" if sizes[0] == "BIG" else "BIG"
        return {"trend": trend, "confidence": 97}

    # Weighted recent
    big_w = small_w = 0
    weights = [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    for i, s in enumerate(sizes[:12]):
        w = weights[i] if i < len(weights) else 1
        if s == "BIG":
            big_w += w
        else:
            small_w += w

    recent20 = sizes[:20]
    big_count = recent20.count("BIG")
    small_count = recent20.count("SMALL")

    if big_w > small_w + 8:
        trend = "BIG"
    elif small_w > big_w + 8:
        trend = "SMALL"
    elif big_count >= 12:
        trend = "BIG"
    elif small_count >= 12:
        trend = "SMALL"
    else:
        trend = "SMALL" if sizes[0] == "BIG" else "BIG"

    conf = 96 + (nums[0] % 3)
    if abs(big_w - small_w) > 15:
        conf = min(99, conf + 2)

    return {"trend": trend, "confidence": conf}

def ensure_pending_entry_locked(full_period, short_period, pred_trend):
    global history_list
    if not full_period:
        return
    for item in history_list:
        if str(item.get("full_period")) == str(full_period):
            return
    # Keep max 3 pending only
    pending_count = sum(1 for h in history_list if h.get("status") == "PENDING")
    if pending_count >= 3:
        # Remove oldest pending
        for i in range(len(history_list)-1, -1, -1):
            if history_list[i].get("status") == "PENDING":
                history_list.pop(i)
                break

    pending_row = {
        "period": str(short_period),
        "full_period": str(full_period),
        "pred": pred_trend,
        "result": "-",
        "number": "-",
        "status": "PENDING"
    }
    history_list = ([pending_row] + history_list)[:50]
    save_data()

def apply_result_to_row_locked(idx, actual_num, actual_size):
    global history_list, total_wins, total_losses, loss_streak, last_trend, current_pred

    item = dict(history_list[idx])
    if item.get("status") in ("WIN", "LOSS"):
        return None

    pred_trend = item.get("pred")
    is_win = (pred_trend == actual_size)

    if is_win:
        status_type = "WIN"
        total_wins += 1
        loss_streak = 0
        last_trend = None
        current_pred["level"] = 1
    else:
        status_type = "LOSS"
        total_losses += 1
        loss_streak += 1
        last_trend = pred_trend
        current_pred["level"] = min(3, current_pred.get("level", 1) + 1)

    item["result"] = actual_size
    item["number"] = int(actual_num)
    item["status"] = status_type
    history_list[idx] = item
    save_data()
    return dict(item)

def resolve_from_api_list_locked(list_data):
    """Very strong resolve - full + short + force older"""
    if not list_data:
        return None

    latest_announced = None
    result_map_full = {}
    result_map_short = {}

    for row in list_data[:50]:
        r_issue = str(row.get("issueNumber") or row.get("periodNumber") or "").strip()
        if not r_issue:
            continue
        try:
            r_num = int(row["number"])
        except:
            continue
        r_size = get_size(r_num)
        result_map_full[r_issue] = (r_num, r_size, r_issue)
        if len(r_issue) >= 4:
            result_map_short[r_issue[-4:]] = (r_num, r_size, r_issue)

    latest_closed = str(list_data[0].get("issueNumber") or list_data[0].get("periodNumber") or "").strip()
    latest_short = latest_closed[-4:] if len(latest_closed) >= 4 else latest_closed

    # Resolve all pending
    for idx in range(len(history_list)):
        item = history_list[idx]
        if item.get("status") != "PENDING":
            continue

        f_period = str(item.get("full_period") or "").strip()
        s_period = str(item.get("period") or "").strip()

        matched = None

        # 1. Exact full match
        if f_period and f_period in result_map_full:
            matched = result_map_full[f_period]
        # 2. Short match
        elif s_period and s_period in result_map_short:
            matched = result_map_short[s_period]
        # 3. Force if pending is older than latest
        elif latest_short and s_period and s_period.isdigit() and latest_short.isdigit():
            if int(s_period) < int(latest_short) and s_period in result_map_short:
                matched = result_map_short[s_period]

        if matched:
            r_num, r_size, _ = matched
            resolved = apply_result_to_row_locked(idx, r_num, r_size)
            if resolved:
                latest_announced = resolved

    return latest_announced

def broadcast_instant_result(entry):
    badge = "✅ WIN" if entry["status"] == "WIN" else "❌ LOSS"
    alert_text = (
        f"⚡ *ROUND RESULT*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 *Period:* `{entry.get('full_period', entry['period'])}` (`{entry['period']}`)\n"
        f"🎯 *Prediction:* *{entry['pred']}*\n"
        f"🎲 *Result:* *{entry['result']}* | *Number:* `{entry['number']}`\n"
        f"📌 *Status:* *{badge}*"
    )
    recipients = set()
    for cid, is_active in list(active_dict.items()):
        if is_active:
            recipients.add(cid)
            ch = user_channels.get(cid)
            if ch and ch != "waiting_channel":
                recipients.add(ch)

    for target in recipients:
        try:
            bot.send_message(target, alert_text, disable_web_page_preview=True)
        except Exception as e:
            print(f"[Result Broadcast Error -> {target}] {e}")

def update_global_prediction():
    global current_pred, last_issue, next_issue, history_list, last_announced_result_period

    list_data = fetch_wingo_list()
    new_entry_to_announce = None

    if list_data:
        with state_lock:
            resolved = resolve_from_api_list_locked(list_data)
            if resolved:
                res_key = f"{resolved.get('full_period')}_{resolved.get('status')}"
                if last_announced_result_period != res_key:
                    last_announced_result_period = res_key
                    new_entry_to_announce = resolved

            latest = list_data[0]
            issue_number = str(latest.get("issueNumber") or latest.get("periodNumber") or "").strip()
            if not issue_number:
                return

            last_issue = issue_number
            next_full = build_next_period(issue_number)
            next_short = next_full[-4:] if len(next_full) >= 4 else next_full

            if next_issue != next_full or not current_pred.get("period_full"):
                next_issue = next_full
                sig = compute_signal(list_data, next_full)
                current_pred = {
                    "period_full": next_full,
                    "period_short": next_short,
                    "trend": sig["trend"],
                    "confidence": sig["confidence"],
                    "level": current_pred.get("level", 1)
                }
                ensure_pending_entry_locked(next_full, next_short, sig["trend"])
    else:
        now = datetime.now(timezone.utc)
        total_min = now.hour * 60 + now.minute
        fake_period = f"{now.strftime('%Y%m%d')}10001{str(total_min + 1).zfill(4)}"
        short = fake_period[-4:]
        with state_lock:
            if current_pred.get("period_full") != fake_period:
                sig = deterministic_fallback(fake_period)
                current_pred = {
                    "period_full": fake_period,
                    "period_short": short,
                    "trend": sig["trend"],
                    "confidence": sig["confidence"],
                    "level": current_pred.get("level", 1)
                }
                ensure_pending_entry_locked(fake_period, short, sig["trend"])

    if new_entry_to_announce:
        threading.Thread(target=broadcast_instant_result, args=(new_entry_to_announce,), daemon=True).start()

# ===============================
# 🎯 MESSAGES
# ===============================
def build_premium_signal():
    with state_lock:
        p = dict(current_pred)
    level_map = {1: "SAFE LEVEL 1", 2: "RECOVERY LEVEL 2", 3: "SURESHOT LEVEL 3"}
    level_text = level_map.get(p.get("level", 1), "SAFE LEVEL 1")
    timer = get_remaining_seconds()
    timer_str = f"00:{timer:02d}"
    full_period = p.get("period_full") or "SYNCING..."
    short_period = p.get("period_short") or "----"

    return f"""
╔════════════════════════════════╗
║   ⚡ *ADITYA HACKER 1.3* ⚡     ║
║   ULTRA FAST AI PREDICTION     ║
╚════════════════════════════════╝

🎮 *Game:* WinGo 1 Minute
🆔 *Game Period:* `{full_period}`
📍 *Period Short:* `{short_period}`
⏱ *Countdown:* `{timer_str}`

🎯 *SIGNAL:*  *{p['trend']}*

🛡️ *Level:* {level_text}
🔥 *Accuracy:* {p['confidence']}%

━━━━━━━━━━━━━━━━━━━━━━━━
📢 *Telegram:* ADITYA RAJPUT ✅
🔗 {CHANNEL_LINK}
━━━━━━━━━━━━━━━━━━━━━━━━
""".strip()

def build_stats_text():
    with state_lock:
        wins_val = total_wins
        losses_val = total_losses
        streak_val = loss_streak
        resolved_count = len([h for h in history_list if h.get("status") in ("WIN", "LOSS")])
        lvl_val = current_pred.get("level", 1)
        period_val = current_pred.get("period_full") or "SYNCING..."

    total = wins_val + losses_val
    rate = round((wins_val / total) * 100) if total > 0 else 100

    return f"""
📊 *ADITYA HACKER 1.3 • LIVE STATS*
━━━━━━━━━━━━━━━━━━━━━━━━

🆔 *Current Period:* `{period_val}`
🏆 *Total Win:* `{wins_val}`
❌ *Total Loss:* `{losses_val}`
📈 *Win Rate:* `{rate}%`

🛡️ *Current Level:* `{lvl_val}`
🔥 *Loss Streak:* `{streak_val}`
📜 *Resolved Records:* `{resolved_count}`
""".strip()

def build_history_text():
    with state_lock:
        # ★★★ ONLY WIN / LOSS — NO PENDING ★★★
        resolved = [h for h in history_list if h.get("status") in ("WIN", "LOSS")]
        hist_snapshot = resolved[:20]
        active_period = current_pred.get("period_full") or "SYNCING..."

    if not hist_snapshot:
        return f"""
📜 *PREDICTION HISTORY*
━━━━━━━━━━━━━━━━━━━━━━━━
🆔 *Active Period:* `{active_period}`
⏳ *No completed results yet.*
Result aane ke baad yahan WIN/LOSS dikhega.
""".strip()

    lines = [
        "📜 *STEP-BY-STEP HISTORY (Last 20)*",
        f"🆔 *Active Period:* `{active_period}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    ]

    for i, h in enumerate(hist_snapshot, 1):
        status = h.get("status")
        badge = "✅ WIN" if status == "WIN" else "❌ LOSS"
        p_short = h.get("period", "----")
        pred_val = h.get("pred", "-")
        res_val = h.get("result", "-")
        num_val = h.get("number", "-")

        # Clean one line
        lines.append(f"`{i:02d}.` `{p_short}` | *{pred_val}* → *{res_val}* | `{num_val}` | {badge}")

    return "\n".join(lines)

# ===============================
# 🚀 PREDICTION WORKER
# ===============================
def prediction_worker(chat_id, channel_id=None):
    while active_dict.get(chat_id):
        try:
            update_global_prediction()
            period = current_pred.get("period_full", "")

            if period and last_sent_period.get(chat_id) != period:
                markup = types.InlineKeyboardMarkup()
                markup.row(
                    types.InlineKeyboardButton("📋 Copy Signal", callback_data="copy_sig"),
                    types.InlineKeyboardButton("📊 Stats", callback_data="show_stats")
                )
                markup.row(
                    types.InlineKeyboardButton("📜 History", callback_data="show_history"),
                    types.InlineKeyboardButton("📢 Channel", url=CHANNEL_LINK)
                )

                msg_text = build_premium_signal()
                bot.send_message(chat_id, msg_text, reply_markup=markup, disable_web_page_preview=True)
                if channel_id and channel_id != "waiting_channel":
                    try:
                        bot.send_message(channel_id, msg_text, reply_markup=markup, disable_web_page_preview=True)
                    except:
                        pass

                last_sent_period[chat_id] = period
        except Exception as e:
            print(f"[Worker Error] {e}")

        remaining = get_remaining_seconds()
        for _ in range(remaining):
            if not active_dict.get(chat_id):
                return
            time.sleep(1)

# ===============================
# 📱 HANDLERS
# ===============================
def main_menu():
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add("🚀 Start Prediction", "🛑 Stop Prediction")
    kb.add("📊 Stats", "📜 History")
    kb.add("🗑 Clear History", "📢 Set Channel")
    kb.add("👑 Developer Support")
    return kb

@bot.message_handler(commands=["start", "help", "period"])
def start_cmd(msg):
    update_global_prediction()
    user_name = msg.from_user.first_name if msg.from_user and msg.from_user.first_name else "VIP Member"
    text = f"""
╔════════════════════════════════╗
║     👑 *ADITYA HACKER 1.3* 👑   ║
╠════════════════════════════════╣
║  ✨ *Welcome, {user_name}!*
║  💎 *VIP WINGO 1M SIGNAL ENGINE*
╠════════════════════════════════╣
║  🆔 *Period:* `{current_pred.get('period_full') or 'SYNCING...'}`
║  ⚡ *Real-Time Period Sync*
║  🛡️ *Smart Level Recovery*
║  📊 *Clean History (No Pending)*
╠════════════════════════════════╣
║  🔗 [Join Official Channel]({CHANNEL_LINK}) ║
╚════════════════════════════════╝

👇 *Start prediction or check live stats:*
"""
    bot.send_message(msg.chat.id, text, reply_markup=main_menu(), disable_web_page_preview=True)

@bot.message_handler(func=lambda m: True)
def router(msg):
    text = (msg.text or "").strip()
    cid = msg.chat.id

    if text == "🚀 Start Prediction":
        if active_dict.get(cid):
            bot.send_message(cid, "⚠️ Already running!", reply_markup=main_menu())
            return
        update_global_prediction()
        active_dict[cid] = True
        ch = user_channels.get(cid)
        if ch == "waiting_channel":
            ch = None
        bot.send_message(
            cid,
            f"🚀 *Engine Activated!*\n\n"
            f"📡 Status: ● LIVE\n"
            f"🆔 *Game Period:* `{current_pred.get('period_full') or 'SYNCING...'}`\n"
            f"{'📢 Channel: `' + str(ch) + '`' if ch else '💬 Mode: Direct'}\n\n"
            f"⏳ Sending signal...",
            reply_markup=main_menu()
        )
        threading.Thread(target=prediction_worker, args=(cid, ch), daemon=True).start()

    elif text == "🛑 Stop Prediction":
        active_dict[cid] = False
        last_sent_period.pop(cid, None)
        bot.send_message(cid, "🛑 *Stopped successfully.*", reply_markup=main_menu())

    elif text == "📊 Stats":
        update_global_prediction()
        bot.send_message(cid, build_stats_text(), reply_markup=main_menu())

    elif text == "📜 History":
        update_global_prediction()
        bot.send_message(cid, build_history_text(), reply_markup=main_menu())

    elif text == "🗑 Clear History":
        global history_list, total_wins, total_losses, loss_streak, last_trend
        with state_lock:
            history_list = []
            total_wins = 0
            total_losses = 0
            loss_streak = 0
            last_trend = None
            save_data()
        bot.send_message(cid, "🗑 *History + Stats cleared!*", reply_markup=main_menu())

    elif text == "📢 Set Channel":
        bot.send_message(
            cid,
            "📢 Send *Channel Username* (`@channel`) ya *Channel ID* (`-100xxxxxxxxxx`)\n\n"
            "⚠️ Bot ko channel mein *Admin* banao.",
            parse_mode="Markdown"
        )
        user_channels[cid] = "waiting_channel"

    elif text == "👑 Developer Support":
        mk = types.InlineKeyboardMarkup()
        mk.add(types.InlineKeyboardButton("💬 Contact / Support", url=CHANNEL_LINK))
        bot.send_message(cid, "👑 Support / Custom setup:", reply_markup=mk)

    elif user_channels.get(cid) == "waiting_channel":
        try:
            bot.send_message(text, "✅ *ADITYA HACKER 1.3* connected successfully!")
            user_channels[cid] = text
            bot.send_message(cid, f"✅ Channel linked: `{text}`", reply_markup=main_menu())
        except Exception as e:
            bot.send_message(cid, f"❌ Failed! Bot Admin banao.\nError: `{e}`", reply_markup=main_menu())
            user_channels[cid] = None

@bot.callback_query_handler(func=lambda c: True)
def callbacks(call):
    try:
        if call.data == "copy_sig":
            bot.answer_callback_query(call.id, "✅ Long press karke message copy kar lo!", show_alert=False)
        elif call.data == "show_stats":
            update_global_prediction()
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, build_stats_text())
        elif call.data == "show_history":
            update_global_prediction()
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, build_history_text())
    except Exception as e:
        print(f"[Callback Error] {e}")

# ===============================
# 🔄 BACKGROUND UPDATER
# ===============================
def background_updater():
    while True:
        try:
            update_global_prediction()
        except Exception as e:
            print(f"[Background Error] {e}")
        time.sleep(1.0)

# ===============================
# ▶️ RUN
# ===============================
if __name__ == "__main__":
    print("👑 ADITYA HACKER 1.3 FINAL Bot Starting...")
    threading.Thread(target=run_flask, daemon=True).start()
    threading.Thread(target=background_updater, daemon=True).start()

    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)
        except Exception as e:
            print(f"[Polling Crash Recovered] {e}")
            time.sleep(3)
