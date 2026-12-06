"""
File description: Unified ROS 2 Launch File

A single ROS 2 launch file that starts the synchronized OAK-D Lite camera, 
TI AWR1843BOOST radar, extrinsic TF transform, and 5-minute .mcap chunk recorder together.

Save this file to /home/pi/logger.launch.py 
(alongside /home/pi/oak_lite_sync.yaml from the previous step).
Note: Adjust the --x, --y, --z arguments in static_tf_node to match the 
measured distance (in meters) from your front bumper radar to 
windshield camera on the Vehicle (e.g., camera is ~1.35 m behind the bumper, ~0.85 m higher).
"""

import os
from datetime import datetime
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription, ExecuteProcess, TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory


def generate_launch_description():
    # Paths
    oak_launch_dir = os.path.join(
        get_package_share_directory('depthai_ros_driver'), 'launch'
    )
    ti_launch_dir = os.path.join(
        get_package_share_directory('ti_mmwave_rospkg'), 'launch'
    )
    oak_params_file = '/home/pi/oak_lite_sync.yaml'

    # Output folder on NVMe SSD
    timestamp_str = datetime.now().strftime('%Y%m%d_%H%M%S')
    bag_output_path = f'/mnt/nvme/staging/drive_{timestamp_str}'

    # 1. Forward Camera Node (OAK-D Lite with host chrony clock sync)
    oak_camera_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(oak_launch_dir, 'camera.launch.py')
        ),
        launch_arguments={
            'camera_model': 'OAK-D-LITE',
            'params_file': oak_params_file,
            'use_rviz': 'false',
        }.items(),
    )

    # 2. mmWave Radar Node (TI AWR1843BOOST 3D PointCloud)
    ti_radar_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(ti_launch_dir, '1843_multi_3d_0.launch.py')
        ),
        launch_arguments={
            'rviz': 'false',
        }.items(),
    )

    # 3. Extrinsic Static Transform (Radar frame -> Camera frame)
    # Replace x, y, z (meters) with your vehicle's physical sensor offsets
    static_tf_node = Node(
        package='tf2_ros',
        executable='static_transform_publisher',
        name='radar_to_camera_tf',
        arguments=[
            '--x', '-1.35',
            '--y', '0.0',
            '--z', '0.85',
            '--roll', '0.0',
            '--pitch', '0.0',
            '--yaw', '0.0',
            '--frame-id', 'ti_mmwave_0',
            '--child-frame-id', 'oak_rgb_camera_optical_frame',
        ],
    )

    # 4. Chunked MCAP Recorder (delayed 5s so both sensors finish initializing)
    mcap_recorder = TimerAction(
        period=5.0,
        actions=[
            ExecuteProcess(
                cmd=[
                    'ros2', 'bag', 'record',
                    '--storage', 'mcap',
                    '--storage-preset-profile', 'zstd_fast',
                    '--max-bag-duration', '300',
                    '--max-bag-size', '1000000000',
                    '-o', bag_output_path,
                    '/ti_mmwave/radar_scan',
                    '/oak/rgb/image_raw/compressed',
                    '/tf_static',
                ],
                output='screen',
            )
        ],
    )

    return LaunchDescription([
        oak_camera_launch,
        ti_radar_launch,
        static_tf_node,
        mcap_recorder,
    ])
