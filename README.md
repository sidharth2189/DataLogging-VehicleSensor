
# DIY vehicle sensor data logging
The repository hosts a standalone sensor (Camera and Radar) logging setup for old cars (For e.g. a 2005 year model, Suzuki Alto) covering hardware, physical mounting, microsecond time synchronization, and a Store-and-Forward pipeline that produces synchronized ```.mf4``` files (from which ```.mcap``` file can be extracted anytime) and uploads them to AWS S3 at a Wi-Fi station. 

Note: Standalone implies that no vehicle ECU/Signal wiring is needed as part of the exercise.

## Contents
- [1. Directory structure](#1-directory-structure)
- [2. Hardware](#2-hardware)
  - [Sensors, compute and time sync](#sensors-compute-and-time-sync)
  - [Mounting, Weatherproofing & Cables](#mounting-weatherproofing--cables)
  - [Cloud storage (Recurring cost)](#cloud-storage-recurring-cost)
- [3. Physical Installation Steps](#3-physical-installation-steps)
  - [Step 1: Uninterruptible Power Chain](#step-1-uninterruptible-power-chain)
  - [Step 2: Front Bumper Radar Mounting](#step-2-front-bumper-radar-mounting)
  - [Step 3: Camera & GNSS Mounting](#step-3-camera--gnss-mounting)
- [4. Time Synchronization Architecture (Radar ↔ Camera)](#4-time-synchronization-architecture-radar--camera)
  - [1. GNSS 1PPS Clock Lock (gpsd + chrony)](#1-gnss-1pps-clock-lock-gpsd--chrony)
  - [2. Sensor Timestamping](#2-sensor-timestamping)
- [5. Data Pipeline: Recording → .mf4 → AWS S3 → .mcap Extraction](#5-data-pipeline-recording--mf4--aws-s3--mcap-extraction)
  - [Phase 1. On-Road Recording (Crash-Safe .mcap Chunks)](#phase-1-on-road-recording-crash-safe-mcap-chunks)
  - [Phase 2: Edge Conversion to .mf4 (Separate Radar & Camera Channels)](#phase-2-edge-conversion-to-mf4-separate-radar--camera-channels)
  - [Phase 3: Station Upload to AWS S3 (ap-south-1 Mumbai)](#phase-3-station-upload-to-aws-s3-ap-south-1-mumbai)
  - [Phase 4: Re-Extracting .mcap from .mf4 in the Cloud/Workstation](#phase-4-re-extracting-mcap-from-mf4-in-the-cloudworkstation)
- [6. Data logging process](#6-data-logging-process)
- [7. How to run on the Raspberry Pi 5](#7-how-to-run-on-the-raspberry-pi-5)
- [8. Live Onboard 3D Object Detection](#8-live-onboard-3d-object-detection)
- [9. Offline Radar with Camera Projection Script](#9-offline-radar-with-camera-projection-script)


## 1. Directory structure
```
DataLogging-VehicleSensor/
├── README.md                           # Hardware BOM, mounting, and pipeline overview
├── data_storage.md                     # AWS S3 lifecycle and Pi sync guide
├── hardware.md                         # Hardware guide
├── mount_radar.md                      # Radar mount guide
├── config_radar.md                     # Radar configuration guide, to be used with ti_mmwave_rospkg
├── checklist.md                        # Pre-Drive checklist
├── LICENSE                             # MIT License
├── config/
│   ├── awr1843_bumper_3d.cfg           # Radar config file to be used with ti_mmwave_rospkg (Default in launch/logger.launch.py)
│   ├── awr1843_bumper_highway_3d.cfg   # Highway variant radar config file to be used with ti_mmwave_rospkg
│   ├── oak_lite_sync.yaml              # OAK-D Lite (camera) and host-clock sync parameters (Default in launch/logger.launch.py)
│   ├── oak_lite_spatial_ai.yaml        # OAK-D Lite spatial AI config (additional, Not recommended)
│   └── pipeline.env                    # Network: Shared Wi-Fi SSID, AWS S3 bucket, NVMe paths, and shutdown settings
├── launch/
│   └── logger.launch.py                # Unified ROS 2 launch file, dynamicaly loads sensor config files
├── scripts/
│   ├── mcap_mf4_converter.py           # Bidirectional ROS 2 .mcap / ASAM MDF 4.10 converter
│   ├── sync_to_s3.sh                   # S3 conversion and upload script
│   ├── idle_shutdown.sh                # Safe auto-shutdown watchdog script
│   ├── install.sh                      # One-command setup script for dependencies, NVMe folders, and enabling systemd units
│   └── fuse_radar_camera.py            # Radar-camera projection script (additional and offline)
└── systemd/
    ├── sensor-logger.service           # Auto-starts logger on boot
    ├── vehicle-s3-sync.*               # Timer and service units for S3 sync
    └── idle-shutdown.*                 # Timer and service units for power-off
```

1. ```README.md``` & ```data_storage.md```: Includes a full Table of Contents, hardware BOM, physical mounting steps, 1PPS GNSS time sync, Store-and-Forward ```.mcap → .mf4``` → AWS S3 pipeline, live spatial AI reference, and offline YOLOv8 + radar fusion guide.
2. Centralized Configuration (```config/```): Separates radar config (`awr1843_bumper_3d.cfg`), camera sync parameters (```oak_lite_sync.yaml```), optional onboard camera AI (```oak_lite_spatial_ai.yaml```), and shared Wi-Fi/S3/NVMe settings (```pipeline.env```).
3. End-to-End Automation (```launch/, scripts/, systemd/```): Covers one-command setup (```install.sh```), boot-time ROS 2 recording (```sensor-logger.service + logger.launch.py```), edge ```.mf4``` conversion and Wi-Fi S3 sync (```sync_to_s3.sh + mcap_mf4_converter.py```), graceful power-off (```idle_shutdown.sh```), and offline 3D object fusion (```fuse_radar_camera.py```)

## 2. Hardware

### Sensors, compute and time sync
| Item | Specification | Where to Buy | Approx. Cost (INR) |
| --- | --- | --- | --- |
| Radar |	Texas Instruments AWR1843BOOST (77 GHz 3D mmWave, outputs X/Y/Z + Velocity over USB) | Mouser India/Element14 |	₹45,000 |
| Forward Camera |	Luxonis OAK-D Lite (USB 3.0, onboard H.265 compression) |	Robu.in/Thingbits |	₹38,000 |
| Compute Board |	Raspberry Pi 5 (8GB RAM) + Official 27W Power Supply + Active Cooler |	Robu.in / Silverline | ₹25,000 |
| Storage Adapter |	Raspberry Pi 5 PCIe to M.2 NVMe HAT (Waveshare / Pimoroni) |	Robu.in / Amazon.in | ₹2000 |
| Local NVMe Buffer |	1TB M.2 2280 NVMe SSD (Crucial P3 / WD Blue SN580) |	Amazon.in / MDComputers |	₹20,000 |
| GNSS Time Sync |	u-blox NEO-M8T / ZED-F9P Breakout Board with 1PPS Pin + Magnetic Roof Antenna |	Robu.in / Evelta |	₹24,000 |

### Mounting, Weatherproofing & Cables
| Item | Specification | Where to Buy | Approx. Cost (INR) |
| --- | --- | --- | --- |
| Radar Enclosure |	IP65 ABS Plastic Junction Box (~150×110×70 mm, solid non-metallic lid) + PG9 Cable Gland + Silica Gel Sachets + M3 Standoff Kit | Robu.in / Amazon.in |	₹750 |
| Bumper Brackets |	UV-Resistant Nylon Zip Ties (300mm) + 2-inch Slotted Aluminum L-Brackets | 	Amazon.in / Hardware Shop |	₹250 |
| Camera Mount | GoPro Adhesive Windshield Mount + 1/4"-20 Tripod Adapter + 3M VHB Heat-Resistant Tape | 	Amazon.in |	₹750 |
| Radar Cables | 3m USB 2.0 A-to-Micro-USB Cable (data) + 3m USB-to-5V Barrel Jack (5.5×2.1mm) (RF power) | Amazon.in / Robu.in |	₹700 |
| Camera & Sync Cables | 2m USB 3.0 A-to-USB-C Braided Cable + Female-to-Female Jumper Wires (for GNSS 1PPS to Pi GPIO) | Amazon.in / Robu.in |	₹600 |
| Power & Routing | 20,000mAh 65W PD Pass-Through Power Bank + 65W Car Charger + Adhesive Cable Clips | Amazon.in / Flipkart |	₹4,550 |

##### Total Estimated Cost: ~1,62,300 INR (~1700 EUR)
1. In 2026, that is well above 20% of the price of one of the top selling cars (no ADAS support) in a high volume automotive consumer market like India where car ownership per capita remains relatively low (more than 15 times lower than Germany in 2024 ([ref](https://en.wikipedia.org/wiki/List_of_countries_and_territories_by_motor_vehicles_per_capita))).
2. In 2025, the ratio of the price of one of the top selling car to the reported annual average salaried worker's full time gross pay in India is ~2.5 times ([ref](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2246009&reg=3&lang=1)). In comparison, that is ~0.5 times in Germany ([ref](https://www.destatis.de/EN/Themes/Labour/Earnings/Earnings-Earnings-Differences/Tables/liste-average-gross-monthly-earnings.html#56290)).

##### Remark on Purpose
Considering the above observation, the following may be regarded as the purpose of the exercise.
1. Enabling access to DIY perception, especially in geographies with
      1. a considerable share of safety-unequipped vehicles in the market, owing to historical disparity in access to urban mobility.
      2. large scale, cost sensitive markets with lesser push for safety regulation (For e.g. BNCAP).

   This helps in penetration of safe mobility with eventual provisioning of solutions.

2. Enabling crowdsourced contextual scenario cataloguing. (An edge case in a region might be a norm in another, for e.g. urban low speed cut-in without lane markers in heterogenous, dense traffic.). This provides data for addressing concerns in unsafe scenario arising out of local infrastructure and driving behavior/pattern.

Note:
1. Geography-related regulation and manufacturer-advised usage need to be adhered.
2. The intent applies to both, commercial and passenger vehicles.

### Cloud storage (Recurring cost)
At 1 hour per day (30 hours/month), the vehicle logger will generate roughly 300 GB of ```.mf4``` files every single month (~3.6 TB per year) at ~10 GB/hour.

With AWS S3, do not leave files in S3 Standard, or the monthly bill will snow-ball quickly as 300 GB/month accumulates. Use an S3 Lifecycle Rule that moves ```.mf4``` files into S3 Glacier Deep Archive after 3 days.

| Month | Cumulative data | S3 standard only (no lifecycle) | With Lifecycle → Glacier Deep Archive (after 3 days) |
| --- | --- | --- | --- |
| 1 |	300 GB | ~₹690 / mo |	~₹130 / mo |
| 6 |	1.8 TB | ~₹4,150 / mo |	~₹320 / mo |
| 12 |	3.6 TB | ~₹8,300 / mo |	~₹540 / mo |

Estimates include 18% Indian GST; assuming files are inspected within 3 days before archiving and download <100 GB/month to stay inside AWS's free egress tier. Downloading 300 GB back to laptop in a single month would add ~₹2,000 in egress fees.

## 3. Physical Installation Steps

### Step 1: Uninterruptible Power Chain

1. Plug the 65W Car Charger into the Alto’s 12V cigarette socket → connect to the 65W Pass-Through Power Bank → power the Raspberry Pi 5.
2. Why: Bridges the 8V voltage sag when cranking the Alto's starter motor and keeps the Pi alive for 20–30 minutes after parking to finish file conversion/uploads.


### Step 2: Front Bumper Radar Mounting

1. Mount the `TI AWR1843BOOST` inside the IP65 ABS box on M3 standoffs with silica gel packets inside, antenna facing flat against the plastic wall.
2. Remove the Alto's front bumper (4 bolts on top, 2 screws per wheel arch) and bolt/zip-tie the box to the lower metal cross-member behind the black plastic grille (away from the chrome Suzuki 'S' badge, which blocks `77 GHz` waves) at `~40 cm` height, parallel to the ground.
3. Route both 3m radar cables through the passenger-side firewall rubber grommet to the Pi 5.

For deatils, read [more](mount_radar.md).

### Step 3: Camera & GNSS Mounting

1. Stick the OAK-D Lite behind the interior rearview mirror inside the wiper sweep zone using 3M VHB tape; route the 2m USB 3.0 cable along the headliner and A-pillar to the Pi 5.
2. Place the magnetic GNSS antenna on the roof center (routed via the rear hatch rubber seal) and connect the GNSS module's USB and 1PPS pin → Pi 5 GPIO 18 (Pin 12).

## 4. Time Synchronization Architecture (Radar ↔ Camera)
Because neither sensor has a hardware trigger input wired together, both rely on the Raspberry Pi 5’s Linux system clock locked to GPS atomic time

### 1. GNSS 1PPS Clock Lock (gpsd + chrony)

1. Enable the pps-gpio overlay on GPIO 18 in ```/boot/firmware/config.txt``` (reboot after adding).
```
dtoverlay=pps-gpio,gpiopin=18
```
2. Configure chrony to discipline the Pi 5’s system clock using the GNSS module’s 1PPS (Pulse Per Second) hardware interrupt. This keeps the Pi’s wall clock accurate to within <10 microseconds.
```
refclock PPS /dev/pps0 refid PPS precision 1e-7 lock NMEA
refclock SHM 0 refid NMEA offset 0.100 precision 1e-3 noselect
makestep 1.0 3
```

3. Verify Lock Status (run before every drive)
```bash
chronyc sources -v
```

### 2. Sensor Timestamping

#### 1. Radar (```ti_mmwave_rospkg```): Stamps every incoming 3D radar scan (```sensor_msgs/PointCloud2```) with the exact chrony-disciplined ROS 2 system timestamp upon USB arrival (~15 Hz).
Radar Launch Command (```ti_mmwave_rospkg```)

Note: ```launch/logger.launch.py``` uses ```config/awr1843_bumper_3d.cfg```

##### 1. Grant Serial Port Permissions (or add a persistent ```udev``` rule)
```bash
sudo chmod 666 /dev/ttyACM0 /dev/ttyACM1
```
(On the AWR1843BOOST, ```ttyACM0``` is the CLI configuration port and ```ttyACM1``` is the high-speed data port).

##### 2. Verified Radar Launch Command (3D Point Cloud without RViz GUI)
```bash
ros2 launch ti_mmwave_rospkg 1843_multi_3d_0.launch.py rviz:=false
```
This configures the AWR1843BOOST with 3D elevation + Doppler velocity and stamps every ```sensor_msgs/PointCloud2``` message on ```/ti_mmwave/radar_scan``` using the Pi’s ```chrony```-locked ROS clock.

#### 2. Camera (```depthai_ros_driver```): Synchronizes the OAK-D internal clock with the host Pi 5 clock via USB offset calibration, stamping every H.265/MJPEG frame (```/oak/rgb/image_raw/compressed```) to the same timebase (~30 FPS).
In the official Luxonis DepthAI ROS Driver, two critical parameters ensure tight timestamp alignment with your radar when ```chrony``` is disciplining the host clock:

1. ```i_get_base_device_timestamp```: false — Aligns DepthAI device timestamps directly to ROS host time.
2. ```i_update_ros_base_time_on_ros_msg```: true — Re-syncs the camera’s base offset whenever chrony steps or slews the Pi’s clock.
3. ```i_pipeline_type```: RGB — Disables stereo depth & onboard MobileNet AI to save USB bandwidth and prevent frame drops on the Pi 5

Note: ```launch/logger.launch.py``` uses ```config/oak_lite_sync.yaml```

##### 1. Camera Sync Parameters [```config/oak_lite_sync.yaml```](config/oak_lite_sync.yaml)
(Setting ```i_low_bandwidth```: true uses the OAK-D Lite’s hardware MJPEG encoder, publishing directly to ```/oak/rgb/image_raw/compressed``` without taxing the Pi 5 CPU).

##### 2. Verified Camera Launch Command
```bash
ros2 launch depthai_ros_driver camera.launch.py \
  camera_model:=OAK-D-LITE \
  params_file:=/home/pi/DataLogging-VehicleSensor/config/oak_lite_sync.yaml \
  use_rviz:=false
```
(Note: If you run ROS 2 Jazzy or newer DepthAI v3 driver builds, ```driver.launch.py``` is also available alongside ```camera.launch.py```)

## 5. Data Pipeline: Recording → ```.mf4``` → AWS S3 → ```.mcap``` Extraction

Verify both sensors are publishing and check their header timestamps before starting the bag.
```
ros2 topic echo /oak/rgb/image_raw/compressed/header --once
ros2 topic echo /ti_mmwave/radar_scan/header --once
```
(Both ```sec``` and ```nanosec``` fields should match current UTC epoch time within ```milliseconds```).

Then start the 5-minute rolling MCAP recorder onto your NVMe SSD.
```bash
ros2 bag record \
  --storage mcap \
  --storage-preset-profile zstd_fast \
  --max-bag-duration 300 \
  --max-bag-size 1000000000 \
  -o /mnt/nvme/staging/drive_$(date +%Y%m%d_%H%M%S) \
  /ti_mmwave/radar_scan \
  /oak/rgb/image_raw/compressed \
  /tf_static
```
```--max-bag-duration 300``` & ```--max-bag-size 1000000000```: Automatically splits files every 5 minutes or 1 GB (whichever comes first) so each closed ```.mcap``` chunk immediately triggers your ```.mcap → .mf4``` converter and enters the AWS S3 upload queue

Note:
1. A single unified ROS 2 Python launch file [```logger.launch.py```](launch\logger.launch.py) can launch the camera, radar, static TF transform, and MCAP recorder together with one command. Run it using following command.
```ros2 launch /home/pi/DataLogging-VehicleSensor/launch/logger.launch.py```

2. The Python ```mcap → mf4``` converter script [```mcap_mf4_converter.py```](scripts\mcap_mf4_converter.py) is tailored to these exact two topic schemas (```/ti_mmwave/radar_scan``` and ```/oak/rgb/image_raw/compressed```). Install Dependencies on Pi 5 & Workstation using following command.
```bash
pip install asammdf mcap mcap-ros2-support numpy
```

3. Usage example of the above.
  
  Convert a recorded 5-minute chunk to ```.mf4``` (for AWS S3 upload)
  ```bash
  python3 /home/pi/DataLogging-VehicleSensor/scripts/mcap_mf4_converter.py to_mf4 \
    /mnt/nvme/staging/drive_20261206_0/drive_20261206_0_0.mcap \
    /mnt/nvme/upload_queue/drive_20261206_0_0.mf4
  ```
  Re-extract an ```.mcap``` from an ```.mf4``` later (for Foxglove Studio visualization)
  ```
  python3 /home/pi/DataLogging-VehicleSensor/scripts/mcap_mf4_converter.py to_mcap \
    drive_20261206_0_0.mf4 \
    reconstructed_drive.mcap
  ```

### Phase 1. On-Road Recording (Crash-Safe ```.mcap``` Chunks)
While driving, ROS 2 records both channels into 5-minute .mcap chunks (~700 MB each) onto the NVMe SSD so a sudden power cut never corrupts an entire trip. Refer early part of Section 5 for the command.

### Phase 2: Edge Conversion to `.mf4` (Separate Radar & Camera Channels)

As each 5-minute `.mcap` chunk closes, `scripts/mcap_mf4_converter.py` (`mcap-ros2-support` + `asammdf`) generates a standardized ASAM MDF 4.10 (`.mf4`) file inside `/mnt/nvme/upload_queue/` containing two distinct channel groups synchronized to the master ROS timestamp:

* **Channel Group 1 (`Radar_AWR1843`):** Stores `radar_point_count` (`uint32`) and `radar_xyzvi_bytes` (packed `float32` binary array of `[x, y, z, velocity, intensity]` per point, 20 bytes/point) at each scan timestamp.
* **Channel Group 2 (`Camera_Forward_OAKD`):** Stores `camera_frame_size` (`uint32`) and `camera_mjpeg_bytes` (raw `MJPEG` compressed frame payload) at each frame timestamp.


### Phase 3: Station Upload to AWS S3 (ap-south-1 Mumbai)
When the vehicle is parked at a Wi-Fi/Uploading station:
1. A systemd service detects Wi-Fi connectivity and runs ```aws s3 mv /mnt/nvme/upload_queue/ s3://vehicle-logs/ --recursive``` (using multipart upload with automatic resume).
2. Once S3 verifies checksum integrity, the local ```.mf4``` is deleted from the NVMe SSD.

### Phase 4: Re-Extracting ```.mcap``` from ```.mf4``` in the Cloud/Workstation
Because ```.mf4``` preserves the exact ```ROS timestamps, radar point arrays,``` and ```compressed MJPEG frames```, anytime one needs an ```.mcap``` for Foxglove Studio or ROS 2 playback, run a simple Python script using ```asammdf + mcap (McapWriter)``` that reads the ```Radar_AWR1843``` and ```Camera_Forward_OAKD``` channel groups from the ```.mf4``` and writes them back out as ```sensor_msgs/PointCloud2``` and ```sensor_msgs/CompressedImage``` messages with identical timestamps.

## 6. Data logging process
For regular data logging and automated AWS S3 Wi-Fi offloading, refer [```data_storage.md```](data_storage.md)

## 7. How to run on the Raspberry Pi 5
The Raspberry Pi 5 acts as the central timekeeper, data recorder, edge converter, and automated Wi-Fi upload hub that bridges sensors to AWS S3 (cloud data storage). Read [more](hardware.md)

1. Clone the repository and execute the installer
```
git clone https://github.com/sidharth2189/DataLogging-VehicleSensor /home/pi/DataLogging-VehicleSensor
chmod +x /home/pi/DataLogging-VehicleSensor/scripts/install.sh
/home/pi/DataLogging-VehicleSensor/scripts/install.sh
```

2. Configure/set the Wi-Fi name and S3 bucket

Update [`/home/pi/DataLogging-VehicleSensor/config/pipeline.env`](config/pipeline.env) to configure your `HOME_WIFI_SSID` and `S3_BUCKET`, and set up your AWS credentials (`aws configure`).

3. Verify all three ```systemd``` units are active
```
systemctl status sensor-logger.service vehicle-s3-sync.timer idle-shutdown.timer
```

Note: Once the repository is cloned onto Raspberry Pi 5, a single command can be run to verify that every script, launch file, and systemd unit has valid syntax and matching internal paths.
```bash
bash -n /home/pi/DataLogging-VehicleSensor/scripts/*.sh && \
python3 -m py_compile /home/pi/DataLogging-VehicleSensor/scripts/*.py /home/pi/DataLogging-VehicleSensor/launch/*.py && \
echo "[OK] All shell and Python files compiled cleanly."
```

## 8. Live Onboard 3D Object Detection
When you switch ```i_pipeline_type``` to ```RGBD``` and ``i_nn_type`` to ```spatial``` in Luxonis DepthAI ROS Driver, the OAK-D Lite runs `YOLO` on its Myriad X VPU and publishes 3D object detections on ```/oak/nn/spatial_detections``` (```vision_msgs/msg/Detection3DArray```)

Note that the relevant config file is [config/oak_lite_spatial_ai.yaml](config/oak_lite_spatial_ai.yaml)

How to Run & Inspect the Live Object List
```bash
# Launch camera with spatial AI enabled
ros2 launch depthai_ros_driver camera.launch.py \
  camera_model:=OAK-D-LITE \
  params_file:=/home/pi/DataLogging-VehicleSensor/config/oak_lite_spatial_ai.yaml \
  use_rviz:=false

# View live detected objects (class ID, confidence, and 3D X/Y/Z position in meters)
ros2 topic echo /oak/nn/spatial_detections
```

(Suggestion: Keep original [```config/oak_lite_sync.yaml```](config/oak_lite_sync.yaml) for regular driving logs—stereo depth + onboard YOLO consumes extra USB bandwidth and limits range to `~10 m`, whereas offline fusion gives you full `100 m` radar range).

## 9. Offline Radar with Camera Projection Script
[```fuse_radar_camera.py```](scripts/fuse_radar_camera.py) reads the Radar_AWR1843, Camera_Forward_OAKD, and TF_Static channel groups directly from any ```.mf4``` file created by [```scripts/mcap_mf4_converter.py```](scripts/mcap_mf4_converter.py), aligns timestamps, transforms 3D radar coordinates into the OAK-D optical frame, and projects them onto the video frames.

Note: 
1. You do not even need a printed checkerboard—every Luxonis OAK-D Lite is factory-calibrated, with its exact intrinsic matrix (`fx, fy, cx, cy`) and lens distortion coefficients stored inside its onboard EEPROM. You can extract those exact values.

2. While camera node (```logger.launch.py``` or ```sensor-logger.service```) is running, ```depthai_ros_driver``` automatically reads the EEPROM and publishes the matrix on ```/oak/rgb/camera_info```
```bash
ros2 topic echo /oak/rgb/camera_info --once
```
Look at the ```k```: field in the output (9 numbers in row-major order)
```k: [fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0]```

Map indices ```[0], [4], [2], [5]``` directly into ```K_OAKD_1080P```
```python
K_OAKD_1080P = np.array([
    [k[0],  0.0, k[2]],
    [ 0.0, k[4], k[5]],
    [ 0.0,  0.0,  1.0],
], dtype=np.float64)
```

### 1. Install Workstation Dependencies
```bash
pip install ultralytics asammdf numpy opencv-python scipy
```
### 2. How to Run It on Your Workstation
```bash
python3 scripts/fuse_radar_camera.py drive_20261206_0_0.mf4 fused_yolo.mp4 --csv detected_objects.csv
```
### 3. What you get
1. Outlier-Resistant Fusion: Taking the median of all radar returns inside each bounding box (```np.median```) filters out stray reflections from road signs or guardrails seen through a car's rear window.
2. Color-Coded Overlays
	1. Yellow dots: Radar points successfully matched to a detected vehicle or pedestrian.
	2. Gray dots: Unassociated background radar returns (barriers, trees, walls).
	3. Red bounding boxes (```vel < -0.5 m/s```): Closing-in targets; Green boxes: Moving with traffic or stationary; Blue boxes: Visual detection beyond radar angle/range.
3. Structured Object Table (```--csv```): Exports a timestamped object list with ```class, confidence, x_dist_m, y_lat_m, and doppler_vel_mps``` ready for ADAS analytics or plotting.

### 4. Recommendation
1. On the Road (```config/oak_lite_sync.yaml```): Keeps the OAK-D Lite focused purely on capturing clean `1080p` / `30` FPS MJPEG video tightly synced to your chrony GPS clock, without wasting USB bandwidth or overheating the camera VPU on limited edge AI.
2. Offline on Your Workstation (```scripts/fuse_radar_camera.py```): Runs a far more accurate ```YOLOv8``` model on your recorded ```.mf4``` frames and fuses those detections with the ```TI AWR1843BOOST``` radar's full `100m+` range and Doppler velocity.

## 10. Pre-drive verification checklist
Before hitting the road, the a verification of [checklist](/checklist.md) may be done.
