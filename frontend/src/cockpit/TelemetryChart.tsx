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
    if (!el || typeof window === 'undefined' || !window.matchMedia) return;
    const probe = document.createElement('canvas');
    if (typeof probe.getContext !== 'function' || !probe.getContext('2d')) return;

    const xs = timestamps.length >= 2 ? timestamps : [0, 1];
    const ys = values.length >= 2 ? values : [latestValue, latestValue];
    const width = Math.max(180, el.clientWidth || 220);

    try {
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
        [xs, ys],
        el,
      );
      plotRef.current = plot;
    } catch {
      // jsdom environments without CanvasRenderingContext2D render numeric KPI cleanly
    }

    return () => {
      if (plotRef.current) {
        plotRef.current.destroy();
        plotRef.current = null;
      }
      el.innerHTML = '';
    };
  }, [color, timestamps, values, latestValue]);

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
