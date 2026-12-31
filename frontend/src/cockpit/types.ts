export type SessionState =
  | 'IDLE'
  | 'PREFLIGHT'
  | 'ARMED'
  | 'RECORDING'
  | 'DEGRADED'
  | 'FINALIZING'
  | 'REVIEW_PENDING'
  | 'QUARANTINED'
  | 'RECOVERING';

export interface CameraSpec {
  key: string;
  width: number;
  height: number;
  fps: number;
}

export interface AdapterInfo {
  adapter_id: string;
  label: string;
  robot_type: string;
  fps: number;
  state_dim: number;
  action_dim: number;
  joint_names: string[];
  cameras: CameraSpec[];
  mode: string;
  available: boolean;
  unavailable_reason: string;
  env_options?: string[];
  active_env?: string;
}

export interface PreflightCheck {
  check_id: string;
  title: string;
  passed: boolean;
  summary: string;
  remediation: string;
  metrics: Record<string, unknown>;
}

export interface PreflightReport {
  passed: boolean;
  checked_at_iso: string;
  config_fingerprint: string;
  checks: PreflightCheck[];
  failed_ids: string[];
}

export interface ChaosConfig {
  c1_camera_drop_s: number;
  c2_slow_disk_ms: number;
  c3_kill_writer_after_frames: number;
  c4_preflight_disk_low: boolean;
  c4_preflight_encoder_fail: boolean;
  c5_timestamp_spike: boolean;
}

export interface TelemetryPoint {
  ts_s: number;
  actual_fps: number;
  target_fps: number;
  step_latency_ms: number;
  parent_rss_mb: number;
  parent_cpu_pct: number;
  writer_rss_mb: number;
  writer_cpu_pct: number;
  writer_pid: number;
  queue_depth: number;
  max_queue_depth: number;
  queue_capacity: number;
  frames_captured: number;
  frames_written: number;
  frames_dropped: number;
  sync_skew_ms?: number;
}

export interface SyncStatus {
  mode: string;
  clock_source?: string;
  latest_skew_ms: number;
  max_skew_ms: number;
  ideal_threshold_ms: number;
  degraded_threshold_ms: number;
  stale_threshold_ms?: number;
  status: string;
  degraded_frames?: number;
  stale_frames?: number;
}

export interface CameraCalibrationInfo {
  mount_type: string;
  parent_frame: string;
  width: number;
  height: number;
  intrinsics_k: number[][];
  distortion_model: string;
  dist_coeffs: number[];
  extrinsics_4x4: number[][];
  reprojection_error_px: number;
  fovy_deg?: number;
}

export interface StationCalibrationInfo {
  schema_version?: number;
  source: string;
  robot_type: string;
  calibrated_at_iso?: string;
  cameras: Record<string, CameraCalibrationInfo>;
  board_spec?: Record<string, unknown>;
}

export interface VirtualCharucoResult {
  passed: boolean;
  robot_id: string;
  eye_to_hand: {
    translation_error_mm: number;
    rotation_error_deg: number;
    reprojection_error_px: number;
    corners_detected: number;
  };
  eye_in_hand_ax_xb: {
    poses_used: number;
    translation_error_mm: number;
    rotation_error_deg: number;
    mean_reprojection_error_px: number;
  };
}

export interface LiveCharucoDetectResult {
  cameras: Record<string, { detected: boolean; num_corners: number; num_markers: number }>;
}

export interface Arm3DSnapshot {
  ee_pos: [number, number, number];
  target_pos: [number, number, number];
  gripper: number;
}

export interface Scene3DState {
  robot_profile?: string;
  asset_source?: string;
  control_mode?: 'expert' | 'teleop' | string;
  phase?: string;
  ee_pos?: [number, number, number];
  target_pos?: [number, number, number];
  gripper?: number;
  arms?: Record<string, Arm3DSnapshot>;
  cube_pos?: [number, number, number];
  tray_pos?: [number, number, number];
  held_by_arm?: string;
  workspace_min?: [number, number, number];
  workspace_max?: [number, number, number];
}

export interface TeleopCommand {
  dx?: number;
  dy?: number;
  dz?: number;
  target_x?: number;
  target_y?: number;
  target_z?: number;
  gripper?: number;
  mode?: 'expert' | 'teleop';
  arm?: 'left' | 'right';
  reset?: boolean;
}

export interface EpisodeRow {
  episode_index: number;
  length: number;
  tasks: string[];
  size_kb: number;
  cameras: number;
  fps: number;
  chaos_c5?: boolean;
}

export interface QuarantinedRun {
  run_id: string;
  quarantined_at_iso: string;
  reason: string;
  files_preserved?: string[];
}

export interface IncidentEntry {
  ts_iso: string;
  kind: string;
  message: string;
}

export interface SessionSnapshot {
  app_version: string;
  state: SessionState;
  output_dir: string;
  task_prompt: string;
  sink_id?: string;
  available_sinks?: Array<{ sink_id: string; label: string }>;
  active_run_id: string | null;
  active_episode_index: number | null;
  adapter: AdapterInfo;
  available_adapters: AdapterInfo[];
  preflight: PreflightReport | null;
  chaos: ChaosConfig;
  telemetry: TelemetryPoint;
  telemetry_history: TelemetryPoint[];
  camera_status: Record<string, string>;
  joint_preview: number[];
  scene_3d?: Scene3DState;
  sync_status?: SyncStatus;
  calibration?: StationCalibrationInfo | null;
  strict_calib_sync?: boolean;
  episodes: EpisodeRow[];
  quarantined_runs: QuarantinedRun[];
  incidents: IncidentEntry[];
  qc_gate_enabled?: boolean;
  latest_qc_report?: import('../station/types').EpisodeQCReport | null;
  pending_review?: import('../station/types').EpisodeQCReport | null;
  coverage?: import('../station/types').CoverageSnapshot | null;
  desk_bounds?: import('../station/types').DeskBoundsInput | null;
  qc_ledger?: import('../station/types').EpisodeQCReport[];
}

export interface TelemetryWsPacket {
  type: 'telemetry';
  state: SessionState;
  telemetry: TelemetryPoint;
  camera_status: Record<string, string>;
  joint_preview: number[];
  scene_3d?: Scene3DState;
  episodes_count: number;
  quarantined_count: number;
  chaos: ChaosConfig;
  frames?: Record<string, string>;
}

export interface RoboDataHandoffResult {
  robodata_installed: boolean;
  checked: boolean;
  passed?: boolean;
  returncode?: number;
  episodes_checked?: number;
  issues_count?: number;
  issues_preview?: Array<{
    episode_index?: number;
    rule?: string;
    message?: string;
  }>;
  open_command: string;
  check_command: string;
  install_hint?: string;
}
