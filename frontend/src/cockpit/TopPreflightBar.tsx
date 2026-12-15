import { CheckCircle2, Globe, Moon, ShieldAlert, ShieldCheck, Sun } from 'lucide-react';
import { pickText, stateBadgeStyle, type Lang } from './i18n';
import type { AdapterInfo, PreflightReport, SessionState } from './types';

interface TopPreflightBarProps {
  lang: Lang;
  theme: 'light' | 'dark';
  appVersion: string;
  isStaticDemo: boolean;
  state: SessionState;
  adapter: AdapterInfo;
  availableAdapters: AdapterInfo[];
  preflight: PreflightReport | null;
  busy: boolean;
  onToggleTheme: () => void;
  onToggleLang: () => void;
  onSelectAdapter: (adapterId: string) => void;
  onSelectEnv: (envId: string) => void;
  onRunPreflight: () => void;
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
  busy,
  onToggleTheme,
  onToggleLang,
  onSelectAdapter,
  onSelectEnv,
  onRunPreflight,
}: TopPreflightBarProps) {
  const badge = stateBadgeStyle(state);
  const canSwitch = state === 'IDLE' || state === 'ARMED';
  const pfPassed = preflight?.passed ?? false;
  const envOptions = adapter.env_options || [];

  return (
    <header
      className="border-b px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 shrink-0"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2">
          <span
            className="inline-flex h-7 w-7 items-center justify-center rounded-lg text-xs font-bold text-white"
            style={{ background: 'var(--accent)' }}
          >
            RC
          </span>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-semibold tracking-tight">RoboCollect Station</h1>
              <span
                className="mono text-[11px] px-1.5 py-0.5 rounded"
                style={{ background: 'var(--bg-muted)', color: 'var(--fg-secondary)' }}
              >
                v{appVersion}
              </span>
              {isStaticDemo && (
                <span
                  className="text-[11px] px-1.5 py-0.5 rounded font-medium"
                  style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}
                >
                  {pickText(lang, '在线交互沙盒', 'Static Browser Demo')}
                </span>
              )}
            </div>
            <p className="text-[11px]" style={{ color: 'var(--fg-muted)' }}>
              {pickText(
                lang,
                'LeRobot v2.1 边缘稳态数采控制面 → 对接 RoboData Workbench',
                'Process-Isolated LeRobot v2.1 Edge Collector → RoboData Workbench',
              )}
            </p>
          </div>
        </div>

        <span
          data-testid="session-state-badge"
          className="mono text-xs font-semibold px-2.5 py-1 rounded-full"
          style={{ background: badge.bg, color: badge.fg }}
        >
          {state}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select
          data-testid="adapter-select"
          aria-label={pickText(lang, '选择硬件适配器', 'Select Hardware Adapter')}
          value={adapter.adapter_id}
          disabled={!canSwitch || busy}
          onChange={(e) => onSelectAdapter(e.target.value)}
          className="text-xs rounded-lg border px-2.5 py-1.5 outline-none"
          style={{
            background: 'var(--bg-canvas)',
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
            aria-label={pickText(lang, '选择仿真环境', 'Select Physics Env')}
            value={adapter.active_env || envOptions[0]}
            disabled={!canSwitch || busy}
            onChange={(e) => onSelectEnv(e.target.value)}
            className="text-xs rounded-lg border px-2 py-1.5 outline-none mono"
            style={{
              background: 'var(--bg-canvas)',
              borderColor: 'var(--border-strong)',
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
          className="inline-flex items-center gap-1.5 text-xs font-medium rounded-lg px-3 py-1.5 border transition cursor-pointer disabled:opacity-50"
          style={{
            background: pfPassed ? 'var(--ok-soft)' : 'var(--accent-soft)',
            borderColor: pfPassed ? 'var(--ok)' : 'var(--accent)',
            color: pfPassed ? 'var(--ok)' : 'var(--accent)',
          }}
        >
          {pfPassed ? <ShieldCheck className="w-3.5 h-3.5" /> : <ShieldAlert className="w-3.5 h-3.5" />}
          {pfPassed
            ? pickText(lang, '班前体检 6/6 通过', 'Preflight 6/6 Passed')
            : pickText(lang, '运行班前体检', 'Run 6-Point Preflight')}
        </button>

        {preflight && (
          <div className="hidden xl:flex items-center gap-1" title={preflight.config_fingerprint}>
            {preflight.checks.map((c) => (
              <span
                key={c.check_id}
                title={`${c.title}: ${c.summary}`}
                className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded"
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

        <button
          type="button"
          onClick={onToggleLang}
          aria-label="Toggle language"
          className="inline-flex items-center gap-1 text-xs rounded-lg border px-2 py-1.5 cursor-pointer"
          style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
        >
          <Globe className="w-3.5 h-3.5" />
          {lang === 'zh' ? 'EN' : '中文'}
        </button>

        <button
          type="button"
          onClick={onToggleTheme}
          aria-label="Toggle theme"
          className="inline-flex items-center justify-center rounded-lg border p-1.5 cursor-pointer"
          style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
        >
          {theme === 'dark' ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
        </button>
      </div>
    </header>
  );
}
