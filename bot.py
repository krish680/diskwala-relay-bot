import os
import re
import asyncio
import traceback
import aiohttp
from aiohttp import web
from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.errors import ChatForwardsRestrictedError

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
STRING_SESSION = os.environ["STRING_SESSION"]
BOT_TOKEN = os.environ["BOT_TOKEN"]

BOT_USERNAME = os.environ.get("BOT_USERNAME", "diskwallaconverterbot")
SOURCE_CHATS = [int(x.strip()) for x in os.environ.get("SOURCE_CHATS", "-1004347076027").split(",") if x.strip()]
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
        print(f"[DiskWala API Error]: {e}", flush=True)
        return original_url


async def format_post_caption(text: str) -> str:
    if not text:
        return ""

    raw_links = list(dict.fromkeys(DISKWALA_REGEX.findall(text)))
    if not raw_links:
        return text

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = ""
    for line in lines:
        if not line.lower().startswith("http") and line.lower() != "more":
            title = line
            break

    converted_links = [await convert_diskwala_link(url) for url in raw_links]

    output_parts = []
    if title:
        output_parts.append(f"{title}\n{converted_links[0]}")
    else:
        output_parts.append(converted_links[0])

    if len(converted_links) > 1:
        extra_links = "\n\n".join(converted_links[1:])
        output_parts.append(f"More\n{extra_links}")

    return "\n\n".join(output_parts)


@user_client.on(events.NewMessage)
async def step1_user_to_bot(event):
    if event.chat_id not in SOURCE_CHATS:
        return

    print(f"[EVENT] Post {event.id} matched source chat {event.chat_id}", flush=True)
    try:
        await user_client.send_message(
            BOT_USERNAME,
            message=event.message.message or "",
            file=event.message.media
        )
        print(f"[1/2] Forwarded post {event.id} to @{BOT_USERNAME}", flush=True)
    except ChatForwardsRestrictedError:
        temp_path = None
        try:
            if event.message.media:
                temp_path = await event.message.download_media()
            await user_client.send_message(
                BOT_USERNAME,
                message=event.message.message or "",
                file=temp_path
            )
            print(f"[1/2] Downloaded & relayed protected post {event.id} to @{BOT_USERNAME}", flush=True)
        except Exception as inner_e:
            print(f"[Error Step 1 Protected Fallback]: {inner_e}", flush=True)
        finally:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)
    except Exception as e:
        print(f"[Error Step 1]: {e}", flush=True)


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
        print("[2/2] Converted links and posted formatted layout to private channel!", flush=True)
    except Exception as e:
        print(f"[Error Step 2]: {e}", flush=True)


async def keep_channel_updates_alive():
    while True:
        await asyncio.sleep(60)
        try:
            await user_client.get_dialogs(limit=20)
        except Exception as e:
            print(f"[KeepAlive Warning]: {e}", flush=True)


async def start_health_server():
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="Bot is alive!"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    await web.TCPSite(runner, "0.0.0.0", port).start()


async def main():
    await start_health_server()
    print("Waiting 12s for previous container to exit cleanly...", flush=True)
    await asyncio.sleep(12)
    try:
        await user_client.start()
        dialogs = await user_client.get_dialogs()
        loaded_ids = {d.id for d in dialogs}
        missing = [cid for cid in SOURCE_CHATS if cid not in loaded_ids]
        print(f"Loaded {len(dialogs)} chats. Missing source IDs from account: {missing}", flush=True)
        await bot_client.start(bot_token=BOT_TOKEN)
        print(f"LIVE 24/7! Watching source channels: {SOURCE_CHATS}", flush=True)
        await asyncio.gather(
            user_client.run_until_disconnected(),
            bot_client.run_until_disconnected(),
            keep_channel_updates_alive()
        )
    except Exception:
        print("[FATAL STARTUP ERROR]:", flush=True)
        traceback.print_exc()
        await asyncio.sleep(30)


if __name__ == "__main__":
    asyncio.run(main())
