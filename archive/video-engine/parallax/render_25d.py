import math
from pathlib import Path
import subprocess
import sys
import cv2
import numpy as np
from PIL import Image
from rembg import new_session, remove

_REMBG_SESSION = None


def _get_session():
    global _REMBG_SESSION
    if _REMBG_SESSION is None:
        _REMBG_SESSION = new_session("u2net")
    return _REMBG_SESSION


def _fit_vertical_1080x1920(bgr: np.ndarray) -> np.ndarray:
    target_w, target_h = 1080, 1920
    h, w = bgr.shape[:2]
    scale = max(target_w / w, target_h / h)
    resized = cv2.resize(bgr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_LANCZOS4)
    rh, rw = resized.shape[:2]
    x0 = max(0, (rw - target_w) // 2)
    y0 = max(0, (rh - target_h) // 2)
    return resized[y0 : y0 + target_h, x0 : x0 + target_w]


def render_25d_parallax_clip(
    image_path: Path,
    output_mp4: Path,
    duration_sec: float = 3.0,
    motion_preset: str = "zoom_in",
    fps: int = 30,
) -> None:
    raw_bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if raw_bgr is None:
        raise ValueError(f"Failed to read image: {image_path}")

    base_bgr = _fit_vertical_1080x1920(raw_bgr)
    base_rgb = cv2.cvtColor(base_bgr, cv2.COLOR_BGR2RGB)

    fg_rgba = np.array(remove(Image.fromarray(base_rgb), session=_get_session()))
    alpha = fg_rgba[:, :, 3].astype(np.float32) / 255.0
    fg_bgr = cv2.cvtColor(fg_rgba[:, :, :3], cv2.COLOR_RGB2BGR)

    inpaint_mask = ((alpha > 0.15).astype(np.uint8)) * 255
    inpaint_mask = cv2.dilate(inpaint_mask, np.ones((21, 21), np.uint8), iterations=1)
    bg_inpainted = cv2.inpaint(base_bgr, inpaint_mask, 12, cv2.INPAINT_TELEA)
    bg_soft = cv2.GaussianBlur(bg_inpainted, (5, 5), 0)

    h, w = 1920, 1080
    total_frames = max(30, int(round(duration_sec * fps)))

    rng = np.random.default_rng(abs(hash(image_path.name)) % (2**31))
    num_particles = 28
    px = rng.uniform(0, w, num_particles)
    py = rng.uniform(0, h, num_particles)
    pspeed = rng.uniform(1.2, 3.2, num_particles)
    psize = rng.integers(2, 6, num_particles)

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "bgr24",
        "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "18",
        str(output_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None

    try:
        for f_idx in range(total_frames):
            t = f_idx / max(1, total_frames - 1)
            if motion_preset == "zoom_out":
                bg_scale, fg_scale, dx_bg, dx_fg = 1.12 - 0.06 * t, 1.22 - 0.14 * t, 0.0, 0.0
            elif motion_preset == "pan_left":
                bg_scale, fg_scale, dx_bg, dx_fg = 1.09, 1.16, 18.0 * (1.0 - 2.0 * t), -32.0 * (1.0 - 2.0 * t)
            elif motion_preset == "pan_right":
                bg_scale, fg_scale, dx_bg, dx_fg = 1.09, 1.16, -18.0 * (1.0 - 2.0 * t), 32.0 * (1.0 - 2.0 * t)
            else:
                bg_scale, fg_scale, dx_bg, dx_fg = 1.04 + 0.06 * t, 1.06 + 0.14 * t, 0.0, 0.0

            dy_fg = math.sin(t * math.pi * 2.0) * 8.0
            m_bg = np.float32([[bg_scale, 0, (1 - bg_scale) * (w / 2.0) + dx_bg], [0, bg_scale, (1 - bg_scale) * (h / 2.0)]])
            m_fg = np.float32([[fg_scale, 0, (1 - fg_scale) * (w / 2.0) + dx_fg], [0, fg_scale, (1 - fg_scale) * (h / 2.0) + dy_fg]])

            frame_bg = cv2.warpAffine(bg_soft, m_bg, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
            frame_fg = cv2.warpAffine(fg_bgr, m_fg, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
            frame_a = cv2.warpAffine(alpha, m_fg, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)[:, :, None]

            composited = (frame_fg.astype(np.float32) * frame_a + frame_bg.astype(np.float32) * (1.0 - frame_a)).astype(np.uint8)
            for i in range(num_particles):
                cy = int((py[i] - f_idx * pspeed[i]) % h)
                cx = int((px[i] + math.sin(f_idx * 0.05 + i) * 12) % w)
                cv2.circle(composited, (cx, cy), int(psize[i]), (220, 240, 255), -1)

            proc.stdin.write(composited.tobytes())
    finally:
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("FFmpeg 2.5D pipe failed")