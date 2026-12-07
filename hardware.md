# Hardware
The document describes the function of the onboard compute device and reasons the choice of sensors in the set up.

## Table of Contents
- [1. What the Raspberry Pi 5 does?](#1-what-the-raspberry-pi-5-does)
  - [1. Master Timekeeper (GNSS 1PPS Clock Sync)](#1-master-timekeeper-gnss-1pps-clock-sync)
  - [2. Sensor Host & ROS 2 Orchestrator](#2-sensor-host--ros-2-orchestrator)
  - [3. Crash-Safe NVMe Data Recorder](#3-crash-safe-nvme-data-recorder)
  - [4. Edge Format Converter (.mcap → .mf4)](#4-edge-format-converter-mcap--mf4)
  - [5. Automated Wi-Fi Offloader & Power Manager](#5-automated-wi-fi-offloader--power-manager)
- [2. Choice of sensors](#2-choice-of-sensors)
  - [1. Camera](#1-camera)
    - [1. Existing Indian-Market Car Cameras Are Difficult for DIY Logging.](#1-existing-indian-market-car-cameras-are-difficult-for-diy-logging)
    - [2. Comparison with Production Automotive Cameras](#2-comparison-with-production-automotive-cameras)
  - [2. Radar](#2-radar)
    - [1. Why Production Indian-Market Radars Cannot Run Standalone](#1--why-production-indian-market-radars-cannot-run-standalone)
    - [2. Comparison with Production Automotive Radars](#2-comparison-with-production-automotive-radars)


## 1. What the Raspberry Pi 5 does?
### 1. Master Timekeeper (GNSS 1PPS Clock Sync)

1. Why it matters: The radar and camera do not have a physical trigger wire connecting them, so their data can only be fused if both use the exact same clock.
2. What the Pi does: It reads the hardware 1PPS (Pulse Per Second) electrical pulse on GPIO 18 and time messages over USB from your u-blox GNSS receiver. Using ```gpsd``` and ```chrony```, the Pi disciplines its Linux system clock to GPS atomic time within ```<10 microseconds```, providing a single master clock that stamps every incoming radar scan and camera frame.

### 2. Sensor Host & ROS 2 Orchestrator

1. What the Pi does: As soon as you turn the ignition key, ```systemd``` (```sensor-logger.service```) boots the Pi and automatically launches ```launch/logger.launch.py```.
2. It communicates over USB with both sensors (```depthai_ros_driver``` for the OAK-D Lite and ```ti_mmwave_rospkg``` for the ```TI AWR1843BOOST```) and broadcasts the ```/tf_static``` geometric offset between your front bumper radar and windshield camera.

### 3. Crash-Safe NVMe Data Recorder

1. What the Pi does: It runs ros2 bag record to write the compressed camera stream (`/oak/rgb/image_raw/compressed`), 3D radar point clouds (`/ti_mmwave/radar_scan`), and static transforms (`/tf_static`) onto your PCIe M.2 NVMe SSD (```/mnt/nvme/staging/```).
2. It splits the recording into 5-minute (or 1 GB) ```.mcap``` chunks so that a sudden power loss or bump never corrupts an entire drive.

### 4. Edge Format Converter (`.mcap → .mf4`)

1. What the Pi does: Every 2 minutes while you drive, ```vehicle-s3-sync.timer``` runs `scripts/sync_to_s3.sh` in the background.
2. Whenever it sees a completed 5-minute `.mcap` chunk, it runs `scripts/mcap_mf4_converter.py` to repackage the sensor data and timestamps into a Deflate-compressed ASAM MDF 4.10 (`.mf4`) file inside `/mnt/nvme/upload_queue/` and deletes the temporary `.mcap` file to free up SSD space.

### 5. Automated Wi-Fi Offloader & Power Manager

1. What the Pi does: When you park at home, your pass-through power bank keeps the Pi running after you switch off the car.
2. Auto-Upload: `sync_to_s3.sh` detects your `HOME_WIFI_SSID`, pushes all queued `.mf4` files to AWS S3 (`s3://vehicle-logs`) with checksum verification, and clears the NVMe queue once S3 confirms receipt.
3. Clean Auto-Shutdown: Once both local folders are empty, [`idle-shutdown.timer`](scripts/idle_shutdown.sh) cleanly stops the ROS 2 logger (so the final partial `.mcap` file closes properly), flushes that last chunk to S3, and shuts down the Pi so your power bank goes to sleep instead of draining overnight.

## 2. Choice of sensors

### 1. Camera
#### 1. Existing Indian-Market Car Cameras Are Difficult for DIY Logging.

1. Incompatible Physical Interface (GMSL2 / FPD-Link vs. USB 3.0). Automotive cameras do not use USB. They transmit high-speed video, power, and control signals over coaxial FAKRA cables using automotive SerDes protocols like Analog Devices GMSL2 or TI FPD-Link. Connecting one to a Raspberry Pi 5 requires adding a specialized deserializer HAT (such as the Waveshare MAX9296 GMSL HAT or BE-IIS GMSL2 Camera HAT) wired into the Pi's internal CSI-2 ribbon ports.
2. Locked Firmware & Undocumented Protocols (Salvaged OEM Parts). If you buy a spare ADAS camera module for a Tata, Mahindra, or Hyundai from a parts dealer, its firmware is cryptographically locked to the car's body/gateway ECU. Front ADAS modules output proprietary object lists over private CAN-FD or Automotive Ethernet without public DBC definitions, while raw surround-view cameras require proprietary I2C register initialization tables that Tier-1 suppliers (Bosch, Continental, Aptiv) never release publicly.
3. Raspberry Pi 5 Lacks a Hardware Video Encoder. Unlike the Raspberry Pi 4, the Raspberry Pi 5 removed the hardware H.264 encoder block. Automotive GMSL2 cameras stream heavy, uncompressed YUV or RAW12 video over CSI-2. Compressing 1080p@30fps YUV in software on the Pi 5 CPU while simultaneously logging 3D radar data causes high heat and dropped frames. The OAK-D Lite offloads MJPEG/H.265 compression to its onboard Intel Myriad X VPU.
4. Driver Bring-Up & Total System Cost. Aftermarket automotive-grade GMSL2 cameras available in India (such as e-con Systems or Hubtronics 3MP GMSL2 modules) cost ₹31,700–₹37,500+ for the camera alone, plus another ~₹8,000–₹10,000 for a Pi 5 deserializer HAT—and still require custom V4L2 device-tree overlays and manual ROS 2 timestamping. The OAK-D Lite costs ~₹12,000–₹18,000 total, comes factory-calibrated, and syncs its clock to chrony automatically via depthai_ros_driver.

#### 2. Comparison with Production Automotive Cameras
Production automotive cameras have two genuine optical/mechanical advantages over the OAK-D Lite:
1. 120–140 dB High Dynamic Range (HDR) with LED Flicker Mitigation (LFM): Automotive sensors handle harsh Indian night-time high-beam glare and tunnel exits without blowing out the image, and prevent LED traffic lights/taillights from flickering.
2. Exterior Weatherproofing & Heat Tolerance: Automotive cameras survive direct sun on a dashboard at 60°C+ and external monsoon spray.

How the setup compensates:
1. Mounting the OAK-D Lite inside the cabin behind the rearview mirror protects it from rain and direct bumper heat, while your TI AWR1843BOOST radar (mounted behind the front bumper in an IP65 box) provides reliable 100m+ distance and velocity measurements even when night-time headlight glare blinds the camera.
2. When parked in direct Indian summer sun, unplugging or shading the windshield prevents the OAK-D Lite from exceeding its 50°C operating limit.

### 2. Radar
The Texas Instruments AWR1843BOOST uses the exact same 77 GHz automotive radar silicon family found inside commercial ADAS sensors, but outputs open 3D point clouds over USB instead of locked, vehicle-dependent object lists. Production radars in Indian-market cars—such as the Bosch and Continental units used in the Mahindra XUV700, Hyundai Creta, and Tata Harrier—cannot work standalone on an older vehicle because they depend on live wheel-speed and yaw-rate signals from the car's stability control (ESP) bus.

#### 1.  Why Production Indian-Market Radars Cannot Run Standalone
1. Dependency on Vehicle Speed & Yaw Rate (Ego-Motion): Production radars run internal Kalman trackers that subtract your own car's speed and turning rate from incoming radar reflections. Without live CAN / CAN-FD messages from an ABS/ESP module (which a 2005 Alto lacks), a production radar cannot tell whether a guardrail is stationary or moving toward you, causing false alerts or tracker dropouts.
2. Locked Firmware & Secret CAN DBCs: Tier-1 automotive suppliers (Bosch, Continental, Aptiv) lock their production radar firmware and encrypt or withhold the CAN database (.dbc) definitions. Even if you buy a replacement radar module for an XUV700 or Creta, you cannot read its raw point cloud or configure its chirp settings without OEM diagnostic keys.
3. Object Lists vs. Raw Point Clouds: Production radars filter out raw reflections internally and only send a final list of ~32–64 tracked targets over CAN-FD to save vehicle bus bandwidth. For research, dataset collection, and offline sensor fusion, having the full 3D point cloud (X, Y, Z, Doppler velocity, SNR) from the AWR1843BOOST is far more valuable.

#### 2. Comparison with Production Automotive Radars
Production automotive radars have three real advantages over an evaluation board.
1. Longer Highway Range (200 m+): Production front radars use high-gain waveguide or multi-chip antennas to spot stationary trucks 200+ meters ahead at 100+ km/h. The AWR1843BOOST's PCB patch antenna is optimized for urban and highway speeds up to ~80–100 m, which is ideal for typical Indian city and arterial traffic.
2. Tuned Radome & EMI Shielding: Production housings use radar-transparent plastics engineered to exact half-wavelength thickness to avoid signal loss. Placing your AWR1843BOOST flat against a thin, non-metallic ABS lid (away from metallic paint or chrome badges) keeps attenuation minimal.
3. Onboard Multi-Target Tracking: Production radars track objects continuously across frames inside the sensor chip. The offline script (`scripts/fuse_radar_camera.py`) replaces this by clustering radar returns inside YOLOv8 bounding boxes on workstation.

