import os
import re
import time
import asyncio
import logging
import tempfile
import ipaddress
import socket

from urllib.parse import urlparse, urljoin

import aiohttp
import telebot
from telebot import types


# ==========================================
# CONFIGURATION
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "9027356433:AAFiGZXXl4TTzykVIi28VZNbtxJioLD6oTE")

BOT_NAME = "PUBLIC HTML DOWNLOADER"

MAX_FILE_SIZE = 3 * 1024 * 1024
REQUEST_TIMEOUT = 30
MAX_REDIRECTS = 5

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is missing.")

bot = telebot.TeleBot(
    BOT_TOKEN,
    parse_mode="HTML",
    threaded=True
)

total_requests = 0
successful_downloads = 0
failed_downloads = 0


# ==========================================
# KEYBOARD
# ==========================================

def main_keyboard():
    keyboard = types.ReplyKeyboardMarkup(
        resize_keyboard=True
    )

    keyboard.row(
        "🌐 Download HTML",
        "📊 Bot Status"
    )

    keyboard.row(
        "ℹ️ About",
        "❓ Help"
    )

    return keyboard


# ==========================================
# URL SECURITY
# ==========================================

def is_public_url(url):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            return False

        if not parsed.hostname:
            return False

        hostname = parsed.hostname.lower()

        if hostname == "localhost":
            return False

        if hostname.endswith(".local"):
            return False

        results = socket.getaddrinfo(
            hostname,
            None,
            type=socket.SOCK_STREAM
        )

        if not results:
            return False

        for result in results:
            ip = ipaddress.ip_address(
                result[4][0]
            )

            if not ip.is_global:
                return False

        return True

    except Exception:
        return False


# ==========================================
# FETCH HTML
# ==========================================

async def fetch_html(url):

    timeout = aiohttp.ClientTimeout(
        total=REQUEST_TIMEOUT
    )

    headers = {
        "User-Agent": "Mozilla/5.0 PublicHTMLBot/1.0",
        "Accept": "text/html"
    }

    connector = aiohttp.TCPConnector(
        limit=10,
        ttl_dns_cache=0
    )

    async with aiohttp.ClientSession(
        timeout=timeout,
        headers=headers,
        connector=connector
    ) as session:

        current_url = url

        for _ in range(MAX_REDIRECTS + 1):

            if not is_public_url(current_url):
                raise ValueError("Unsafe URL or redirect blocked.")

            async with session.get(
                current_url,
                allow_redirects=False
            ) as response:

                if response.status in (301, 302, 303, 307, 308):

                    location = response.headers.get("Location")

                    if not location:
                        raise ValueError("Invalid redirect.")

                    current_url = urljoin(
                        current_url,
                        location
                    )

                    continue

                if response.status != 200:
                    raise ValueError(
                        f"Website HTTP Error: {response.status}"
                    )

                content_type = response.headers.get(
                    "Content-Type", ""
                ).lower()

                if "text/html" not in content_type:
                    raise ValueError(
                        "URL did not return an HTML page."
                    )

                if (
                    response.content_length
                    and response.content_length > MAX_FILE_SIZE
                ):
                    raise ValueError("HTML file is too large.")

                content = await response.content.read(
                    MAX_FILE_SIZE + 1
                )

                if len(content) > MAX_FILE_SIZE:
                    raise ValueError("HTML file is too large.")

                encoding = response.charset or "utf-8"

                html = content.decode(
                    encoding,
                    errors="replace"
                )

                return html, str(response.url)

        raise ValueError("Maximum redirects exceeded.")


# ==========================================
# START COMMAND
# ==========================================

@bot.message_handler(commands=["start"])
def start_command(message):

    bot.send_message(
        message.chat.id,
        (
            f"👋 Welcome <b>{message.from_user.first_name}</b>!\n\n"
            f"🌐 <b>{BOT_NAME}</b>\n\n"
            "Send a public website URL.\n"
            "I will fetch its HTML and send the .html file.\n\n"
            "✅ No channel joining required.\n"
            "✅ Direct HTML file.\n"
            "✅ Simple interface.\n\n"
            "Example:\n"
            "<code>https://example.com</code>"
        ),
        reply_markup=main_keyboard()
    )


# ==========================================
# HELP
# ==========================================

@bot.message_handler(commands=["help"])
def help_command(message):

    bot.send_message(
        message.chat.id,
        (
            "❓ <b>HOW TO USE</b>\n\n"
            "1. Copy a public website URL.\n"
            "2. Send it to this bot.\n"
            "3. Wait for processing.\n"
            "4. Receive the HTML file.\n\n"
            "/start - Start\n"
            "/help - Help\n"
            "/about - About\n"
            "/status - Statistics"
        ),
        reply_markup=main_keyboard()
    )


# ==========================================
# ABOUT
# ==========================================

@bot.message_handler(commands=["about"])
def about_command(message):

    bot.send_message(
        message.chat.id,
        (
            "ℹ️ <b>ABOUT</b>\n\n"
            "This bot fetches publicly accessible "
            "HTML pages and sends them as .html files.\n\n"
            "Private backend code and server files "
            "are not downloaded."
        ),
        reply_markup=main_keyboard()
    )


# ==========================================
# STATUS
# ==========================================

@bot.message_handler(commands=["status"])
def status_command(message):

    bot.send_message(
        message.chat.id,
        (
            "📊 <b>BOT STATISTICS</b>\n\n"
            f"Total Requests: <code>{total_requests}</code>\n"
            f"Successful: <code>{successful_downloads}</code>\n"
            f"Failed: <code>{failed_downloads}</code>\n\n"
            "Status: 🟢 Running"
        ),
        reply_markup=main_keyboard()
    )


# ==========================================
# BUTTONS
# ==========================================

@bot.message_handler(
    func=lambda m: m.text == "❓ Help"
)
def help_button(message):
    help_command(message)


@bot.message_handler(
    func=lambda m: m.text == "ℹ️ About"
)
def about_button(message):
    about_command(message)


@bot.message_handler(
    func=lambda m: m.text == "📊 Bot Status"
)
def status_button(message):
    status_command(message)


@bot.message_handler(
    func=lambda m: m.text == "🌐 Download HTML"
)
def download_button(message):

    bot.send_message(
        message.chat.id,
        "🌐 Send your public website URL."
    )


# ==========================================
# URL HANDLER
# ==========================================

@bot.message_handler(content_types=["text"])
def handle_url(message):

    global total_requests
    global successful_downloads
    global failed_downloads

    url = message.text.strip()

    if url.startswith("www."):
        url = "https://" + url

    if not re.match(r"^https?://", url, re.I):

        bot.reply_to(
            message,
            "❌ Send a valid website URL.\n"
            "Example: https://example.com"
        )

        return

    if not is_public_url(url):

        bot.reply_to(
            message,
            "❌ This URL is not allowed. "
            "Send a public website URL."
        )

        return

    total_requests += 1

    status = bot.send_message(
        message.chat.id,
        "⏳ <b>Fetching HTML...</b>"
    )

    filename = None

    try:

        html, final_url = asyncio.run(
            fetch_html(url)
        )

        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".html",
            prefix="website_",
            encoding="utf-8",
            delete=False
        ) as temp_file:

            temp_file.write(html)
            filename = temp_file.name

        file_size = os.path.getsize(filename)

        with open(filename, "rb") as html_file:

            bot.send_document(
                message.chat.id,
                html_file,
                visible_file_name="website.html",
                caption=(
                    "✅ <b>HTML Download Complete</b>\n\n"
                    f"📄 Size: {file_size} bytes\n"
                    f"🌐 URL: <code>{final_url[:200]}</code>"
                )
            )

        successful_downloads += 1

        bot.edit_message_text(
            "✅ <b>Download completed successfully!</b>",
            message.chat.id,
            status.message_id
        )

    except Exception as error:

        failed_downloads += 1

        logger.exception("Download failed")

        try:
            bot.edit_message_text(
                "❌ <b>Download Failed</b>\n\n"
                f"<code>{str(error)[:250]}</code>",
                message.chat.id,
                status.message_id
            )
        except Exception:
            pass

    finally:

        if filename and os.path.exists(filename):

            try:
                os.remove(filename)
            except OSError:
                logger.warning("Temporary file cleanup failed.")


# ==========================================
# OTHER MESSAGE TYPES
# ==========================================

@bot.message_handler(
    content_types=[
        "photo",
        "video",
        "audio",
        "document",
        "sticker",
        "voice",
        "location",
        "contact"
    ]
)
def unsupported_message(message):

    bot.reply_to(
        message,
        "⚠️ Please send a website URL as text."
    )


# ==========================================
# MAIN RUNNER
# ==========================================

def main():

    logger.info("%s starting...", BOT_NAME)

    while True:

        try:

            logger.info("Telegram polling started.")

            bot.infinity_polling(
                timeout=30,
                long_polling_timeout=30,
                skip_pending=True
            )

        except KeyboardInterrupt:
            logger.info("Bot stopped.")
            break

        except Exception:
            logger.exception("Polling error. Restarting...")
            time.sleep(5)


if __name__ == "__main__":
    main()
