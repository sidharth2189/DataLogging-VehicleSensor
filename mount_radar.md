# Mounting the Radar
Mounting the `TI AWR1843BOOST` low on a front bumper (`~40 cm` off the ground) places the lower edge of its `±15°` vertical beam directly onto the road surface just `1.5–3 meters` ahead of the car. Rough asphalt, speed breakers, manhole covers, and reflections from the plastic enclosure or bumper grille will generate false radar points unless you filter them across three layers: physical mounting, radar DSP configuration (`.cfg`), and offline post-processing.

## 1. Physical Mounting & Enclosure Adjustments

1. Add a `2°` to `5°` Upward Tilt: Shim the bottom mounting standoffs inside your IP65 ABS box with a `1–2 mm` washer so the antenna PCB tilts slightly upward (`+2°` to `+5°`). Lifting the lower beam edge keeps it off the immediate asphalt surface while still easily detecting low cars, motorbikes, and pedestrians out to `80–100 m`.

2. Control the Antenna-to-Lid Air Gap: At `77 GHz`, one wavelength in air is `~3.9 mm`. Mounting the antenna PCB directly against the ABS lid or at a random distance causes internal reflections that create false "ghost" targets at close range. Use M3 standoffs to keep a clean `~4 mm` or `~8 mm` air gap between the antenna face and the non-metallic ABS lid.

3. Eliminate Metallic Obstructions & Bumper Bounce: Ensure the radar sits behind an open plastic grille slot rather than behind painted bumper plastic (metallic flakes in automotive paint attenuate `77 GHz` waves) or chrome badges. Add a strip of RF-absorbing foam (or carbon-loaded foam) around the inside perimeter of the ABS box around the antenna PCB to absorb sideways reflections from the bumper cross-member.

## 2. Radar DSP Firmware Filtering (`ti_mmwave_rospkg` `.cfg` File)

You can suppress most ground clutter and bumper self-reflections directly on the AWR1843 chip before points are even sent over USB by tuning the CLI commands inside your ti_mmwave_rospkg `.cfg` file (documented in the [TI mmWave SDK User Guide](https://www.google.com/goto?url=CAESwQEBxCJF1804xDbIcu_oGxEmYaQRJQI5FO0sOseGFjyQ0wG9GxMTWPmlrL9dns83_7LF7oZmmN5BCq0Fk2UNWOYK62a5FCsc7uHNV9ebyH3G_cs-MUwK-warM7LpG_odbqSMJvuyxfbnDG6nZKOHRdwu_QcaLXxiaCDU_FqyJK-MDpipXWS11hXZEEgXBnaNJSZFsxPUHPNfTHNBwXJ_DLB9i2NJjDXR2-FBv_IcWKl9hexLA-nRaEfi-9mh_ApDbLqY)):
1. Cut Off Near-Range Bumper Reflections (`cfarFovCfg`): Set the minimum range cutoff to `1.0 m` so reflections from your own bumper grille and enclosure lid are discarded by the radar DSP:
```text
cfarFovCfg -1 0 1.0 100.0
```
`config/awr1843_bumper_3d.cfg` uses `1.0 60.0` (urban) while `config/awr1843_bumper_highway_3d.cfg` uses `2.0 100.0` (highway).

(Direction `0` = range in meters; ignores anything closer than `1.0 m`).

2. Trim the Lower Elevation Angle (`aoaFovCfg`): Restrict the vertical angle-of-arrival window so downward-pointing ground returns below `-5°` are filtered out on-chip:
```text
aoaFovCfg -1 -60 60 -5 15
```
(Filters azimuth to `±60°` and elevation to `-5°` through `+15°`).

3. Raise the CFAR Detection Threshold (`cfarCfg`): Asphalt texture produces weak, low-SNR returns compared to vehicles. Raising the range CFAR threshold scale slightly (for example, from `15` to `18` or `20 dB` in `cfarCfg -1 0 ...`) removes speckled ground noise while preserving vehicles and two-wheelers.

4. Enable Static Clutter Removal (`clutterRemoval`):
```text
clutterRemoval -1 1
```
(Note: `clutterRemoval` subtracts zero-Doppler targets when your car is stationary at a traffic light; while moving, the road surface has a relative velocity equal to your car's speed, which is why `aoaFovCfg` and height filtering below remain essential).

## 3. Software Height (`z`) Filtering in `scripts/fuse_radar_camera.py`

Because the `AWR1843BOOST` measures 3D elevation (`z`), any reflection coming from the road surface at a `~40 cm` mounting height will appear around `z ≈ -0.35 m to -0.45 m` relative to the radar sensor.

Add a simple height and range gate inside `project_radar_to_image()` in `scripts/fuse_radar_camera.py` right after `in_front = pts_cam[:, 2] > 0.5`:
```python
# Combine forward-camera check with bumper (>1.0 m) and ground-clutter (Z > -0.25 m) gates
valid_mask = (pts_cam[:, 2] > 0.5) & (points_xyzvi[:, 0] > 1.0) & (points_xyzvi[:, 2] > -0.25)
pts_cam = pts_cam[valid_mask]
valid_pts = points_xyzvi[valid_mask]
```
1. Keeping `z > -0.25 m` (when mounted at `0.40 m` height) discards returns within `15 cm` of the asphalt (manhole covers, speed bumps, road texture) while keeping vehicle bumpers, wheels, motorbikes, and pedestrians intact.
2. Update the `pitch` value in `launch/logger.launch.py` (`--pitch` in radians, e.g., `-0.05` rad for `~3°` upward tilt) if you physically tilt the radar upward so your 3D-to-2D camera projection stays aligned.