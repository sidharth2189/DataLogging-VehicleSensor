# Vehicle ADAS Data Logger — Automated MCAP-to-MF4 & AWS S3 Wi-Fi Offload

This guide configures your **Raspberry Pi 5** (mounted inside your vehicle) to automatically convert 5-minute `.mcap` sensor chunks into **ASAM MDF 4.10 (`.mf4`)** files on the road and upload them to **AWS S3 (`ap-south-1` Mumbai)** whenever you park at home and connect to your Wi-Fi.

---

## Prerequiste
The below hardware/OS item set-up (refer [`README.md`](/README.md)) need to be completed first, so the automated services work seamlessly on boot.
1. Base ROS 2 & Sensor Drivers Installed: Ubuntu (22.04/24.04) with ROS 2 (`humble` or `jazzy`), `depthai_ros_driver` (for the OAK-D Lite), and `ti_mmwave_rospkg` compiled in `/home/pi/ros2_ws`.
2. 1TB NVMe SSD Mounted at `/mnt/nvme`: Format and mount your PCIe NVMe SSD at `/mnt/nvme` in `/etc/fstab` before running `scripts/install.sh` (otherwise `/mnt/nvme/staging` will write to your microSD card instead of the NVMe drive).
3. GNSS 1PPS & `chrony` Configured (`README.md` Section 4.1): Add `dtoverlay=pps-gpio,gpiopin=18` to `/boot/firmware/config.txt` and configure `gpsd + chrony so chronyc sources -v` locks onto `#* PPS`.
4. Persistent Radar USB Permissions: Add user `pi` to the `dialout` group once (`sudo usermod -aG dialout pi` and reboot) so [`sensor-logger.service`](systemd\sensor-logger.service) can open `/dev/ttyACM0` and `/dev/ttyACM1` automatically on boot without needing manual `sudo chmod 666`.
5. Physical Mounting & Extrinsic Offsets: Mount the sensors in your vehicle, update `tf_x, tf_y, tf_z` in [`launch/logger.launch`](launch/logger.launch.py) to match your measured radar-to-camera distances, and copy the OAK-D Lite's `K_OAKD_1080P` matrix from `/oak/rgb/camera_info` into `scripts/fuse_radar_camera.py` when you run offline fusion.

## Table of Contents

- [1. Architecture Overview](#architecture-overview)
- [2. AWS S3 Bucket & IAM Setup (One-Time in AWS Console)](#1-aws-s3-bucket--iam-setup-one-time-in-aws-console)
  - [Step 1.1: Create the S3 Bucket](#step-11-create-the-s3-bucket)
  - [Step 1.2: Add a 3-Day Glacier Deep Archive Lifecycle Rule](#step-12-add-a-3-day-glacier-deep-archive-lifecycle-rule)
  - [Step 1.3: Create a Restricted IAM Uploader User](#step-13-create-a-restricted-iam-uploader-user)
- [3. Raspberry Pi 5 Setup](#2-raspberry-pi-5-setup)
  - [Step 2.1: Run the One-Command Installer](#step-21-run-the-one-command-installer)
  - [Step 2.2: Configure AWS CLI & Multipart Tuning](#step-22-configure-aws-cli--multipart-tuning)
  - [Step 2.3: Set Your Home Wi-Fi SSID](#step-23-set-your-home-wi-fi-ssid)
- [4. Automated Services & Daily Workflow](#3-automated-services--daily-workflow)
  - [Installed systemd Units](#installed-systemd-units)
  - [Useful Monitoring Commands](#useful-monitoring-commands)


## 1. Architecture Overview

1. **On the Road (Offline):** ROS 2 records 5-minute `.mcap` chunks to `/mnt/nvme/staging/`. Every 2 minutes, a background timer (`vehicle-s3-sync.timer`) converts closed `.mcap` files into `.mf4` files inside `/mnt/nvme/upload_queue/`.
2. **At Home (Wi-Fi Station):** Once parked within range of your home Wi-Fi (`YOUR_HOME_WIFI_NAME`), the Pi automatically connects, pushes all queued `.mf4` files to AWS S3 using checksum-verified multipart uploads, and deletes local copies only after S3 confirms integrity.
3. **Clean Auto-Shutdown:** Once both queues are empty at home, `idle-shutdown.timer` cleanly stops `sensor-logger.service`, flushes the final partial `.mcap` chunk to S3, and powers off the Pi so your pass-through power bank does not drain overnight.
4. **Cost Optimization (AWS Lifecycle):** Newly uploaded `.mf4` files stay in **S3 Standard** for 3 days (allowing free inspection/downloads within the 100 GB/month free egress tier) before transitioning automatically to **S3 Glacier Deep Archive** (~₹0.09/GB/month).

---

## 2. AWS S3 Bucket & IAM Setup (One-Time in AWS Console)

### Step 2.1: Create the S3 Bucket
1. Open **AWS S3** → **Create bucket**.
2. **Region:** Select **Asia Pacific (Mumbai) `ap-south-1`** for lowest latency and fastest uploads from India.
3. **Bucket Name:** Create `vehicle-logs` (or a globally unique name like `vehicle-logs-2026`, updating `S3_BUCKET` in [```config/pipeline.env```](config\pipeline.env) to match).
4. Keep **Block all public access** enabled and create the bucket.

### Step 2.2: Add a 3-Day Glacier Deep Archive Lifecycle Rule
At ~1 hour/day of driving (~300 GB/month), transitioning files to Glacier Deep Archive after 3 days keeps recurring storage costs low (~₹130–₹540/month) while preserving 99.999999999% durability:
1. Open your bucket → **Management** tab → **Create lifecycle rule**.
2. **Rule name:** `ArchiveOldMF4`
3. **Rule scope:** Apply to all objects in the bucket.
4. **Lifecycle rule actions:** Check **Transition current versions of objects between storage classes**.
5. **Storage class transition:** Select **Glacier Deep Archive** at **3 days** after object creation.
6. Save the rule.

### Step 2.3: Create a Restricted IAM Uploader User
Create an IAM user with upload-only permissions so your vehicle's Pi cannot accidentally delete archived logs:
1. Go to **IAM** → **Users** → **Create user** (`vehicle-pi-uploader`).
2. Attach the following inline JSON policy (replace `vehicle-logs` if you chose a different bucket name):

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
        "arn:aws:s3:::vehicle-logs",
        "arn:aws:s3:::vehicle-logs/*"
      ]
    }
  ]
}
```

3. Open the user → **Security credentials** → **Create access key** (Command Line Interface) and save the **Access Key ID** and **Secret Access Key**.

---

## 3. Raspberry Pi 5 Setup

### Step 3.1: Run the One-Command Installer
Clone the repository to `/home/pi/DataLogging-VehicleSensor` and run [scripts/install.sh](scripts/install.sh). This installs `awscli` and Python packages, creates `/mnt/nvme/staging` and `/mnt/nvme/upload_queue`, configures passwordless shutdown permissions, and enables all `systemd` units:

```bash
chmod +x /home/pi/DataLogging-VehicleSensor/scripts/install.sh
/home/pi/DataLogging-VehicleSensor/scripts/install.sh
```

### Step 3.2: Configure AWS CLI & Multipart Tuning
Run `aws configure` as user `pi`:

```bash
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

### Step 3.3: Set Your Home Wi-Fi SSID
Update `HOME_WIFI_SSID` (and `S3_BUCKET` if customized) in [```config/pipeline.env```](config\pipeline.env)

---

## 4. Automated Services & Daily Workflow

### Installed `systemd` Units
* **[systemd/sensor-logger.service](systemd/sensor-logger.service):** Automatically launches [launch/logger.launch.py](launch/logger.launch.py) on boot when you turn on the ignition key. Uses `SIGINT` on stop so `ros2 bag record` cleanly closes and indexes the active `.mcap` file before shutdown. *(Verify `ROS_DISTRO` is set to `humble` or `jazzy` inside the service file).*
* **[systemd/vehicle-s3-sync.timer](systemd/vehicle-s3-sync.timer) & [systemd/vehicle-s3-sync.service](systemd/vehicle-s3-sync.service):** Runs [scripts/sync_to_s3.sh](scripts/sync_to_s3.sh) every 2 minutes to convert closed `.mcap` chunks to `.mf4` and upload them to `s3://vehicle-logs/` whenever connected to your home Wi-Fi.
* **[systemd/idle-shutdown.timer](systemd/idle-shutdown.timer) & [systemd/idle-shutdown.service](systemd/idle-shutdown.service):** Runs [scripts/idle_shutdown.sh](scripts/idle_shutdown.sh) every 2 minutes (after 5 minutes of uptime). Once parked on home Wi-Fi with empty staging and upload queues, it stops `sensor-logger.service`, flushes the final partial `.mcap` file to S3, and powers off the Raspberry Pi 5 so your power bank does not drain overnight.

### Useful Monitoring Commands
* **Check all active units:** `systemctl status sensor-logger.service vehicle-s3-sync.timer idle-shutdown.timer`
* **View live conversion/upload logs:** `journalctl -u vehicle-s3-sync.service -f`
* **View auto-shutdown logs:** `journalctl -u idle-shutdown.service -f`
* **Check remaining local queue:** `ls -lh /mnt/nvme/staging /mnt/nvme/upload_queue`
