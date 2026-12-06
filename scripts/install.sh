#!/bin/bash
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_USER="${SUDO_USER:-$USER}"
NVME_BASE="/mnt/nvme"

echo "============================================================"
echo " Installing Vehicle Sensor Data Logger"
echo " Repo Directory : $REPO_DIR"
echo " Target User    : $TARGET_USER"
echo "============================================================"

# 1. Install required system packages
echo "[1/6] Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y awscli wireless-tools python3-pip

# 2. Install Python dependencies for MCAP <-> MF4 conversion
echo "[2/6] Installing Python packages (asammdf, mcap, mcap-ros2-support, numpy)..."
pip3 install --user --break-system-packages asammdf mcap mcap-ros2-support numpy 2>/dev/null || \
    pip3 install --user asammdf mcap mcap-ros2-support numpy

# 3. Create NVMe staging and upload queue directories
echo "[3/6] Creating NVMe buffer directories..."
sudo mkdir -p "$NVME_BASE/staging" "$NVME_BASE/upload_queue"
sudo chown -R "$TARGET_USER:$TARGET_USER" "$NVME_BASE"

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
echo "  1. Set HOME_WIFI_SSID in $REPO_DIR/scripts/sync_to_s3.sh"
echo "     and $REPO_DIR/scripts/idle_shutdown.sh"
echo "  2. Run 'aws configure' as $TARGET_USER (Region: ap-south-1)"
echo "  3. Configure S3 multipart settings:"
echo "     aws configure set default.s3.max_concurrent_requests 4"
echo "     aws configure set default.s3.multipart_threshold 64MB"
echo "     aws configure set default.s3.multipart_chunksize 32MB"
echo "============================================================"
