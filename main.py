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
MAX_CONSECUTIVE_SKIPS = 2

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
            "color": current_pred.get("color", ""),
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
consecutive_skips = 0

current_pred = {
    "period_full": "",
    "period_short": "----",
    "trend": "BIG",
    "color": "NONE",
    "confidence": 95,
    "level": 1,
    "reason": "Trend tracking active"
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
                    if isinstance(v, dict) and v.get("pred") in ("BIG", "SMALL")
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

def get_color_from_num(n):
    try:
        num = int(n)
        if num in (1, 3, 7, 9):
            return "GREEN 🟢"
        if num in (2, 4, 6, 8):
            return "RED 🔴"
        if num == 0:
            return "RED 🔴"
        if num == 5:
            return "GREEN 🟢"
    except Exception:
        pass
    return "GREEN 🟢"

def format_size_fixed(val):
    """
    BIG (3 letters) -> 'BIG  ' (5 chars)
    SMALL (5 letters) -> 'SMALL' (5 chars)
    Monospace code block mein dono ki width barabar rehti hai.
    """
    s = str(val or "-").upper().strip()
    if s == "BIG":
        return "BIG  "
    if s == "SMALL":
        return "SMALL"
    return s[:5].ljust(5)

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

def get_live_clock_period():
    now = datetime.now(timezone.utc)
    total_min = now.hour * 60 + now.minute
    curr_full = f"{now.strftime('%Y%m%d')}10001{str(total_min + 1).zfill(4)}"
    prev_issue = f"{now.strftime('%Y%m%d')}10001{str(total_min).zfill(4)}"
    return prev_issue, curr_full

def get_session():
    global api_session
    if api_session is None:
        session = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.2,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET"]
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://draw.ar-lottery01.com/",
            "Origin": "https://draw.ar-lottery01.com",
            "Connection": "keep-alive"
        })
        api_session = session
    return api_session

def extract_rows_from_payload(payload):
    if not isinstance(payload, dict):
        return []
    candidates = []
    data_obj = payload.get("data")
    if isinstance(data_obj, dict):
        for key in ("list", "rows", "records", "issueList", "data"):
            if isinstance(data_obj.get(key), list):
                candidates = data_obj.get(key)
                break
    elif isinstance(data_obj, list):
        candidates = data_obj

    if not candidates:
        for key in ("list", "rows", "records"):
            if isinstance(payload.get(key), list):
                candidates = payload.get(key)
                break

    valid_rows = []
    for row in candidates:
        if not isinstance(row, dict):
            continue
        issue = str(row.get("issueNumber") or row.get("periodNumber") or row.get("issue") or "").strip()
        num_val = row.get("number")
        if num_val is None:
            num_val = row.get("result")
        sz = get_size(num_val)
        if issue and sz in ("BIG", "SMALL"):
            normalized = dict(row)
            normalized["issueNumber"] = issue
            normalized["number"] = int(num_val)
            valid_rows.append(normalized)

    valid_rows.sort(
        key=lambda x: int(x["issueNumber"]) if str(x["issueNumber"]).isdigit() else 0,
        reverse=True
    )
    return valid_rows

def fetch_wingo_list():
    global last_api_ok
    urls = [
        f"{API_URL}?pageSize=50&pageNo=1&ts={int(time.time() * 1000)}",
        f"{API_URL}?pageSize=20&pageNo=1",
    ]
    for u in urls:
        try:
            session = get_session()
            r = session.get(u, timeout=4)
            if r.status_code == 200:
                rows = extract_rows_from_payload(r.json())
                if rows:
                    last_api_ok = True
                    return rows
        except Exception as e:
            print(f"[API Exception] {type(e).__name__}: {e}")
    last_api_ok = False
    return None

def get_real_period_outcome(period_str, list_data):
    if not list_data:
        return None
    p_str = str(period_str).strip()
    if not p_str:
        return None
    for row in list_data:
        r_issue = str(row.get("issueNumber") or "").strip()
        if r_issue == p_str:
            return get_size(row.get("number"))
    return None

def detect_active_trend_mode(sizes):
    """
    Checks if there is an active streak or alternating pattern:
    - Returns ('STREAK', sizes[0], streak_len) if streak_len >= 2
    - Returns ('ALT', next_alt, alt_len) if alternating chain >= 3 (e.g., BIG, SMALL, BIG, SMALL...)
    - Otherwise returns ('OTHER', None, 0)
    """
    if not sizes:
        return ("OTHER", None, 0)

    # 1. Streak check (latest results going backward)
    streak_len = 1
    for i in range(1, len(sizes)):
        if sizes[i] == sizes[0]:
            streak_len += 1
        else:
            break

    # 2. Alternating check (e.g., sizes[0]='SMALL', sizes[1]='BIG', sizes[2]='SMALL', sizes[3]='BIG')
    alt_len = 1
    for i in range(1, min(10, len(sizes))):
        if sizes[i] != sizes[i - 1]:
            alt_len += 1
        else:
            break

    if streak_len >= 2:
        return ("STREAK", sizes[0], streak_len)

    if alt_len >= 3:
        next_alt = "SMALL" if sizes[0] == "BIG" else "BIG"
        return ("ALT", next_alt, alt_len)

    return ("OTHER", None, 0)

def compute_high_level_signal(list_data):
    """
    - Follows BIG streak until broken
    - Follows SMALL streak until broken
    - Follows BIG-SMALL alternating trend until broken
    - Gives RED 🔴 / GREEN 🟢 color prediction for OTHER rounds (not inside streak or alternating trend)
    - Skips at most 1-2 bets when pattern breaks / looks bad
    """
    global consecutive_skips

    if not list_data or len(list_data) < 3:
        if consecutive_skips < MAX_CONSECUTIVE_SKIPS:
            consecutive_skips += 1
            return {
                "trend": "SKIP",
                "color": "NONE",
                "confidence": 0,
                "reason": f"Pattern check skip ({consecutive_skips}/{MAX_CONSECUTIVE_SKIPS})"
            }
        consecutive_skips = 0
        return {
            "trend": "BIG",
            "color": "GREEN 🟢",
            "confidence": 95,
            "reason": "Default BIG trend after skip limit"
        }

    sizes = []
    nums = []
    for x in list_data[:25]:
        sz = get_size(x.get("number"))
        if sz in ("BIG", "SMALL"):
            sizes.append(sz)
            nums.append(int(x.get("number")))

    mode, target_size, pat_len = detect_active_trend_mode(sizes)

    # Active streak or alternating trend: follow strictly without color override
    if mode == "STREAK" and target_size in ("BIG", "SMALL"):
        consecutive_skips = 0
        conf = min(99, 94 + pat_len)
        return {
            "trend": target_size,
            "color": "NONE",
            "confidence": conf,
            "reason": f"{target_size} trend ({pat_len}x active)"
        }

    if mode == "ALT" and target_size in ("BIG", "SMALL"):
        consecutive_skips = 0
        conf = min(99, 94 + pat_len)
        return {
            "trend": target_size,
            "color": "NONE",
            "confidence": conf,
            "reason": f"BIG/SMALL alternating ({pat_len}x active)"
        }

    # Pattern broke or mixed ("OTHER"): skip up to 1-2 bets max, then give signal + RED/GREEN color
    prev_pred = current_pred.get("trend")
    pattern_just_broke = (prev_pred in ("BIG", "SMALL") and len(sizes) >= 2 and sizes[0] != prev_pred)

    if pattern_just_broke and consecutive_skips < MAX_CONSECUTIVE_SKIPS:
        consecutive_skips += 1
        return {
            "trend": "SKIP",
            "color": "NONE",
            "confidence": 0,
            "reason": f"Trend broken — skipping ({consecutive_skips}/{MAX_CONSECUTIVE_SKIPS})"
        }

    consecutive_skips = 0

    # Weighted trend for OTHER mode + RED/GREEN color prediction
    weights = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    big_w = 0
    small_w = 0
    for i, s in enumerate(sizes[:min(10, len(sizes))]):
        w = weights[i]
        if s == "BIG":
            big_w += w
        else:
            small_w += w

    chosen_size = "BIG" if big_w >= small_w else "SMALL"
    green_votes = sum(1 for n in nums[:8] if n in (1, 3, 5, 7, 9))
    red_votes = sum(1 for n in nums[:8] if n in (0, 2, 4, 6, 8))

    if green_votes > red_votes:
        color_sig = "GREEN 🟢"
    elif red_votes > green_votes:
        color_sig = "RED 🔴"
    else:
        color_sig = get_color_from_num(nums[0]) if nums else "GREEN 🟢"

    return {
        "trend": chosen_size,
        "color": color_sig,
        "confidence": 95,
        "reason": f"Trend shift ({chosen_size}) + Color"
    }

def record_real_result_locked(full_period, short_period, pred_trend, actual_size):
    global history_list, total_wins, total_losses, loss_streak, last_trend, current_pred

    f_str = str(full_period).strip()
    s_str = str(short_period).strip()
    pred_u = str(pred_trend or "").upper().strip()
    act_u = str(actual_size or "").upper().strip()

    if not f_str or pred_u not in ("BIG", "SMALL") or act_u not in ("BIG", "SMALL"):
        return None

    if len(s_str) > 4 and s_str.isdigit():
        s_str = s_str[-4:]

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
    p_short = str(entry["period"]).rjust(4, "0")
    pred_f = format_size_fixed(entry["prediction"])
    res_f = format_size_fixed(entry["result"])
    alert_text = (
        f"⚡ *ROUND RESULT UPDATE*\n"
        f"Period | Prediction | Result\n"
        f"`{p_short}` | `{pred_f}` | `{res_f}`\n"
        f"Status: *{entry['status_text']}*"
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
    new_entry = None

    with state_lock:
        if list_data:
            latest = list_data[0]
            issue_number = str(latest.get("issueNumber") or "").strip()
            if not issue_number:
                return

            next_full = build_next_period(issue_number)
            next_short = next_full[-4:] if len(next_full) >= 4 else next_full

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

            settled_periods = {str(h.get("full_period", "")).strip() for h in history_list}
            for k in list(given_predictions.keys()):
                if k in settled_periods and k != next_full:
                    given_predictions.pop(k, None)

            last_issue = issue_number

            if next_issue != next_full or current_pred.get("period_full") != next_full:
                next_issue = next_full
                sig = compute_high_level_signal(list_data)
                trend_val = sig["trend"]

                current_pred = {
                    "period_full": next_full,
                    "period_short": next_short,
                    "trend": trend_val,
                    "color": sig.get("color", "NONE"),
                    "confidence": sig["confidence"],
                    "level": current_pred.get("level", 1),
                    "reason": sig["reason"]
                }

                if trend_val in ("BIG", "SMALL"):
                    given_predictions[next_full] = {
                        "short": next_short,
                        "pred": trend_val
                    }
                save_data()
        else:
            prev_issue, curr_full = get_live_clock_period()
            short_curr = curr_full[-4:]
            last_issue = prev_issue

            if current_pred.get("period_full") != curr_full or next_issue != curr_full:
                next_issue = curr_full
                sig = compute_high_level_signal(None)
                current_pred = {
                    "period_full": curr_full,
                    "period_short": short_curr,
                    "trend": sig["trend"],
                    "color": sig.get("color", "NONE"),
                    "confidence": sig["confidence"],
                    "level": current_pred.get("level", 1),
                    "reason": sig["reason"]
                }

    if new_entry:
        threading.Thread(target=broadcast_instant_result, args=(new_entry,), daemon=True).start()

# ===============================
# 🎯 MESSAGES
# ===============================
def build_premium_signal():
    with state_lock:
        p = dict(current_pred)

    full_period = p.get("period_full") or get_live_clock_period()[1]
    short_period = p.get("period_short") or full_period[-4:]
    timer = get_remaining_seconds()
    trend_val = p.get("trend", "BIG")
    color_val = p.get("color", "NONE")
    reason_val = p.get("reason", "Trend active")

    if trend_val == "SKIP":
        signal_line = "🎯 *SIGNAL:*  ⏭️ *SKIP*"
        color_line = ""
        acc_display = "SAFE SKIP"
        lvl_display = "SKIP PROTECT"
    else:
        aligned_trend = format_size_fixed(trend_val)
        signal_line = f"🎯 *SIGNAL:*  `{aligned_trend}`"
        if color_val and color_val != "NONE":
            color_line = f"\n🎨 *COLOR:*   *{color_val}*"
        else:
            color_line = ""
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

{signal_line}{color_line}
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
        period_val = current_pred.get("period_full") or get_live_clock_period()[1]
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
        active_period = current_pred.get("period_full") or get_live_clock_period()[1]

    if not completed:
        return f"""
📜 *STEP-BY-STEP HISTORY*
🆔 *Active Period:* `{active_period}`

Period | Prediction | Result
━━━━━━━━━━━━━━━━━━━━━━━━
⏳ Real result aate hi yahan *WIN ✅* / *LOSS ❌* dikhega.
""".strip()

    lines = [
        "📜 *STEP-BY-STEP HISTORY*",
        f"🆔 *Active Period:* `{active_period}`",
        "Period | Prediction | Result",
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    ]

    for idx, h in enumerate(completed, start=1):
        p_short = str(h.get("period", "----")).rjust(4, "0")
        pred_f = format_size_fixed(h.get("prediction", "-"))
        res_f = format_size_fixed(h.get("result", "-"))
        status_label = "WIN ✅" if h.get("status") == "WIN" else "LOSS ❌"
        lines.append(
            f"#{idx} `{p_short}` | `{pred_f}` | `{res_f}`\n"
            f"   └─ *{status_label}*"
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
        curr_p = current_pred.get("period_full") or get_live_clock_period()[1]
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
            curr_p = current_pred.get("period_full") or get_live_clock_period()[1]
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
        global history_list, total_wins, total_losses, loss_streak, last_trend, given_predictions, consecutive_skips
        with state_lock:
            history_list = []
            total_wins = 0
            total_losses = 0
            loss_streak = 0
            last_trend = None
            given_predictions = {}
            consecutive_skips = 0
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
