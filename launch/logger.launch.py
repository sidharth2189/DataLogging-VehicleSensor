"""
File description: Unified ROS 2 Launch File

A single ROS 2 launch file that starts the synchronized OAK-D Lite camera, 
TI AWR1843BOOST radar, extrinsic TF transform, and 5-minute .mcap chunk recorder together.

Note: Adjust the --x, --y, --z arguments in static_tf_node to match the 
measured distance (in meters) from your front bumper radar to 
windshield camera on the Vehicle (e.g., camera is ~1.35 m behind the bumper, ~0.85 m higher).
"""
import os
from datetime import datetime
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, ExecuteProcess, TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory

def generate_launch_description():
    # Resolve paths dynamically relative to DataLogging-VehicleSensor/launch/
    repo_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    oak_params_file = os.path.join(repo_dir, 'config', 'oak_lite_sync.yaml')
    radar_cfg_file = os.path.join(repo_dir, 'config', 'awr1843_bumper_3d.cfg')

    oak_launch_dir = os.path.join(
        get_package_share_directory('depthai_ros_driver'), 'launch'
    )
    ti_launch_dir = os.path.join(
        get_package_share_directory('ti_mmwave_rospkg'), 'launch'
    )

    # Ensure staging directory exists on NVMe SSD
    staging_base = '/mnt/nvme/staging'
    os.makedirs(staging_base, exist_ok=True)
    timestamp_str = datetime.now().strftime('%Y%m%d_%H%M%S')
    bag_output_path = os.path.join(staging_base, f'drive_{timestamp_str}')

    # Configurable extrinsic transform arguments (Radar -> Camera optical frame)
    # Default --pitch -0.05 rad accounts for a ~3° upward physical radar tilt
    tf_x = LaunchConfiguration('tf_x', default='-1.35')
    tf_y = LaunchConfiguration('tf_y', default='0.0')
    tf_z = LaunchConfiguration('tf_z', default='0.85')
    tf_roll = LaunchConfiguration('tf_roll', default='0.0')
    tf_pitch = LaunchConfiguration('tf_pitch', default='-0.05')
    tf_yaw = LaunchConfiguration('tf_yaw', default='0.0')

    declare_tf_args = [
        DeclareLaunchArgument('tf_x', default_value='-1.35', description='X offset (m) from radar to camera'),
        DeclareLaunchArgument('tf_y', default_value='0.0', description='Y offset (m) from radar to camera'),
        DeclareLaunchArgument('tf_z', default_value='0.85', description='Z offset (m) from radar to camera'),
        DeclareLaunchArgument('tf_roll', default_value='0.0', description='Roll (rad)'),
        DeclareLaunchArgument('tf_pitch', default_value='-0.05', description='Pitch (rad), -0.05 compensates ~3 deg upward radar tilt'),
        DeclareLaunchArgument('tf_yaw', default_value='0.0', description='Yaw (rad)'),
    ]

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

    # 2. mmWave Radar Node (TI AWR1843BOOST 3D PointCloud with bumper clutter profile)
    ti_radar_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(ti_launch_dir, '1843_multi_3d_0.launch.py')
        ),
        launch_arguments={
            'command_file': radar_cfg_file,
            'rviz': 'false',
        }.items(),
    )

    # 3. Extrinsic Static Transform (Radar frame -> Camera frame)
    static_tf_node = Node(
        package='tf2_ros',
        executable='static_transform_publisher',
        name='radar_to_camera_tf',
        arguments=[
            '--x', tf_x,
            '--y', tf_y,
            '--z', tf_z,
            '--roll', tf_roll,
            '--pitch', tf_pitch,
            '--yaw', tf_yaw,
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
        *declare_tf_args,
        oak_camera_launch,
        ti_radar_launch,
        static_tf_node,
        mcap_recorder,
    ])
