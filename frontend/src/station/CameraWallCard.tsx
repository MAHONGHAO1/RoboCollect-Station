import { Camera } from 'lucide-react';
import { pickText, type Lang } from '../cockpit/i18n';
import type { CameraSpec } from '../cockpit/types';

interface CameraWallCardProps {
  lang: Lang;
  cameras: CameraSpec[];
  cameraStatus?: Record<string, string>;
  frames: Record<string, string>;
  subtitle?: string;
}

export function CameraWallCard({
  lang,
  cameras,
  cameraStatus = {},
  frames,
  subtitle,
}: CameraWallCardProps) {
  const keys = cameras.length > 0 ? cameras.map((c) => c.key) : Object.keys(frames);
  const specMap = new Map(cameras.map((c) => [c.key, c]));
  const count = keys.length;

  return (
    <section
      data-testid="camera-wall-card"
      className="rounded-xl border overflow-hidden flex flex-col flex-1 min-h-0"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div
        className="px-4 py-2 border-b flex items-center justify-between gap-2 text-xs shrink-0"
        style={{ borderColor: 'var(--border-subtle)' }}
      >
        <span className="font-semibold flex items-center gap-1.5" style={{ color: 'var(--fg-primary)' }}>
          <Camera className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
          {pickText(lang, `真实多路相机画面 (${count})`, `Live Camera Streams (${count})`)}
        </span>
        {subtitle && (
          <span className="mono text-[11px] tabular-nums" style={{ color: 'var(--fg-muted)' }}>
            {subtitle}
          </span>
        )}
      </div>

      {count === 0 ? (
        <div
          className="flex-1 flex items-center justify-center p-6 text-xs"
          style={{ background: 'var(--bg-canvas)', color: 'var(--fg-muted)' }}
        >
          {pickText(lang, '暂无相机画面（等待新轨迹落盘或开始采集）', 'No camera frames yet — awaiting capture or new episode')}
        </div>
      ) : (
        <div
          className={`flex-1 min-h-0 p-3 grid gap-3 overflow-hidden ${
            count >= 3 ? 'grid-cols-2 grid-rows-2' : count === 2 ? 'grid-cols-2' : 'grid-cols-1'
          }`}
          style={{ background: 'var(--bg-canvas)' }}
        >
          {keys.map((key, idx) => {
            const spec = specMap.get(key);
            const status = cameraStatus[key] || 'ok';
            const isBad = status !== 'ok';
            const raw = frames[key];
            const src = raw
              ? raw.startsWith('data:')
                ? raw
                : `data:image/jpeg;base64,${raw}`
              : '';
            const spanFull = count === 3 && idx === 0 ? 'col-span-2' : '';
            return (
              <div
                key={key}
                className={`relative rounded-lg border overflow-hidden flex items-center justify-center min-h-[180px] ${spanFull}`}
                style={{
                  background: '#07090d',
                  borderColor: isBad ? 'var(--danger)' : 'var(--border-subtle)',
                }}
              >
                {src ? (
                  <img src={src} alt={key} className="w-full h-full object-contain" />
                ) : (
                  <span className="mono text-xs" style={{ color: 'var(--fg-muted)' }}>
                    {pickText(lang, '等待画面帧...', 'Awaiting stream...')}
                  </span>
                )}
                <div className="absolute top-2 left-2 right-2 flex items-center justify-between pointer-events-none">
                  <span
                    className="mono text-[11px] px-2 py-0.5 rounded-md"
                    style={{ background: 'rgba(11,13,16,0.82)', color: '#e6eaf0' }}
                  >
                    {key.replace('observation.images.', '')}
                  </span>
                  <span
                    className="mono text-[11px] px-2 py-0.5 rounded-md tabular-nums"
                    style={{
                      background: isBad ? '#dc2626' : 'rgba(11,13,16,0.82)',
                      color: isBad ? '#fff' : '#34d399',
                    }}
                  >
                    {isBad ? status.toUpperCase() : spec ? `${spec.width}×${spec.height} · ${spec.fps}Hz` : 'OK'}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
