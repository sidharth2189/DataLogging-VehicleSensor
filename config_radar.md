# Radar config
The document reasons the parameters used in the Ready-to-use radar configuration files for `ti_mmwave_rospkg`.

## 1. Key Parameters & Bumper-Clutter Filters

[Radar config - Urban](config/awr1843_bumper_3d.cfg)

| Parameter Line | Setting | Purpose for Bumper Mounting |
| --- | --- | --- |
| `cfarFovCfg -1 0 1.0 60.0` | Range 1.0 m to 60.0 m | Discards < 1.0 m self-reflections from your own bumper grille and IP65 enclosure lid while covering 60 m ahead. |
| `aoaFovCfg -1 -60 60 -5 15` | Azimuth ±60°, Elevation -5° to +15° | Trims downward-angled reflections hitting the asphalt close to the bumper while keeping low cars and two-wheelers in view. |
| `cfarCfg -1 0 ... 18.0 0` | Range CFAR threshold 18.0 dB | Raised from the default 15.0 dB to filter out weak speckled road-surface noise while retaining vehicles and pedestrians. |
| `clutterRemoval -1 1` |	Enabled (1) | Subtracts static zero-Doppler clutter (guardrails, parked objects) when your vehicle is stopped at traffic lights. |
| `extendedMaxVelocity -1 1` |	Enabled (1) | Doubles unambiguous Doppler velocity range to ±11.0 m/s (~±40 km/h relative speed) for 3-TX TDM-MIMO chirps. |
| `frameCfg ... 66.67 1 0` | 66.67 ms periodicity | Runs cleanly at 15 Hz with UART heatmaps disabled (`guiMonitor -1 1 0 0 0 0 0`) so USB serial never bottlenecks. |

##  2. Urban vs. Expressway Profile Comparison

[Radar config - Highway](config/awr1843_bumper_highway_3d.cfg)

To extend the `TI AWR1843BOOST` detection range to `100 meters` for expressway driving, the chirp frequency slope (`freqSlopeConst`) in `profileCfg` is lowered from `12 MHz/µs` to `7.5 MHz/µs`, and the sampling rate is paired with an `85 µs` ramp time.

| Parameter | awr1843_bumper_3d.cfg (Urban) | awr1843_bumper_highway_3d.cfg (Expressway) |	Why It Changed for Highways |
| --- | --- | --- | --- |
| Max Detection Range |	60.0 m | 100.0 m | Lower chirp slope (7.5 MHz/µs) stretches the beat frequency to see 100 m ahead. |
| Range Resolution | ~0.24 m | ~0.39 m | Slightly wider range bins trade close-up detail for longer reach. |
| RX Gain (rxGain) | 30 dB | 36 dB | Boosts weak radar reflections from distant cars and two-wheelers at 70–100 m. |
| Azimuth / Elevation FoV |	±60° / -5°..+15° | ±45° / -4°..+12° | Narrows side-to-side spread to ignore distant highway guardrails and overhead sign gantries.|
| Unambiguous Doppler |	±11.0 m/s (~±40 km/h) |	±18.0 m/s (~±65 km/h) |	Longer chirp ramp (85 µs + extendedMaxVelocity) handles faster closing speeds on expressways.|
| Range CFAR Threshold | 18.0 dB | 19.0 dB | Suppresses high-speed asphalt clutter while keeping solid metallic targets clear.|
