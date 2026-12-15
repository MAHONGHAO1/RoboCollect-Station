/**
 * Pure browser-side deterministic simulator used when built with `--mode pages`
 * for zero-backend interactive GitHub Pages showcase.
 */
import type {
  AdapterInfo,
  ChaosConfig,
  EpisodeRow,
  IncidentEntry,
  PreflightReport,
  QuarantinedRun,
  RoboDataHandoffResult,
  SessionSnapshot,
  SessionState,
  TelemetryPoint,
  TelemetryWsPacket,
} from '../cockpit/types';

const SYNTH_ADAPTER: AdapterInfo = {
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

const ALL_ADAPTERS: AdapterInfo[] = [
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
  },
];

function renderStaticSvgFrame(camKey: string, tick: number, dropped: boolean): string {
  const isTop = camKey.endsWith('cam_top');
  const cx1 = Math.round(95 + 40 * Math.sin(tick * 0.12));
  const cy1 = Math.round(120 + 35 * Math.cos(tick * 0.09));
  const cx2 = Math.round(225 + 35 * Math.cos(tick * 0.11));
  const cy2 = Math.round(120 + 35 * Math.sin(tick * 0.13));
  const statusBanner = dropped
    ? '<rect x="0" y="95" width="320" height="48" fill="#be123c" fill-opacity="0.88"/><text x="160" y="124" fill="#fff" font-size="14" font-family="monospace" text-anchor="middle">CAMERA SIGNAL DROPPED (C1)</text>'
    : '';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240" viewBox="0 0 320 240">
    <rect width="320" height="240" fill="#101622"/>
    <path d="M0 60H320M0 120H320M0 180H320M80 0V240M160 0V240M240 0V240" stroke="#1e293b" stroke-width="1"/>
    <rect width="320" height="6" fill="${isTop ? '#4338ca' : '#15803d'}"/>
    <circle cx="${cx1}" cy="${cy1}" r="16" fill="${isTop ? '#818cf8' : '#38bdf8'}"/>
    <circle cx="${cx2}" cy="${cy2}" r="16" fill="${isTop ? '#34d399' : '#f472b6'}"/>
    <rect x="8" y="218" width="${Math.max(12, ((tick * 7) % 304))}" height="8" rx="3" fill="${isTop ? '#6366f1' : '#10b981'}"/>
    <text x="10" y="24" fill="#94a3b8" font-size="11" font-family="monospace">${camKey} · frame #${tick}</text>
    ${statusBanner}
  </svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

export class StaticEdgeSimulator {
  private state: SessionState = 'IDLE';
  private taskPrompt = 'pick_and_place_demo';
  private preflight: PreflightReport | null = null;
  private chaos: ChaosConfig = {
    c1_camera_drop_s: 0,
    c2_slow_disk_ms: 0,
    c3_kill_writer_after_frames: 0,
    c4_preflight_disk_low: false,
    c4_preflight_encoder_fail: false,
    c5_timestamp_spike: false,
  };
  private episodes: EpisodeRow[] = [];
  private quarantined: QuarantinedRun[] = [];
  private incidents: IncidentEntry[] = [];
  private history: TelemetryPoint[] = [];
  private tick = 0;
  private captured = 0;
  private written = 0;
  private dropped = 0;
  private qDepth = 0;
  private maxQ = 0;
  private c1UntilTick = 0;
  private timer: number | null = null;
  private listeners = new Set<(pkt: TelemetryWsPacket) => void>();

  constructor() {
    this.timer = window.setInterval(() => this.onTick(), 160);
  }

  private logIncident(kind: string, message: string): void {
    this.incidents = [
      ...this.incidents.slice(-39),
      { ts_iso: new Date().toISOString(), kind, message },
    ];
  }

  private currentTelemetry(): TelemetryPoint {
    const recording = this.state === 'RECORDING' || this.state === 'DEGRADED';
    return {
      ts_s: Number((this.tick * 0.16).toFixed(2)),
      actual_fps: recording ? (this.qDepth > 32 ? 26.4 : 30.0) : 0,
      target_fps: 30,
      step_latency_ms: recording ? Number((1.8 + (this.chaos.c2_slow_disk_ms > 0 ? 4.2 : 0.4)).toFixed(2)) : 0,
      parent_rss_mb: 74.2,
      parent_cpu_pct: recording ? 3.2 : 0.4,
      writer_rss_mb: recording ? Number((118.4 + Math.min(22, this.qDepth * 0.35)).toFixed(1)) : 0,
      writer_cpu_pct: recording ? 8.5 : 0,
      writer_pid: recording ? 41028 : 0,
      queue_depth: this.qDepth,
      max_queue_depth: this.maxQ,
      queue_capacity: 64,
      frames_captured: this.captured,
      frames_written: this.written,
      frames_dropped: this.dropped,
    };
  }

  private onTick(): void {
    this.tick += 1;
    const camDropped = this.c1UntilTick > this.tick;
    if (this.state === 'RECORDING' || this.state === 'DEGRADED') {
      this.captured += 5;
      if (this.chaos.c2_slow_disk_ms > 0) {
        this.qDepth = Math.min(64, this.qDepth + 4);
        this.written += 2;
        if (this.qDepth >= 64) {
          this.dropped += 2;
        }
      } else {
        this.qDepth = Math.max(0, this.qDepth - 6);
        this.written = Math.min(this.captured - this.dropped, this.written + 6);
      }
      this.maxQ = Math.max(this.maxQ, this.qDepth);
      if (camDropped || this.qDepth >= 32) {
        this.state = 'DEGRADED';
      } else {
        this.state = 'RECORDING';
      }
      const pt = this.currentTelemetry();
      this.history = [...this.history.slice(-119), pt];
    }

    const joints = Array.from({ length: 12 }, (_, i) =>
      Number((0.5 * Math.sin(this.tick * 0.14 + i * 0.5)).toFixed(3)),
    );
    const pkt: TelemetryWsPacket = {
      type: 'telemetry',
      state: this.state,
      telemetry: this.currentTelemetry(),
      camera_status: {
        'observation.images.cam_top': 'ok',
        'observation.images.cam_wrist': camDropped ? 'disconnected' : 'ok',
      },
      joint_preview: joints,
      episodes_count: this.episodes.length,
      quarantined_count: this.quarantined.length,
      chaos: { ...this.chaos },
      frames: {
        'observation.images.cam_top': renderStaticSvgFrame('observation.images.cam_top', this.tick, false),
        'observation.images.cam_wrist': renderStaticSvgFrame(
          'observation.images.cam_wrist',
          this.tick,
          camDropped,
        ),
      },
    };
    this.listeners.forEach((fn) => fn(pkt));
  }

  subscribe(fn: (pkt: TelemetryWsPacket) => void): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  snapshot(): SessionSnapshot {
    return {
      app_version: '0.1.0-pages',
      state: this.state,
      output_dir: '~/robocollect_demo_session (Static Browser Simulation)',
      task_prompt: this.taskPrompt,
      active_run_id: this.state === 'RECORDING' || this.state === 'DEGRADED' ? 'run_pages_live' : null,
      active_episode_index: this.state === 'RECORDING' ? this.episodes.length : null,
      adapter: SYNTH_ADAPTER,
      available_adapters: ALL_ADAPTERS,
      preflight: this.preflight,
      chaos: { ...this.chaos },
      telemetry: this.currentTelemetry(),
      telemetry_history: this.history,
      camera_status: {
        'observation.images.cam_top': 'ok',
        'observation.images.cam_wrist': this.c1UntilTick > this.tick ? 'disconnected' : 'ok',
      },
      joint_preview: Array.from({ length: 12 }, (_, i) => Number((0.4 * Math.sin(i + this.tick * 0.1)).toFixed(3))),
      episodes: this.episodes,
      quarantined_runs: this.quarantined,
      incidents: this.incidents,
    };
  }

  runPreflight(): { preflight: PreflightReport; state: SessionState } {
    const checks = [
      { check_id: 'adapter_connected', title: 'Adapter & Sensor Connectivity', passed: true, summary: 'synthetic ready (2 cameras, 12-DOF)', remediation: '', metrics: {} },
      { check_id: 'clock_monotonic', title: 'Monotonic Clock Health', passed: true, summary: 'Monotonic delta=2.04 ms', remediation: '', metrics: {} },
      { check_id: 'output_dir_writable', title: 'Output Directory Writable & Symlink-Free', passed: true, summary: 'Writable directory verified', remediation: '', metrics: {} },
      {
        check_id: 'disk_headroom',
        title: 'Disk Space Headroom',
        passed: !this.chaos.c4_preflight_disk_low,
        summary: this.chaos.c4_preflight_disk_low ? 'Insufficient free disk: 12.0 MB < 256 MB (C4)' : '245,120 MB free (threshold 256 MB)',
        remediation: this.chaos.c4_preflight_disk_low ? 'Disable C4 disk-low injection or free disk space.' : '',
        metrics: {},
      },
      {
        check_id: 'video_encoder_ready',
        title: 'PyAV H.264 Video Encoder',
        passed: !this.chaos.c4_preflight_encoder_fail,
        summary: this.chaos.c4_preflight_encoder_fail ? 'Injected C4 fault: video encoder unavailable' : 'Codec libx264 yuv420p verified (2/2 frames)',
        remediation: this.chaos.c4_preflight_encoder_fail ? 'Disable C4 encoder fault.' : '',
        metrics: {},
      },
      { check_id: 'frame_rate_budget', title: 'Capture Frame-Rate Budget', passed: true, summary: 'Sample 0.35 ms <= 85% of 33.33 ms budget (30 Hz)', remediation: '', metrics: {} },
    ];
    const failed_ids = checks.filter((c) => !c.passed).map((c) => c.check_id);
    this.preflight = {
      passed: failed_ids.length === 0,
      checked_at_iso: new Date().toISOString(),
      config_fingerprint: 'static-pages-fp',
      checks,
      failed_ids,
    };
    this.state = this.preflight.passed ? 'ARMED' : 'IDLE';
    if (!this.preflight.passed) {
      this.logIncident('preflight_blocked', `Preflight blocked: ${failed_ids.join(', ')}`);
    }
    return { preflight: this.preflight, state: this.state };
  }

  configure(patch: { task_prompt?: string }): SessionSnapshot {
    if (patch.task_prompt) {
      this.taskPrompt = patch.task_prompt;
    }
    return this.snapshot();
  }

  startRecording(taskPrompt?: string): void {
    if (this.state !== 'ARMED') {
      throw new Error('Run preflight first to arm the session.');
    }
    if (taskPrompt) this.taskPrompt = taskPrompt;
    this.captured = 0;
    this.written = 0;
    this.dropped = 0;
    this.qDepth = 0;
    this.maxQ = 0;
    this.history = [];
    this.state = 'RECORDING';
    if (this.chaos.c1_camera_drop_s > 0) {
      this.c1UntilTick = this.tick + 12;
      this.logIncident('chaos_c1', 'Injected camera dropout (1.5s) on cam_wrist');
    }
  }

  stopRecording(): void {
    if (this.state !== 'RECORDING' && this.state !== 'DEGRADED') {
      throw new Error('Not recording');
    }
    const ep: EpisodeRow = {
      episode_index: this.episodes.length,
      length: Math.max(30, this.written),
      tasks: [this.taskPrompt],
      size_kb: Number((Math.max(30, this.written) * 2.4).toFixed(1)),
      cameras: 2,
      fps: 30,
      chaos_c5: this.chaos.c5_timestamp_spike,
    };
    this.episodes = [...this.episodes, ep];
    this.state = 'ARMED';
    this.qDepth = 0;
    if (this.chaos.c5_timestamp_spike) {
      this.logIncident('chaos_c5', `Recorded intentional bad episode #${ep.episode_index} for RoboData QC demo`);
    }
  }

  killWriterNow(): void {
    if (this.state !== 'RECORDING' && this.state !== 'DEGRADED') {
      throw new Error('No active writer subprocess');
    }
    this.state = 'QUARANTINED';
    this.logIncident('chaos_c3', 'Injected SIGKILL on writer subprocess pid=41028; staging quarantined');
  }

  recover(): void {
    this.quarantined = [
      ...this.quarantined,
      {
        run_id: `run_crashed_${this.quarantined.length + 1}`,
        quarantined_at_iso: new Date().toISOString(),
        reason: 'explicit_recovery',
        files_preserved: ['wal.json', 'observation.images.cam_top.mp4 (incomplete)'],
      },
    ];
    this.state = 'IDLE';
    this.preflight = null;
    this.logIncident('recovery', 'Quarantined incomplete staging run; committed episodes 100% intact');
  }

  discardLast(): void {
    if (!this.episodes.length) return;
    const removed = this.episodes[this.episodes.length - 1];
    this.episodes = this.episodes.slice(0, -1);
    this.logIncident('discard', `Atomically discarded episode #${removed.episode_index}`);
  }

  updateChaos(patch: Partial<ChaosConfig>): ChaosConfig {
    this.chaos = { ...this.chaos, ...patch };
    if (patch.c4_preflight_disk_low !== undefined || patch.c4_preflight_encoder_fail !== undefined) {
      this.preflight = null;
      if (this.state === 'ARMED') this.state = 'IDLE';
    }
    if (patch.c1_camera_drop_s && patch.c1_camera_drop_s > 0 && this.state === 'RECORDING') {
      this.c1UntilTick = this.tick + 12;
      this.logIncident('chaos_c1', 'Injected live camera dropout on cam_wrist');
    }
    return { ...this.chaos };
  }

  handoffRoboData(): RoboDataHandoffResult {
    const badEps = this.episodes.filter((e) => e.chaos_c5);
    const issues = badEps.flatMap((e) => [
      { episode_index: e.episode_index, rule: 'timestamp_interval', message: '相邻样本时间间隔超出容差 (+0.45s)' },
      { episode_index: e.episode_index, rule: 'signal_step_spike', message: '单帧关节状态突变超出自适应阈值' },
    ]);
    return {
      robodata_installed: true,
      checked: true,
      passed: issues.length === 0 && this.episodes.length > 0,
      episodes_checked: this.episodes.length,
      issues_count: issues.length,
      issues_preview: issues,
      open_command: 'robodata open ./robocollect_session',
      check_command: 'robodata check --data-root ./robocollect_session --fail-on-incomplete',
    };
  }

  dispose(): void {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
  }
}
