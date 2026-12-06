#!/bin/bash
# File description: Invokes /home/pi/DataLogging-VehicleSensor/scripts/mcap_mf4_converter.py and uses the generic s3://vehicle-logs bucket placeholder
set -e

REPO_DIR="/home/pi/DataLogging-VehicleSensor"
STAGING_DIR="/mnt/nvme/staging"
QUEUE_DIR="/mnt/nvme/upload_queue"
S3_BUCKET="s3://vehicle-logs"
HOME_WIFI_SSID="YOUR_HOME_WIFI_NAME"

mkdir -p "$STAGING_DIR" "$QUEUE_DIR"

# 1. Convert any closed .mcap files (not modified in the last 15 seconds) into .mf4
find "$STAGING_DIR" -type f -name "*.mcap" -mmin +0.25 | while read -r mcap_file; do
    base_name=$(basename "$mcap_file" .mcap)
    mf4_out="$QUEUE_DIR/${base_name}.mf4"
    echo "[CONVERT] Converting $mcap_file -> $mf4_out"
    if python3 "$REPO_DIR/scripts/mcap_mf4_converter.py" to_mf4 "$mcap_file" "$mf4_out"; then
        rm -f "$mcap_file"
    fi
done

# 2. Verify connection to your specific Home Wi-Fi before uploading
CURRENT_SSID=$(iwgetid -r || true)
if [ "$CURRENT_SSID" != "$HOME_WIFI_SSID" ]; then
    echo "[SKIP] Not on home Wi-Fi (Current: ${CURRENT_SSID:-none}). Waiting..."
    exit 0
fi

# 3. Move queued .mf4 files to AWS S3 (verifies checksum before deleting local copy)
if [ -n "$(ls -A "$QUEUE_DIR"/*.mf4 2>/dev/null)" ]; then
    echo "[UPLOAD] Home Wi-Fi detected ($HOME_WIFI_SSID). Uploading .mf4 files to $S3_BUCKET..."
    aws s3 mv "$QUEUE_DIR/" "$S3_BUCKET/" \
        --recursive \
        --exclude "*" \
        --include "*.mf4" \
        --only-show-errors
    echo "[DONE] All queued .mf4 files safely uploaded to AWS S3."
fi
