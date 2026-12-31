"""Check 2: fast pure-NumPy sampled-frame vision QC (black, frozen, blur, 4x4 occlusion)."""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import av
import numpy as np

from .types import CheckFinding, EpisodeSample, QCThresholds


def _downsample_rgb(frame: np.ndarray, target_w: int = 160) -> np.ndarray:
    h, w = frame.shape[:2]
    step = max(1, w // target_w)
    return np.asarray(frame[::step, ::step, :3], dtype=np.uint8)


def _decode_window_frames(
    container: Any, stream: Any, *, max_frames: int, start_s: float | None, end_s: float | None
) -> list[np.ndarray]:
    if start_s is not None and start_s > 0.5:
        with contextlib.suppress(Exception):
            container.seek(int((start_s - 0.5) * av.time_base))
    fps = float(stream.average_rate or 30.0)
    span = max(0.1, (end_s - (start_s or 0.0))) if end_s is not None else 2.0
    stride = max(1, int(round(span * fps)) // max(1, max_frames))
    kept: list[np.ndarray] = []
    in_idx = 0
    for idx, pkt in enumerate(container.decode(video=0)):
        t = float(pkt.time) if pkt.time is not None else (idx / max(fps, 1.0))
        if start_s is not None and t < start_s - 1e-3:
            continue
        if end_s is not None and t >= end_s - 1e-3:
            break
        if in_idx % stride == 0:
            kept.append(_downsample_rgb(pkt.to_ndarray(format="rgb24")))
            if len(kept) >= max_frames:
                break
        in_idx += 1
    return kept


def _decode_full_frames(container: Any, stream: Any, *, max_frames: int) -> list[np.ndarray]:
    total = int(stream.frames or 0)
    stride = max(1, total // max_frames) if total > max_frames else 1
    frames: list[np.ndarray] = []
    for idx, pkt_frame in enumerate(container.decode(video=0)):
        if total > max_frames and idx % stride != 0:
            continue
        frames.append(_downsample_rgb(pkt_frame.to_ndarray(format="rgb24")))
        if len(frames) >= max_frames:
            break
    return frames


def sample_video_frames(
    video_path: Path,
    *,
    max_frames: int = 10,
    start_s: float | None = None,
    end_s: float | None = None,
) -> list[np.ndarray]:
    """Decode up to ``max_frames`` evenly spaced RGB frames (optional timestamp window) via PyAV."""
    if not video_path.is_file():
        return []
    try:
        with av.open(str(video_path)) as container:
            if not container.streams.video:
                return []
            stream = container.streams.video[0]
            if start_s is not None or end_s is not None:
                return _decode_window_frames(
                    container, stream, max_frames=max_frames, start_s=start_s, end_s=end_s
                )
            return _decode_full_frames(container, stream, max_frames=max_frames)
    except Exception:
        return []


def _to_luma(rgb: np.ndarray) -> np.ndarray:
    arr = np.asarray(rgb, dtype=np.float32)
    return 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]


def _laplacian_var(luma: np.ndarray) -> float:
    if luma.shape[0] < 4 or luma.shape[1] < 4:
        return 0.0
    lap = (
        4.0 * luma[1:-1, 1:-1]
        - luma[:-2, 1:-1]
        - luma[2:, 1:-1]
        - luma[1:-1, :-2]
        - luma[1:-1, 2:]
    )
    return float(np.var(lap))


def _block_occlusion_ratio(lumas: list[np.ndarray]) -> float:
    """Detect transient scene-loss occlusion OR persistent >=80% dark-flat lens blockage."""
    if not lumas:
        return 0.0
    h, w = lumas[0].shape
    bh, bw = max(4, h // 4), max(4, w // 4)
    ch, cw = bh * 4, bw * 4
    stds = np.stack([np.std(g[:ch, :cw].reshape(4, bh, 4, bw), axis=(1, 3)) for g in lumas], axis=0)
    means = np.stack(
        [np.mean(g[:ch, :cw].reshape(4, bh, 4, bw), axis=(1, 3)) for g in lumas], axis=0
    )

    # 1) Persistent full/near-full dark lens blockage across the entire clip
    persistent_dark_flat = (stds < 3.0) & (means < 24.0)
    persistent_ratio = float(np.mean(np.all(persistent_dark_flat, axis=0)))
    if persistent_ratio >= 0.90:
        return persistent_ratio

    # 2) Transient mid-episode occlusion: sudden drop in visible textured blocks vs episode median
    tex_per_frame = np.sum(stds >= 6.0, axis=(1, 2))
    baseline_tex = float(np.median(tex_per_frame))
    if baseline_tex < 4.0:
        return 0.0
    worst_drop = max(0.0, baseline_tex - float(np.min(tex_per_frame)))
    return worst_drop / baseline_tex


def _arm_is_moving(sample: EpisodeSample) -> bool:
    state = np.asarray(sample.state, dtype=np.float64)
    if state.ndim != 2 or state.shape[0] < 4:
        return False
    return float(np.max(np.ptp(state, axis=0))) > 0.03


def _check_single_camera(
    cam_key: str, frames: list[np.ndarray], arm_moving: bool, th: QCThresholds
) -> list[CheckFinding]:
    short_cam = cam_key.replace("observation.images.", "")
    if not frames:
        return [
            CheckFinding(
                rule_id="camera_missing_frames",
                category="vision",
                severity="fail",
                summary_zh=f"相机 {short_cam} 无法读取有效画面帧",
                summary_en=f"Camera {short_cam} returned no readable frames",
                metrics={"camera": short_cam},
            )
        ]

    lumas = [_to_luma(_downsample_rgb(f)) for f in frames]
    mean_lumas = [float(np.mean(g)) for g in lumas]
    min_mean, max_mean = min(mean_lumas), max(mean_lumas)
    findings: list[CheckFinding] = []

    if min_mean < th.dark_luma_fail:
        findings.append(
            CheckFinding(
                rule_id="black_frame",
                category="vision",
                severity="fail",
                summary_zh=f"相机 {short_cam} 出现黑屏或镜头全遮（亮度 {min_mean:.1f}）",
                summary_en=f"Camera {short_cam} black/covered frame (luma {min_mean:.1f})",
                metrics={"camera": short_cam, "min_luma": round(min_mean, 2)},
            )
        )
        return findings

    if max_mean > th.bright_luma_fail:
        findings.append(
            CheckFinding(
                rule_id="overexposed_frame",
                category="vision",
                severity="fail",
                summary_zh=f"相机 {short_cam} 严重过曝白屏（亮度 {max_mean:.1f}）",
                summary_en=f"Camera {short_cam} severe overexposure (luma {max_mean:.1f})",
                metrics={"camera": short_cam, "max_luma": round(max_mean, 2)},
            )
        )
        return findings

    if len(lumas) >= 3 and arm_moving:
        pair_diffs = [np.abs(lumas[i + 1] - lumas[i]) for i in range(len(lumas) - 1)]
        frozen_pairs = sum(
            1
            for diff in pair_diffs
            if float(np.mean(diff)) < 0.18 and float(np.percentile(diff, 99.5)) < 4.0
        )
        frozen_ratio = frozen_pairs / float(len(pair_diffs))
        if frozen_ratio >= th.freeze_ratio_fail:
            findings.append(
                CheckFinding(
                    rule_id="frozen_camera",
                    category="vision",
                    severity="fail",
                    summary_zh=f"相机 {short_cam} 画面疑似冻帧（机械臂在动但画面静止）",
                    summary_en=f"Camera {short_cam} appears frozen while robot moves",
                    metrics={"camera": short_cam, "frozen_ratio": round(frozen_ratio, 3)},
                )
            )

    occ = _block_occlusion_ratio(lumas)
    if occ >= th.occlusion_block_fail:
        findings.append(
            CheckFinding(
                rule_id="camera_occlusion",
                category="vision",
                severity="fail",
                summary_zh=f"相机 {short_cam} 镜头疑似大面积遮挡（{occ * 100:.0f}% 区域受阻）",
                summary_en=f"Camera {short_cam} heavy occlusion ({occ * 100:.0f}% blocks)",
                metrics={"camera": short_cam, "occlusion_ratio": round(occ, 3)},
            )
        )
    elif occ >= th.occlusion_block_warn:
        findings.append(
            CheckFinding(
                rule_id="camera_partial_occlusion",
                category="vision",
                severity="warn",
                summary_zh=f"相机 {short_cam} 边缘存在局部遮挡（{occ * 100:.0f}%）",
                summary_en=f"Camera {short_cam} partial occlusion ({occ * 100:.0f}%)",
                metrics={"camera": short_cam, "occlusion_ratio": round(occ, 3)},
            )
        )

    med_lap = float(np.median([_laplacian_var(g) for g in lumas]))
    if med_lap < th.blur_lap_fail:
        findings.append(
            CheckFinding(
                rule_id="camera_blur",
                category="vision",
                severity="fail",
                summary_zh=f"相机 {short_cam} 画面严重失焦模糊（清晰度 {med_lap:.1f}）",
                summary_en=f"Camera {short_cam} severely blurred (sharpness {med_lap:.1f})",
                metrics={"camera": short_cam, "laplacian_var": round(med_lap, 2)},
            )
        )
    elif med_lap < th.blur_lap_warn:
        findings.append(
            CheckFinding(
                rule_id="camera_soft_focus",
                category="vision",
                severity="warn",
                summary_zh=f"相机 {short_cam} 画面略偏模糊（清晰度 {med_lap:.1f}）",
                summary_en=f"Camera {short_cam} soft focus (sharpness {med_lap:.1f})",
                metrics={"camera": short_cam, "laplacian_var": round(med_lap, 2)},
            )
        )
    return findings


def check_vision_quality(sample: EpisodeSample, th: QCThresholds) -> list[CheckFinding]:
    """Check 2: run fast pure-NumPy visual checks over all sampled cameras."""
    findings: list[CheckFinding] = []
    moving = _arm_is_moving(sample)
    keys = sample.camera_keys or tuple(sample.sampled_frames.keys())
    for cam_key in keys:
        frames = sample.sampled_frames.get(cam_key, [])
        findings.extend(_check_single_camera(cam_key, frames, moving, th))
    return findings
