import { useEffect, useRef } from 'react';
import uPlot from 'uplot';

interface TelemetryChartProps {
  title: string;
  unit: string;
  color: string;
  timestamps: number[];
  values: number[];
  latestValue: number;
  subtitle?: string;
}

function hasCanvas2d(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return false;
  const probe = document.createElement('canvas');
  return typeof probe.getContext === 'function' && Boolean(probe.getContext('2d'));
}

export function TelemetryChart({
  title,
  unit,
  color,
  timestamps,
  values,
  latestValue,
  subtitle,
}: TelemetryChartProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const plotRef = useRef<uPlot | null>(null);

  // Create uPlot instance ONCE per mount; resize cleanly with ResizeObserver
  useEffect(() => {
    const el = hostRef.current;
    if (!el || !hasCanvas2d()) return;

    const width = Math.max(180, el.clientWidth || 220);
    const plot = new uPlot(
      {
        width,
        height: 86,
        legend: { show: false },
        cursor: { show: false },
        scales: { x: { time: false } },
        axes: [
          { show: false },
          {
            size: 38,
            stroke: '#64748b',
            grid: { stroke: 'rgba(148,163,184,0.16)', width: 1 },
            ticks: { show: false },
            font: '10px ui-monospace, monospace',
          },
        ],
        series: [
          {},
          {
            stroke: color,
            width: 2,
            fill: `${color}1f`,
          },
        ],
      },
      [
        [0, 1],
        [0, 0],
      ],
      el,
    );
    plotRef.current = plot;

    const ro =
      typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver((entries) => {
            const w = Math.floor(entries[0]?.contentRect.width || 0);
            if (w >= 120 && plotRef.current) {
              plotRef.current.setSize({ width: w, height: 86 });
            }
          })
        : null;
    ro?.observe(el);

    return () => {
      ro?.disconnect();
      plot.destroy();
      plotRef.current = null;
      el.innerHTML = '';
    };
  }, [color]);

  // High-frequency incremental data updates without destroying/recreating canvas
  useEffect(() => {
    const plot = plotRef.current;
    if (!plot) return;
    const xs = timestamps.length >= 2 ? timestamps : [0, 1];
    const ys = values.length >= 2 ? values : [latestValue, latestValue];
    plot.setData([xs, ys]);
  }, [timestamps, values, latestValue]);

  return (
    <div
      className="rounded-xl border p-3 flex flex-col gap-1.5"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-xs font-medium" style={{ color: 'var(--fg-secondary)' }}>
          {title}
        </span>
        <span className="mono text-sm font-semibold" style={{ color }}>
          {latestValue.toFixed(1)}
          <span className="text-[11px] ml-0.5 font-normal" style={{ color: 'var(--fg-muted)' }}>
            {unit}
          </span>
        </span>
      </div>
      <div ref={hostRef} className="w-full min-h-[86px] overflow-hidden" />
      {subtitle && (
        <div className="mono text-[11px] truncate" style={{ color: 'var(--fg-muted)' }}>
          {subtitle}
        </div>
      )}
    </div>
  );
}
