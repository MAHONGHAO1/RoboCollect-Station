export type TrafficLight = 'green' | 'yellow' | 'red';
export type UiMode = 'station' | 'watch' | 'demo';

export interface CheckFinding {
  rule_id: string;
  category: string;
  severity: 'ok' | 'warn' | 'fail';
  summary_zh: string;
  summary_en: string;
  metrics: Record<string, unknown>;
}

export interface EpisodeQCReport {
  episode_index: number;
  task: string;
  light: TrafficLight;
  score: number;
  elapsed_ms: number;
  headline_zh: string;
  headline_en: string;
  findings: CheckFinding[];
  coverage_delta: number;
  conflict_with: number[];
  evaluated_at_iso: string;
  source_path: string;
  forced_override: boolean;
  override_reason: string;
}

export interface CoverageSnapshot {
  task: string;
  mode: 'explicit_xy' | 'builtin_fk' | 'desk_calibrated' | 'polar_sector';
  grid: number[][];
  coverage_pct: number;
  active_cells: number;
  total_cells: number;
  cold_cell: [number, number];
  cold_zone_zh: string;
  cold_zone_en: string;
  episode_count: number;
  conflict_episodes: number[];
}

export interface DeskBoundsInput {
  front_left: [number, number];
  front_right: [number, number];
  back_left: [number, number];
  back_right: [number, number];
}

export interface WatchSnapshot {
  app_version: string;
  ui_mode: 'watch';
  watch_dir: string;
  state_dir: string;
  detected_format: string;
  watcher_status: string;
  read_only: boolean;
  counts: { green: number; yellow: number; red: number };
  latest_report: EpisodeQCReport | null;
  coverage: CoverageSnapshot;
  desk_bounds: DeskBoundsInput | null;
  preview_frames: Record<string, string>;
  ledger: EpisodeQCReport[];
}

export interface HealthResponse {
  status: string;
  version: string;
  ui_mode?: UiMode;
  state: string;
  scope: string;
  frontend_version_match?: boolean;
}
