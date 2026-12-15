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

  useEffect(() => {
    const el = hostRef.current;
    if (!el || !hasCanvas2d()) return;

    const width = Math.max(150, el.clientWidth || 190);
    const plot = new uPlot(
      {
        width,
        height: 54,
        legend: { show: false },
        cursor: { show: false },
        scales: { x: { time: false } },
        axes: [
          { show: false },
          {
            size: 32,
            stroke: '#667085',
            grid: { stroke: 'rgba(148,163,184,0.12)', width: 1 },
            ticks: { show: false },
            font: '9px JetBrains Mono, ui-monospace, monospace',
          },
        ],
        series: [
          {},
          {
            stroke: color,
            width: 1.75,
            fill: `${color}22`,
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
            if (w >= 100 && plotRef.current) {
              plotRef.current.setSize({ width: w, height: 54 });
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

  useEffect(() => {
    const plot = plotRef.current;
    if (!plot) return;
    const xs = timestamps.length >= 2 ? timestamps : [0, 1];
    const ys = values.length >= 2 ? values : [latestValue, latestValue];
    plot.setData([xs, ys]);
  }, [timestamps, values, latestValue]);

  return (
    <div
      className="border-r last:border-r-0 px-2.5 py-1.5 flex flex-col justify-between min-w-0"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div className="flex items-baseline justify-between gap-1.5">
        <span className="text-[11px] font-medium truncate" style={{ color: 'var(--fg-secondary)' }}>
          {title}
        </span>
        <span className="mono text-xs font-semibold shrink-0" style={{ color }}>
          {latestValue.toFixed(1)}
          <span className="text-[10px] ml-0.5 font-normal" style={{ color: 'var(--fg-muted)' }}>
            {unit}
          </span>
        </span>
      </div>
      <div ref={hostRef} className="w-full min-h-[54px] overflow-hidden" />
      {subtitle && (
        <div className="mono text-[10px] truncate" style={{ color: 'var(--fg-muted)' }}>
          {subtitle}
        </div>
      )}
    </div>
  );
}
