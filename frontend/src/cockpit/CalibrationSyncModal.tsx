import { CheckCircle2, Clock, Crosshair, Download, ScanEye, ShieldCheck, X } from 'lucide-react';
import { useState } from 'react';
import { CALIBRATION_BOARD_URL, IS_STATIC_DEMO } from './api';
import { pickText, type Lang } from './i18n';
import type {
  LiveCharucoDetectResult,
  StationCalibrationInfo,
  SyncStatus,
  VirtualCharucoResult,
} from './types';

interface CalibrationSyncModalProps {
  lang: Lang;
  open: boolean;
  syncStatus?: SyncStatus;
  calibration?: StationCalibrationInfo | null;
  strictGate: boolean;
  busy: boolean;
  onClose: () => void;
  onToggleStrictGate: (enabled: boolean) => void;
  onVerifySim: () => Promise<VirtualCharucoResult>;
  onDetectLive: () => Promise<LiveCharucoDetectResult>;
}

export function CalibrationSyncModal({
  lang, open, syncStatus, calibration, strictGate, busy, onClose, onToggleStrictGate, onVerifySim, onDetectLive,
}: CalibrationSyncModalProps) {
  const [verifying, setVerifying] = useState(false);
  const [verifyRes, setVerifyRes] = useState<VirtualCharucoResult | null>(null);
  const [detectRes, setDetectRes] = useState<LiveCharucoDetectResult | null>(null);
  const [localErr, setLocalErr] = useState('');

  if (!open) return null;

  const cams = Object.entries(calibration?.cameras || {});
  const source = calibration?.source || 'uncalibrated';
  const isCalibrated = source !== 'uncalibrated' && cams.length > 0;
  const skewMs = syncStatus?.latest_skew_ms ?? 0;

  const runModalAction = async (fn: () => Promise<void>) => {
    setVerifying(true); setLocalErr('');
    try { await fn(); }
    catch (err) { setLocalErr(err instanceof Error ? err.message : String(err)); }
    finally { setVerifying(false); }
  };

  return (
    <div
      data-testid="calibration-sync-modal"
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      style={{ background: 'rgba(5, 7, 10, 0.76)' }}
    >
      <div
        className="w-full max-w-3xl max-h-[88vh] flex flex-col rounded-lg border shadow-2xl overflow-hidden"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-strong)' }}
      >
        <div
          className="px-4 py-2.5 border-b flex items-center justify-between"
          style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-subtle)' }}
        >
          <div className="flex items-center gap-2">
            <Crosshair className="w-4 h-4" style={{ color: 'var(--accent)' }} />
            <h2 className="text-xs font-semibold">
              {pickText(lang, '多流时间同步与手眼空间标定中心', 'Multi-Stream Time Sync & Spatial Calibration')}
            </h2>
            <span
              className="mono text-[10px] px-1.5 py-0.5 rounded border"
              style={{
                background: isCalibrated ? 'var(--ok-soft)' : 'var(--warn-soft)',
                borderColor: isCalibrated ? 'var(--ok)' : 'var(--warn)',
                color: isCalibrated ? 'var(--ok)' : 'var(--warn)',
              }}
            >
              {source}
            </span>
          </div>
          <button
            type="button"
            aria-label="Close calibration modal"
            onClick={onClose}
            className="p-1 rounded border cursor-pointer"
            style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>

        <div className="p-4 overflow-y-auto space-y-3 text-xs">
          {/* 1. Time Sync Policy & Strict Gate */}
          <div
            className="rounded border p-3 flex flex-wrap items-center justify-between gap-2"
            style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
          >
            <div className="space-y-1">
              <div className="flex items-center gap-1.5 font-semibold">
                <Clock className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
                {pickText(lang, '软对齐双阈值时间同步引擎', 'Dual-Threshold Soft-Alignment Sync Engine')}
              </div>
              <div className="mono text-[11px]" style={{ color: 'var(--fg-secondary)' }}>
                mode={syncStatus?.mode || 'lockstep'} · skew={skewMs.toFixed(2)}ms · ideal≤
                {syncStatus?.ideal_threshold_ms ?? 15}ms · degraded≤{syncStatus?.degraded_threshold_ms ?? 80}ms ·
                stale&gt;500ms
              </div>
            </div>

            <label className="inline-flex items-center gap-2 cursor-pointer select-none">
              <input
                type="checkbox"
                data-testid="strict-calib-sync-toggle"
                checked={strictGate}
                disabled={busy}
                onChange={(e) => onToggleStrictGate(e.target.checked)}
                className="accent-sky-400"
              />
              <span className="text-[11px] font-medium">
                {pickText(lang, '开启严格门禁 (未标定/高偏差硬拦 HTTP 409)', 'Strict Calib & Sync Gate (HTTP 409)')}
              </span>
            </label>
          </div>

          {/* 2. Camera Intrinsics & Extrinsics Table */}
          <div className="rounded border overflow-hidden" style={{ borderColor: 'var(--border-subtle)' }}>
            <div
              className="px-3 py-1.5 text-[11px] font-semibold flex items-center justify-between border-b"
              style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-subtle)' }}
            >
              <span>{pickText(lang, '相机内参与手眼外参 (meta/calibration.json)', 'Camera Intrinsics & Extrinsics (meta/calibration.json)')}</span>
              <span className="mono text-[10px]" style={{ color: 'var(--fg-muted)' }}>
                {cams.length} cameras · robot={calibration?.robot_type || 'n/a'}
              </span>
            </div>
            {cams.length === 0 ? (
              <div className="p-3 text-[11px]" style={{ color: 'var(--warn)' }}>
                {pickText(
                  lang,
                  '当前为未标定真机：请打印下方 ChArUco 标定板并在实机视野内采集标定，标定结果将永久缓存至 ~/.robocollect/calibrations/。',
                  'Hardware uncalibrated: print the ChArUco board below and scan once; profile persists in ~/.robocollect/calibrations/.',
                )}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left mono text-[11px]">
                  <thead style={{ background: 'var(--bg-canvas)', color: 'var(--fg-muted)' }}>
                    <tr>
                      <th className="px-2.5 py-1.5">Camera</th>
                      <th className="px-2.5 py-1.5">Mount / Parent</th>
                      <th className="px-2.5 py-1.5">Res / fx,fy</th>
                      <th className="px-2.5 py-1.5">t (x, y, z) m</th>
                      <th className="px-2.5 py-1.5">Reproj</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cams.map(([key, c]) => {
                      const isEih = c.mount_type === 'eye_in_hand';
                      const t = c.extrinsics_4x4;
                      const xyz = t && t.length >= 3 ? [t[0][3], t[1][3], t[2][3]] : [0, 0, 0];
                      return (
                        <tr key={key} className="border-t" style={{ borderColor: 'var(--border-subtle)' }}>
                          <td className="px-2.5 py-1.5 font-semibold">{key.replace('observation.images.', '')}</td>
                          <td className="px-2.5 py-1.5">
                            <span
                              className="px-1.5 py-0.5 rounded text-[10px]"
                              style={{
                                background: isEih ? 'var(--warn-soft)' : 'var(--accent-soft)',
                                color: isEih ? 'var(--warn)' : 'var(--accent)',
                              }}
                            >
                              {c.mount_type} ({c.parent_frame})
                            </span>
                          </td>
                          <td className="px-2.5 py-1.5">
                            {c.width}×{c.height} · {c.intrinsics_k?.[0]?.[0]?.toFixed(1)},
                            {c.intrinsics_k?.[1]?.[1]?.toFixed(1)}
                          </td>
                          <td className="px-2.5 py-1.5">[{xyz.map((v) => v.toFixed(3)).join(', ')}]</td>
                          <td className="px-2.5 py-1.5" style={{ color: 'var(--ok)' }}>
                            {c.reprojection_error_px.toFixed(3)} px
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* 3. Actions: Virtual ChArUco Self-Check + Printable Board + Live Corner Detection */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="verify-sim-charuco-btn"
              disabled={verifying}
              onClick={() => void runModalAction(async () => setVerifyRes(await onVerifySim()))}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded border font-medium cursor-pointer disabled:opacity-50"
              style={{ background: 'var(--accent-soft)', borderColor: 'var(--accent)', color: 'var(--accent)' }}
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              {verifying
                ? pickText(lang, '正在运行 OpenCV AX=XB 反解验证...', 'Running OpenCV AX=XB Verification...')
                : pickText(lang, '一键虚拟 ChArUco 标定自检 (Eye-to-Hand & AX=XB)', 'Verify Virtual ChArUco (Eye-to-Hand & AX=XB)')}
            </button>

            <button
              type="button"
              data-testid="detect-live-charuco-btn"
              disabled={verifying}
              onClick={() => void runModalAction(async () => setDetectRes(await onDetectLive()))}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border cursor-pointer disabled:opacity-50"
              style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-strong)' }}
            >
              <ScanEye className="w-3.5 h-3.5" />
              {pickText(lang, '检测当前实时画面角点', 'Detect Live ChArUco Corners')}
            </button>

            {!IS_STATIC_DEMO && (
              <a
                href={CALIBRATION_BOARD_URL}
                download="robocollect_charuco_5x7.png"
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded border"
                style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-strong)', color: 'var(--fg-primary)' }}
              >
                <Download className="w-3.5 h-3.5" />
                {pickText(lang, '下载可打印 ChArUco 标定板 PNG', 'Download ChArUco PNG')}
              </a>
            )}
          </div>

          {localErr && (
            <div className="p-2 rounded border mono text-[11px]" style={{ borderColor: 'var(--danger)', color: 'var(--danger)' }}>
              {localErr}
            </div>
          )}

          {verifyRes && (
            <div
              data-testid="verify-sim-result"
              className="rounded border p-3 space-y-1.5 mono text-[11px]"
              style={{
                background: verifyRes.passed ? 'var(--ok-soft)' : 'var(--danger-soft)',
                borderColor: verifyRes.passed ? 'var(--ok)' : 'var(--danger)',
              }}
            >
              <div className="flex items-center gap-1.5 font-semibold" style={{ color: verifyRes.passed ? 'var(--ok)' : 'var(--danger)' }}>
                <CheckCircle2 className="w-3.5 h-3.5" />
                {verifyRes.passed ? 'VIRTUAL CHARUCO SELF-CHECK PASSED (< 2.0 mm, < 0.5°)' : 'VERIFICATION FAILED'}
              </div>
              <div>
                Eye-to-Hand (T_base_cam): err={verifyRes.eye_to_hand.translation_error_mm}mm /{' '}
                {verifyRes.eye_to_hand.rotation_error_deg}° · reproj={verifyRes.eye_to_hand.reprojection_error_px}px ·
                corners={verifyRes.eye_to_hand.corners_detected}
              </div>
              <div>
                Eye-in-Hand AX=XB (T_ee_cam, {verifyRes.eye_in_hand_ax_xb.poses_used} poses): err=
                {verifyRes.eye_in_hand_ax_xb.translation_error_mm}mm /{' '}
                {verifyRes.eye_in_hand_ax_xb.rotation_error_deg}° · mean_reproj=
                {verifyRes.eye_in_hand_ax_xb.mean_reprojection_error_px}px
              </div>
            </div>
          )}

          {detectRes && (
            <div
              data-testid="detect-live-result"
              className="rounded border p-2.5 mono text-[11px]"
              style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
            >
              {Object.entries(detectRes.cameras).map(([cam, info]) => (
                <div key={cam}>
                  {cam.replace('observation.images.', '')}: detected={String(info.detected)} · corners={info.num_corners}{' '}
                  · markers={info.num_markers}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
