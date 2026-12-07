
# Pre-Drive Verification Checklist
Before hitting the road, the following checks may be done.

## 1. Storage, Permissions & Config Check

1. Confirm NVMe SSD is mounted at /mnt/nvme (so logs do not fill the microSD card):
```bash
df -h /mnt/nvme
```
(Verify it shows your ~1 TB NVMe drive, not / root filesystem).

2. Confirm persistent radar USB permissions (no manual `chmod` needed on boot):
```bash
groups pi | grep -q dialout && echo "[OK] dialout group set" || echo "[FIX] Run: sudo usermod -aG dialout pi && sudo reboot"
ls -l /dev/ttyACM0 /dev/ttyACM1
```

3. Verify `config/pipeline.env` and AWS credentials:
```bash
cat /home/pi/DataLogging-VehicleSensor/config/pipeline.env
aws s3 ls s3://vehicle-logs/
```
(Confirm `HOME_WIFI_SSID` matches your exact Wi-Fi name and `aws s3 ls` succeeds without permission errors).

## 2. GNSS 1PPS Time Synchronization Check

1. Verify GPS 1PPS hardware lock (requires clear sky view for GNSS antenna):
```bash
chronyc sources -v
```
Pass condition: The `PPS` line shows `#* PPS` (locked) and `NMEA` shows `#? NMEA` or `#* NMEA`.

Wait if needed: Cold-start GNSS lock takes 30–90 seconds outdoors; do not start driving logs until `#* PPS` appears.

## 3. Live Sensors & MCAP Recording Check

1. Check that all three `systemd` units are active:
```bash
systemctl is-active sensor-logger.service vehicle-s3-sync.timer idle-shutdown.timer
```
(All three should output `active`).

2. Verify camera (`30 FPS`) and radar (`15 Hz`) publish rates:
```bash
ros2 topic hz /oak/rgb/image_raw/compressed --window 30
ros2 topic hz /ti_mmwave/radar_scan --window 15
```

3. Verify sensor timestamps match current UTC epoch time:
```bash
date +%s && ros2 topic echo /oak/rgb/image_raw/compressed/header --once && ros2 topic echo /ti_mmwave/radar_scan/header --once
```
(Confirm `sec` in both sensor headers matches `date +%s` within `1 second`).

4. Verify active `.mcap` recording on NVMe:
```bash
ls -lh /mnt/nvme/staging/drive_*/
```
(Confirm the `.mcap` file size grows steadily every few seconds).

## 4. Conversion, S3 Upload & Auto-Shutdown Dry Run

1. Test clean stop and `.mcap → .mf4 →` S3 flush (while connected to `HOME_WIFI_SSID`):
```bash
sudo systemctl stop sensor-logger.service
/home/pi/DataLogging-VehicleSensor/scripts/sync_to_s3.sh
```
Pass condition: Prints `[CONVERT] ..., [UPLOAD] ..., and [DONE]`, leaving `/mnt/nvme/staging` and `/mnt/nvme/upload_queue` empty while the new `.mf4` file appears in `aws s3 ls s3://vehicle-logs/`.

2. Restart the logger service so it is ready for your drive.
```bash
sudo systemctl start sensor-logger.service
```

## 5. Quick Physical Walkaround Before Driving

1. Power chain: 65W car charger → 65W pass-through power bank → Raspberry Pi 5 USB-C power port (verify power bank stays on when ignition cycles).
2. Front bumper radar: IP65 box firmly secured behind non-metallic grille, silica gel pack inside, cables clear of radiator fan and exhaust.
3. Windshield camera & roof GNSS: OAK-D Lite lens clean and inside wiper sweep zone; USB 3.0 cable and GPIO 18 1PPS jumper firmly seated.