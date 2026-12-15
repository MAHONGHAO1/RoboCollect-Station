"""On-demand downsampled JPEG encoder for WebSocket cockpit preview streams."""

from __future__ import annotations

import io

from PIL import Image

from ..adapters.protocol import CapturedStep


def encode_preview_jpegs(
    step: CapturedStep | None,
    *,
    max_width: int = 384,
    quality: int = 72,
) -> dict[str, bytes]:
    """Encode camera RGB arrays into compact JPEG bytes strictly when a viewer subscribes."""
    if step is None:
        return {}
    encoded: dict[str, bytes] = {}
    for cam_key, rgb in step.images.items():
        img = Image.fromarray(rgb)
        if img.width > max_width:
            new_h = max(1, int(img.height * (max_width / float(img.width))))
            img = img.resize((max_width, new_h), Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        encoded[cam_key] = buf.getvalue()
    return encoded
