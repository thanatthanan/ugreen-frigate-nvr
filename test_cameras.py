#!/usr/bin/env python3
"""
UGREEN NVR Prototype - Camera Diagnostic & Snapshot Dashboard Generator
Checks all 4 home cameras on 192.168.1.x, probes RTSP streams with ffprobe,
captures live snapshots with ffmpeg, and generates preview.html.
"""

import os
import html
import socket
import subprocess
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SNAP_DIR = BASE_DIR / "snapshots"
ENV_FILE = BASE_DIR / ".env"


def load_env(path: Path) -> dict:
    env = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def check_port(ip: str, port: int, timeout: float = 1.0) -> bool:
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        s.close()
        return True
    except Exception:
        return False


def probe_stream(rtsp_url: str, transport: str = "tcp") -> dict:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-rtsp_transport", transport,
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate",
        "-of", "default=noprint_wrappers=1",
        rtsp_url,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            err = res.stderr.strip().splitlines()[-1] if res.stderr.strip() else "ffprobe failed"
            return {"ok": False, "error": err}
        info = {}
        for line in res.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                info[k.strip()] = v.strip()
        return {"ok": True, "info": info}
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}


def capture_snapshot(rtsp_url: str, out_path: Path, transport: str = "tcp") -> bool:
    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-rtsp_transport", transport,
        "-i", rtsp_url,
        "-frames:v", "1",
        "-q:v", "3",
        str(out_path),
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
        return res.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0
    except subprocess.TimeoutExpired:
        return False


def main():
    SNAP_DIR.mkdir(exist_ok=True)
    env = load_env(ENV_FILE)

    nas_ok = check_port("192.168.1.199", 445) or check_port("192.168.1.199", 80)
    print(f"NAS (192.168.1.199) reachable: {'YES' if nas_ok else 'NO'}")

    cameras = [
        {
            "id": "frontyard",
            "name": "Frontyard (Yoosee)",
            "ip": "192.168.1.101",
            "mac": "AA:BB:CC:DD:EE:01",
            "port": 554,
            "transport": "udp",
            "url": "rtsp://192.168.1.101:554/onvif1",
            "needs_auth": False,
        },
        {
            "id": "living_room",
            "name": "Living room (Tuya / AJCloud)",
            "ip": "192.168.1.102",
            "mac": "AA:BB:CC:DD:EE:02",
            "port": 554,
            "transport": "tcp",
            "user_key": "FRIGATE_LIVING_ROOM_USER",
            "pass_key": "FRIGATE_LIVING_ROOM_PASS",
            "url_template": "rtsp://{user}:{pwd}@192.168.1.102:554/live/ch0",
            "needs_auth": True,
        },
        {
            "id": "netcam2",
            "name": "NetCam2 (VStarcam)",
            "ip": "192.168.1.119",
            "mac": "AA:BB:CC:DD:EE:03",
            "port": 10554,
            "transport": "tcp",
            "user_key": "FRIGATE_NETCAM2_USER",
            "pass_key": "FRIGATE_NETCAM2_PASS",
            "url_template": "rtsp://{user}:{pwd}@192.168.1.119:10554/tcp/av0_0",
            "needs_auth": True,
        },
        {
            "id": "watashi_cam",
            "name": "W42-52PHM (Watashi)",
            "ip": "192.168.1.107",
            "mac": "AA:BB:CC:DD:EE:04",
            "port": 554,
            "transport": "tcp",
            "user_key": "FRIGATE_WATASHI_USER",
            "pass_key": "FRIGATE_WATASHI_PASS",
            "url_template": "rtsp://{user}:{pwd}@192.168.1.107:554/stream1",
            "needs_auth": True,
        },
    ]

    cards = []
    for cam in cameras:
        port_open = check_port(cam["ip"], cam["port"])
        status_label = "PORT CLOSED"
        status_class = "warn"
        detail = f"Port {cam['port']} is closed"
        snap_rel = ""

        if port_open:
            if cam["needs_auth"]:
                user = env.get(cam["user_key"], "")
                pwd = env.get(cam["pass_key"], "")
                if not user or not pwd or pwd == "CHANGE_ME":
                    status_label = "NEEDS PASSWORD (.env)"
                    status_class = "warn"
                    detail = f"Port {cam['port']} OPEN — set {cam['pass_key']} in .env"
                    url = None
                else:
                    url = cam["url_template"].format(user=user, pwd=pwd)
            else:
                url = cam["url"]

            if url:
                probe = probe_stream(url, cam["transport"])
                if probe["ok"]:
                    info = probe["info"]
                    res_str = f"{info.get('width', '?')}x{info.get('height', '?')}"
                    codec = info.get("codec_name", "?").upper()
                    fps = info.get("r_frame_rate", "?")
                    snap_file = SNAP_DIR / f"{cam['id']}.jpg"
                    snap_ok = capture_snapshot(url, snap_file, cam["transport"])
                    status_label = "ONLINE"
                    status_class = "ok"
                    detail = f"{codec} {res_str} @ {fps} ({cam['transport'].upper()})"
                    if snap_ok:
                        snap_rel = f"snapshots/{cam['id']}.jpg"
                else:
                    status_label = "STREAM ERROR"
                    status_class = "err"
                    detail = probe["error"]

        print(f"[{status_label}] {cam['name']} ({cam['ip']}:{cam['port']}) -> {detail}")
        cards.append((cam, status_label, status_class, detail, snap_rel))

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    card_html = []
    for cam, label, cls, detail, snap in cards:
        img_block = (
            f'<img src="{html.escape(snap)}" alt="{html.escape(cam["name"])}">'
            if snap
            else '<div class="placeholder">ยังไม่มีภาพตัวอย่าง<br><small>ตั้งค่า RTSP/รหัสผ่านใน .env แล้วรัน test_cameras.py ใหม่</small></div>'
        )
        card_html.append(f"""
        <div class="card">
          <div class="card-header">
            <span class="title">{html.escape(cam['name'])}</span>
            <span class="badge {cls}">{html.escape(label)}</span>
          </div>
          <div class="preview">{img_block}</div>
          <div class="meta">
            <div>IP: <code>{html.escape(cam['ip'])}:{cam['port']}</code> | MAC: <code>{html.escape(cam['mac'])}</code></div>
            <div>{html.escape(detail)}</div>
          </div>
        </div>
        """)

    page = f"""<!doctype html>
<html lang="th">
<head>
  <meta charset="utf-8">
  <title>UGREEN NVR Prototype - Camera Preview</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 22px; }}
    .sub {{ color: #94a3b8; font-size: 13px; margin-bottom: 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 12px; overflow: hidden; }}
    .card-header {{ display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; border-bottom: 1px solid #334155; }}
    .title {{ font-weight: 600; }}
    .badge {{ font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 999px; }}
    .badge.ok {{ background: #14532d; color: #86efac; }}
    .badge.warn {{ background: #78350f; color: #fde68a; }}
    .badge.err {{ background: #7f1d1d; color: #fca5a5; }}
    .preview {{ aspect-ratio: 16 / 9; background: #020617; display: flex; align-items: center; justify-content: center; overflow: hidden; }}
    .preview img {{ width: 100%; height: 100%; object-fit: contain; }}
    .placeholder {{ text-align: center; color: #64748b; padding: 20px; line-height: 1.5; }}
    .meta {{ padding: 10px 16px; font-size: 12px; color: #cbd5e1; line-height: 1.6; }}
    code {{ background: #0f172a; padding: 1px 5px; border-radius: 4px; color: #38bdf8; }}
  </style>
</head>
<body>
  <h1>UGREEN NAS NVR Prototype (4 Cameras)</h1>
  <div class="sub">อัปเดตล่าสุด: {now_str} | NAS: <code>192.168.1.199</code> ({'ออนไลน์' if nas_ok else 'ไม่ตอบสนอง'})</div>
  <div class="grid">
    {''.join(card_html)}
  </div>
</body>
</html>
"""
    out_html = BASE_DIR / "preview.html"
    out_html.write_text(page, encoding="utf-8")
    print(f"\nGenerated: {out_html}")


if __name__ == "__main__":
    main()
