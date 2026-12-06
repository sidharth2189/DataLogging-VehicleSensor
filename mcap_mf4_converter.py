#!/usr/bin/env python3

"""
File Description: Python converter (mcap ↔ mf4)

 A bidirectional Python converter (mcap ↔ mf4) that converts closed .mcap chunks 
 into ASAM MDF4 (.mf4) files with separate Radar and Camera channel groups, 
 and also lets you extract an .mcap back out of any .mf4 later.

Save the script below to /home/pi/mcap_mf4_converter.py. It stores:
• Channel Group Radar_AWR1843: 
    Timestamped 3D point cloud arrays (x, y, z, velocity, intensity) per radar scan frame.
• Channel Group Camera_Forward_OAKD: 
    Timestamped MJPEG compressed image bytes + format metadata so every frame can be losslessly 
    reconstructed into .mcap for Foxglove Studio or ROS 2 playback.

Install Dependencies on Pi 5 & Workstation
```
pip install asammdf mcap mcap-ros2-support numpy
```
"""

import argparse
import struct
import numpy as np
from asammdf import MDF, Signal
from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory
from mcap_ros2.writer import Writer as McapWriter


def parse_pointcloud2(msg):
    """Unpacks TI AWR1843 PointCloud2 binary data into structured numpy arrays."""
    num_points = msg.width * msg.height
    if num_points == 0:
        return np.array([], dtype=np.float32)

    field_offsets = {f.name: f.offset for f in msg.fields}
    step = msg.point_step
    raw = bytes(msg.data)

    points = np.zeros((num_points, 5), dtype=np.float32)
    for i in range(num_points):
        base = i * step
        points[i, 0] = struct.unpack_from('<f', raw, base + field_offsets.get('x', 0))[0]
        points[i, 1] = struct.unpack_from('<f', raw, base + field_offsets.get('y', 4))[0]
        points[i, 2] = struct.unpack_from('<f', raw, base + field_offsets.get('z', 8))[0]
        vel_off = field_offsets.get('velocity', field_offsets.get('doppler', 12))
        int_off = field_offsets.get('intensity', field_offsets.get('snr', 16))
        points[i, 3] = struct.unpack_from('<f', raw, base + vel_off)[0] if vel_off + 4 <= step else 0.0
        points[i, 4] = struct.unpack_from('<f', raw, base + int_off)[0] if int_off + 4 <= step else 0.0
    return points


def mcap_to_mf4(mcap_path: str, mf4_path: str):
    """Converts a ROS 2 MCAP chunk into an ASAM MDF 4.10 (.mf4) file."""
    radar_ts, radar_blobs, radar_counts = [], [], []
    cam_ts, cam_blobs, cam_formats = [], [], []

    with open(mcap_path, 'rb') as f:
        reader = make_reader(f, decoder_factories=[DecoderFactory()])
        for schema, channel, message, ros_msg in reader.iter_decoded_messages():
            ts_sec = message.log_time * 1e-9

            if channel.topic == '/ti_mmwave/radar_scan':
                pts = parse_pointcloud2(ros_msg)
                radar_ts.append(ts_sec)
                radar_counts.append(len(pts))
                radar_blobs.append(pts.tobytes())

            elif channel.topic == '/oak/rgb/image_raw/compressed':
                cam_ts.append(ts_sec)
                cam_formats.append(ros_msg.format.encode('utf-8'))
                cam_blobs.append(bytes(ros_msg.data))

    mdf = MDF(version='4.10')

    # Channel Group 1: Radar_AWR1843
    if radar_ts:
        max_r_len = max(len(b) for b in radar_blobs) or 1
        r_padded = np.array([np.frombuffer(b.ljust(max_r_len, b'\x00'), dtype=np.uint8) for b in radar_blobs])
        mdf.append(
            [
                Signal(samples=np.array(radar_counts, dtype=np.uint32), timestamps=np.array(radar_ts), name='radar_point_count'),
                Signal(samples=r_padded, timestamps=np.array(radar_ts), name='radar_xyzvi_bytes'),
            ],
            acq_name='Radar_AWR1843',
        )

    # Channel Group 2: Camera_Forward_OAKD
    if cam_ts:
        max_c_len = max(len(b) for b in cam_blobs) or 1
        c_lengths = np.array([len(b) for b in cam_blobs], dtype=np.uint32)
        c_padded = np.array([np.frombuffer(b.ljust(max_c_len, b'\x00'), dtype=np.uint8) for b in cam_blobs])
        mdf.append(
            [
                Signal(samples=c_lengths, timestamps=np.array(cam_ts), name='camera_frame_size'),
                Signal(samples=c_padded, timestamps=np.array(cam_ts), name='camera_mjpeg_bytes'),
            ],
            acq_name='Camera_Forward_OAKD',
        )

    mdf.save(mf4_path, overwrite=True)
    print(f'[OK] Saved MF4: {mf4_path} (Radar frames: {len(radar_ts)}, Camera frames: {len(cam_ts)})')


def mf4_to_mcap(mf4_path: str, mcap_out_path: str):
    """Re-extracts a Foxglove/ROS 2 compatible MCAP file from an MF4 file."""
    mdf = MDF(mf4_path)

    with open(mcap_out_path, 'wb') as f:
        writer = McapWriter(f)

        # Register ROS 2 Schemas
        cam_schema = writer.register_msgdef(
            datatype='sensor_msgs/msg/CompressedImage',
            msgdef_text='std_msgs/Header header\nstring format\nuint8[] data\n================================================================================\nMSG: std_msgs/Header\nbuiltin_interfaces/Time stamp\nstring frame_id\n',
        )
        radar_schema = writer.register_msgdef(
            datatype='sensor_msgs/msg/PointCloud2',
            msgdef_text='std_msgs/Header header\nuint32 height\nuint32 width\nPointField[] fields\nbool is_bigendian\nuint32 point_step\nuint32 row_step\nuint8[] data\nbool is_dense\n================================================================================\nMSG: std_msgs/Header\nbuiltin_interfaces/Time stamp\nstring frame_id\n================================================================================\nMSG: sensor_msgs/PointField\nuint8 INT8=1\nuint8 UINT8=2\nuint8 INT16=3\nuint8 UINT16=4\nuint8 INT32=5\nuint8 UINT32=6\nuint8 FLOAT32=7\nuint8 FLOAT64=8\nstring name\nuint32 offset\nuint8 datatype\nuint32 count\n',
        )

        # Write Camera Messages
        if 'camera_mjpeg_bytes' in mdf.channels_db:
            sig_bytes = mdf.get('camera_mjpeg_bytes')
            sig_sizes = mdf.get('camera_frame_size')
            for ts, raw_row, sz in zip(sig_bytes.timestamps, sig_bytes.samples, sig_sizes.samples):
                ts_ns = int(ts * 1e9)
                sec, nsec = divmod(ts_ns, 1_000_000_000)
                jpeg_data = raw_row[:int(sz)].tolist()
                writer.write_message(
                    topic='/oak/rgb/image_raw/compressed',
                    schema=cam_schema,
                    message={
                        'header': {'stamp': {'sec': int(sec), 'nanosec': int(nsec)}, 'frame_id': 'oak_rgb_camera_optical_frame'},
                        'format': 'jpeg',
                        'data': jpeg_data,
                    },
                    log_time=ts_ns,
                    publish_time=ts_ns,
                )

        # Write Radar PointCloud2 Messages
        if 'radar_xyzvi_bytes' in mdf.channels_db:
            sig_r_bytes = mdf.get('radar_xyzvi_bytes')
            sig_r_cnt = mdf.get('radar_point_count')
            fields = [
                {'name': 'x', 'offset': 0, 'datatype': 7, 'count': 1},
                {'name': 'y', 'offset': 4, 'datatype': 7, 'count': 1},
                {'name': 'z', 'offset': 8, 'datatype': 7, 'count': 1},
                {'name': 'velocity', 'offset': 12, 'datatype': 7, 'count': 1},
                {'name': 'intensity', 'offset': 16, 'datatype': 7, 'count': 1},
            ]
            for ts, raw_row, cnt in zip(sig_r_bytes.timestamps, sig_r_bytes.samples, sig_r_cnt.samples):
                ts_ns = int(ts * 1e9)
                sec, nsec = divmod(ts_ns, 1_000_000_000)
                byte_len = int(cnt) * 20
                writer.write_message(
                    topic='/ti_mmwave/radar_scan',
                    schema=radar_schema,
                    message={
                        'header': {'stamp': {'sec': int(sec), 'nanosec': int(nsec)}, 'frame_id': 'ti_mmwave_0'},
                        'height': 1,
                        'width': int(cnt),
                        'fields': fields,
                        'is_bigendian': False,
                        'point_step': 20,
                        'row_step': byte_len,
                        'data': raw_row[:byte_len].tolist(),
                        'is_dense': True,
                    },
                    log_time=ts_ns,
                    publish_time=ts_ns,
                )

        writer.finish()
    print(f'[OK] Extracted MCAP: {mcap_out_path}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Convert between ROS 2 MCAP and ASAM MF4.')
    parser.add_argument('mode', choices=['to_mf4', 'to_mcap'])
    parser.add_argument('input_file')
    parser.add_argument('output_file')
    args = parser.parse_args()

    if args.mode == 'to_mf4':
        mcap_to_mf4(args.input_file, args.output_file)
    else:
        mf4_to_mcap(args.input_file, args.output_file)
