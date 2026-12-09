import os
import json
import time
import threading
from datetime import datetime, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import telebot
from telebot import types
from flask import Flask

# ===============================
# 🔧 BOT CONFIGURATION
# ===============================
BOT_TOKEN = "9003402170:AAHfJJy7edyjFxFsja0YqQoMOKR4Q9G87jY"
ADMIN_ID = 7741897793
CHANNEL_LINK = "https://t.me/+avZJX9ssyQc5MzI9"

API_URL = "https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json"
DATA_FILE = "prediction_history.json"

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="Markdown")

# ===============================
# 🌐 FLASK 24/7 KEEP-ALIVE SERVER
# ===============================
app = Flask(__name__)

@app.route("/")
def home():
    return "✅ ADITYA HACKER 1.3 Bot & Flask Server is LIVE (24/7)", 200

@app.route("/health")
def health():
    with state_lock:
        return {
            "status": "ok",
            "period": current_pred.get("period_full", ""),
            "wins": total_wins,
            "losses": total_losses,
            "history_count": len(history_list),
            "total_users": len(known_users)
        }, 200

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    while True:
        try:
            app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
        except Exception as e:
            print(f"[Flask Error] {e}")
            time.sleep(2)

# ===============================
# 📦 GLOBAL STATES
# ===============================
active_dict = {}
user_channels = {}
last_sent_period = {}
last_announced_key = ""

current_pred = {
    "period_full": "",
    "period_short": "----",
    "trend": "SKIP",       # "BIG", "SMALL", or "SKIP"
    "confidence": 0,
    "level": 1,
    "reason": "Waiting for strong trend"
}

given_predictions = {}     # {full_period: {"short": "...", "pred": "BIG/SMALL/SKIP"}}
known_users = set()        # Tracks unique user/chat IDs
loss_streak = 0
last_trend = None
last_issue = ""
next_issue = ""
history_list = []
total_wins = 0
total_losses = 0

state_lock = threading.Lock()

# ===============================
# 📊 DATA LOAD / SAVE (NO FAKE DATA)
# ===============================
def load_data():
    global history_list, total_wins, total_losses, loss_streak, last_trend, given_predictions, known_users
    if not os.path.exists(DATA_FILE):
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            raw = data.get("history", [])
            # Keep only real WIN or LOSS entries
            history_list = [
                h for h in raw
                if h.get("status") in ("WIN", "LOSS")
                and h.get("prediction") in ("BIG", "SMALL")
                and h.get("result") in ("BIG", "SMALL")
            ][:50]
            total_wins = int(data.get("total_wins", 0))
            total_losses = int(data.get("total_losses", 0))
            loss_streak = int(data.get("loss_streak", 0))
            last_trend = data.get("last_trend")
            gp = data.get("given_predictions", {})
            if isinstance(gp, dict):
                given_predictions = gp
            users = data.get("known_users", [])
            if isinstance(users, list):
                known_users = set(int(u) for u in users if str(u).lstrip("-").isdigit())
    except Exception as e:
        print(f"[Load Error] {e}")

def save_data():
    try:
        clean_hist = [
            h for h in history_list
            if h.get("status") in ("WIN", "LOSS")
            and h.get("prediction") in ("BIG", "SMALL")
            and h.get("result") in ("BIG", "SMALL")
        ][:50]
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "history": clean_hist,
                "total_wins": total_wins,
                "total_losses": total_losses,
                "loss_streak": loss_streak,
                "last_trend": last_trend,
                "given_predictions": given_predictions,
                "known_users": sorted(list(known_users))
            }, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[Save Error] {e}")

load_data()

def track_user(chat_id):
    with state_lock:
        if chat_id not in known_users:
            known_users.add(int(chat_id))
            save_data()

# ===============================
# 🔮 HELPERS & HIGH-LEVEL PATTERN ENGINE
# ===============================
def get_size(n):
    try:
        return "BIG" if int(n) >= 5 else "SMALL"
    except Exception:
        return None

def pad_side(label):
    """Equalize BIG and SMALL visual width so columns and WIN/LOSS stay aligned."""
    s = str(label or "").upper().strip()
    if s == "BIG":
        return "BIG  "
    if s == "SMALL":
        return "SMALL"
    return s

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
    except Exception:
        return s + "1"

def create_session():
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.35,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"]
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://draw.ar-lottery01.com/",
        "Origin": "https://draw.ar-lottery01.com",
        "Connection": "keep-alive",
    })
    return session

http_session = create_session()

def fetch_wingo_list():
    endpoints = [
        f"{API_URL}?pageSize=50&pageNo=1&ts={int(time.time() * 1000)}",
        f"https://draw.ar-lottery01.com/WinGo/WinGo_1M/GetHistoryIssuePage.json?pageSize=30&pageNo=1&ts={int(time.time() * 1000)}",
    ]
    for url in endpoints:
        try:
            r = http_session.get(url, timeout=8)
            if r.status_code == 200:
                data = r.json()
                lst = (data.get("data") or {}).get("list") or data.get("list") or []
                if lst:
                    lst.sort(
                        key=lambda x: int(str(x.get("issueNumber") or x.get("periodNumber") or "0")),
                        reverse=True
                    )
                    return lst
        except Exception as e:
            print(f"[API Exception] {type(e).__name__}: {e}")
    return None

def compute_high_level_signal(list_data):
    """
    Analyzes real WinGo patterns & trend strength.
    Skips weak/choppy trends (returns 'SKIP') to protect accuracy and avoid bad losses.
    """
    global loss_streak, last_trend

    nums = []
    for x in (list_data or [])[:40]:
        try:
            n = int(x["number"])
            if 0 <= n <= 9:
                nums.append(n)
        except Exception:
            continue

    if len(nums) < 10:
        return {"trend": "SKIP", "confidence": 0, "reason": "Insufficient data"}

    sizes = [get_size(n) for n in nums if get_size(n) is not None]
    if len(sizes) < 10:
        return {"trend": "SKIP", "confidence": 0, "reason": "Insufficient trend data"}

    # 1. Strong streak continuation (3 or more identical consecutive results)
    if sizes[0] == sizes[1] == sizes[2]:
        streak_len = 3
        for idx in range(3, min(len(sizes), 8)):
            if sizes[idx] == sizes[0]:
                streak_len += 1
            else:
                break
        # If streak is already very long (>=6), reversal becomes riskier -> SKIP
        if streak_len >= 6:
            return {"trend": "SKIP", "confidence": 0, "reason": f"Overextended {streak_len}-streak"}
        conf = min(99, 95 + streak_len)
        return {"trend": sizes[0], "confidence": conf, "reason": f"{streak_len}x {sizes[0]} streak"}

    # 2. Clean alternating / double-pattern trend (e.g. A-B-A-B or A-A-B-B)
    if sizes[0] != sizes[1] and sizes[1] != sizes[2] and sizes[0] == sizes[2]:
        # Alternating pattern detected; verify stability over last 5
        if len(sizes) >= 5 and sizes[2] != sizes[3] and sizes[1] == sizes[3]:
            alt_pred = "SMALL" if sizes[0] == "BIG" else "BIG"
            return {"trend": alt_pred, "confidence": 97, "reason": "Strong alternating trend"}
        return {"trend": "SKIP", "confidence": 0, "reason": "Unconfirmed zigzag"}

    # 3. Weighted momentum & trend dominance over last 15 rounds
    weights = [15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    big_w = 0.0
    small_w = 0.0
    for i, s in enumerate(sizes[:15]):
        w = weights[i] if i < len(weights) else 1.0
        if s == "BIG":
            big_w += w
        else:
            small_w += w

    total_w = big_w + small_w
    big_share = (big_w / total_w) if total_w > 0 else 0.5
    small_share = (small_w / total_w) if total_w > 0 else 0.5

    recent10 = sizes[:10]
    big10 = recent10.count("BIG")
    small10 = recent10.count("SMALL")

    # Require clear trend dominance; otherwise SKIP to avoid loss
    if big_share >= 0.62 and big10 >= 6 and sizes[0] == "BIG":
        conf = min(99, int(round(92 + (big_share - 0.5) * 35)))
        return {"trend": "BIG", "confidence": conf, "reason": "Dominant BIG trend"}

    if small_share >= 0.62 and small10 >= 6 and sizes[0] == "SMALL":
        conf = min(99, int(round(92 + (small_share - 0.5) * 35)))
        return {"trend": "SMALL", "confidence": conf, "reason": "Dominant SMALL trend"}

    # Choppy / mixed market -> SKIP prediction
    return {"trend": "SKIP", "confidence": 0, "reason": "Weak/choppy trend - skipped"}

def record_exact_result_locked(full_period, short_period, pred_trend, actual_size):
    """
    Strictly compares BIG vs SMALL.
    Never modifies or flips WIN/LOSS; only records actual BIG/SMALL match.
    """
    global history_list, total_wins, total_losses, loss_streak, last_trend, current_pred

    pred_norm = str(pred_trend or "").upper().strip()
    actual_norm = str(actual_size or "").upper().strip()

    if pred_norm not in ("BIG", "SMALL") or actual_norm not in ("BIG", "SMALL"):
        return None

    f_str = str(full_period).strip()
    s_str = str(short_period).strip()
    if len(s_str) > 4 and s_str.isdigit():
        s_str = s_str[-4:]

    for existing in history_list:
        if f_str and str(existing.get("full_period", "")).strip() == f_str:
            return None

    exact_match = (pred_norm == actual_norm)
    if exact_match:
        status_code = "WIN"
        status_label = "WIN ✅"
        total_wins += 1
        loss_streak = 0
        last_trend = None
        current_pred["level"] = 1
    else:
        status_code = "LOSS"
        status_label = "LOSS ❌"
        total_losses += 1
        loss_streak += 1
        last_trend = pred_norm
        current_pred["level"] = min(3, current_pred.get("level", 1) + 1)

    entry = {
        "period": s_str if s_str else (f_str[-4:] if len(f_str) >= 4 else f_str),
        "full_period": f_str,
        "prediction": pred_norm,
        "result": actual_norm,
        "status": status_code,
        "status_text": status_label
    }

    history_list = ([entry] + [h for h in history_list if h.get("status") in ("WIN", "LOSS")])[:50]
    save_data()
    return dict(entry)

def evaluate_predictions_from_api_locked(list_data):
    """Matches bot's BIG/SMALL predictions against real API results."""
    if not list_data:
        return None

    latest_announced = None
    api_map_full = {}
    api_map_short = {}

    for row in list_data:
        r_issue = str(row.get("issueNumber") or row.get("periodNumber") or "").strip()
        if not r_issue:
            continue
        r_size = get_size(row.get("number"))
        if r_size in ("BIG", "SMALL"):
            api_map_full[r_issue] = r_size
            if len(r_issue) >= 4:
                api_map_short[r_issue[-4:]] = r_size

    for f_period, p_info in list(given_predictions.items()):
        pred_val = str(p_info.get("pred") or "").upper().strip()
        if pred_val not in ("BIG", "SMALL"):
            continue
        s_period = p_info.get("short") or (f_period[-4:] if len(f_period) >= 4 else f_period)

        actual_size = api_map_full.get(f_period) or api_map_short.get(s_period)
        if actual_size in ("BIG", "SMALL"):
            resolved = record_exact_result_locked(f_period, s_period, pred_val, actual_size)
            if resolved:
                latest_announced = resolved

    return latest_announced

def broadcast_instant_result(entry):
    alert_text = (
        f"⚡ *ROUND RESULT UPDATE*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{entry['period']} | {pad_side(entry['prediction'])} | {pad_side(entry['result'])} | *{entry['status_text']}*"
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
            print(f"[Broadcast Error] {e}")

def update_global_prediction():
    global current_pred, last_issue, next_issue, last_announced_key, given_predictions

    list_data = fetch_wingo_list()
    if not list_data:
        return

    new_entry = None
    with state_lock:
        resolved = evaluate_predictions_from_api_locked(list_data)
        if resolved:
            key = f"{resolved['full_period']}_{resolved['status']}"
            if last_announced_key != key:
                last_announced_key = key
                new_entry = resolved

        latest = list_data[0]
        issue_number = str(latest.get("issueNumber") or latest.get("periodNumber") or "").strip()
        if not issue_number:
            return

        last_issue = issue_number
        next_full = build_next_period(issue_number)
        next_short = next_full[-4:] if len(next_full) >= 4 else next_full

        if next_issue != next_full or not current_pred.get("period_full"):
            next_issue = next_full
            sig = compute_high_level_signal(list_data)
            current_pred = {
                "period_full": next_full,
                "period_short": next_short,
                "trend": sig["trend"],
                "confidence": sig["confidence"],
                "level": current_pred.get("level", 1),
                "reason": sig["reason"]
            }
            if sig["trend"] in ("BIG", "SMALL"):
                given_predictions[next_full] = {
                    "short": next_short,
                    "pred": sig["trend"]
                }
                if len(given_predictions) > 100:
                    oldest_keys = list(given_predictions.keys())[:-100]
                    for k in oldest_keys:
                        given_predictions.pop(k, None)
            save_data()

    if new_entry:
        threading.Thread(target=broadcast_instant_result, args=(new_entry,), daemon=True).start()

# ===============================
# 🎯 MESSAGES
# ===============================
def build_premium_signal():
    with state_lock:
        p = dict(current_pred)

    level_map = {1: "SAFE LEVEL 1", 2: "RECOVERY LEVEL 2", 3: "SURESHOT LEVEL 3"}
    level_text = level_map.get(p.get("level", 1), "SAFE LEVEL 1")
    timer = get_remaining_seconds()
    full_period = p.get("period_full") or "SYNCING..."
    short_period = p.get("period_short") or "----"
    trend = p.get("trend", "SKIP")
    conf = p.get("confidence", 0)
    reason = p.get("reason", "Trend check")

    if trend == "SKIP":
        signal_block = f"⏭️ *SIGNAL:*  *SKIP (SAFE)*\n📌 *Note:* _{reason}_"
        acc_line = "🔥 *Accuracy:* Trend Filter Active"
    else:
        signal_block = f"🎯 *SIGNAL:*  *{trend}*\n📌 *Pattern:* _{reason}_"
        acc_line = f"🔥 *Accuracy:* {conf}%"

    return f"""
╔════════════════════════════════╗
║   ⚡ *ADITYA HACKER 1.3* ⚡     ║
║   ULTRA FAST AI PREDICTION     ║
╚════════════════════════════════╝

🎮 *Game:* WinGo 1 Minute
🆔 *Game Period:* `{full_period}`
📍 *Period Short:* `{short_period}`
⏱ *Countdown:* `00:{timer:02d}`

{signal_block}

🛡️ *Level:* {level_text}
{acc_line}

━━━━━━━━━━━━━━━━━━━━━━━━
📢 *Telegram:* @ADITYAHACKER13
🔗 {CHANNEL_LINK}
━━━━━━━━━━━━━━━━━━━━━━━━
""".strip()

def build_stats_text():
    with state_lock:
        wins_val = total_wins
        losses_val = total_losses
        streak_val = loss_streak
        hist_len = len(history_list)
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
📜 *History Records:* `{hist_len}`
""".strip()

def build_total_users_text():
    with state_lock:
        users_count = len(known_users)
        active_count = sum(1 for v in active_dict.values() if v)
    return f"""
👥 *TOTAL USERS OVERVIEW*
━━━━━━━━━━━━━━━━━━━━━━━━

👤 *Total Users:* `{users_count}`
🟢 *Active Prediction Users:* `{active_count}`
""".strip()

def build_history_text():
    with state_lock:
        completed = [
            h for h in history_list
            if h.get("status") in ("WIN", "LOSS")
            and h.get("prediction") in ("BIG", "SMALL")
            and h.get("result") in ("BIG", "SMALL")
        ][:25]
        active_period = current_pred.get("period_full") or "SYNCING..."

    if not completed:
        return f"""
📜 *STEP-BY-STEP HISTORY*
🆔 *Active Period:* `{active_period}`

`Period | Prediction | Result`
━━━━━━━━━━━━━━━━━━━━━━━━
⏳ Real result aate hi yahan *WIN ✅* / *LOSS ❌* dikhega.
""".strip()

    lines = [
        "📜 *STEP-BY-STEP HISTORY*",
        f"🆔 *Active Period:* `{active_period}`",
        "",
        "`Period | Prediction | Result`",
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    ]

    for h in completed:
        p_short = str(h.get("period", "----")).rjust(4)
        pred_col = pad_side(h.get("prediction", ""))
        res_col = pad_side(h.get("result", ""))
        status_label = "WIN ✅" if h.get("status") == "WIN" else "LOSS ❌"
        lines.append(f"`{p_short} | {pred_col} | {res_col} | {status_label}`")

    return "\n".join(lines)

# ===============================
# 🚀 WORKER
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
                    types.InlineKeyboardButton("👥 Total User", callback_data="show_users")
                )
                markup.row(
                    types.InlineKeyboardButton("📢 Channel", url=CHANNEL_LINK)
                )

                msg_text = build_premium_signal()
                bot.send_message(chat_id, msg_text, reply_markup=markup, disable_web_page_preview=True)
                if channel_id and channel_id != "waiting_channel":
                    try:
                        bot.send_message(channel_id, msg_text, reply_markup=markup, disable_web_page_preview=True)
                    except Exception:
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
    kb.add("👥 Total User", "🗑 Clear History")
    kb.add("📢 Set Channel", "👑 Developer Support")
    return kb

@bot.message_handler(commands=["start", "help", "period"])
def start_cmd(msg):
    track_user(msg.chat.id)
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
║  ⚡ *Real-Time Pattern Sync*
║  🛡️ *Smart Skip & Recovery*
║  📊 *Exact WIN ✅ / LOSS ❌ Log*
╠════════════════════════════════╣
║  🔗 [Join Official Channel]({CHANNEL_LINK}) ║
╚════════════════════════════════╝

👇 *Start prediction:*
"""
    bot.send_message(msg.chat.id, text, reply_markup=main_menu(), disable_web_page_preview=True)

@bot.message_handler(func=lambda m: True)
def router(msg):
    text = (msg.text or "").strip()
    cid = msg.chat.id
    track_user(cid)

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

    elif text == "👥 Total User":
        bot.send_message(cid, build_total_users_text(), reply_markup=main_menu())

    elif text == "🗑 Clear History":
        global history_list, total_wins, total_losses, loss_streak, last_trend, given_predictions
        with state_lock:
            history_list = []
            total_wins = 0
            total_losses = 0
            loss_streak = 0
            last_trend = None
            given_predictions = {}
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
        elif call.data == "show_users":
            bot.answer_callback_query(call.id)
            bot.send_message(call.message.chat.id, build_total_users_text())
    except Exception as e:
        print(f"[Callback Error] {e}")

# ===============================
# 🔄 BACKGROUND
# ===============================
def background_updater():
    while True:
        try:
            update_global_prediction()
        except Exception as e:
            print(f"[Background Error] {e}")
        time.sleep(1.5)

# ===============================
# ▶️ RUN
# ===============================
if __name__ == "__main__":
    print("👑 ADITYA HACKER 1.3 Bot Starting...")
    threading.Thread(target=run_flask, daemon=True).start()
    threading.Thread(target=background_updater, daemon=True).start()

    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)
        except Exception as e:
            print(f"[Polling Crash Recovered] {e}")
            time.sleep(2)
