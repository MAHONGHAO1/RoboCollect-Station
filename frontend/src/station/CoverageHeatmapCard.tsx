import { Compass, Crosshair, RotateCcw, TriangleAlert } from 'lucide-react';
import { AnimatePresence, motion } from 'motion/react';
import { useState } from 'react';
import { pickText, type Lang } from '../cockpit/i18n';
import { getHeatmapCellVisual, getHeatmapLegendStops, type StationTheme } from './heatmapPalette';
import { BUTTON_HOVER, BUTTON_TAP, EASE_DRAWER, SPRING_CELL, SPRING_TACTILE } from './motionPresets';
import type { CoverageSnapshot, DeskBoundsInput } from './types';

interface CoverageHeatmapCardProps {
  lang: Lang;
  theme?: StationTheme;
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

export function CoverageHeatmapCard({
  lang,
  theme = 'dark',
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
  const finiteCounts = grid.flat().filter((v) => Number.isFinite(v) && v > 0);
  const maxVal = finiteCounts.length > 0 ? Math.max(...finiteCounts) : 1;
  const coldRow = coverage?.cold_cell?.[0] ?? 3;
  const coldCol = coverage?.cold_cell?.[1] ?? 3;
  const modePair = coverage ? MODE_LABELS[coverage.mode] : MODE_LABELS.polar_sector;
  const legendStops = getHeatmapLegendStops(theme);

  const parsePair = (raw: string, fallback: [number, number]): [number, number] => {
    const parts = raw.split(',').map((s) => Number(s.trim()));
    return parts.length === 2 && Number.isFinite(parts[0]) && Number.isFinite(parts[1])
      ? [parts[0], parts[1]]
      : fallback;
  };

  const handleSaveCorners = () => {
    onCalibrateCorners({
      front_left: parsePair(fl, [-0.4, 0.4]), front_right: parsePair(fr, [0.4, 0.4]),
      back_left: parsePair(bl, [-0.4, -0.2]), back_right: parsePair(br, [0.4, -0.2]),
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
          <motion.button
            type="button"
            data-testid="desk-calibrate-toggle-btn"
            whileTap={BUTTON_TAP}
            whileHover={BUTTON_HOVER}
            transition={SPRING_TACTILE}
            onClick={() => setCalOpen((v) => !v)}
            className="text-[11px] px-2 py-1 rounded-md border flex items-center gap-1 cursor-pointer"
            style={{
              borderColor: calOpen ? 'var(--accent)' : 'var(--border-subtle)',
              color: calOpen ? 'var(--accent)' : 'var(--fg-secondary)',
            }}
          >
            <Crosshair className="w-3 h-3" />
            {pickText(lang, '10秒标四角', '4-Corner')}
          </motion.button>
          <motion.button
            type="button"
            disabled={busy}
            whileTap={BUTTON_TAP}
            transition={SPRING_TACTILE}
            onClick={onResetCoverage}
            title={pickText(lang, '重置覆盖计数', 'Reset coverage')}
            className="p-1 rounded-md border cursor-pointer disabled:opacity-50"
            style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-muted)' }}
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </motion.button>
        </div>
      </div>

      <div
        className="rounded-lg p-2.5 border"
        style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex justify-between text-[10px] mb-1.5 px-0.5" style={{ color: 'var(--fg-muted)' }}>
          <span>{pickText(lang, '后左', 'Back-L')}</span>
          <span>{pickText(lang, '桌面远端', 'Far Edge')}</span>
          <span>{pickText(lang, '后右', 'Back-R')}</span>
        </div>
        <div className="grid grid-cols-8 gap-1">
          {grid.map((row, rIdx) =>
            row.map((val, cIdx) => {
              const isCold = rIdx === coldRow && cIdx === coldCol;
              const safeVal = Number.isFinite(val) && val > 0 ? val : 0;
              const visual = getHeatmapCellVisual(safeVal, maxVal, theme, isCold);
              return (
                <motion.div
                  key={`${rIdx}-${cIdx}`}
                  title={`(${rIdx},${cIdx}): ${safeVal}`}
                  whileHover={{ scale: 1.07 }}
                  transition={SPRING_CELL}
                  className="aspect-square rounded-[5px] flex items-center justify-center mono text-[10px] font-medium tabular-nums select-none"
                  style={{
                    background: visual.background,
                    border: `${isCold ? '2px' : '1px'} solid ${visual.borderColor}`,
                    color: visual.color,
                  }}
                >
                  {isCold && safeVal === 0 ? '★' : safeVal > 0 ? safeVal : ''}
                </motion.div>
              );
            }),
          )}
        </div>
        <div className="flex justify-between text-[10px] mt-1.5 px-0.5" style={{ color: 'var(--fg-muted)' }}>
          <span>{pickText(lang, '前左', 'Front-L')}</span>
          <span>{pickText(lang, '操作员侧', 'Operator Side')}</span>
          <span>{pickText(lang, '前右', 'Front-R')}</span>
        </div>
        <div
          data-testid="heatmap-chroma-legend"
          className="mt-2 pt-2 border-t flex items-center justify-between gap-2 text-[10px]"
          style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-muted)' }}
        >
          <span>{pickText(lang, '密度色阶', 'Density')}</span>
          <div className="flex items-center gap-1.5">
            {legendStops.map((stop) => (
              <span key={stop.labelEn} className="inline-flex items-center gap-1">
                <span
                  className="w-2.5 h-2.5 rounded-[3px] inline-block border"
                  style={{ background: stop.color, borderColor: 'rgba(148,163,184,0.28)' }}
                />
                <span>{pickText(lang, stop.labelZh, stop.labelEn)}</span>
              </span>
            ))}
          </div>
        </div>
      </div>

      <div
        data-testid="cold-zone-guidance"
        className="rounded-lg px-3 py-2 text-xs font-medium border flex items-center justify-between gap-2"
        style={{ background: 'var(--danger-soft)', borderColor: 'var(--danger)', color: 'var(--fg-primary)' }}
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
          style={{ background: 'var(--warn-soft)', borderColor: 'var(--warn)', color: 'var(--warn)' }}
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

      <AnimatePresence initial={false}>
        {calOpen && (
          <motion.div
            data-testid="desk-calibrate-panel"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={EASE_DRAWER}
            className="overflow-hidden rounded-lg p-2.5 border flex flex-col gap-2 text-xs"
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
                    <motion.button
                      type="button"
                      whileTap={BUTTON_TAP}
                      transition={SPRING_TACTILE}
                      data-testid={`capture-corner-${key}`}
                      onClick={() => captureLiveTo(setter)}
                      className="px-1.5 py-1 rounded border text-[10px] shrink-0 cursor-pointer"
                      style={{ borderColor: 'var(--accent)', color: 'var(--accent)' }}
                    >
                      {label}
                    </motion.button>
                  )}
                </div>
              ))}
            </div>
            <motion.button
              type="button"
              data-testid="save-desk-corners-btn"
              disabled={busy}
              whileTap={BUTTON_TAP}
              transition={SPRING_TACTILE}
              onClick={handleSaveCorners}
              className="py-1.5 rounded-md text-xs font-semibold text-white cursor-pointer"
              style={{ background: 'var(--accent-strong)' }}
            >
              {pickText(lang, '保存桌面四角边界', 'Save Desk Bounds')}
            </motion.button>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}
