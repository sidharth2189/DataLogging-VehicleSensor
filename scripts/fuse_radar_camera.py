#!/usr/bin/env python3

"""
File description: YOLOv8 + Radar Fusion

1. Install YOLOv8 on Workstation
    ```
    pip install ultralytics asammdf numpy opencv-python scipy
    ```

2. How to Run
    ```
    python3 scripts/fuse_radar_camera.py drive_20261206_0_0.mf4 fused_yolo.mp4 --csv detected_objects.csv
    ```
(On the first run, ultralytics automatically downloads the lightweight yolov8n.pt weights).
"""

import argparse
import csv
import json
import cv2
import numpy as np
from asammdf import MDF
from scipy.spatial.transform import Rotation
from ultralytics import YOLO

# Approximate OAK-D Lite 1080p (1920x1080) Camera Intrinsic Matrix K
K_OAKD_1080P = np.array([
    [1500.0,    0.0, 960.0],
    [   0.0, 1500.0, 540.0],
    [   0.0,    0.0,   1.0],
], dtype=np.float64)

# Standard ROS Frame (X-forward, Y-left, Z-up) -> Optical Frame (Z-forward, X-right, Y-down)
R_ROS_TO_OPTICAL = np.array([
    [ 0.0, -1.0,  0.0],
    [ 0.0,  0.0, -1.0],
    [ 1.0,  0.0,  0.0],
], dtype=np.float64)

# COCO class IDs relevant to road scenes
TRAFFIC_CLASSES = {
    0: 'person',
    1: 'bicycle',
    2: 'car',
    3: 'motorbike',
    5: 'bus',
    7: 'truck',
}


def load_extrinsic_matrix(mdf: MDF) -> np.ndarray:
    """Builds a 4x4 transform mapping Radar points -> Camera optical frame."""
    T = np.eye(4, dtype=np.float64)
    if 'tf_static_json' in mdf.channels_db:
        sig_tf = mdf.get('tf_static_json')
        tf_list = json.loads(sig_tf.samples[0].tobytes().decode('utf-8'))
        if tf_list:
            item = tf_list[0]
            t_vec = np.array(item['translation'], dtype=np.float64)
            r_mat = Rotation.from_quat(item['rotation']).as_matrix()
            T[:3, :3] = R_ROS_TO_OPTICAL @ r_mat.T
            T[:3, 3] = -T[:3, :3] @ t_vec
            return T

    # Fallback default offset if /tf_static is absent
    T[:3, :3] = R_ROS_TO_OPTICAL
    T[:3, 3] = R_ROS_TO_OPTICAL @ np.array([1.35, 0.0, -0.85])
    return T


def project_radar_to_image(points_xyzvi: np.ndarray, T_cam_radar: np.ndarray, K: np.ndarray, img_shape):
    """Projects 3D radar points (N, 5) onto 2D image pixels (u, v)."""
    if len(points_xyzvi) == 0:
        return np.empty((0, 2), dtype=int), np.empty((0, 5), dtype=np.float32)

    xyz_hom = np.hstack([points_xyzvi[:, :3], np.ones((len(points_xyzvi), 1), dtype=np.float32)])
    pts_cam = (T_cam_radar @ xyz_hom.T).T[:, :3]

    in_front = pts_cam[:, 2] > 0.5
    
    # Reject bumper self-reflections (< 1.0 m forward) and ground clutter (Z < -0.25 m below radar)
    above_ground = (points_xyzvi[:, 0] > 1.0) & (points_xyzvi[:, 2] > -0.25)
    points_xyzvi = points_xyzvi[above_ground]

    pts_cam = pts_cam[in_front]
    valid_pts = points_xyzvi[in_front]

    if len(pts_cam) == 0:
        return np.empty((0, 2), dtype=int), np.empty((0, 5), dtype=np.float32)

    uvw = (K @ pts_cam.T).T
    uv = np.round(uvw[:, :2] / uvw[:, 2:3]).astype(int)

    h, w = img_shape[:2]
    in_bounds = (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
    return uv[in_bounds], valid_pts[in_bounds]


def render_fused_video(mf4_path: str, output_mp4: str, model_name: str = 'yolov8n.pt', csv_out: str = None):
    mdf = MDF(mf4_path)
    T_cam_radar = load_extrinsic_matrix(mdf)
    model = YOLO(model_name)

    cam_bytes = mdf.get('camera_mjpeg_bytes')
    cam_sizes = mdf.get('camera_frame_size')
    rad_bytes = mdf.get('radar_xyzvi_bytes')
    rad_counts = mdf.get('radar_point_count')

    cam_ts = cam_bytes.timestamps
    rad_ts = rad_bytes.timestamps

    writer = None
    csv_rows = []

    for frame_idx, (t_cam, raw_jpg, sz) in enumerate(zip(cam_ts, cam_bytes.samples, cam_sizes.samples)):
        jpg_buf = np.frombuffer(raw_jpg[:int(sz)], dtype=np.uint8)
        frame = cv2.imdecode(jpg_buf, cv2.IMREAD_COLOR)
        if frame is None:
            continue

        if writer is None:
            h, w = frame.shape[:2]
            writer = cv2.VideoWriter(output_mp4, cv2.VideoWriter_fourcc(*'mp4v'), 30.0, (w, h))

        # 1. Project nearest radar scan within +/- 50 ms
        uv = np.empty((0, 2), dtype=int)
        valid_pts = np.empty((0, 5), dtype=np.float32)
        r_idx = int(np.argmin(np.abs(rad_ts - t_cam)))
        if abs(rad_ts[r_idx] - t_cam) <= 0.050:
            cnt = int(rad_counts.samples[r_idx])
            raw_r = rad_bytes.samples[r_idx][:cnt * 20]
            pts = np.frombuffer(raw_r, dtype=np.float32).reshape(-1, 5)
            uv, valid_pts = project_radar_to_image(pts, T_cam_radar, K_OAKD_1080P, frame.shape)

        # Draw all raw radar points faintly in gray first (unassociated background)
        associated_mask = np.zeros(len(uv), dtype=bool)
        for u, v in uv:
            cv2.circle(frame, (u, v), 3, (160, 160, 160), -1)

        # 2. Run YOLOv8 detection and associate radar points inside each box
        det_result = model(frame, conf=0.35, verbose=False)[0]
        for box in det_result.boxes:
            cls_id = int(box.cls[0])
            if cls_id not in TRAFFIC_CLASSES:
                continue

            label = TRAFFIC_CLASSES[cls_id]
            conf = float(box.conf[0])
            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())

            # Find projected radar points inside this 2D bounding box
            if len(uv) > 0:
                in_box = (uv[:, 0] >= x1) & (uv[:, 0] <= x2) & (uv[:, 1] >= y1) & (uv[:, 1] <= y2)
                matched_pts = valid_pts[in_box]
                matched_uv = uv[in_box]
                associated_mask |= in_box
            else:
                matched_pts = np.empty((0, 5), dtype=np.float32)
                matched_uv = np.empty((0, 2), dtype=int)

            if len(matched_pts) > 0:
                # Use median X (forward range) and median Doppler velocity to reject background outliers
                fused_dist_m = float(np.median(matched_pts[:, 0]))
                fused_lat_m = float(np.median(matched_pts[:, 1]))
                fused_vel_mps = float(np.median(matched_pts[:, 3]))

                box_color = (0, 0, 255) if fused_vel_mps < -0.5 else (0, 220, 0)
                tag = f'{label} ({conf:.2f}) | {fused_dist_m:.1f}m | {fused_vel_mps:+.1f}m/s'

                # Highlight matched radar cluster points inside the object box
                for u, v in matched_uv:
                    cv2.circle(frame, (u, v), 5, (0, 255, 255), -1)

                csv_rows.append([
                    round(float(t_cam), 6), frame_idx, label, round(conf, 3),
                    len(matched_pts), round(fused_dist_m, 2), round(fused_lat_m, 2), round(fused_vel_mps, 2)
                ])
            else:
                box_color = (255, 180, 0)
                tag = f'{label} ({conf:.2f}) | no radar'

            cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 2)
            cv2.putText(frame, tag, (x1, max(20, y1 - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, box_color, 2, cv2.LINE_AA)

        writer.write(frame)

    if writer:
        writer.release()

    if csv_out:
        with open(csv_out, 'w', newline='') as f_csv:
            w_csv = csv.writer(f_csv)
            w_csv.writerow(['timestamp_s', 'frame_idx', 'class', 'confidence', 'radar_pts', 'x_dist_m', 'y_lat_m', 'doppler_vel_mps'])
            w_csv.writerows(csv_rows)
        print(f'[OK] Saved fused object list CSV: {csv_out}')

    print(f'[OK] Saved YOLOv8 + Radar fused video: {output_mp4}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Fuse MF4 radar points with YOLOv8 detections.')
    parser.add_argument('mf4_file', help='Input .mf4 log file')
    parser.add_argument('output_mp4', help='Output annotated .mp4 video')
    parser.add_argument('--model', default='yolov8n.pt', help='YOLOv8 weights (e.g., yolov8n.pt, yolov8s.pt)')
    parser.add_argument('--csv', default=None, help='Optional CSV path to export fused object detections')
    args = parser.parse_args()

    render_fused_video(args.mf4_file, args.output_mp4, args.model, args.csv)
