import { Compass, Crosshair, RotateCcw, TriangleAlert } from 'lucide-react';
import { useState } from 'react';
import { pickText, type Lang } from '../cockpit/i18n';
import type { CoverageSnapshot, DeskBoundsInput } from './types';

interface CoverageHeatmapCardProps {
  lang: Lang;
  coverage: CoverageSnapshot | null;
  deskBounds: DeskBoundsInput | null;
  liveUv?: [number, number] | null;
  busy: boolean;
  onCalibrateCorners: (bounds: DeskBoundsInput) => void;
  onResetCoverage: () => void;
}

const MODE_LABELS: Record<CoverageSnapshot['mode'], [string, string]> = {
  explicit_xy: ['末端坐标 XY', 'Explicit EEF XY'],
  builtin_fk: ['内置正运动学', 'Built-in Arm FK'],
  desk_calibrated: ['桌面四角标定', 'Desk 4-Corner'],
  polar_sector: ['底座朝向扇区', 'Base Polar Sector'],
};

function cellColor(count: number, maxCount: number): string {
  if (count <= 0) return 'rgba(148, 163, 184, 0.08)';
  const ratio = Math.min(1, count / Math.max(1, maxCount));
  if (ratio < 0.35) return 'rgba(14, 165, 233, 0.32)';
  if (ratio < 0.7) return 'rgba(16, 185, 129, 0.55)';
  return 'rgba(245, 158, 11, 0.78)';
}

export function CoverageHeatmapCard({
  lang,
  coverage,
  deskBounds,
  liveUv,
  busy,
  onCalibrateCorners,
  onResetCoverage,
}: CoverageHeatmapCardProps) {
  const [calOpen, setCalOpen] = useState(false);
  const [fl, setFl] = useState(deskBounds ? deskBounds.front_left.join(',') : '-0.4,0.4');
  const [fr, setFr] = useState(deskBounds ? deskBounds.front_right.join(',') : '0.4,0.4');
  const [bl, setBl] = useState(deskBounds ? deskBounds.back_left.join(',') : '-0.4,-0.2');
  const [br, setBr] = useState(deskBounds ? deskBounds.back_right.join(',') : '0.4,-0.2');

  const captureLiveTo = (setter: (v: string) => void) => {
    if (!liveUv) return;
    setter(`${liveUv[0].toFixed(3)},${liveUv[1].toFixed(3)}`);
  };

  const grid = coverage?.grid || Array.from({ length: 8 }, () => Array<number>(8).fill(0));
  const maxVal = Math.max(1, ...grid.flat());
  const coldRow = coverage?.cold_cell?.[0] ?? 3;
  const coldCol = coverage?.cold_cell?.[1] ?? 3;
  const modePair = coverage ? MODE_LABELS[coverage.mode] : MODE_LABELS.polar_sector;

  const parsePair = (raw: string, fallback: [number, number]): [number, number] => {
    const parts = raw.split(',').map((s) => Number(s.trim()));
    if (parts.length === 2 && Number.isFinite(parts[0]) && Number.isFinite(parts[1])) {
      return [parts[0], parts[1]];
    }
    return fallback;
  };

  const handleSaveCorners = () => {
    onCalibrateCorners({
      front_left: parsePair(fl, [-0.4, 0.4]),
      front_right: parsePair(fr, [0.4, 0.4]),
      back_left: parsePair(bl, [-0.4, -0.2]),
      back_right: parsePair(br, [0.4, -0.2]),
    });
    setCalOpen(false);
  };

  return (
    <section
      data-testid="coverage-heatmap-card"
      className="rounded-xl border p-4 flex flex-col gap-3"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <Compass className="w-4 h-4 shrink-0" style={{ color: 'var(--accent)' }} />
          <h3 className="text-sm font-semibold truncate" style={{ color: 'var(--fg-primary)' }}>
            {pickText(lang, '桌面空间覆盖导航 (8×8)', 'Desk Coverage Guide (8×8)')}
          </h3>
        </div>
        <span
          className="text-[11px] px-2 py-0.5 rounded-md border shrink-0"
          style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
        >
          {pickText(lang, modePair[0], modePair[1])}
        </span>
      </div>

      <div className="flex items-baseline justify-between gap-2">
        <div>
          <span className="mono text-2xl font-bold tabular-nums" style={{ color: 'var(--fg-primary)' }}>
            {(coverage?.coverage_pct ?? 0).toFixed(0)}%
          </span>
          <span className="text-xs ml-2 tabular-nums" style={{ color: 'var(--fg-muted)' }}>
            {coverage?.active_cells ?? 0}/{coverage?.total_cells ?? 64} · {coverage?.episode_count ?? 0}{' '}
            {pickText(lang, '条轨迹', 'episodes')}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            data-testid="desk-calibrate-toggle-btn"
            onClick={() => setCalOpen((v) => !v)}
            className="text-[11px] px-2 py-1 rounded-md border flex items-center gap-1 cursor-pointer"
            style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-secondary)' }}
          >
            <Crosshair className="w-3 h-3" />
            {pickText(lang, '10秒标四角', '4-Corner')}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={onResetCoverage}
            title={pickText(lang, '重置覆盖计数', 'Reset coverage')}
            className="p-1 rounded-md border cursor-pointer disabled:opacity-50"
            style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-muted)' }}
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      <div
        className="rounded-lg p-2 border"
        style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex justify-between text-[10px] mb-1 px-0.5" style={{ color: 'var(--fg-muted)' }}>
          <span>{pickText(lang, '后左', 'Back-L')}</span>
          <span>{pickText(lang, '桌面远端', 'Far Edge')}</span>
          <span>{pickText(lang, '后右', 'Back-R')}</span>
        </div>
        <div className="grid grid-cols-8 gap-1">
          {grid.map((row, rIdx) =>
            row.map((val, cIdx) => {
              const isCold = rIdx === coldRow && cIdx === coldCol;
              return (
                <div
                  key={`${rIdx}-${cIdx}`}
                  title={`(${rIdx},${cIdx}): ${val}`}
                  className="aspect-square rounded flex items-center justify-center mono text-[10px] tabular-nums"
                  style={{
                    background: cellColor(val, maxVal),
                    border: isCold ? '2px solid #f43f5e' : '1px solid rgba(148,163,184,0.16)',
                    color: val > 0 ? 'var(--fg-primary)' : 'var(--fg-muted)',
                  }}
                >
                  {isCold && val === 0 ? '★' : val > 0 ? val : ''}
                </div>
              );
            }),
          )}
        </div>
        <div className="flex justify-between text-[10px] mt-1 px-0.5" style={{ color: 'var(--fg-muted)' }}>
          <span>{pickText(lang, '前左', 'Front-L')}</span>
          <span>{pickText(lang, '操作员侧', 'Operator Side')}</span>
          <span>{pickText(lang, '前右', 'Front-R')}</span>
        </div>
      </div>

      <div
        data-testid="cold-zone-guidance"
        className="rounded-lg px-3 py-2 text-xs font-medium border flex items-center justify-between gap-2"
        style={{
          background: 'rgba(244, 63, 94, 0.08)',
          borderColor: 'rgba(244, 63, 94, 0.35)',
          color: 'var(--fg-primary)',
        }}
      >
        <span>
          {pickText(
            lang,
            `下一条建议摆到：${coverage?.cold_zone_zh ?? '桌面中央区域'}（红框 ★）`,
            `Next placement target: ${coverage?.cold_zone_en ?? 'desk center'} (red ★)`,
          )}
        </span>
      </div>

      {coverage && coverage.conflict_episodes.length > 0 && (
        <div
          className="rounded-lg px-3 py-2 text-xs border flex items-center gap-2"
          style={{
            background: 'rgba(245, 158, 11, 0.1)',
            borderColor: 'rgba(245, 158, 11, 0.45)',
            color: '#fbbf24',
          }}
        >
          <TriangleAlert className="w-4 h-4 shrink-0" />
          <span>
            {pickText(
              lang,
              `注意：刚录轨迹与 #${coverage.conflict_episodes.join(', #')} 同位姿动作相反`,
              `Conflict: opposing motion vs #${coverage.conflict_episodes.join(', #')}`,
            )}
          </span>
        </div>
      )}

      {calOpen && (
        <div
          data-testid="desk-calibrate-panel"
          className="rounded-lg p-2.5 border flex flex-col gap-2 text-xs"
          style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
        >
          <div className="flex items-center justify-between gap-2" style={{ color: 'var(--fg-secondary)' }}>
            <span>
              {liveUv
                ? pickText(lang, '将机械臂依次移到桌面四角，点击“采当前点”：', 'Move arm to each desk corner & click Capture:')
                : pickText(lang, '输入桌面四角底座/伸展坐标 (u,v)：', 'Enter 4 desk corner coordinates (u,v):')}
            </span>
            {liveUv && (
              <span className="mono text-[10px] tabular-nums" style={{ color: 'var(--accent)' }}>
                ({liveUv[0].toFixed(2)}, {liveUv[1].toFixed(2)})
              </span>
            )}
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            {(
              [
                ['back-left', pickText(lang, '后左', 'Back-L'), bl, setBl],
                ['back-right', pickText(lang, '后右', 'Back-R'), br, setBr],
                ['front-left', pickText(lang, '前左', 'Front-L'), fl, setFl],
                ['front-right', pickText(lang, '前右', 'Front-R'), fr, setFr],
              ] as const
            ).map(([key, label, val, setter]) => (
              <div key={key} className="flex items-center gap-1">
                <input
                  value={val}
                  onChange={(e) => setter(e.target.value)}
                  aria-label={key}
                  className="min-w-0 flex-1 px-1.5 py-1 rounded border mono text-[11px]"
                  style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                />
                {liveUv && (
                  <button
                    type="button"
                    data-testid={`capture-corner-${key}`}
                    onClick={() => captureLiveTo(setter)}
                    className="px-1.5 py-1 rounded border text-[10px] shrink-0 cursor-pointer"
                    style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                  >
                    {label}
                  </button>
                )}
              </div>
            ))}
          </div>
          <button
            type="button"
            data-testid="save-desk-corners-btn"
            disabled={busy}
            onClick={handleSaveCorners}
            className="py-1 rounded-md text-xs font-semibold text-white cursor-pointer"
            style={{ background: 'var(--accent)' }}
          >
            {pickText(lang, '保存桌面四角边界', 'Save Desk Bounds')}
          </button>
        </div>
      )}
    </section>
  );
}
