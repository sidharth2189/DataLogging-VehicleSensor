#!/bin/bash
# File description: One-command setup script for dependencies, NVMe buffer folders, sudoers rules, and systemd units
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_FILE="$REPO_DIR/config/pipeline.env"
TARGET_USER="${SUDO_USER:-$USER}"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "[ERROR] Missing configuration file: $CONFIG_FILE"
    exit 1
fi
source "$CONFIG_FILE"

STAGING_DIR="${STAGING_DIR:-/mnt/nvme/staging}"
QUEUE_DIR="${QUEUE_DIR:-/mnt/nvme/upload_queue}"

echo "============================================================"
echo " Installing Vehicle Sensor Data Logger"
echo " Repo Directory : $REPO_DIR"
echo " Target User    : $TARGET_USER"
echo " Staging Dir    : $STAGING_DIR"
echo " Queue Dir      : $QUEUE_DIR"
echo "============================================================"

# 1. Install required system packages
echo "[1/6] Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y awscli wireless-tools python3-pip

# 2. Install Python dependencies for MCAP <-> MF4 conversion
echo "[2/6] Installing Python packages (asammdf, mcap, mcap-ros2-support, numpy)..."
pip3 install --user --break-system-packages asammdf mcap mcap-ros2-support numpy 2>/dev/null || \
    pip3 install --user asammdf mcap mcap-ros2-support numpy

# 3. Create NVMe staging and upload queue directories from config/pipeline.env
echo "[3/6] Creating NVMe buffer directories..."
sudo mkdir -p "$STAGING_DIR" "$QUEUE_DIR"
sudo chown -R "$TARGET_USER:$TARGET_USER" "$STAGING_DIR" "$QUEUE_DIR"

# 4. Set executable permissions on scripts
echo "[4/6] Setting executable permissions on scripts..."
chmod +x "$REPO_DIR"/scripts/*.sh "$REPO_DIR"/scripts/*.py

# 5. Configure passwordless sudo for clean logger stop & auto-shutdown
echo "[5/6] Configuring sudoers rule for idle shutdown..."
SUDOERS_FILE="/etc/sudoers.d/pi-logger-shutdown"
echo "$TARGET_USER ALL=(ALL) NOPASSWD: /bin/systemctl stop sensor-logger.service, /sbin/shutdown" | sudo tee "$SUDOERS_FILE" > /dev/null
sudo chmod 0440 "$SUDOERS_FILE"

# 6. Install and enable systemd services and timers
echo "[6/6] Installing and enabling systemd services & timers..."
sudo cp "$REPO_DIR"/systemd/*.service "$REPO_DIR"/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sensor-logger.service
sudo systemctl enable --now vehicle-s3-sync.timer
sudo systemctl enable --now idle-shutdown.timer

echo "============================================================"
echo " Installation Complete!"
echo " Next Steps:"
echo "  1. Edit $CONFIG_FILE to set HOME_WIFI_SSID and S3_BUCKET"
echo "  2. Run 'aws configure' as $TARGET_USER (Region: ap-south-1)"
echo "  3. Configure S3 multipart settings:"
echo "     aws configure set default.s3.max_concurrent_requests 4"
echo "     aws configure set default.s3.multipart_threshold 64MB"
echo "     aws configure set default.s3.multipart_chunksize 32MB"
echo "============================================================"
