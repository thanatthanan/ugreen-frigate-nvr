# UGREEN NAS NVR Prototype (Frigate + go2rtc)

ต้นแบบระบบรวมศูนย์กล้องวงจรปิดทั้ง 4 ตัวบน **UGREEN NAS (`192.168.1.199`)** โดยออกแบบให้ **ถนอมฮาร์ดดิสก์ (Seagate IronWolf Pro / Toshiba N300)** ไม่เขียนข้อมูล 24/7 ตลอดเวลา แต่บันทึกเฉพาะช่วงที่ AI ตรวจจับคน/รถ/สัตว์ หรือความเคลื่อนไหว

---

## รายการกล้องในระบบปัจจุบัน (วง `192.168.1.x`)

| ชื่อกล้อง | IP | MAC Address | พอร์ต RTSP | สถานะ |
| :--- | :--- | :--- | :--- | :--- |
| **Frontyard** (Yoosee) | `192.168.1.101` | `AA:BB:CC:DD:EE:01` | `554` (UDP) | ✅ ทดสอบดึงภาพได้แล้ว (`HEVC 1920x2160 @ 15fps`) |
| **Living room** (Tuya/AJCloud) | `192.168.1.102` | `AA:BB:CC:DD:EE:02` | `554` (TCP) | ⏳ รอกรอกรหัสผ่านใน `.env` |
| **NetCam2** (VStarcam) | `192.168.1.117` | `AA:BB:CC:DD:EE:03` | `10554` (TCP) | ⏳ รอตั้งรหัสในเมนู `Plaintext passwords -> NVR/PC/WEB only` |
| **W42-52PHM** (Watashi) | `192.168.1.107` | `AA:BB:CC:DD:EE:04` | `554` (ปิดอยู่) | ⚠️ เช็กเมนูเปิด RTSP/ONVIF ในแอปของกล้อง |

---

## ขั้นตอนที่ 1: ทดสอบต้นแบบบน Mac ก่อนย้ายขึ้น NAS

1. คัดลอกไฟล์ `.env.example` เป็น `.env` แล้วกรอกรหัสผ่านกล้อง:
   ```bash
   cp .env.example .env
   ```
2. รันสคริปต์ทดสอบกล้องและสร้างหน้า Preview:
   ```bash
   python3 test_cameras.py
   ```
3. เปิดไฟล์ `preview.html` ในเบราว์เซอร์เพื่อดูภาพ Snapshot จริงและสถานะของกล้องทั้ง 4 ตัว

---

## ขั้นตอนที่ 2: ล็อก IP กล้องบน Router (`192.168.1.1`)

เข้าไปที่หน้าตั้งค่า Router (`192.168.1.1`) → **DHCP Reservation / Static IP** แล้วผูก MAC Address กับ IP เดิม:
- `AA:BB:CC:DD:EE:01` → `192.168.1.101`
- `AA:BB:CC:DD:EE:02` → `192.168.1.102`
- `AA:BB:CC:DD:EE:04` → `192.168.1.107`
- `AA:BB:CC:DD:EE:03` → `192.168.1.117`

---

## ขั้นตอนที่ 3: ติดตั้งขึ้น UGREEN NAS (`192.168.1.199`)

1. สร้างโฟลเดอร์บน UGREEN NAS เช่น `/docker/frigate` (และโฟลเดอร์ย่อย `config` กับ `storage`)
2. คัดลอกไฟล์เหล่านี้ไปวางใน `/docker/frigate`:
   - `docker-compose.yml`
   - `.env` (ที่กรอกรหัสผ่านแล้ว)
   - `config/config.yml` (เปลี่ยน `enabled: true` ให้กล้องที่พร้อมแล้ว)
3. เปิดแอป **Docker** ใน UGOS Pro → **Project** → **Create** → เลือก `docker-compose.yml` แล้วกด **Deploy**
4. เปิดหน้าเว็บ Frigate ได้ที่:
   - `https://192.168.1.199:8971` (มีรหัสผ่าน — ดูรหัสแรกเข้าจาก Container Logs)
   - หรือ `http://192.168.1.199:5000` (เข้าดูในวง LAN ได้ทันที)
