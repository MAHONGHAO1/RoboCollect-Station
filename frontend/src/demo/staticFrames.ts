import type { AdapterInfo } from '../cockpit/types';

export const SYNTH_ADAPTER: AdapterInfo = {
  adapter_id: 'synthetic',
  label: 'Synthetic Bimanual Rig (Browser Demo)',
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
  {
    adapter_id: 'gymnasium_sim',
    label: 'Gymnasium MuJoCo Reacher-v5 ([sim] extra)',
    robot_type: 'mujoco_reacher_v5',
    fps: 30,
    state_dim: 10,
    action_dim: 2,
    joint_names: Array.from({ length: 10 }, (_, i) => `sim_obs_${i}`),
    cameras: [{ key: 'observation.images.cam_sim', width: 320, height: 240, fps: 30 }],
    mode: 'physics_sim',
    available: false,
    unavailable_reason: 'Run locally with pip install "robocollect-station[web,sim]"',
    env_options: ['Reacher-v5', 'Pusher-v5'],
    active_env: 'Reacher-v5',
  },
];

export function renderStaticSvgFrame(camKey: string, tick: number, dropped: boolean): string {
  const isTop = camKey.endsWith('cam_top');
  const cx1 = Math.round(95 + 40 * Math.sin(tick * 0.12));
  const cy1 = Math.round(120 + 35 * Math.cos(tick * 0.09));
  const cx2 = Math.round(225 + 35 * Math.cos(tick * 0.11));
  const cy2 = Math.round(120 + 35 * Math.sin(tick * 0.13));
  const banner = dropped
    ? '<rect x="0" y="95" width="320" height="48" fill="#be123c" fill-opacity="0.88"/><text x="160" y="124" fill="#fff" font-size="14" font-family="monospace" text-anchor="middle">CAMERA SIGNAL DROPPED (C1)</text>'
    : '';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240">
    <rect width="320" height="240" fill="#101622"/>
    <path d="M0 60H320M0 120H320M0 180H320M80 0V240M160 0V240M240 0V240" stroke="#1e293b" stroke-width="1"/>
    <rect width="320" height="6" fill="${isTop ? '#4338ca' : '#15803d'}"/>
    <circle cx="${cx1}" cy="${cy1}" r="16" fill="${isTop ? '#818cf8' : '#38bdf8'}"/>
    <circle cx="${cx2}" cy="${cy2}" r="16" fill="${isTop ? '#34d399' : '#f472b6'}"/>
    <rect x="8" y="218" width="${Math.max(12, (tick * 7) % 304)}" height="8" rx="3" fill="${isTop ? '#6366f1' : '#10b981'}"/>
    <text x="10" y="24" fill="#94a3b8" font-size="11" font-family="monospace">${camKey} · frame #${tick}</text>
    ${banner}
  </svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}
