import type { AdapterInfo, EpisodeRow, RoboDataHandoffResult, Scene3DState } from '../cockpit/types';

export function buildStaticHandoff(episodes: EpisodeRow[]): RoboDataHandoffResult {
  const badEps = episodes.filter((e) => e.chaos_c5);
  const issues = badEps.flatMap((e) => [
    { episode_index: e.episode_index, rule: 'timestamp_interval', message: '相邻样本时间间隔超出容差 (+0.45s)' },
    { episode_index: e.episode_index, rule: 'signal_step_spike', message: '单帧关节状态突变超出自适应阈值' },
  ]);
  return {
    robodata_installed: true,
    checked: true,
    passed: issues.length === 0 && episodes.length > 0,
    episodes_checked: episodes.length,
    issues_count: issues.length,
    issues_preview: issues,
    open_command: 'robodata open ./robocollect_session',
    check_command: 'robodata check --data-root ./robocollect_session --fail-on-incomplete',
  };
}

export const STATIC_ROBOT_PROFILES: Record<string, AdapterInfo> = {
  franka_panda: {
    adapter_id: 'mujoco_arm',
    label: 'MuJoCo 3D Robot Arms',
    robot_type: 'franka_panda',
    fps: 30,
    state_dim: 8,
    action_dim: 8,
    joint_names: [
      'panda_joint1',
      'panda_joint2',
      'panda_joint3',
      'panda_joint4',
      'panda_joint5',
      'panda_joint6',
      'panda_joint7',
      'panda_gripper',
    ],
    cameras: [
      { key: 'observation.images.cam_front', width: 360, height: 270, fps: 30 },
      { key: 'observation.images.cam_wrist', width: 360, height: 270, fps: 30 },
    ],
    mode: 'physics_sim',
    available: true,
    unavailable_reason: '',
    env_options: ['franka_panda', 'so_arm100', 'aloha_bimanual'],
    active_env: 'franka_panda',
  },
  so_arm100: {
    adapter_id: 'mujoco_arm',
    label: 'MuJoCo 3D Robot Arms',
    robot_type: 'so_arm100',
    fps: 30,
    state_dim: 6,
    action_dim: 6,
    joint_names: ['shoulder_pan', 'shoulder_lift', 'elbow_flex', 'wrist_flex', 'wrist_roll', 'gripper'],
    cameras: [
      { key: 'observation.images.cam_front', width: 360, height: 270, fps: 30 },
      { key: 'observation.images.cam_wrist', width: 360, height: 270, fps: 30 },
    ],
    mode: 'physics_sim',
    available: true,
    unavailable_reason: '',
    env_options: ['franka_panda', 'so_arm100', 'aloha_bimanual'],
    active_env: 'so_arm100',
  },
  aloha_bimanual: {
    adapter_id: 'mujoco_arm',
    label: 'MuJoCo 3D Robot Arms',
    robot_type: 'aloha_bimanual',
    fps: 15,
    state_dim: 14,
    action_dim: 14,
    joint_names: [
      'left_waist',
      'left_shoulder',
      'left_elbow',
      'left_forearm_roll',
      'left_wrist_angle',
      'left_wrist_rotate',
      'left_gripper',
      'right_waist',
      'right_shoulder',
      'right_elbow',
      'right_forearm_roll',
      'right_wrist_angle',
      'right_wrist_rotate',
      'right_gripper',
    ],
    cameras: [
      { key: 'observation.images.cam_high', width: 288, height: 216, fps: 15 },
      { key: 'observation.images.cam_left_wrist', width: 288, height: 216, fps: 15 },
      { key: 'observation.images.cam_right_wrist', width: 288, height: 216, fps: 15 },
    ],
    mode: 'physics_sim',
    available: true,
    unavailable_reason: '',
    env_options: ['franka_panda', 'so_arm100', 'aloha_bimanual'],
    active_env: 'aloha_bimanual',
  },
};

export const SYNTH_ADAPTER: AdapterInfo = {
  adapter_id: 'synthetic',
  label: 'Synthetic Bimanual Rig (12-DOF)',
  robot_type: 'bimanual_synth_12dof',
  fps: 30,
  state_dim: 12,
  action_dim: 12,
  joint_names: [
    'left_shoulder_pan',
    'left_shoulder_lift',
    'left_elbow_flex',
    'left_wrist_flex',
    'left_wrist_roll',
    'left_gripper',
    'right_shoulder_pan',
    'right_shoulder_lift',
    'right_elbow_flex',
    'right_wrist_flex',
    'right_wrist_roll',
    'right_gripper',
  ],
  cameras: [
    { key: 'observation.images.cam_top', width: 320, height: 240, fps: 30 },
    { key: 'observation.images.cam_wrist', width: 320, height: 240, fps: 30 },
  ],
  mode: 'synthetic',
  available: true,
  unavailable_reason: '',
};

export const STATIC_ADAPTERS: AdapterInfo[] = [
  STATIC_ROBOT_PROFILES.franka_panda,
  SYNTH_ADAPTER,
  {
    adapter_id: 'webcam',
    label: 'Local Webcam ([camera] extra)',
    robot_type: 'webcam_proxy_6dof',
    fps: 30,
    state_dim: 6,
    action_dim: 6,
    joint_names: ['j1', 'j2', 'j3', 'j4', 'j5', 'gripper'],
    cameras: [{ key: 'observation.images.cam_webcam', width: 320, height: 240, fps: 30 }],
    mode: 'hardware_camera',
    available: false,
    unavailable_reason: 'Run locally with pip install "robocollect-station[web,camera]"',
  },
];

export function renderStaticCameraSvg(
  camKey: string,
  tick: number,
  dropped: boolean,
  scene3d: Scene3DState,
): string {
  const isWrist = camKey.includes('wrist');
  const ee = scene3d.ee_pos ?? [0.46, 0, 0.3];
  const cube = scene3d.cube_pos ?? [0.46, -0.14, 0.025];
  const tray = scene3d.tray_pos ?? [0.46, 0.16, 0.005];
  const grip = scene3d.gripper ?? 0.8;
  const phase = (scene3d.phase || 'ready').toUpperCase();
  const shortCam = camKey.replace('observation.images.', '');

  const banner = dropped
    ? '<rect x="0" y="92" width="320" height="52" fill="#e11d48" fill-opacity="0.92"/><text x="160" y="122" fill="#fff" font-size="13" font-family="monospace" font-weight="700" text-anchor="middle">CAMERA DROPPED · C1 FAULT</text>'
    : '';

  if (isWrist) {
    const dx = Math.max(-75, Math.min(75, Math.round((cube[1] - ee[1]) * 360)));
    const dy = Math.max(-60, Math.min(60, Math.round((cube[0] - ee[0]) * 360)));
    const scale = Math.max(22, Math.min(62, Math.round(62 - Math.max(0, ee[2] - 0.06) * 140)));
    const jawGap = Math.round(16 + grip * 48);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240">
      <rect width="320" height="240" fill="#090c10"/>
      <path d="M0 60H320M0 120H320M0 180H320M80 0V240M160 0V240M240 0V240" stroke="#18202c" stroke-width="1"/>
      <rect x="${160 + dx - scale / 2}" y="${120 + dy - scale / 2}" width="${scale}" height="${scale}" rx="4" fill="#f43f5e" stroke="#fda4af" stroke-width="1.5"/>
      <rect x="${160 - jawGap - 28}" y="168" width="28" height="72" rx="3" fill="#232a36" stroke="#38bdf8" stroke-width="1"/>
      <rect x="${160 + jawGap}" y="168" width="28" height="72" rx="3" fill="#232a36" stroke="#38bdf8" stroke-width="1"/>
      <circle cx="160" cy="120" r="14" fill="none" stroke="#38bdf8" stroke-width="1" stroke-dasharray="3 3" opacity="0.7"/>
      <text x="10" y="20" fill="#98a2b3" font-size="10" font-family="monospace">${shortCam} · EYE-IN-HAND · ${phase} · #${tick}</text>
      ${banner}
    </svg>`;
    return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
  }

  const mapX = (y: number) => Math.max(36, Math.min(284, Math.round(160 + y * 420)));
  const mapY = (z: number) => Math.max(36, Math.min(204, Math.round(196 - z * 280)));
  const eeX = mapX(ee[1]);
  const eeY = mapY(ee[2]);
  const cX = mapX(cube[1]);
  const cY = mapY(cube[2]);
  const tX = mapX(tray[1]);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240">
    <rect width="320" height="240" fill="#0b0e14"/>
    <path d="M0 196H320M0 140H320M0 84H320M80 0V240M160 0V240M240 0V240" stroke="#19212d" stroke-width="1"/>
    <rect x="${tX - 24}" y="191" width="48" height="8" rx="2" fill="#10b981" opacity="0.85"/>
    <rect x="${cX - 11}" y="${cY - 11}" width="22" height="22" rx="3" fill="#f43f5e" stroke="#fda4af" stroke-width="1.2"/>
    <polyline points="160,196 160,126 ${Math.round((160 + eeX) / 2)},${Math.max(40, Math.round((126 + eeY) / 2) - 24)} ${eeX},${eeY}" fill="none" stroke="#e6eaf0" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="${eeX}" cy="${eeY}" r="6" fill="#38bdf8"/>
    <text x="10" y="20" fill="#98a2b3" font-size="10" font-family="monospace">${shortCam} · ${scene3d.robot_profile || 'arm'} · ${phase} · #${tick}</text>
    ${banner}
  </svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}
