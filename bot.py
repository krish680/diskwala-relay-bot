import os
import re
import asyncio
import aiohttp
from aiohttp import web
from telethon import TelegramClient, events
from telethon.sessions import StringSession

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
STRING_SESSION = os.environ["STRING_SESSION"]
BOT_TOKEN = os.environ["BOT_TOKEN"]

BOT_USERNAME = os.environ.get("BOT_USERNAME", "diskwallaconverterbot")
SOURCE_CHATS = [int(x.strip()) for x in os.environ.get("SOURCE_CHATS", "-1004347076027").split(",")]
PRIVATE_CHANNEL_ID = int(os.environ.get("PRIVATE_CHANNEL_ID", "-1005875311274"))

DISKWALA_API_KEY = os.environ.get("DISKWALA_API_KEY", "")
DISKWALA_API_URL = os.environ.get("DISKWALA_API_URL", "https://www.diskwala.com/api/link/create")

user_client = TelegramClient(StringSession(STRING_SESSION), API_ID, API_HASH)
bot_client = TelegramClient("bot_session", API_ID, API_HASH)

DISKWALA_REGEX = re.compile(r"(https?://(?:www\.)?diskwala\.com/[^\s]+)", re.IGNORECASE)


async def convert_diskwala_link(original_url: str) -> str:
    if not DISKWALA_API_KEY:
        return original_url
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                DISKWALA_API_URL,
                json={"api_key": DISKWALA_API_KEY, "url": original_url},
                timeout=15
            ) as resp:
                data = await resp.json()
                return data.get("link") or data.get("url") or data.get("short_url") or original_url
    except Exception as e:
        print(f"[DiskWala API Error]: {e}")
        return original_url


async def format_post_caption(text: str) -> str:
    if not text:
        return ""

    # 1. Extract all DiskWala URLs in order of appearance (preserving order, removing duplicates)
    raw_links = list(dict.fromkeys(DISKWALA_REGEX.findall(text)))

    # If no DiskWala links exist in the post, return original text untouched
    if not raw_links:
        return text

    # 2. Extract title (first non-empty line that is not a URL or the word "More")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = ""
    for line in lines:
        if not line.lower().startswith("http") and line.lower() != "more":
            title = line
            break

    # 3. Convert every DiskWala link to your own link
    converted_links = [await convert_diskwala_link(url) for url in raw_links]

    # 4. Build the exact target layout
    output_parts = []
    if title:
        output_parts.append(f"{title}\n{converted_links[0]}")
    else:
        output_parts.append(converted_links[0])

    if len(converted_links) > 1:
        extra_links = "\n\n".join(converted_links[1:])
        output_parts.append(f"More\n{extra_links}")

    return "\n\n".join(output_parts)


@user_client.on(events.NewMessage(chats=SOURCE_CHATS))
async def step1_user_to_bot(event):
    try:
        await user_client.send_message(
            BOT_USERNAME,
            message=event.message.message,
            file=event.message.media
        )
        print(f"[1/2] Forwarded post {event.id} to @{BOT_USERNAME}")
    except Exception as e:
        print(f"[Error Step 1]: {e}")


@bot_client.on(events.NewMessage(incoming=True))
async def step2_bot_to_channel(event):
    me = await user_client.get_me()
    if event.sender_id != me.id:
        return
    try:
        formatted_caption = await format_post_caption(event.message.message or "")
        await bot_client.send_message(
            PRIVATE_CHANNEL_ID,
            message=formatted_caption,
            file=event.message.media
        )
        print("[2/2] Converted links and posted formatted layout to private channel!")
    except Exception as e:
        print(f"[Error Step 2]: {e}")


async def start_health_server():
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    await web.TCPSite(runner, "0.0.0.0", port).start()


async def main():
    await start_health_server()
    await user_client.start()
    await bot_client.start(bot_token=BOT_TOKEN)
    print("LIVE 24/7! Watching source channels...")
    await asyncio.gather(
        user_client.run_until_disconnected(),
        bot_client.run_until_disconnected()
    )


if __name__ == "__main__":
    asyncio.run(main())
