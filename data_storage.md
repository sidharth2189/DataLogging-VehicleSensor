# Vehicle ADAS Data Logger — Automated MCAP-to-MF4 & AWS S3 Wi-Fi Offload

This guide configures your **Raspberry Pi 5** (mounted inside your vehicle) to automatically convert 5-minute `.mcap` sensor chunks into **ASAM MDF 4.10 (`.mf4`)** files on the road and upload them to **AWS S3 (`ap-south-1` Mumbai)** whenever you park at home and connect to your Wi-Fi.

---

## Architecture Overview

1. **On the Road (Offline):** ROS 2 records 5-minute `.mcap` chunks to `/mnt/nvme/staging/`. Every 2 minutes, a background job converts closed `.mcap` files into `.mf4` files inside `/mnt/nvme/upload_queue/`.
2. **At Home (Wi-Fi Station):** Once parked within range of your home Wi-Fi (`YOUR_HOME_WIFI_NAME`), the Pi automatically connects, pushes all queued `.mf4` files to AWS S3 using checksum-verified multipart uploads, and deletes local copies only after S3 confirms integrity.
3. **Cost Optimization (AWS Lifecycle):** Newly uploaded `.mf4` files stay in **S3 Standard** for 3 days (allowing free inspection/downloads within the 100 GB/month free egress tier) before transitioning automatically to **S3 Glacier Deep Archive** (~₹0.09/GB/month).

---

## 1. AWS S3 Bucket & IAM Setup (One-Time in AWS Console)

### Step 1.1: Create the S3 Bucket
1. Open **AWS S3** → **Create bucket**.
2. **Region:** Select **Asia Pacific (Mumbai) `ap-south-1`** for lowest latency and fastest uploads from India.
3. **Bucket Name:** Choose a globally unique name (e.g., `vehicle-adas-sensor-logs-2026`).
4. Keep **Block all public access** enabled and create the bucket.

### Step 1.2: Add a 3-Day Glacier Deep Archive Lifecycle Rule
At ~1 hour/day of driving (~300 GB/month), transitioning files to Glacier Deep Archive after 3 days keeps recurring storage costs low (~₹130–₹540/month) while preserving 99.999999999% durability:
1. Open your bucket → **Management** tab → **Create lifecycle rule**.
2. **Rule name:** `ArchiveOldMF4`
3. **Rule scope:** Apply to all objects in the bucket.
4. **Lifecycle rule actions:** Check **Transition current versions of objects between storage classes**.
5. **Storage class transition:** Select **Glacier Deep Archive** at **3 days** after object creation.
6. Save the rule.

### Step 1.3: Create a Restricted IAM Uploader User
Create an IAM user with upload-only permissions so your vehicle's Pi cannot accidentally delete archived logs:
1. Go to **IAM** → **Users** → **Create user** (`vehicle-pi-uploader`).
2. Attach the following inline JSON policy (replace `vehicle-adas-sensor-logs-2026` with your bucket name):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:ListBucket",
        "s3:AbortMultipartUpload"
      ],
      "Resource": [
        "arn:aws:s3:::vehicle-adas-sensor-logs-2026",
        "arn:aws:s3:::vehicle-adas-sensor-logs-2026/*"
      ]
    }
  ]
}
```

3. Open the user → **Security credentials** → **Create access key** (Command Line Interface) and save the **Access Key ID** and **Secret Access Key**.

---

## 2. Raspberry Pi 5 Setup

### Step 2.1: Install & Tune AWS CLI
SSH into your Raspberry Pi 5 and install the AWS CLI:

```bash
sudo apt update && sudo apt install -y awscli wireless-tools
aws configure
```

Enter your IAM credentials when prompted:
* **AWS Access Key ID:** `<YOUR_ACCESS_KEY>`
* **AWS Secret Access Key:** `<YOUR_SECRET_KEY>`
* **Default region name:** `ap-south-1`
* **Default output format:** `json`

Tune S3 multipart settings for fast, resilient Wi-Fi transfers of ~700 MB `.mf4` files:

```bash
aws configure set default.s3.max_concurrent_requests 4
aws configure set default.s3.multipart_threshold 64MB
aws configure set default.s3.multipart_chunksize 32MB
```

### Step 2.2: Create the Conversion & Upload Script (`/home/pi/sync_to_s3.sh`)
Ensure `/home/pi/mcap_mf4_converter.py` is already saved on your Pi, then create `/home/pi/sync_to_s3.sh` (update `S3_BUCKET` and `HOME_WIFI_SSID` to match your setup):

```bash
cat << 'EOF' > /home/pi/sync_to_s3.sh
#!/bin/bash
set -e

STAGING_DIR="/mnt/nvme/staging"
QUEUE_DIR="/mnt/nvme/upload_queue"
S3_BUCKET="s3://vehicle-adas-sensor-logs-2026"
HOME_WIFI_SSID="YOUR_HOME_WIFI_NAME"

mkdir -p "\(STAGING_DIR" "\)QUEUE_DIR"

# 1. Convert any closed .mcap files (not modified in the last 15 seconds) into .mf4
find "\$STAGING_DIR" -type f -name "*.mcap" -mmin +0.25 | while read -r mcap_file; do
    base_name=(basename "mcap_file" .mcap)
    mf4_out="\(QUEUE_DIR/\){base_name}.mf4"
    echo "[CONVERT] Converting \(mcap_file ->\)mf4_out"
    if python3 /home/pi/mcap_mf4_converter.py to_mf4 "\(mcap_file" "\)mf4_out"; then
        rm -f "\$mcap_file"
    fi
done

# 2. Verify connection to your specific Home Wi-Fi before uploading
CURRENT_SSID=\$(iwgetid -r || true)
if [ "\(CURRENT_SSID" != "\)HOME_WIFI_SSID" ]; then
    echo "[SKIP] Not on home Wi-Fi (Current: \${CURRENT_SSID:-none}). Waiting..."
    exit 0
fi

# 3. Move queued .mf4 files to AWS S3 (verifies checksum before deleting local copy)
if [ -n "(ls -A "QUEUE_DIR"/*.mf4 2>/dev/null)" ]; then
    echo "[UPLOAD] Home Wi-Fi detected (\$HOME_WIFI_SSID). Uploading .mf4 files to \$S3_BUCKET..."
    aws s3 mv "\(QUEUE_DIR/" "\)S3_BUCKET/" \
        --recursive \
        --exclude "*" \
        --include "*.mf4" \
        --only-show-errors
    echo "[DONE] All queued .mf4 files safely uploaded to AWS S3."
fi
EOF

chmod +x /home/pi/sync_to_s3.sh
```

### Step 2.3: Configure `systemd` Service & Timer
Create the `systemd` unit file `/etc/systemd/system/vehicle-s3-sync.service`:

```bash
sudo tee /etc/systemd/system/vehicle-s3-sync.service > /dev/null << 'EOF'
[Unit]
Description=Convert MCAP to MF4 and upload to AWS S3 on Home Wi-Fi
After=network-online.target

[Service]
Type=oneshot
User=pi
ExecStart=/home/pi/sync_to_s3.sh
EOF
```

Create the `systemd` timer `/etc/systemd/system/vehicle-s3-sync.timer` to check every 2 minutes:

```bash
sudo tee /etc/systemd/system/vehicle-s3-sync.timer > /dev/null << 'EOF'
[Unit]
Description=Run Vehicle S3 Sync every 2 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=2min
Unit=vehicle-s3-sync.service

[Install]
WantedBy=timers.target
EOF
```

Enable and start the timer:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now vehicle-s3-sync.timer
```

---

## 3. Daily Operating Workflow & Verification

1. **Drive:** Start your vehicle. The pass-through USB-C PD power bank keeps the Raspberry Pi 5 running smoothly across engine cranking dips while ROS 2 writes 5-minute `.mcap` chunks to `/mnt/nvme/staging/`.
2. **Background Conversion:** Every 2 minutes, `vehicle-s3-sync.timer` converts completed `.mcap` files into `.mf4` files in `/mnt/nvme/upload_queue/`.
3. **Park at Home:** Pull into your home parking spot. The Pi auto-connects to `YOUR_HOME_WIFI_NAME` and flushes the day's ~10 GB of `.mf4` logs to AWS S3 Mumbai while powered by your pass-through power bank.

### Useful Monitoring Commands
* **Check timer status:** `systemctl status vehicle-s3-sync.timer`
* **View live conversion/upload logs:** `journalctl -u vehicle-s3-sync.service -f`
* **Check remaining local queue:** `ls -lh /mnt/nvme/upload_queue/`

### Logger auto start and shutdown
1. The systemd auto-start service for  [logger launch](launch/logger.launch.py) so sensor recording starts automatically when the ignition key is turned on.

[Auto-Start](systemd/sensor-logger.service) systemd Service for [logger launch](launch/logger.launch.py)
This service launches camera, radar, static TF, and ```.mcap``` recorder automatically on boot when the ignition key is turned on. It uses ```SIGINT``` on stop so ```ros2 bag record``` cleanly closes and indexes the active ```.mcap``` file before shutdown.

Create ```/etc/systemd/system/sensor-logger.service```

(Adjust ```ROS_DISTRO``` to ```humble``` or ```jazzy```, and update ```/home/pi/ros2_ws/install/setup.bash``` if ```ti_mmwave_rospkg``` workspace is in a different folder).

Enable Auto-Start on Boot
```
sudo systemctl daemon-reload
sudo systemctl enable --now sensor-logger.service
```

2. A clean shutdown script that powers off the Raspberry Pi 5 once upload_queue is empty (so the power bank doesn't drain overnight after finishing the S3 upload)

Because your pass-through power bank keeps the Raspberry Pi 5 running after you turn off the ignition, this watchdog checks if:

    • The Pi has been booted for at least 5 minutes (so it never shuts down while you are pulling out of your driveway).
    • The Pi is connected to your Home Wi-Fi.
    • Both ```/mnt/nvme/staging/``` (```.mcap```) and ```/mnt/nvme/upload_queue/``` (```.mf4```) are completely empty, and no S3 upload is currently running.
When all conditions are met, it stops [```sensor-logger.service```](systemd/sensor-logger.service) cleanly (closing the final ```.mcap```), runs one last conversion + S3 upload pass for that final partial chunk, and powers off the Pi so your power bank goes to sleep.

Step A: Allow Passwordless Stop & Shutdown for User ```pi```
```
sudo tee /etc/sudoers.d/pi-logger-shutdown > /dev/null << 'EOF'
pi ALL=(ALL) NOPASSWD: /bin/systemctl stop sensor-logger.service, /sbin/shutdown
EOF
sudo chmod 0440 /etc/sudoers.d/pi-logger-shutdown
```
Step B: Create ```/home/pi/idle_shutdown.sh```
(Set ```HOME_WIFI_SSID``` to match your home Wi-Fi name).
```
cat << 'EOF' > /home/pi/idle_shutdown.sh
#!/bin/bash
set -e

HOME_WIFI_SSID="YOUR_HOME_WIFI_NAME"
STAGING_DIR="/mnt/nvme/staging"
QUEUE_DIR="/mnt/nvme/upload_queue"
MIN_UPTIME_SEC=300

# 1. Do not shut down within the first 5 minutes of booting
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
    /home/pi/sync_to_s3.sh || true

    echo "[SHUTDOWN] All data flushed to S3. Powering off now."
    sudo /sbin/shutdown -h now
fi
EOF

chmod +x /home/pi/idle_shutdown.sh
```

Step C: Create ```systemd``` Service & Timer (```/etc/systemd/system/idle-shutdown.*```)
```
sudo tee /etc/systemd/system/idle-shutdown.service > /dev/null << 'EOF'
[Unit]
Description=Gracefully shut down Pi after Home Wi-Fi S3 upload completes
After=network-online.target

[Service]
Type=oneshot
User=pi
ExecStart=/home/pi/idle_shutdown.sh
EOF

sudo tee /etc/systemd/system/idle-shutdown.timer > /dev/null << 'EOF'
[Unit]
Description=Check every 2 minutes if Pi can cleanly power off at home

[Timer]
OnBootSec=5min
OnUnitActiveSec=2min
Unit=idle-shutdown.service

[Install]
WantedBy=timers.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now idle-shutdown.timer
```

### Quick Verification Commands
1. Check auto-start logger status: ```systemctl status sensor-logger.service```
2. Check shutdown watchdog timer: ```systemctl status idle-shutdown.timer```
3. Test dry-run without shutting down: Temporarily comment out ```sudo /sbin/shutdown -h now``` in ```/home/pi/idle_shutdown.sh``` and run ```/home/pi/idle_shutdown.sh``` manually while connected to your home Wi-Fi.
