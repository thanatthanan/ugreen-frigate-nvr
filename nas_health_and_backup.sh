#!/usr/bin/env bash
# UGREEN NAS NVR Health Check & Config Backup Script
# Run inside /volume1/docker/frigate on the NAS (with sudo if needed for docker)

set -euo pipefail

BASE_DIR="/volume1/docker/frigate"
BACKUP_DIR="${BASE_DIR}/backups"
STAMP="$(date +%Y%m%d_%H%M%S)"

mkdir -p "${BACKUP_DIR}"
tar -czf "${BACKUP_DIR}/frigate_config_${STAMP}.tar.gz" -C "${BASE_DIR}" docker-compose.yml .env config/config.yml

# Keep only the 7 most recent backups
ls -1t "${BACKUP_DIR}"/frigate_config_*.tar.gz 2>/dev/null | tail -n +8 | xargs -r rm -f

echo "Backup created: ${BACKUP_DIR}/frigate_config_${STAMP}.tar.gz"
echo "--- Container Status ---"
docker ps --filter "name=frigate" --filter "name=tailscale" --format "table {{.Names}}\t{{.Status}}"

echo "--- Tailscale ---"
docker exec tailscale tailscale ip -4 || true

echo "--- Frigate Camera Stats ---"
curl -s http://127.0.0.1:5000/api/stats | python3 -c '
import sys, json
d = json.load(sys.stdin)
for name, c in d.get("cameras", {}).items():
    fps = c.get("camera_fps")
    det = c.get("detection_fps")
    qual = c.get("connection_quality")
    print(f"{name:12s} | fps={fps} | det={det} | quality={qual}")
print("detectors:", d.get("detectors"))
'
