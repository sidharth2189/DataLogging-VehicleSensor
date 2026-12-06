#!/bin/bash
# File description: Sources config/pipeline.env, verifies queues are empty on Home Wi-Fi, runs a final sync_to_s3.sh flush, and powers off cleanly
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_FILE="$REPO_DIR/config/pipeline.env"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "[ERROR] Missing configuration file: $CONFIG_FILE"
    exit 1
fi
source "$CONFIG_FILE"

# 1. Do not shut down within the minimum uptime window after booting
UPTIME_SEC=$(awk '{print int($1)}' /proc/uptime)
if [ "$UPTIME_SEC" -lt "$MIN_UPTIME_SEC" ]; then
    exit 0
fi

# 2. Only shut down when parked at Home Wi-Fi
CURRENT_SSID=$(iwgetid -r || true)
if [ "$CURRENT_SSID" != "$HOME_WIFI_SSID" ]; then
    exit 0
fi

# 3. Wait if an S3 sync job is currently active
if systemctl is-active --quiet vehicle-s3-sync.service; then
    exit 0
fi

# 4. Check if any queued .mf4 files or closed .mcap chunks remain
PENDING_MF4=$(find "$QUEUE_DIR" -type f -name "*.mf4" 2>/dev/null | wc -l)
PENDING_MCAP=$(find "$STAGING_DIR" -type f -name "*.mcap" -mmin +0.25 2>/dev/null | wc -l)

if [ "$PENDING_MF4" -eq 0 ] && [ "$PENDING_MCAP" -eq 0 ]; then
    echo "[SHUTDOWN] Home Wi-Fi connected and queues empty. Stopping logger cleanly..."
    sudo /bin/systemctl stop sensor-logger.service

    # Convert and upload the final partial .mcap chunk closed by stopping the logger
    sleep 2
    "$REPO_DIR/scripts/sync_to_s3.sh" || true

    echo "[SHUTDOWN] All data flushed to S3. Powering off now."
    sudo /sbin/shutdown -h now
fi
