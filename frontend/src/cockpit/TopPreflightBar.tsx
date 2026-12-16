import { CheckCircle2, Crosshair, Gamepad2, Globe, Moon, ShieldAlert, ShieldCheck, Sun } from 'lucide-react';
import { pickText, stateBadgeStyle, type Lang } from './i18n';
import type { AdapterInfo, PreflightReport, SessionState, StationCalibrationInfo, SyncStatus } from './types';

interface TopPreflightBarProps {
  lang: Lang;
  theme: 'light' | 'dark';
  appVersion: string;
  isStaticDemo: boolean;
  state: SessionState;
  adapter: AdapterInfo;
  availableAdapters: AdapterInfo[];
  preflight: PreflightReport | null;
  syncStatus?: SyncStatus;
  calibration?: StationCalibrationInfo | null;
  gamepadConnected: boolean;
  gamepadName: string;
  busy: boolean;
  onToggleTheme: () => void;
  onToggleLang: () => void;
  onSelectAdapter: (adapterId: string) => void;
  onSelectEnv: (envId: string) => void;
  onRunPreflight: () => void;
  onOpenCalibModal: () => void;
}

export function TopPreflightBar({
  lang,
  theme,
  appVersion,
  isStaticDemo,
  state,
  adapter,
  availableAdapters,
  preflight,
  syncStatus,
  calibration,
  gamepadConnected,
  gamepadName,
  busy,
  onToggleTheme,
  onToggleLang,
  onSelectAdapter,
  onSelectEnv,
  onRunPreflight,
  onOpenCalibModal,
}: TopPreflightBarProps) {
  const badge = stateBadgeStyle(state);
  const canSwitch = state === 'IDLE' || state === 'ARMED';
  const pfPassed = preflight?.passed ?? false;
  const totalChecks = preflight?.checks.length || 8;
  const calReady = Boolean(calibration && calibration.source !== 'uncalibrated' && Object.keys(calibration.cameras || {}).length > 0);
  const skewMs = syncStatus?.latest_skew_ms ?? 0;
  const envOptions = adapter.env_options || [];

  return (
    <header
      className="h-11 border-b px-3 flex items-center justify-between gap-2 shrink-0 overflow-x-auto"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div className="flex items-center gap-2.5 shrink-0">
        <span
          className="mono inline-flex h-6 w-6 items-center justify-center rounded text-[11px] font-bold tracking-tight"
          style={{ background: 'var(--accent)', color: 'var(--accent-ink)' }}
        >
          RC
        </span>
        <div className="flex items-center gap-2">
          <h1 className="text-xs font-semibold tracking-tight whitespace-nowrap">RoboCollect Station</h1>
          <span
            className="mono text-[10px] px-1.5 py-0.5 rounded border"
            style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
          >
            v{appVersion}
          </span>
          {isStaticDemo && (
            <span
              className="mono text-[10px] px-1.5 py-0.5 rounded border"
              style={{ background: 'var(--accent-soft)', borderColor: 'var(--accent)', color: 'var(--accent)' }}
            >
              {pickText(lang, '3D 沙盒', '3D SANDBOX')}
            </span>
          )}
        </div>

        <span
          data-testid="session-state-badge"
          className="mono text-[11px] font-semibold px-2 py-0.5 rounded border"
          style={{ background: badge.bg, borderColor: badge.fg, color: badge.fg }}
        >
          {state}
        </span>
      </div>

      <div className="flex items-center gap-1.5 shrink-0">
        <select
          data-testid="adapter-select"
          aria-label={pickText(lang, '选择硬件适配器', 'Select Hardware Adapter')}
          value={adapter.adapter_id}
          disabled={!canSwitch || busy}
          onChange={(e) => onSelectAdapter(e.target.value)}
          className="text-xs rounded border px-2 py-1 outline-none"
          style={{
            background: 'var(--bg-elevated)',
            borderColor: 'var(--border-strong)',
            color: 'var(--fg-primary)',
          }}
        >
          {availableAdapters.map((item) => (
            <option key={item.adapter_id} value={item.adapter_id} disabled={!item.available}>
              {item.label} {!item.available ? '(extra not installed)' : ''}
            </option>
          ))}
        </select>

        {envOptions.length > 0 && (
          <select
            data-testid="sim-env-select"
            aria-label={pickText(lang, '选择机械臂模型', 'Select Robot Model')}
            value={adapter.active_env || envOptions[0]}
            disabled={!canSwitch || busy}
            onChange={(e) => onSelectEnv(e.target.value)}
            className="text-xs rounded border px-2 py-1 outline-none mono"
            style={{
              background: 'var(--bg-elevated)',
              borderColor: 'var(--accent)',
              color: 'var(--fg-primary)',
            }}
          >
            {envOptions.map((envId) => (
              <option key={envId} value={envId}>
                {envId}
              </option>
            ))}
          </select>
        )}

        <button
          type="button"
          data-testid="run-preflight-btn"
          disabled={!canSwitch || busy}
          onClick={onRunPreflight}
          className="inline-flex items-center gap-1.5 text-xs font-medium rounded px-2.5 py-1 border cursor-pointer disabled:opacity-40"
          style={{
            background: pfPassed ? 'var(--ok-soft)' : 'var(--accent-soft)',
            borderColor: pfPassed ? 'var(--ok)' : 'var(--accent)',
            color: pfPassed ? 'var(--ok)' : 'var(--accent)',
          }}
        >
          {pfPassed ? <ShieldCheck className="w-3.5 h-3.5" /> : <ShieldAlert className="w-3.5 h-3.5" />}
          {pfPassed
            ? pickText(lang, `体检 ${totalChecks}/${totalChecks} 通过`, `Preflight ${totalChecks}/${totalChecks} OK`)
            : pickText(lang, '运行 8 项班前体检', 'Run 8-Point Preflight')}
        </button>

        <button
          type="button"
          data-testid="open-calib-sync-btn"
          onClick={onOpenCalibModal}
          className="inline-flex items-center gap-1 mono text-[10px] font-medium px-2 py-1 rounded border cursor-pointer"
          style={{
            background: calReady ? 'var(--ok-soft)' : 'var(--warn-soft)',
            borderColor: calReady ? 'var(--ok)' : 'var(--warn)',
            color: calReady ? 'var(--ok)' : 'var(--warn)',
          }}
        >
          <Crosshair className="w-3 h-3" />
          {calReady ? `SYNC ${skewMs.toFixed(1)}ms · CALIB` : pickText(lang, '标定/同步', 'SYNC/CALIB')}
        </button>

        {preflight && (
          <div className="hidden 2xl:flex items-center gap-1" title={preflight.config_fingerprint}>
            {preflight.checks.map((c) => (
              <span
                key={c.check_id}
                title={`${c.title}: ${c.summary}`}
                className="mono inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded"
                style={{
                  background: c.passed ? 'var(--ok-soft)' : 'var(--danger-soft)',
                  color: c.passed ? 'var(--ok)' : 'var(--danger)',
                }}
              >
                <CheckCircle2 className="w-2.5 h-2.5" />
                {c.check_id.split('_')[0]}
              </span>
            ))}
          </div>
        )}

        <span
          title={gamepadConnected ? gamepadName : pickText(lang, '接入游戏手柄即启用遥操', 'Connect gamepad for teleop')}
          className="hidden md:inline-flex items-center gap-1 mono text-[10px] px-2 py-1 rounded border"
          style={{
            background: gamepadConnected ? 'var(--ok-soft)' : 'var(--bg-elevated)',
            borderColor: gamepadConnected ? 'var(--ok)' : 'var(--border-subtle)',
            color: gamepadConnected ? 'var(--ok)' : 'var(--fg-muted)',
          }}
        >
          <Gamepad2 className="w-3 h-3" />
          {gamepadConnected ? 'PAD' : 'NO PAD'}
        </span>

        <button
          type="button"
          onClick={onToggleLang}
          aria-label="Toggle language"
          className="inline-flex items-center gap-1 text-[11px] rounded border px-2 py-1 cursor-pointer"
          style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
        >
          <Globe className="w-3 h-3" />
          {lang === 'zh' ? 'EN' : '中文'}
        </button>

        <button
          type="button"
          onClick={onToggleTheme}
          aria-label="Toggle theme"
          className="inline-flex items-center justify-center rounded border p-1 cursor-pointer"
          style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
        >
          {theme === 'dark' ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
        </button>
      </div>
    </header>
  );
}
