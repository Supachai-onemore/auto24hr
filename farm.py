import os
import json
import time
import requests
from playwright.sync_api import sync_playwright

GAME_URL = "https://onemorefloorplay.com/"
# เปิดเกมทิ้งไว้ต่อรอบ (วินาที)
STAY_SECONDS = int(os.environ.get("STAY_SECONDS", "300"))
# ถ่ายรูปเก็บเป็นไฟล์ทุกกี่วินาที (1800 = 30 นาที)
SHOT_EVERY = int(os.environ.get("SHOT_EVERY", "1800"))
SHOT_DIR = "screenshots"
ACCOUNT = os.environ.get("ACCOUNT", "acc")

# Telegram (ถ้าไม่ได้ตั้งค่าไว้ บอทจะทำงานตามปกติโดยไม่มี Telegram)
TG_TOKEN = os.environ.get("TG_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TG_CHAT_ID", "")
TG_ON = bool(TG_TOKEN and TG_CHAT)
TG_API = f"https://api.telegram.org/bot{TG_TOKEN}"


def shot(page, name):
    try:
        page.screenshot(path=f"{SHOT_DIR}/{name}.png")
        print(f"ถ่ายรูป: {name}.png", flush=True)
    except Exception as e:
        print(f"ถ่ายรูป {name} ไม่สำเร็จ: {type(e).__name__}", flush=True)


def tg_text(text):
    if not TG_ON:
        return
    try:
        requests.post(f"{TG_API}/sendMessage",
                      data={"chat_id": TG_CHAT, "text": text}, timeout=30)
    except Exception as e:
        print(f"ส่งข้อความ Telegram ไม่สำเร็จ: {type(e).__name__}", flush=True)


def tg_photo(page, caption):
    if not TG_ON:
        return
    try:
        png = page.screenshot()
        requests.post(f"{TG_API}/sendPhoto",
                      data={"chat_id": TG_CHAT, "caption": caption},
                      files={"photo": ("shot.png", png, "image/png")}, timeout=60)
        print("ส่งรูปเข้า Telegram แล้ว", flush=True)
    except Exception as e:
        print(f"ส่งรูป Telegram ไม่สำเร็จ: {type(e).__name__}", flush=True)


def tg_skip_old():
    """ข้ามข้อความเก่าที่พิมพ์ไว้ก่อนบอทเริ่มทำงาน"""
    try:
        r = requests.get(f"{TG_API}/getUpdates", params={"offset": -1}, timeout=30)
        res = r.json().get("result", [])
        return res[-1]["update_id"] + 1 if res else 0
    except Exception:
        return 0


def tg_poll(page, offset, elapsed):
    """รอคำสั่งจาก Telegram สูงสุด 20 วินาที แล้วคืนค่า offset ใหม่"""
    try:
        r = requests.get(f"{TG_API}/getUpdates",
                         params={"offset": offset, "timeout": 20}, timeout=40)
        updates = r.json().get("result", [])
    except Exception as e:
        print(f"อ่านคำสั่ง Telegram ไม่สำเร็จ: {type(e).__name__}", flush=True)
        time.sleep(5)
        return offset

    for u in updates:
        offset = u["update_id"] + 1
        msg = u.get("message") or {}
        # รับคำสั่งจากแชตของเจ้าของเท่านั้น
        if str((msg.get("chat") or {}).get("id")) != TG_CHAT:
            continue
        text = (msg.get("text") or "").strip().lower()
        mins = int(elapsed // 60)
        if text.startswith("/shot"):
            tg_photo(page, f"{ACCOUNT} | รันมาแล้ว {mins} นาที")
        elif text.startswith("/status"):
            left = int((STAY_SECONDS - elapsed) // 60)
            tg_text(f"{ACCOUNT} กำลังทำงาน | รันมาแล้ว {mins} นาที เหลืออีก {left} นาที")
    return offset


def run():
    os.makedirs(SHOT_DIR, exist_ok=True)
    storage_state_env = os.environ.get("GAME_STORAGE_STATE")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = None
        page = None
        try:
            if storage_state_env:
                context = browser.new_context(
                    storage_state=json.loads(storage_state_env),
                    viewport={"width": 1280, "height": 720},
                )
            else:
                print("คำเตือน: ไม่มี GAME_STORAGE_STATE จะเข้าเกมแบบไม่ล็อกอิน", flush=True)
                context = browser.new_context(viewport={"width": 1280, "height": 720})

            page = context.new_page()
            print(f"กำลังเปิดเกม: {GAME_URL}", flush=True)
            page.goto(GAME_URL, wait_until="load", timeout=120000)

            time.sleep(5)
            shot(page, "00_start")

            offset = tg_skip_old() if TG_ON else 0
            if TG_ON:
                tg_photo(page, f"{ACCOUNT} เริ่มทำงานแล้ว พิมพ์ /shot เพื่อขอรูป หรือ /status เพื่อดูสถานะ")
            else:
                print("ไม่ได้ตั้งค่า Telegram จะทำงานโดยไม่รับคำสั่ง", flush=True)

            print(f"เปิดเกมทิ้งไว้ {STAY_SECONDS} วินาที", flush=True)
            start = time.monotonic()
            next_shot = SHOT_EVERY
            n = 0
            while True:
                elapsed = time.monotonic() - start
                if elapsed >= STAY_SECONDS:
                    break
                if elapsed >= next_shot:
                    n += 1
                    shot(page, f"{n:02d}_at_{int(elapsed // 60):03d}min")
                    next_shot += SHOT_EVERY
                if TG_ON:
                    offset = tg_poll(page, offset, elapsed)
                else:
                    time.sleep(5)

            time.sleep(5)
            shot(page, "99_end")
            tg_photo(page, f"{ACCOUNT} จบรอบแล้ว")
            print("จบการทำงานรอบนี้เรียบร้อย", flush=True)

        except Exception:
            if page:
                shot(page, "error")
                tg_photo(page, f"{ACCOUNT} เกิดข้อผิดพลาด")
            raise
        finally:
            if context:
                context.close()
            browser.close()


if __name__ == "__main__":
    run()
