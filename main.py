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
            "signal": current_pred.get("trend", ""),
            "wins": total_wins,
            "losses": total_losses,
            "total_users": len(known_users),
            "history_count": len(history_list),
            "api_ok": last_api_ok
        }, 200

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    while True:
        try:
            app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False, threaded=True)
        except Exception as e:
            print(f"[Flask Error] {e}")
            time.sleep(3)

# ===============================
# 📦 GLOBAL STATES
# ===============================
active_dict = {}
user_channels = {}
last_sent_period = {}
last_announced_key = ""
last_api_ok = False

current_pred = {
    "period_full": "",
    "period_short": "----",
    "trend": "SKIP",
    "confidence": 0,
    "level": 1,
    "reason": "Waiting for trend"
}

given_predictions = {}
loss_streak = 0
last_trend = None
last_issue = ""
next_issue = ""
history_list = []
total_wins = 0
total_losses = 0
known_users = []

state_lock = threading.Lock()
api_session = None

# ===============================
# 📊 DATA LOAD / SAVE
# ===============================
def load_data():
    global history_list, total_wins, total_losses, loss_streak, last_trend, given_predictions, known_users, user_channels
    if not os.path.exists(DATA_FILE):
        return
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            raw = data.get("history", [])
            history_list = [
                h for h in raw
                if h.get("status") in ("WIN", "LOSS") and str(h.get("full_period", "")).strip()
            ][:50]
            total_wins = int(data.get("total_wins", 0))
            total_losses = int(data.get("total_losses", 0))
            loss_streak = int(data.get("loss_streak", 0))
            last_trend = data.get("last_trend")

            gp = data.get("given_predictions", {})
            if isinstance(gp, dict):
                given_predictions = {
                    str(k).strip(): v for k, v in gp.items()
                    if isinstance(v, dict) and v.get("pred") in ("BIG", "SMALL", "SKIP")
                }

            users = data.get("known_users", [])
            if isinstance(users, list):
                known_users = list(dict.fromkeys(int(u) for u in users if str(u).lstrip("-").isdigit()))

            uc = data.get("user_channels", {})
            if isinstance(uc, dict):
                user_channels.update({int(k): v for k, v in uc.items() if str(k).lstrip("-").isdigit()})
    except Exception as e:
        print(f"[Load Error] {e}")

def save_data():
    try:
        clean_hist = [
            h for h in history_list
            if h.get("status") in ("WIN", "LOSS") and str(h.get("full_period", "")).strip()
        ][:50]
        clean_channels = {str(k): v for k, v in user_channels.items() if v and v != "waiting_channel"}
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "history": clean_hist,
                "total_wins": total_wins,
                "total_losses": total_losses,
                "loss_streak": loss_streak,
                "last_trend": last_trend,
                "given_predictions": given_predictions,
                "known_users": known_users,
                "user_channels": clean_channels
            }, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[Save Error] {e}")

def register_user(chat_id):
    try:
        uid = int(chat_id)
    except Exception:
        return
    with state_lock:
        if uid not in known_users:
            known_users.append(uid)
            save_data()

load_data()

# ===============================
# 🔮 HELPERS
# ===============================
def get_size(n):
    try:
        return "BIG" if int(n) >= 5 else "SMALL"
    except Exception:
        return None

def format_size_aligned(val):
    s = str(val or "-").upper().strip()
    if s == "BIG":
        return "BIG  "   # 5 chars aligned with SMALL
    if s == "SMALL":
        return "SMALL"
    return s.ljust(5)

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

def get_session():
    global api_session
    if api_session is None:
        session = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.3,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"]
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://draw.ar-lottery01.com/",
            "Origin": "https://draw.ar-lottery01.com",
        })
        api_session = session
    return api_session

def fetch_wingo_list():
    global last_api_ok
    try:
        session = get_session()
        ts = int(time.time() * 1000)
        url = f"{API_URL}?pageSize=50&pageNo=1&ts={ts}"
        r = session.get(url, timeout=6)
        if r.status_code == 200:
            data = r.json()
            lst = (data.get("data") or {}).get("list") or data.get("list") or []
            if lst:
                valid_rows = []
                for row in lst:
                    issue = str(row.get("issueNumber") or row.get("periodNumber") or "").strip()
                    sz = get_size(row.get("number"))
                    if issue and sz in ("BIG", "SMALL"):
                        valid_rows.append(row)
                if valid_rows:
                    valid_rows.sort(
                        key=lambda x: int(str(x.get("issueNumber") or x.get("periodNumber") or "0"))
                        if str(x.get("issueNumber") or x.get("periodNumber") or "0").isdigit() else 0,
                        reverse=True
                    )
                    last_api_ok = True
                    return valid_rows
    except Exception as e:
        print(f"[API Exception] {type(e).__name__}: {e}")
    last_api_ok = False
    return None

def get_real_period_outcome(period_str, list_data):
    """Sirf real API data se exact period ka BIG/SMALL outcome nikalta hai. Fake outcome nahi banata."""
    if not list_data:
        return None
    p_str = str(period_str).strip()
    if not p_str:
        return None
    for row in list_data:
        r_issue = str(row.get("issueNumber") or row.get("periodNumber") or "").strip()
        if r_issue == p_str:
            return get_size(row.get("number"))
    return None

def compute_high_level_signal(list_data):
    """
    High-level pattern + trend engine with strict skip filter:
    - Requires real API history list
    - Scores streaks, ping-pong/alternating patterns, weighted recent trend, and momentum
    - Skips signal ('SKIP') when trend is choppy, conflicting, or below confidence threshold
    """
    global loss_streak, last_trend

    if not list_data or len(list_data) < 10:
        return {
            "trend": "SKIP",
            "confidence": 0,
            "reason": "Insufficient real history data"
        }

    sizes = []
    for x in list_data[:30]:
        sz = get_size(x.get("number"))
        if sz in ("BIG", "SMALL"):
            sizes.append(sz)

    if len(sizes) < 10:
        return {
            "trend": "SKIP",
            "confidence": 0,
            "reason": "Waiting for valid trend samples"
        }

    # Agar pichle round mein loss aaya tha, toh force recovery ke bajay trend confirmation dekhein
    # Agar continuous 2+ loss ho chuka hai, safety ke liye SKIP karein jab tak strong trend na mile
    if loss_streak >= 2:
        return {
            "trend": "SKIP",
            "confidence": 0,
            "reason": "Safety skip after consecutive losses"
        }

    # 1. Streak detection (3 ya 4 same trend -> follow trend)
    streak_len = 1
    for i in range(1, len(sizes)):
        if sizes[i] == sizes[0]:
            streak_len += 1
        else:
            break

    if streak_len >= 4:
        return {
            "trend": sizes[0],
            "confidence": 97,
            "reason": f"Strong {streak_len}-step {sizes[0]} streak"
        }

    # 2. Alternating / Ping-Pong pattern (e.g. BIG-SMALL-BIG-SMALL at least 4 steps)
    alt_len = 1
    for i in range(1, min(8, len(sizes))):
        if sizes[i] != sizes[i - 1]:
            alt_len += 1
        else:
            break

    if alt_len >= 4:
        alt_next = "SMALL" if sizes[0] == "BIG" else "BIG"
        return {
            "trend": alt_next,
            "confidence": 96,
            "reason": f"Clean {alt_len}-step alternating pattern"
        }

    # 3. Weighted recent trend (last 12 rounds)
    weights = [14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3]
    big_score = 0.0
    small_score = 0.0
    for i, s in enumerate(sizes[:12]):
        w = weights[i]
        if s == "BIG":
            big_score += w
        else:
            small_score += w

    last6 = sizes[:6]
    b6 = last6.count("BIG")
    s6 = last6.count("SMALL")

    last15 = sizes[:15]
    b15 = last15.count("BIG")
    s15 = last15.count("SMALL")

    # Strong directional dominance check
    score_diff = abs(big_score - small_score)
    dominant_trend = "BIG" if big_score > small_score else "SMALL"

    # Reject choppy / mixed zones (e.g. 3 BIG, 3 SMALL in last 6, or tiny weight difference)
    if min(b6, s6) >= 3 and streak_len < 3:
        return {
            "trend": "SKIP",
            "confidence": 0,
            "reason": "Choppy/mixed recent rounds — skipping to avoid loss"
        }

    if score_diff < 16:
        return {
            "trend": "SKIP",
            "confidence": 0,
            "reason": "Weak trend momentum — skipping safe"
        }

    # Confirm short-term and medium-term alignment
    if dominant_trend == "BIG" and b6 >= 4 and b15 >= 8:
        conf = min(99, 94 + int((big_score - small_score) // 6))
        return {
            "trend": "BIG",
            "confidence": conf,
            "reason": f"Confirmed BIG trend ({b6}/6 recent, {b15}/15 window)"
        }

    if dominant_trend == "SMALL" and s6 >= 4 and s15 >= 8:
        conf = min(99, 94 + int((small_score - big_score) // 6))
        return {
            "trend": "SMALL",
            "confidence": conf,
            "reason": f"Confirmed SMALL trend ({s6}/6 recent, {s15}/15 window)"
        }

    return {
        "trend": "SKIP",
        "confidence": 0,
        "reason": "Trend criteria not aligned — skipping"
    }

def record_real_result_locked(full_period, short_period, pred_trend, actual_size):
    """
    Sirf tab call hota hai jab actual_size real API se confirm ho aur pred_trend 'BIG' ya 'SMALL' ho.
    """
    global history_list, total_wins, total_losses, loss_streak, last_trend, current_pred

    f_str = str(full_period).strip()
    s_str = str(short_period).strip()
    pred_u = str(pred_trend or "").upper().strip()
    act_u = str(actual_size or "").upper().strip()

    if not f_str or pred_u not in ("BIG", "SMALL") or act_u not in ("BIG", "SMALL"):
        return None

    if len(s_str) > 4 and s_str.isdigit():
        s_str = s_str[-4:]

    # Duplicate check by exact full_period
    for existing in history_list:
        if str(existing.get("full_period", "")).strip() == f_str:
            return None

    is_win = (pred_u == act_u)
    if is_win:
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
        last_trend = pred_u
        current_pred["level"] = min(3, int(current_pred.get("level", 1)) + 1)

    entry = {
        "period": s_str if s_str else (f_str[-4:] if len(f_str) >= 4 else f_str),
        "full_period": f_str,
        "prediction": pred_u,
        "result": act_u,
        "status": status_code,
        "status_text": status_label
    }

    history_list = ([entry] + [h for h in history_list if h.get("status") in ("WIN", "LOSS")])[:50]
    save_data()
    return dict(entry)

def broadcast_instant_result(entry):
    alert_text = (
        f"⚡ *ROUND RESULT UPDATE*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🆔 *Period:* `{entry['period']}`\n"
        f"🎯 *Prediction:* `{format_size_aligned(entry['prediction'])}`\n"
        f"🎲 *Result:* `{format_size_aligned(entry['result'])}`\n"
        f"📌 *Status:* *{entry['status_text']}*"
    )
    recipients = set()
    with state_lock:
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
        # Real API data na mile toh koi fake history ya fake prediction nahi banayenge
        return

    new_entry = None

    with state_lock:
        latest = list_data[0]
        issue_number = str(latest.get("issueNumber") or latest.get("periodNumber") or "").strip()
        if not issue_number:
            return

        next_full = build_next_period(issue_number)
        next_short = next_full[-4:] if len(next_full) >= 4 else next_full

        # 1. Pehle un sab periods ko check karo jinke liye prediction diya gaya tha aur jinka real result API mein aa chuka hai
        for f_p, p_info in list(given_predictions.items()):
            if not isinstance(p_info, dict):
                continue
            pred_val = str(p_info.get("pred", "")).upper().strip()
            if pred_val not in ("BIG", "SMALL"):
                continue
            if any(str(h.get("full_period", "")).strip() == f_p for h in history_list):
                continue

            real_out = get_real_period_outcome(f_p, list_data)
            if real_out in ("BIG", "SMALL"):
                p_short = p_info.get("short") or (f_p[-4:] if len(f_p) >= 4 else f_p)
                resolved = record_real_result_locked(f_p, p_short, pred_val, real_out)
                if resolved:
                    key = f"{resolved['full_period']}_{resolved['status']}"
                    if last_announced_key != key:
                        last_announced_key = key
                        new_entry = resolved

        # Purane settled/resolved entries ko given_predictions se clean rakhein (last 100 rakhein)
        settled_periods = {str(h.get("full_period", "")).strip() for h in history_list}
        for k in list(given_predictions.keys()):
            if k in settled_periods and k != next_full:
                given_predictions.pop(k, None)

        last_issue = issue_number

        # 2. Agar period badla hai ya abhi tak current_pred set nahi hua, toh naya signal compute karo
        if next_issue != next_full or current_pred.get("period_full") != next_full:
            next_issue = next_full
            sig = compute_high_level_signal(list_data)
            trend_val = sig["trend"]

            current_pred = {
                "period_full": next_full,
                "period_short": next_short,
                "trend": trend_val,
                "confidence": sig["confidence"],
                "level": current_pred.get("level", 1),
                "reason": sig["reason"]
            }

            # Sirf real BIG/SMALL signal ko result tracking mein daalein; SKIP ko track na karein
            if trend_val in ("BIG", "SMALL"):
                given_predictions[next_full] = {
                    "short": next_short,
                    "pred": trend_val
                }
            save_data()

    if new_entry:
        threading.Thread(target=broadcast_instant_result, args=(new_entry,), daemon=True).start()

# ===============================
# 🎯 MESSAGES
# ===============================
def build_premium_signal():
    with state_lock:
        p = dict(current_pred)
        api_status = last_api_ok

    full_period = p.get("period_full") or "SYNCING..."
    short_period = p.get("period_short") or "----"
    timer = get_remaining_seconds()
    trend_val = p.get("trend", "SKIP")
    reason_val = p.get("reason", "Trend check")

    if not api_status or full_period == "SYNCING...":
        signal_display = "⏳ *SYNCING REAL DATA...*"
        acc_display = "N/A"
        lvl_display = "WAITING"
    elif trend_val == "SKIP":
        signal_display = "⏭️ *SKIP (NO SAFE TREND)*"
        acc_display = "SAFE SKIP"
        lvl_display = "PROTECTED"
    else:
        aligned_trend = format_size_aligned(trend_val)
        signal_display = f"*{aligned_trend}*"
        acc_display = f"{p.get('confidence', 95)}%"
        level_map = {1: "SAFE LEVEL 1", 2: "RECOVERY LEVEL 2", 3: "SURESHOT LEVEL 3"}
        lvl_display = level_map.get(p.get("level", 1), "SAFE LEVEL 1")

    return f"""
╔════════════════════════════════╗
║   ⚡ *ADITYA HACKER 1.3* ⚡     ║
║   ULTRA FAST AI PREDICTION     ║
╚════════════════════════════════╝

🎮 *Game:* WinGo 1 Minute
🆔 *Game Period:* `{full_period}`
📍 *Period Short:* `{short_period}`
⏱ *Countdown:* `00:{timer:02d}`

🎯 *SIGNAL:*  {signal_display}
🧠 *Trend:* `{reason_val}`

🛡️ *Level:* {lvl_display}
🔥 *Accuracy:* {acc_display}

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
        users_count = len(known_users)

    total = wins_val + losses_val
    rate = round((wins_val / total) * 100) if total > 0 else 100

    return f"""
📊 *ADITYA HACKER 1.3 • LIVE STATS*
━━━━━━━━━━━━━━━━━━━━━━━━

🆔 *Current Period:* `{period_val}`
👥 *Total Users:* `{users_count}`
🏆 *Total Win:* `{wins_val}`
❌ *Total Loss:* `{losses_val}`
📈 *Win Rate:* `{rate}%`

🛡️ *Current Level:* `{lvl_val}`
🔥 *Loss Streak:* `{streak_val}`
📜 *History Records:* `{hist_len}`
""".strip()

def build_history_text():
    with state_lock:
        completed = [h for h in history_list if h.get("status") in ("WIN", "LOSS")][:25]
        active_period = current_pred.get("period_full") or "SYNCING..."

    if not completed:
        return f"""
📜 *STEP-BY-STEP HISTORY*
🆔 *Active Period:* `{active_period}`

━━━━━━━━━━━━━━━━━━━━━━━━
⏳ Real result aate hi yahan *WIN ✅* / *LOSS ❌* dikhega.
""".strip()

    lines = [
        "📜 *STEP-BY-STEP HISTORY*",
        f"🆔 *Active Period:* `{active_period}`",
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    ]

    for h in completed:
        p_short = str(h.get("period", "----")).rjust(4, "0")
        pred_aligned = format_size_aligned(h.get("prediction", "-"))
        res_aligned = format_size_aligned(h.get("result", "-"))
        status_label = "WIN ✅" if h.get("status") == "WIN" else "LOSS ❌"
        lines.append(
            f"🆔 `{p_short}` | 🎯 `{pred_aligned}` | 🎲 `{res_aligned}`\n"
            f"   └─ Result: *{status_label}*"
        )

    return "\n".join(lines)

def build_total_users_text():
    with state_lock:
        users_count = len(known_users)
        active_count = sum(1 for v in active_dict.values() if v)
    return f"""
👥 *BOT USER OVERVIEW*
━━━━━━━━━━━━━━━━━━━━━━━━
👤 *Total Users:* `{users_count}`
🟢 *Active Prediction Users:* `{active_count}`
""".strip()

# ===============================
# 🚀 WORKER
# ===============================
def prediction_worker(chat_id, channel_id=None):
    while active_dict.get(chat_id):
        try:
            update_global_prediction()
            with state_lock:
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
    kb.add("👥 Total Users", "🗑 Clear History")
    kb.add("📢 Set Channel", "👑 Developer Support")
    return kb

@bot.message_handler(commands=["start", "help", "period"])
def start_cmd(msg):
    register_user(msg.chat.id)
    update_global_prediction()
    user_name = msg.from_user.first_name if msg.from_user and msg.from_user.first_name else "VIP Member"
    with state_lock:
        curr_p = current_pred.get("period_full") or "SYNCING..."
    text = f"""
╔════════════════════════════════╗
║     👑 *ADITYA HACKER 1.3* 👑   ║
╠════════════════════════════════╣
║  ✨ *Welcome, {user_name}!*
║  💎 *VIP WINGO 1M SIGNAL ENGINE*
╠════════════════════════════════╣
║  🆔 *Period:* `{curr_p}`
║  ⚡ *Real-Time Sync*
║  🛡️ *Smart Level Recovery*
║  📊 *Step-by-Step WIN ✅ / LOSS ❌*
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
    register_user(cid)

    if text == "🚀 Start Prediction":
        if active_dict.get(cid):
            bot.send_message(cid, "⚠️ Already running!", reply_markup=main_menu())
            return
        update_global_prediction()
        active_dict[cid] = True
        ch = user_channels.get(cid)
        if ch == "waiting_channel":
            ch = None
        with state_lock:
            curr_p = current_pred.get("period_full") or "SYNCING..."
        bot.send_message(
            cid,
            f"🚀 *Engine Activated!*\n\n"
            f"📡 Status: ● LIVE\n"
            f"🆔 *Game Period:* `{curr_p}`\n"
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

    elif text == "👥 Total Users":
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
            current_pred["level"] = 1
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
            with state_lock:
                save_data()
            bot.send_message(cid, f"✅ Channel linked: `{text}`", reply_markup=main_menu())
        except Exception as e:
            bot.send_message(cid, f"❌ Failed! Bot Admin banao.\nError: `{e}`", reply_markup=main_menu())
            user_channels[cid] = None

@bot.callback_query_handler(func=lambda c: True)
def callbacks(call):
    try:
        if call.message and call.message.chat:
            register_user(call.message.chat.id)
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
# 🔄 BACKGROUND
# ===============================
def background_updater():
    while True:
        try:
            update_global_prediction()
        except Exception as e:
            print(f"[Background Error] {e}")
        time.sleep(2)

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
            time.sleep(3)
