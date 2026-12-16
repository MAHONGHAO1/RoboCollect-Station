import type {
  AdapterInfo,
  ChaosConfig,
  EpisodeRow,
  IncidentEntry,
  LiveCharucoDetectResult,
  PreflightReport,
  QuarantinedRun,
  RoboDataHandoffResult,
  SessionSnapshot,
  SessionState,
  TeleopCommand,
  TelemetryPoint,
  TelemetryWsPacket,
  VirtualCharucoResult,
} from '../cockpit/types';
import {
  applyBrowserTeleop,
  type BrowserArmState,
  createBrowserArmState,
  stepBrowserScene3d,
} from './browserKinematics';
import {
  buildStaticCalibration,
  buildStaticDetectResult,
  buildStaticSyncStatus,
  buildStaticVerifyResult,
} from './staticCalibration';
import {
  buildStaticHandoff,
  renderStaticCameraSvg,
  STATIC_ADAPTERS,
  STATIC_ROBOT_PROFILES,
  SYNTH_ADAPTER,
} from './staticFrames';

export class StaticEdgeSimulator {
  private state: SessionState = 'IDLE';
  private adapterId = 'mujoco_arm';
  private arm: BrowserArmState = createBrowserArmState('franka_panda');
  private taskPrompt = 'pick_cube_to_tray_franka_panda';
  private preflight: PreflightReport | null = null;
  private chaos: ChaosConfig = {
    c1_camera_drop_s: 0, c2_slow_disk_ms: 0, c3_kill_writer_after_frames: 0,
    c4_preflight_disk_low: false, c4_preflight_encoder_fail: false, c5_timestamp_spike: false,
  };
  private episodes: EpisodeRow[] = [];
  private quarantined: QuarantinedRun[] = [];
  private incidents: IncidentEntry[] = [];
  private history: TelemetryPoint[] = [];
  private tick = 0; private captured = 0; private written = 0; private dropped = 0;
  private qDepth = 0; private maxQ = 0; private c1UntilTick = 0;
  private strictCalibSync = false;
  private timer: number | null = null;
  private listeners = new Set<(pkt: TelemetryWsPacket) => void>();

  constructor() {
    this.timer = window.setInterval(() => this.onTick(), 100);
  }

  private currentAdapter(): AdapterInfo {
    if (this.adapterId === 'synthetic') return SYNTH_ADAPTER;
    return STATIC_ROBOT_PROFILES[this.arm.activeEnv] || STATIC_ROBOT_PROFILES.franka_panda;
  }

  private logIncident(kind: string, message: string): void {
    this.incidents = [...this.incidents.slice(-39), { ts_iso: new Date().toISOString(), kind, message }];
  }

  private currentTelemetry(): TelemetryPoint {
    const rec = this.state === 'RECORDING' || this.state === 'DEGRADED';
    const tgtFps = this.currentAdapter().fps;
    return {
      ts_s: Number((this.tick * 0.1).toFixed(2)),
      actual_fps: rec ? (this.qDepth > 32 ? Number((tgtFps * 0.88).toFixed(1)) : tgtFps) : 0,
      target_fps: tgtFps,
      step_latency_ms: rec ? Number((4.2 + (this.chaos.c2_slow_disk_ms > 0 ? 5.1 : 0.6)).toFixed(2)) : 0,
      parent_rss_mb: 66.2,
      parent_cpu_pct: rec ? 3.4 : 0.6,
      writer_rss_mb: rec ? Number((85.8 + Math.min(18, this.qDepth * 0.25)).toFixed(1)) : 0,
      writer_cpu_pct: rec ? 7.4 : 0,
      writer_pid: rec ? 41028 : 0,
      queue_depth: this.qDepth,
      max_queue_depth: this.maxQ,
      queue_capacity: 64,
      frames_captured: this.captured,
      frames_written: this.written,
      frames_dropped: this.dropped,
      sync_skew_ms: 0.0,
    };
  }

  private onTick(): void {
    this.tick += 1;
    const camDropped = this.c1UntilTick > this.tick;
    if (this.state === 'RECORDING' || this.state === 'DEGRADED') {
      this.captured += 3;
      if (this.chaos.c2_slow_disk_ms > 0) {
        this.qDepth = Math.min(64, this.qDepth + 4);
        this.written += 1;
        if (this.qDepth >= 64) this.dropped += 2;
      } else {
        this.qDepth = Math.max(0, this.qDepth - 6);
        this.written = Math.min(this.captured - this.dropped, this.written + 4);
      }
      this.maxQ = Math.max(this.maxQ, this.qDepth);
      this.state = camDropped || this.qDepth >= 32 ? 'DEGRADED' : 'RECORDING';
      this.history = [...this.history.slice(-119), this.currentTelemetry()];
    }

    const adp = this.currentAdapter();
    const scene3d = stepBrowserScene3d(this.arm, this.tick, this.adapterId);
    const joints = Array.from({ length: adp.state_dim }, (_, i) =>
      Number((0.45 * Math.sin(this.tick * 0.1 + i * 0.55) + (this.arm.eePos[i % 3] || 0)).toFixed(3)),
    );
    const camStatus: Record<string, string> = {};
    const frames: Record<string, string> = {};
    adp.cameras.forEach((cam, idx) => {
      const isBad = camDropped && idx === adp.cameras.length - 1;
      camStatus[cam.key] = isBad ? 'disconnected' : 'ok';
      frames[cam.key] = renderStaticCameraSvg(cam.key, this.tick, isBad, scene3d);
    });

    const pkt: TelemetryWsPacket = {
      type: 'telemetry',
      state: this.state,
      telemetry: this.currentTelemetry(),
      camera_status: camStatus,
      joint_preview: joints,
      scene_3d: scene3d,
      episodes_count: this.episodes.length,
      quarantined_count: this.quarantined.length,
      chaos: { ...this.chaos },
      frames,
    };
    this.listeners.forEach((fn) => fn(pkt));
  }

  subscribe(fn: (pkt: TelemetryWsPacket) => void): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  sendControl(cmd: TeleopCommand): void {
    applyBrowserTeleop(this.arm, cmd);
  }

  snapshot(): SessionSnapshot {
    const adp = this.currentAdapter();
    const scene3d = stepBrowserScene3d(this.arm, this.tick, this.adapterId);
    const camStatus: Record<string, string> = {};
    adp.cameras.forEach((cam, idx) => {
      camStatus[cam.key] = this.c1UntilTick > this.tick && idx === adp.cameras.length - 1 ? 'disconnected' : 'ok';
    });
    return {
      app_version: '0.4.1-pages',
      state: this.state,
      output_dir: '~/robocollect_session (Browser 3D Sandbox)',
      task_prompt: this.taskPrompt,
      sink_id: 'lerobot_v21',
      available_sinks: [{ sink_id: 'lerobot_v21', label: 'LeRobot v2.1 (Atomic Episode Layout)' }],
      active_run_id: this.state === 'RECORDING' || this.state === 'DEGRADED' ? 'run_pages_live' : null,
      active_episode_index: this.state === 'RECORDING' ? this.episodes.length : null,
      adapter: adp,
      available_adapters: STATIC_ADAPTERS,
      preflight: this.preflight,
      chaos: { ...this.chaos },
      telemetry: this.currentTelemetry(),
      telemetry_history: this.history,
      camera_status: camStatus,
      joint_preview: Array.from({ length: adp.state_dim }, (_, i) => Number((0.4 * Math.sin(i + this.tick * 0.1)).toFixed(3))),
      scene_3d: scene3d,
      sync_status: buildStaticSyncStatus(this.adapterId),
      calibration: buildStaticCalibration(adp.robot_type),
      strict_calib_sync: this.strictCalibSync,
      episodes: this.episodes,
      quarantined_runs: this.quarantined,
      incidents: this.incidents,
    };
  }

  runPreflight(): { preflight: PreflightReport; state: SessionState } {
    const adp = this.currentAdapter();
    const dl = this.chaos.c4_preflight_disk_low;
    const ef = this.chaos.c4_preflight_encoder_fail;
    const checks = [
      { check_id: 'adapter_connected', title: 'Adapter Connectivity', passed: true, summary: `${adp.robot_type} ready (${adp.cameras.length} cams)`, remediation: '', metrics: {} },
      { check_id: 'clock_monotonic', title: 'Monotonic Clock Health', passed: true, summary: 'Monotonic delta=1.92 ms', remediation: '', metrics: {} },
      { check_id: 'output_dir_writable', title: 'Output Directory Writable', passed: true, summary: 'Writable directory verified', remediation: '', metrics: {} },
      { check_id: 'disk_headroom', title: 'Disk Space Headroom', passed: !dl, summary: dl ? 'Insufficient free disk: 12 MB < 256 MB (C4)' : '245,120 MB free', remediation: dl ? 'Disable C4.' : '', metrics: {} },
      { check_id: 'video_encoder_ready', title: 'PyAV H.264 Video Encoder', passed: !ef, summary: ef ? 'Injected C4 encoder fault' : 'Codec libx264 yuv420p ok', remediation: ef ? 'Disable C4.' : '', metrics: {} },
      { check_id: 'frame_rate_budget', title: 'Capture Frame-Rate Budget', passed: true, summary: `Sample 11.4 ms <= 85% (${adp.fps} Hz)`, remediation: '', metrics: {} },
      { check_id: 'time_sync_health', title: 'Multi-Stream Time Sync Health', passed: true, summary: 'Sync ready (mode=mujoco_step_lock, skew=0.00ms)', remediation: '', metrics: {} },
      { check_id: 'spatial_calibration_ready', title: 'Spatial Calibration Ready', passed: true, summary: `Calibration valid (${adp.cameras.length} cams, mujoco_ground_truth)`, remediation: '', metrics: {} },
    ];
    const failed_ids = checks.filter((c) => !c.passed).map((c) => c.check_id);
    this.preflight = { passed: failed_ids.length === 0, checked_at_iso: new Date().toISOString(), config_fingerprint: `pages-${adp.robot_type}`, checks, failed_ids };
    this.state = this.preflight.passed ? 'ARMED' : 'IDLE';
    if (!this.preflight.passed) this.logIncident('preflight_blocked', `Preflight blocked: ${failed_ids.join(', ')}`);
    return { preflight: this.preflight, state: this.state };
  }

  configure(patch: { adapter_id?: string; env_id?: string; task_prompt?: string; strict_calib_sync?: boolean }): SessionSnapshot {
    if (patch.adapter_id) { this.adapterId = patch.adapter_id; this.preflight = null; if (this.state === 'ARMED') this.state = 'IDLE'; }
    if (patch.env_id && STATIC_ROBOT_PROFILES[patch.env_id]) {
      this.arm = createBrowserArmState(patch.env_id);
      this.taskPrompt = `pick_and_place_${patch.env_id}`;
      this.preflight = null;
      if (this.state === 'ARMED') this.state = 'IDLE';
    }
    if (patch.task_prompt) this.taskPrompt = patch.task_prompt;
    if (patch.strict_calib_sync !== undefined) { this.strictCalibSync = patch.strict_calib_sync; this.preflight = null; if (this.state === 'ARMED') this.state = 'IDLE'; }
    return this.snapshot();
  }

  startRecording(taskPrompt?: string): void {
    if (this.state !== 'ARMED') throw new Error('Run preflight first to arm the session.');
    if (taskPrompt) this.taskPrompt = taskPrompt;
    this.captured = this.written = this.dropped = this.qDepth = this.maxQ = 0;
    this.history = [];
    this.state = 'RECORDING';
    if (this.chaos.c1_camera_drop_s > 0) {
      this.c1UntilTick = this.tick + 15;
      this.logIncident('chaos_c1', 'Injected camera dropout (1.5s) on wrist camera');
    }
  }

  stopRecording(): void {
    if (this.state !== 'RECORDING' && this.state !== 'DEGRADED') throw new Error('Not recording');
    const adp = this.currentAdapter();
    const len = Math.max(30, this.written);
    const ep: EpisodeRow = {
      episode_index: this.episodes.length,
      length: len,
      tasks: [this.taskPrompt],
      size_kb: Number((len * 2.4).toFixed(1)),
      cameras: adp.cameras.length,
      fps: adp.fps,
      chaos_c5: this.chaos.c5_timestamp_spike,
    };
    this.episodes = [...this.episodes, ep];
    this.state = 'ARMED';
    this.qDepth = 0;
    if (this.chaos.c5_timestamp_spike) {
      this.logIncident('chaos_c5', `Recorded bad episode #${ep.episode_index} for RoboData QC demo`);
    }
  }

  killWriterNow(): void {
    if (this.state !== 'RECORDING' && this.state !== 'DEGRADED') throw new Error('No active writer');
    this.state = 'QUARANTINED';
    this.logIncident('chaos_c3', 'Injected SIGKILL on writer pid=41028; staging quarantined');
  }

  recover(): void {
    this.quarantined = [
      ...this.quarantined,
      {
        run_id: `run_crashed_${this.quarantined.length + 1}`,
        quarantined_at_iso: new Date().toISOString(),
        reason: 'explicit_recovery',
        files_preserved: ['wal.json', 'observation.images.cam_front.mp4 (incomplete)'],
      },
    ];
    this.state = 'IDLE';
    this.preflight = null;
    this.logIncident('recovery', 'Quarantined incomplete staging run; committed episodes intact');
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
      this.c1UntilTick = this.tick + 15;
      this.logIncident('chaos_c1', 'Injected live camera dropout on wrist camera');
    }
    return { ...this.chaos };
  }

  handoffRoboData(): RoboDataHandoffResult { return buildStaticHandoff(this.episodes); }
  verifySimCharuco(): VirtualCharucoResult { return buildStaticVerifyResult(this.currentAdapter().robot_type); }
  detectLiveCharuco(): LiveCharucoDetectResult { return buildStaticDetectResult(this.currentAdapter().cameras.map((c) => c.key)); }
  dispose(): void { if (this.timer !== null) { window.clearInterval(this.timer); this.timer = null; } }
}
