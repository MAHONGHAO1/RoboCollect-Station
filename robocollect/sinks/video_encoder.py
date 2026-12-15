"""Streaming PyAV H.264 video encoder and O(1)-memory strided RGB image statistics."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

import av
import numpy as np


class RunningImageStats:
    """O(1)-memory strided channel statistics for LeRobot episodes_stats.jsonl."""

    def __init__(self) -> None:
        self.count = 0
        self.c_min = np.full(3, np.inf, dtype=np.float64)
        self.c_max = np.full(3, -np.inf, dtype=np.float64)
        self.c_sum = np.zeros(3, dtype=np.float64)
        self.c_sq = np.zeros(3, dtype=np.float64)

    def update(self, rgb: np.ndarray) -> None:
        sampled = rgb[::4, ::4].astype(np.float32) * (1.0 / 255.0)
        pixels = sampled.reshape(-1, 3)
        self.c_min = np.minimum(self.c_min, pixels.min(axis=0))
        self.c_max = np.maximum(self.c_max, pixels.max(axis=0))
        self.c_sum += pixels.mean(axis=0, dtype=np.float64)
        self.c_sq += np.mean(pixels * pixels, axis=0, dtype=np.float64)
        self.count += 1

    def finalize(self) -> dict[str, Any]:
        if self.count == 0:
            zeros = [[[0.0]], [[0.0]], [[0.0]]]
            return {"min": zeros, "max": zeros, "mean": zeros, "std": zeros, "count": [0]}
        mean = self.c_sum / float(self.count)
        var = np.maximum(0.0, (self.c_sq / float(self.count)) - mean * mean)
        std = np.sqrt(var)
        return {
            "min": [[[float(v)]] for v in self.c_min],
            "max": [[[float(v)]] for v in self.c_max],
            "mean": [[[float(v)]] for v in mean],
            "std": [[[float(v)]] for v in std],
            "count": [int(self.count)],
        }


class CameraEncoder:
    """Streaming PyAV H.264 encoder with explicit monotonic PTS and fixed 1/fps time_base."""

    def __init__(self, output_path: Path, width: int, height: int, fps: int) -> None:
        self._container = av.open(str(output_path), mode="w", format="mp4")
        self.codec_name = "h264"
        try:
            stream = self._container.add_stream("libx264", rate=fps)
            stream.options = {"preset": "ultrafast", "crf": "23"}
        except Exception:
            self.codec_name = "mpeg4"
            stream = self._container.add_stream("mpeg4", rate=fps)
        stream.width = int(width)
        stream.height = int(height)
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, int(fps))
        self._stream = stream
        self.frames_written = 0
        self._closed = False

    def write_frame(self, rgb: np.ndarray) -> None:
        frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
        frame.pts = self.frames_written
        for packet in self._stream.encode(frame):
            self._container.mux(packet)
        self.frames_written += 1

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for packet in self._stream.encode():
            self._container.mux(packet)
        self._container.close()
