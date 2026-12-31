"""Three-tier physical workspace XY coordinate resolver for live desk coverage heatmaps."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .types import CoordMode, EpisodeSample

_XY_X_RE = re.compile(r"(?:^|[._/\-])(?:ee|eef|tcp|pos|xyz)?[._\-]?x$", re.IGNORECASE)
_XY_Y_RE = re.compile(r"(?:^|[._/\-])(?:ee|eef|tcp|pos|xyz)?[._\-]?y$", re.IGNORECASE)


@dataclass(frozen=True)
class DeskBounds:
    """Operator-calibrated 4-corner physical workspace envelope in raw (u, v) space."""

    front_left: tuple[float, float]
    front_right: tuple[float, float]
    back_left: tuple[float, float]
    back_right: tuple[float, float]

    def to_dict(self) -> dict[str, list[float]]:
        return {
            "front_left": [float(self.front_left[0]), float(self.front_left[1])],
            "front_right": [float(self.front_right[0]), float(self.front_right[1])],
            "back_left": [float(self.back_left[0]), float(self.back_left[1])],
            "back_right": [float(self.back_right[0]), float(self.back_right[1])],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DeskBounds:
        return cls(
            front_left=(float(data["front_left"][0]), float(data["front_left"][1])),
            front_right=(float(data["front_right"][0]), float(data["front_right"][1])),
            back_left=(float(data["back_left"][0]), float(data["back_left"][1])),
            back_right=(float(data["back_right"][0]), float(data["back_right"][1])),
        )

    def normalize(self, uv: np.ndarray) -> np.ndarray:
        """Map raw (u, v) samples into normalized [0, 1] x [0, 1] desk coordinates."""
        pts = np.asarray(
            [self.front_left, self.front_right, self.back_left, self.back_right],
            dtype=np.float64,
        )
        u_min, v_min = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
        u_max, v_max = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
        u_span = max(u_max - u_min, 1e-4)
        v_span = max(v_max - v_min, 1e-4)
        norm_x = np.clip((uv[:, 0] - u_min) / u_span, 0.0, 1.0)
        norm_y = np.clip((uv[:, 1] - v_min) / v_span, 0.0, 1.0)
        return np.column_stack([norm_x, norm_y])


def load_desk_bounds(path: Path) -> DeskBounds | None:
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "front_left" in raw:
            return DeskBounds.from_dict(raw)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def save_desk_bounds(path: Path, bounds: DeskBounds) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(bounds.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _find_explicit_xy(state: np.ndarray, joint_names: tuple[str, ...]) -> np.ndarray | None:
    if not joint_names or len(joint_names) != state.shape[1]:
        return None
    x_idx = next((i for i, n in enumerate(joint_names) if _XY_X_RE.search(n)), None)
    y_idx = next((i for i, n in enumerate(joint_names) if _XY_Y_RE.search(n)), None)
    if x_idx is None or y_idx is None or x_idx == y_idx:
        return None
    return np.column_stack([state[:, x_idx], state[:, y_idx]])


def _planar_fk(
    pan: np.ndarray, shoulder: np.ndarray, elbow: np.ndarray, l1: float, l2: float
) -> np.ndarray:
    reach = l1 * np.cos(shoulder) + l2 * np.cos(shoulder + elbow)
    x = reach * np.sin(pan)
    y = reach * np.cos(pan)
    return np.column_stack([x, y])


def _normalize_angles_rad(arr: np.ndarray) -> np.ndarray:
    """Convert degrees to radians automatically when joint magnitudes exceed 2*pi."""
    if arr.size > 0 and float(np.max(np.abs(arr))) > 6.5:
        return np.deg2rad(arr)
    return arr


def _try_builtin_fk(sample: EpisodeSample, state: np.ndarray) -> np.ndarray | None:
    rt = sample.robot_type.lower()
    names = tuple(n.lower() for n in sample.joint_names)
    d = state.shape[1]

    is_so = any(k in rt for k in ("so100", "so101", "so_arm", "so-100", "so-101")) or (
        d >= 5
        and any("shoulder_pan" in n for n in names)
        and any("shoulder_lift" in n for n in names)
        and any("elbow_flex" in n for n in names)
    )
    if is_so and d >= 3:
        q = _normalize_angles_rad(state[:, :3])
        return _planar_fk(q[:, 0], q[:, 1], q[:, 2], l1=0.116, l2=0.135)

    is_franka = (
        "franka" in rt
        or "panda" in rt
        or (d >= 7 and any("panda_joint1" in n for n in names))
    )
    if is_franka and d >= 4:
        q = _normalize_angles_rad(state[:, :4])
        return _planar_fk(q[:, 0], q[:, 1], q[:, 3], l1=0.316, l2=0.384)

    is_aloha = "aloha" in rt or (d >= 12 and any("waist" in n for n in names))
    if is_aloha and d >= 10:
        q = _normalize_angles_rad(state)
        left_xy = _planar_fk(q[:, 0], q[:, 1], q[:, 2], l1=0.25, l2=0.25)
        right_xy = _planar_fk(q[:, 7], q[:, 8], q[:, 9], l1=0.25, l2=0.25)
        l_move = float(np.sum(np.abs(np.diff(left_xy, axis=0))))
        r_move = float(np.sum(np.abs(np.diff(right_xy, axis=0))))
        return left_xy if l_move >= r_move else right_xy

    return None


def raw_polar_uv(state: np.ndarray) -> np.ndarray:
    """Fallback physical pan/reach proxy from base joint and secondary extension joints."""
    if state.shape[1] == 1:
        return np.column_stack([state[:, 0], np.zeros(state.shape[0], dtype=np.float64)])
    pan = state[:, 0]
    reach = np.mean(state[:, 1 : min(4, state.shape[1])], axis=1)
    return np.column_stack([pan, reach])


def extract_desk_xy(
    sample: EpisodeSample, *, desk_bounds: DeskBounds | None = None
) -> tuple[np.ndarray, CoordMode]:
    """Resolve physical 2D workspace coordinates using the 3-tier fallback ladder."""
    state = np.asarray(sample.state, dtype=np.float64)
    if state.ndim == 1:
        state = state[:, None]
    if state.shape[0] == 0 or state.shape[1] == 0:
        return np.zeros((0, 2), dtype=np.float64), "polar_sector"

    explicit = _find_explicit_xy(state, sample.joint_names)
    if explicit is not None:
        return explicit, "explicit_xy"

    if desk_bounds is not None:
        return desk_bounds.normalize(raw_polar_uv(state)), "desk_calibrated"

    fk = _try_builtin_fk(sample, state)
    if fk is not None:
        return fk, "builtin_fk"

    return raw_polar_uv(state), "polar_sector"
