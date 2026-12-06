#!/usr/bin/env python3

"""
File Description: Bidirectional ROS 2 MCAP <-> ASAM MDF 4.10 (.mf4) Converter

Converts closed .mcap chunks into compressed ASAM MDF4 (.mf4) files with separate
Radar, Camera, and TF_Static channel groups, and extracts Foxglove/ROS 2-compatible
.mcap files back out of any .mf4 archive.

Location: /home/pi/DataLogging-VehicleSensor/scripts/mcap_mf4_converter.py

Install Dependencies on Pi 5 & Workstation:
    pip install asammdf mcap mcap-ros2-support numpy
"""

import argparse
import json
import struct
import numpy as np
from asammdf import MDF, Signal
from mcap.reader import make_reader
from mcap_ros2.decoder import DecoderFactory
from mcap_ros2.writer import Writer as McapWriter


def get_header_time_sec(ros_msg, fallback_log_time_ns: int) -> float:
    """Extracts ROS header stamp in seconds, falling back to bag log_time."""
    if hasattr(ros_msg, 'header') and hasattr(ros_msg.header, 'stamp'):
        stamp = ros_msg.header.stamp
        if stamp.sec > 0 or stamp.nanosec > 0:
            return float(stamp.sec) + float(stamp.nanosec) * 1e-9
    return float(fallback_log_time_ns) * 1e-9


def parse_pointcloud2(msg) -> np.ndarray:
    """Unpacks TI AWR1843 PointCloud2 binary data into an (N, 5) float32 array."""
    num_points = msg.width * msg.height
    if num_points == 0:
        return np.zeros((0, 5), dtype=np.float32)

    field_offsets = {f.name: f.offset for f in msg.fields}
    step = msg.point_step
    raw = bytes(msg.data)

    points = np.zeros((num_points, 5), dtype=np.float32)
    x_off = field_offsets.get('x', 0)
    y_off = field_offsets.get('y', 4)
    z_off = field_offsets.get('z', 8)
    vel_off = field_offsets.get('velocity', field_offsets.get('doppler', 12))
    int_off = field_offsets.get('intensity', field_offsets.get('snr', 16))

    for i in range(num_points):
        base = i * step
        points[i, 0] = struct.unpack_from('<f', raw, base + x_off)[0]
        points[i, 1] = struct.unpack_from('<f', raw, base + y_off)[0]
        points[i, 2] = struct.unpack_from('<f', raw, base + z_off)[0]
        if vel_off + 4 <= step:
            points[i, 3] = struct.unpack_from('<f', raw, base + vel_off)[0]
        if int_off + 4 <= step:
            points[i, 4] = struct.unpack_from('<f', raw, base + int_off)[0]
    return points


def mcap_to_mf4(mcap_path: str, mf4_path: str):
    """Converts a ROS 2 MCAP chunk into a compressed ASAM MDF 4.10 (.mf4) file."""
    radar_ts, radar_blobs, radar_counts = [], [], []
    cam_ts, cam_blobs = [], []
    tf_transforms = []

    with open(mcap_path, 'rb') as f:
        reader = make_reader(f, decoder_factories=[DecoderFactory()])
        for schema, channel, message, ros_msg in reader.iter_decoded_messages():
            ts_sec = get_header_time_sec(ros_msg, message.log_time)

            if channel.topic == '/ti_mmwave/radar_scan':
                pts = parse_pointcloud2(ros_msg)
                radar_ts.append(ts_sec)
                radar_counts.append(len(pts))
                radar_blobs.append(pts.tobytes())

            elif channel.topic == '/oak/rgb/image_raw/compressed':
                cam_ts.append(ts_sec)
                cam_blobs.append(bytes(ros_msg.data))

            elif channel.topic == '/tf_static' and not tf_transforms:
                for t in ros_msg.transforms:
                    tf_transforms.append({
                        'parent': t.header.frame_id,
                        'child': t.child_frame_id,
                        'translation': [
                            float(t.transform.translation.x),
                            float(t.transform.translation.y),
                            float(t.transform.translation.z),
                        ],
                        'rotation': [
                            float(t.transform.rotation.x),
                            float(t.transform.rotation.y),
                            float(t.transform.rotation.z),
                            float(t.transform.rotation.w),
                        ],
                    })

    mdf = MDF(version='4.10')

    # Channel Group 1: Radar_AWR1843
    if radar_ts:
        max_r_len = max(len(b) for b in radar_blobs) or 1
        r_padded = np.array(
            [np.frombuffer(b.ljust(max_r_len, b'\x00'), dtype=np.uint8) for b in radar_blobs],
            dtype=np.uint8,
        )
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
        c_padded = np.array(
            [np.frombuffer(b.ljust(max_c_len, b'\x00'), dtype=np.uint8) for b in cam_blobs],
            dtype=np.uint8,
        )
        mdf.append(
            [
                Signal(samples=c_lengths, timestamps=np.array(cam_ts), name='camera_frame_size'),
                Signal(samples=c_padded, timestamps=np.array(cam_ts), name='camera_mjpeg_bytes'),
            ],
            acq_name='Camera_Forward_OAKD',
        )

    # Channel Group 3: Extrinsic TF_Static
    if tf_transforms:
        tf_bytes = np.frombuffer(json.dumps(tf_transforms).encode('utf-8'), dtype=np.uint8).reshape(1, -1)
        t0 = radar_ts[0] if radar_ts else (cam_ts[0] if cam_ts else 0.0)
        mdf.append(
            [Signal(samples=tf_bytes, timestamps=np.array([t0]), name='tf_static_json')],
            acq_name='TF_Static',
        )

    # compression=2 enables MDF4 Deflate (DZ) compression to collapse zero-padded bytes
    mdf.save(mf4_path, compression=2, overwrite=True)
    print(f'[OK] Saved MF4: {mf4_path} (Radar frames: {len(radar_ts)}, Camera frames: {len(cam_ts)})')

def mf4_to_mcap(mf4_path: str, mcap_out_path: str):
    """Re-extracts a Foxglove/ROS 2 compatible MCAP file from an MF4 file."""
    mdf = MDF(mf4_path)

    with open(mcap_out_path, 'wb') as f:
        writer = McapWriter(f)

        # Register ROS 2 Schemas
        cam_schema = writer.register_msgdef(
            datatype='sensor_msgs/msg/CompressedImage',
            msgdef_text=(
                'std_msgs/Header header\nstring format\nuint8[] data\n'
                '================================================================================\n'
                'MSG: std_msgs/Header\nbuiltin_interfaces/Time stamp\nstring frame_id\n'
            ),
        )
        radar_schema = writer.register_msgdef(
            datatype='sensor_msgs/msg/PointCloud2',
            msgdef_text=(
                'std_msgs/Header header\nuint32 height\nuint32 width\nPointField[] fields\n'
                'bool is_bigendian\nuint32 point_step\nuint32 row_step\nuint8[] data\nbool is_dense\n'
                '================================================================================\n'
                'MSG: std_msgs/Header\nbuiltin_interfaces/Time stamp\nstring frame_id\n'
                '================================================================================\n'
                'MSG: sensor_msgs/PointField\nuint8 INT8=1\nuint8 UINT8=2\nuint8 INT16=3\nuint8 UINT16=4\n'
                'uint8 INT32=5\nuint8 UINT32=6\nuint8 FLOAT32=7\nuint8 FLOAT64=8\n'
                'string name\nuint32 offset\nuint8 datatype\nuint32 count\n'
            ),
        )
        tf_schema = writer.register_msgdef(
            datatype='tf2_msgs/msg/TFMessage',
            msgdef_text=(
                'geometry_msgs/TransformStamped[] transforms\n'
                '================================================================================\n'
                'MSG: geometry_msgs/TransformStamped\nstd_msgs/Header header\nstring child_frame_id\ngeometry_msgs/Transform transform\n'
                '================================================================================\n'
                'MSG: std_msgs/Header\nbuiltin_interfaces/Time stamp\nstring frame_id\n'
                '================================================================================\n'
                'MSG: geometry_msgs/Transform\ngeometry_msgs/Vector3 translation\ngeometry_msgs/Quaternion rotation\n'
                '================================================================================\n'
                'MSG: geometry_msgs/Vector3\nfloat64 x\nfloat64 y\nfloat64 z\n'
                '================================================================================\n'
                'MSG: geometry_msgs/Quaternion\nfloat64 x\nfloat64 y\nfloat64 z\nfloat64 w\n'
            ),
        )

        # Write Camera Messages
        if 'camera_mjpeg_bytes' in mdf.channels_db:
            sig_bytes = mdf.get('camera_mjpeg_bytes')
            sig_sizes = mdf.get('camera_frame_size')
            for ts, raw_row, sz in zip(sig_bytes.timestamps, sig_bytes.samples, sig_sizes.samples):
                ts_ns = round(float(ts) * 1e9)
                sec, nsec = divmod(ts_ns, 1_000_000_000)
                writer.write_message(
                    topic='/oak/rgb/image_raw/compressed',
                    schema=cam_schema,
                    message={
                        'header': {'stamp': {'sec': int(sec), 'nanosec': int(nsec)}, 'frame_id': 'oak_rgb_camera_optical_frame'},
                        'format': 'jpeg',
                        'data': raw_row[:int(sz)].tolist(),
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
                ts_ns = round(float(ts) * 1e9)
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

        # Write /tf_static if present
        if 'tf_static_json' in mdf.channels_db:
            sig_tf = mdf.get('tf_static_json')
            ts_ns = round(float(sig_tf.timestamps[0]) * 1e9)
            sec, nsec = divmod(ts_ns, 1_000_000_000)
            tf_list = json.loads(sig_tf.samples[0].tobytes().decode('utf-8'))
            transforms_msg = [
                {
                    'header': {'stamp': {'sec': int(sec), 'nanosec': int(nsec)}, 'frame_id': item['parent']},
                    'child_frame_id': item['child'],
                    'transform': {
                        'translation': {
                            'x': float(item['translation'][0]),
                            'y': float(item['translation'][1]),
                            'z': float(item['translation'][2]),
                        },
                        'rotation': {
                            'x': float(item['rotation'][0]),
                            'y': float(item['rotation'][1]),
                            'z': float(item['rotation'][2]),
                            'w': float(item['rotation'][3]),
                        },
                    },
                }
                for item in tf_list
            ]
            writer.write_message(
                topic='/tf_static',
                schema=tf_schema,
                message={'transforms': transforms_msg},
                log_time=ts_ns,
                publish_time=ts_ns,
            )

        writer.finish()
    print(f'[OK] Extracted MCAP: {mcap_out_path}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Convert between ROS 2 MCAP and ASAM MDF 4.10 (.mf4).')
    parser.add_argument('mode', choices=['to_mf4', 'to_mcap'])
    parser.add_argument('input_file')
    parser.add_argument('output_file')
    args = parser.parse_args()

    if args.mode == 'to_mf4':
        mcap_to_mf4(args.input_file, args.output_file)
    else:
        mf4_to_mcap(args.input_file, args.output_file)
