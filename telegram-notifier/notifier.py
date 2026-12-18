#!/usr/bin/env python3
"""Lightweight Telegram Notifier for Frigate 0.18+ with GenAI Thai Summaries.

Uses Python standard library only (zero external dependencies, zero HDD writes).
Polls Frigate's internal HTTP API (/api/review), waits briefly for GenAI review
summaries (or object descriptions), and sends a snapshot + Thai summary to Telegram.
If the Mac mini Ollama server is offline/asleep, falls back cleanly after
GENAI_WAIT_SECONDS so alerts are never silently dropped.
"""

from __future__ import annotations

import datetime
import html
import json
import os
import pathlib
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


def _load_dotenv_defaults() -> None:
    """Load ../.env into os.environ for keys not already set (helpful for CLI --test)."""
    env_path = pathlib.Path(__file__).resolve().parent.parent / ".env"
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


def _normalize_public_url(raw: str) -> str:
    url = raw.strip().rstrip("/")
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


_load_dotenv_defaults()

FRIGATE_URL = os.environ.get("FRIGATE_URL", "http://frigate:5000").rstrip("/")
FRIGATE_PUBLIC_URL = _normalize_public_url(os.environ.get("FRIGATE_PUBLIC_URL", ""))
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
CAMERAS = [
    c.strip()
    for c in os.environ.get("CAMERAS", "frontyard").split(",")
    if c.strip()
]
POLL_INTERVAL = max(2, int(os.environ.get("POLL_INTERVAL", "5")))
GENAI_WAIT_SECONDS = max(5, int(os.environ.get("GENAI_WAIT_SECONDS", "75")))
MIN_THREAT_LEVEL = int(os.environ.get("MIN_THREAT_LEVEL", "0"))
COOLDOWN_SECONDS = max(0, int(os.environ.get("COOLDOWN_SECONDS", "15")))
TZ_OFFSET_HOURS = int(os.environ.get("TZ_OFFSET_HOURS", "7"))

BKK_TZ = datetime.timezone(datetime.timedelta(hours=TZ_OFFSET_HOURS))

LABEL_TH = {
    "person": "คน",
    "car": "รถยนต์",
    "motorcycle": "มอเตอร์ไซค์",
    "bicycle": "จักรยาน",
    "dog": "สุนัข",
    "cat": "แมว",
    "package": "พัสดุ",
}

CAMERA_TH = {
    "frontyard": "หน้าบ้าน / โรงจอดรถ",
    "living_room": "ห้องนั่งเล่น",
    "netcam2": "โซนครัว",
}

THREAT_BADGE = {
    0: "🟢 ระดับปกติ",
    1: "🟡 น่าสงสัย",
    2: "🔴 อันตราย!",
}

_running = True


def _handle_signal(signum, _frame):
    global _running
    log(f"Received signal {signum}, shutting down...")
    _running = False


signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)


def log(msg: str) -> None:
    now = datetime.datetime.now(BKK_TZ).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {msg}", flush=True)


def is_telegram_configured() -> bool:
    if not TELEGRAM_BOT_TOKEN or TELEGRAM_BOT_TOKEN == "CHANGE_ME":
        return False
    if not TELEGRAM_CHAT_ID or TELEGRAM_CHAT_ID == "CHANGE_ME":
        return False
    return True


def http_get_json(url: str, timeout: int = 10):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get_bytes(url: str, timeout: int = 15) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def send_telegram_photo(image_bytes: bytes, caption: str, filename: str = "snapshot.jpg") -> None:
    boundary = f"----FrigateTelegram{uuid.uuid4().hex}"
    fields = {
        "chat_id": TELEGRAM_CHAT_ID,
        "caption": caption[:1024],
        "parse_mode": "HTML",
    }

    body = bytearray()
    for name, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")

    content_type = "image/webp" if filename.endswith(".webp") else "image/jpeg"
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'.encode()
    )
    body.extend(f"Content-Type: {content_type}\r\n\r\n".encode())
    body.extend(image_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendPhoto"
    req = urllib.request.Request(
        url,
        data=bytes(body),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")


def send_telegram_text(text: str) -> None:
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": TELEGRAM_CHAT_ID,
            "text": text[:4096],
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")


def fetch_event_description(detection_ids: list[str]) -> tuple[str | None, str | None]:
    """Return (description, best_event_id) from tracked object events."""
    best_event_id = detection_ids[0] if detection_ids else None
    for det_id in detection_ids[:5]:
        try:
            ev = http_get_json(f"{FRIGATE_URL}/api/events/{urllib.parse.quote(det_id)}", timeout=6)
        except Exception:
            continue
        if ev.get("has_snapshot"):
            best_event_id = det_id
        desc = (ev.get("data") or {}).get("description")
        if desc and str(desc).strip():
            return str(desc).strip(), det_id
    return None, best_event_id


def fetch_best_snapshot(camera: str, review_id: str, event_id: str | None) -> tuple[bytes | None, str]:
    candidates = []
    if event_id:
        candidates.append(
            (
                f"{FRIGATE_URL}/api/events/{urllib.parse.quote(event_id)}/snapshot.jpg?bbox=1&timestamp=1",
                "snapshot.jpg",
            )
        )
    candidates.append(
        (
            f"{FRIGATE_URL}/api/review/{urllib.parse.quote(review_id)}/thumbnail.webp",
            "thumb.webp",
        )
    )
    candidates.append(
        (
            f"{FRIGATE_URL}/api/{urllib.parse.quote(camera)}/latest.jpg?h=720",
            "latest.jpg",
        )
    )
    for url, fname in candidates:
        try:
            data = http_get_bytes(url, timeout=10)
            if data and len(data) > 500:
                return data, fname
        except Exception:
            continue
    return None, "snapshot.jpg"


def format_caption(review: dict, obj_desc: str | None) -> str:
    camera = review.get("camera", "unknown")
    cam_label = CAMERA_TH.get(camera, camera)
    start_ts = review.get("start_time") or time.time()
    time_str = datetime.datetime.fromtimestamp(start_ts, tz=BKK_TZ).strftime(
        "%d/%m/%Y %H:%M:%S"
    )

    data = review.get("data") or {}
    objects = data.get("objects") or []
    objects_th = ", ".join(LABEL_TH.get(o, o) for o in objects) or "ไม่ระบุ"

    metadata = data.get("metadata") or {}
    title = (metadata.get("title") or "").strip()
    short_summary = (metadata.get("shortSummary") or "").strip()
    scene = (metadata.get("scene") or "").strip()
    threat_level = metadata.get("potential_threat_level")
    concerns = metadata.get("other_concerns") or []

    if isinstance(threat_level, int) and threat_level in THREAT_BADGE:
        header = f"{THREAT_BADGE[threat_level]} | 📷 <b>{html.escape(cam_label)}</b>"
    else:
        header = f"📷 <b>แจ้งเตือนกล้อง: {html.escape(cam_label)}</b>"

    lines = [header]
    if title:
        lines.append(f"📌 <b>{html.escape(title)}</b>")

    summary_text = short_summary or scene or (obj_desc or "")
    if summary_text:
        lines.append(f"\n🤖 <b>สรุปจาก AI:</b>\n{html.escape(summary_text)}")
    else:
        lines.append("\nℹ️ <i>(ยังไม่ได้รับคำอธิบายจาก AI — Mac mini อาจหลับหรือปิดอยู่)</i>")

    if concerns and isinstance(concerns, list):
        concern_txt = ", ".join(str(c) for c in concerns if c)
        if concern_txt:
            lines.append(f"⚠️ <b>จุดสังเกต:</b> {html.escape(concern_txt)}")

    lines.append(f"\n🔎 <b>วัตถุที่พบ:</b> {html.escape(objects_th)}")
    lines.append(f"🕒 <b>เวลา:</b> {time_str}")

    if FRIGATE_PUBLIC_URL:
        lines.append(f'🔗 <a href="{html.escape(FRIGATE_PUBLIC_URL)}">เปิดดูใน Frigate</a>')

    return "\n".join(lines)


def run_test() -> int:
    if not is_telegram_configured():
        log("ERROR: กรุณาตั้งค่า TELEGRAM_BOT_TOKEN และ TELEGRAM_CHAT_ID ในไฟล์ .env ก่อนทดสอบ")
        return 1
    cam = CAMERAS[0] if CAMERAS else "frontyard"
    log(f"Sending test snapshot from camera '{cam}' to Telegram chat {TELEGRAM_CHAT_ID}...")
    img, fname = fetch_best_snapshot(cam, "test", None)
    now_str = datetime.datetime.now(BKK_TZ).strftime("%d/%m/%Y %H:%M:%S")
    caption = (
        f"✅ <b>ทดสอบระบบแจ้งเตือน Frigate + Local AI สำเร็จ!</b>\n"
        f"📷 <b>กล้อง:</b> {html.escape(CAMERA_TH.get(cam, cam))}\n"
        f"🕒 <b>เวลา:</b> {now_str}"
    )
    if FRIGATE_PUBLIC_URL:
        caption += f'\n🔗 <a href="{html.escape(FRIGATE_PUBLIC_URL)}">เปิดดูใน Frigate</a>'
    if img:
        send_telegram_photo(img, caption, fname)
    else:
        send_telegram_text(caption)
    log("Test message sent successfully!")
    return 0


def main() -> int:
    if "--test" in sys.argv:
        return run_test()

    log(
        f"Starting Frigate Telegram Notifier | Frigate={FRIGATE_URL} | "
        f"Cameras={','.join(CAMERAS)} | GenAI wait={GENAI_WAIT_SECONDS}s"
    )

    # Seed existing reviews on startup so container restart doesn't spam historical alerts
    seen_ids: set[str] = set()
    pending: dict[str, float] = {}  # review_id -> first_seen_monotonic
    last_sent_by_cam: dict[str, float] = {}
    last_config_warn = 0.0

    # Wait for Frigate to become reachable and seed current alert IDs
    while _running:
        try:
            cams_q = urllib.parse.quote(",".join(CAMERAS))
            existing = http_get_json(
                f"{FRIGATE_URL}/api/review?cameras={cams_q}&severity=alert&limit=25",
                timeout=10,
            )
            for item in existing:
                rid = item.get("id")
                if rid:
                    seen_ids.add(rid)
            log(f"Connected to Frigate. Seeded {len(seen_ids)} existing alerts (no historical spam).")
            break
        except Exception as e:
            log(f"Waiting for Frigate API ({FRIGATE_URL}): {e}")
            time.sleep(5)

    while _running:
        if not is_telegram_configured():
            now_m = time.monotonic()
            if now_m - last_config_warn >= 600:
                log(
                    "ยังไม่ได้ตั้งค่า TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID ใน .env "
                    "— ระบบจะรอจนกว่าจะกรอกค่าจริงแล้วรีสตาร์ต Container"
                )
                last_config_warn = now_m
            time.sleep(15)
            continue

        try:
            cams_q = urllib.parse.quote(",".join(CAMERAS))
            reviews = http_get_json(
                f"{FRIGATE_URL}/api/review?cameras={cams_q}&severity=alert&limit=15",
                timeout=10,
            )
        except Exception as e:
            log(f"Poll error: {e}")
            time.sleep(POLL_INTERVAL)
            continue

        now_ts = time.time()
        now_m = time.monotonic()

        for review in reversed(reviews):  # oldest new alert first
            rid = review.get("id")
            if not rid or rid in seen_ids:
                continue

            if rid not in pending:
                pending[rid] = now_m
                log(f"New alert detected: {rid} ({review.get('camera')}) — waiting for GenAI summary...")

            data = review.get("data") or {}
            metadata = data.get("metadata")
            end_time = review.get("end_time")
            detections = data.get("detections") or []

            has_review_ai = isinstance(metadata, dict) and bool(
                metadata.get("shortSummary") or metadata.get("scene") or metadata.get("title")
            )

            # Determine if we should wait longer for GenAI
            timed_out = False
            if end_time:
                elapsed_after_end = now_ts - float(end_time)
                timed_out = elapsed_after_end >= GENAI_WAIT_SECONDS
            else:
                # Alert is still ongoing; wait up to 2x timeout before sending fallback
                timed_out = (now_m - pending[rid]) >= (GENAI_WAIT_SECONDS * 2)

            if not has_review_ai and not timed_out:
                continue

            # Fetch object-level GenAI description & best snapshot event ID
            obj_desc, best_event_id = fetch_event_description(detections)

            # Check threat-level filter (only applies when GenAI provided a threat level)
            threat_level = (metadata or {}).get("potential_threat_level") if isinstance(metadata, dict) else None
            if isinstance(threat_level, int) and threat_level < MIN_THREAT_LEVEL:
                log(f"Skipping {rid}: threat_level={threat_level} < MIN_THREAT_LEVEL={MIN_THREAT_LEVEL}")
                seen_ids.add(rid)
                pending.pop(rid, None)
                continue

            # Per-camera cooldown check
            cam = review.get("camera", "frontyard")
            if now_m - last_sent_by_cam.get(cam, 0.0) < COOLDOWN_SECONDS:
                log(f"Skipping {rid}: camera '{cam}' within {COOLDOWN_SECONDS}s cooldown")
                seen_ids.add(rid)
                pending.pop(rid, None)
                continue

            caption = format_caption(review, obj_desc)
            img, fname = fetch_best_snapshot(cam, rid, best_event_id)

            try:
                if img:
                    send_telegram_photo(img, caption, fname)
                else:
                    send_telegram_text(caption)
                log(
                    f"Sent Telegram alert for {rid} (camera={cam}, "
                    f"review_ai={has_review_ai}, obj_ai={bool(obj_desc)})"
                )
                last_sent_by_cam[cam] = now_m
            except Exception as e:
                log(f"Failed to send Telegram alert for {rid}: {e}")
                # Retry on next cycle unless too old (>5 min)
                if now_m - pending[rid] < 300:
                    continue

            seen_ids.add(rid)
            pending.pop(rid, None)

        # Keep seen_ids bounded in memory
        if len(seen_ids) > 500:
            recent_ids = {r.get("id") for r in reviews if r.get("id")}
            seen_ids = recent_ids

        time.sleep(POLL_INTERVAL)

    return 0


if __name__ == "__main__":
    sys.exit(main())
