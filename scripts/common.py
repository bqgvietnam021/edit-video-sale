import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

DEFAULT_CACHE_ROOT = Path(r"D:\Tool\temp\edit_video_sale_cache")
DEFAULT_FONTS_DIR = Path(r"D:\Tool\AutoVideoEditor\assets\fonts")
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".m4v"}
VALID_ICONS = {"bolt", "gear", "gauge", "blade", "layers", "leaf", "factory", "shield", "chat"}
AUDIO_SAMPLE_RATE = 48000
VALID_VOICE_PROFILES = {"clarity", "noisy", "raw"}


def _find_tool(name: str) -> str:
    env_bin = os.environ.get("FFMPEG_BIN", "").strip()
    candidates = []
    if env_bin:
        p = Path(env_bin)
        candidates.append(p / f"{name}.exe" if p.is_dir() else p)
    candidates.extend([
        Path(r"D:\Tool\AutoVideoEditor\bin") / f"{name}.exe",
        Path(r"D:\PhanHoangDuc\app-edit-video-auto\bin") / f"{name}.exe",
    ])
    for c in candidates:
        if c.exists():
            return str(c)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Cannot locate {name}.exe (checked FFMPEG_BIN, AutoVideoEditor/bin, PATH)")


def find_ffmpeg() -> str:
    return _find_tool("ffmpeg")


def find_ffprobe() -> str:
    return _find_tool("ffprobe")


def find_fonts_dir() -> Path:
    if DEFAULT_FONTS_DIR.exists():
        return DEFAULT_FONTS_DIR
    alt = Path(r"D:\PhanHoangDuc\app-edit-video-auto\assets\fonts")
    if alt.exists():
        return alt
    raise FileNotFoundError("Cannot locate fonts directory (BeVietnamPro-ExtraBold.ttf)")


def has_nvenc(ffmpeg_bin: str) -> bool:
    res = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-encoders"],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return "h264_nvenc" in res.stdout


def probe_media(path: str | Path) -> dict:
    ffprobe = find_ffprobe()
    res = subprocess.run([
        ffprobe, "-v", "error",
        "-show_entries", "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt,sample_rate,channels:stream_tags=rotate:stream_side_data=rotation",
        "-of", "json", str(path)
    ], capture_output=True, text=True, check=True, encoding="utf-8", errors="replace")
    data = json.loads(res.stdout)
    fmt = data.get("format", {})
    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)

    rot = 0
    if v_stream.get("tags", {}).get("rotate"):
        try:
            rot = int(float(v_stream["tags"]["rotate"]))
        except ValueError:
            pass
    for sd in v_stream.get("side_data_list", []):
        if "rotation" in sd:
            try:
                rot = int(float(sd["rotation"]))
            except ValueError:
                pass

    w = int(v_stream.get("width", 0))
    h = int(v_stream.get("height", 0))
    disp_w, disp_h = (h, w) if abs(rot) in (90, 270) else (w, h)

    return {
        "duration": float(fmt.get("duration", 0.0)),
        "size_bytes": int(fmt.get("size", 0)),
        "width": w,
        "height": h,
        "disp_w": disp_w,
        "disp_h": disp_h,
        "rotation": rot,
        "fps": v_stream.get("r_frame_rate", "30/1"),
        "pix_fmt": v_stream.get("pix_fmt", ""),
        "video_codec": v_stream.get("codec_name", ""),
        "has_audio": a_stream is not None,
        "audio_codec": a_stream.get("codec_name", "") if a_stream else "",
        "sample_rate": int(a_stream.get("sample_rate", 0)) if a_stream and a_stream.get("sample_rate") else 0,
        "channels": int(a_stream.get("channels", 0)) if a_stream and a_stream.get("channels") else 0,
    }


def detect_silences(video_path: str | Path, noise_db: float = -30.0, min_dur: float = 0.18) -> dict:
    ffmpeg = find_ffmpeg()
    info = probe_media(video_path)
    dur = info["duration"]
    res = subprocess.run([
        ffmpeg, "-vn", "-i", str(video_path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
        "-f", "null", "-"
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")

    silences = []
    cur_start = None
    for line in res.stderr.splitlines():
        m_st = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_st:
            cur_start = float(m_st.group(1))
        m_end = re.search(r"silence_end:\s*([0-9.]+)\s*\|\s*silence_duration:\s*([0-9.]+)", line)
        if m_end and cur_start is not None:
            silences.append({
                "start": round(cur_start, 3),
                "end": round(float(m_end.group(1)), 3),
                "duration": round(float(m_end.group(2)), 3),
            })
            cur_start = None

    rec_end = dur
    if silences and silences[-1]["end"] >= dur - 0.15 and silences[-1]["duration"] >= 1.0:
        rec_end = round(silences[-1]["start"] + 0.10, 2)

    return {
        "duration": round(dur, 3),
        "recommended_end_sec": rec_end,
        "silences": silences,
    }


def draw_vector_icon(draw: ImageDraw.ImageDraw, kind: str, cx: int, cy: int, s: int, col=(17, 24, 39, 255)):
    if kind == "bolt":
        pts = [
            (cx + int(0.12 * s), cy - int(0.88 * s)),
            (cx - int(0.55 * s), cy + int(0.08 * s)),
            (cx - int(0.02 * s), cy + int(0.08 * s)),
            (cx - int(0.18 * s), cy + int(0.88 * s)),
            (cx + int(0.58 * s), cy - int(0.10 * s)),
            (cx + int(0.04 * s), cy - int(0.10 * s)),
        ]
        draw.polygon(pts, fill=col)
    elif kind == "gear":
        r_out, r_mid = int(0.76 * s), int(0.54 * s)
        for i in range(8):
            ang = i * math.pi / 4.0
            da = 0.22
            pts = [
                (cx + int(r_mid * math.cos(ang - da)), cy + int(r_mid * math.sin(ang - da))),
                (cx + int(r_out * math.cos(ang - da * 0.65)), cy + int(r_out * math.sin(ang - da * 0.65))),
                (cx + int(r_out * math.cos(ang + da * 0.65)), cy + int(r_out * math.sin(ang + da * 0.65))),
                (cx + int(r_mid * math.cos(ang + da)), cy + int(r_mid * math.sin(ang + da))),
            ]
            draw.polygon(pts, fill=col)
        r_ring, r_hole = int(0.58 * s), int(0.24 * s)
        draw.ellipse([cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring], fill=col)
        draw.ellipse([cx - r_hole, cy - r_hole, cx + r_hole, cy + r_hole], fill=(255, 214, 10, 255))
    elif kind == "gauge":
        r = int(0.76 * s)
        draw.arc([cx - r, cy - r + int(0.15 * s), cx + r, cy + r + int(0.15 * s)],
                 start=190, end=350, fill=col, width=max(6, int(0.18 * s)))
        draw.line([(cx, cy + int(0.20 * s)), (cx + int(0.52 * s), cy - int(0.40 * s))],
                  fill=col, width=max(6, int(0.16 * s)))
        r_dot = int(0.16 * s)
        draw.ellipse([cx - r_dot, cy + int(0.20 * s) - r_dot, cx + r_dot, cy + int(0.20 * s) + r_dot], fill=col)
    elif kind == "blade":
        for i in range(3):
            ang = i * (2 * math.pi / 3) - math.pi / 2
            pts = [
                (cx, cy),
                (cx + int(0.80 * s * math.cos(ang - 0.25)), cy + int(0.80 * s * math.sin(ang - 0.25))),
                (cx + int(0.82 * s * math.cos(ang + 0.12)), cy + int(0.82 * s * math.sin(ang + 0.12))),
            ]
            draw.polygon(pts, fill=col)
        r_dot = int(0.18 * s)
        draw.ellipse([cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot], fill=(255, 214, 10, 255))
    elif kind == "layers":
        for dy in (-int(0.44 * s), 0, int(0.44 * s)):
            pts = [
                (cx, cy + dy - int(0.24 * s)),
                (cx + int(0.78 * s), cy + dy),
                (cx, cy + dy + int(0.24 * s)),
                (cx - int(0.78 * s), cy + dy),
            ]
            draw.polygon(pts, fill=col)
    elif kind == "leaf":
        pts = [
            (cx - int(0.65 * s), cy + int(0.55 * s)),
            (cx - int(0.50 * s), cy - int(0.40 * s)),
            (cx + int(0.65 * s), cy - int(0.65 * s)),
            (cx + int(0.45 * s), cy + int(0.40 * s)),
        ]
        draw.polygon(pts, fill=col)
        draw.line([(cx - int(0.62 * s), cy + int(0.52 * s)), (cx + int(0.35 * s), cy - int(0.35 * s))],
                  fill=(255, 214, 10, 255), width=max(4, int(0.10 * s)))
    elif kind == "factory":
        pts = [
            (cx - int(0.75 * s), cy + int(0.62 * s)),
            (cx - int(0.75 * s), cy - int(0.22 * s)),
            (cx - int(0.25 * s), cy - int(0.60 * s)),
            (cx - int(0.25 * s), cy - int(0.22 * s)),
            (cx + int(0.25 * s), cy - int(0.60 * s)),
            (cx + int(0.25 * s), cy - int(0.22 * s)),
            (cx + int(0.75 * s), cy - int(0.60 * s)),
            (cx + int(0.75 * s), cy + int(0.62 * s)),
        ]
        draw.polygon(pts, fill=col)
    elif kind == "shield":
        pts = [
            (cx, cy - int(0.78 * s)),
            (cx + int(0.66 * s), cy - int(0.48 * s)),
            (cx + int(0.56 * s), cy + int(0.25 * s)),
            (cx, cy + int(0.80 * s)),
            (cx - int(0.56 * s), cy + int(0.25 * s)),
            (cx - int(0.66 * s), cy - int(0.48 * s)),
        ]
        draw.polygon(pts, fill=col)
        draw.line([
            (cx - int(0.26 * s), cy + int(0.02 * s)),
            (cx - int(0.04 * s), cy + int(0.24 * s)),
            (cx + int(0.32 * s), cy - int(0.20 * s)),
        ], fill=(255, 214, 10, 255), width=max(5, int(0.14 * s)))
    elif kind == "chat":
        r = int(0.68 * s)
        draw.rounded_rectangle([cx - r, cy - int(0.54 * s), cx + r, cy + int(0.42 * s)],
                               radius=int(0.22 * s), fill=col)
        draw.polygon([
            (cx - int(0.28 * s), cy + int(0.38 * s)),
            (cx - int(0.48 * s), cy + int(0.74 * s)),
            (cx + int(0.02 * s), cy + int(0.38 * s)),
        ], fill=col)


def render_hud_card_img(
    icon_kind: str,
    kicker: str,
    hero: str,
    font_bold_path: str,
    font_extrabold_path: str,
    x_left: int = 320,
    max_w: int = 670,
) -> Image.Image:
    W2, H2 = 2160, 320
    img = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    f_kick = ImageFont.truetype(font_bold_path, 38)
    hero_sz = 62
    f_hero = ImageFont.truetype(font_extrabold_path, hero_sz)

    icon_box, pad_l, gap, pad_r = 148, 30, 28, 36
    max_card_w = max_w * 2
    max_text_w = max_card_w - (pad_l + icon_box + gap + pad_r)
    while hero_sz > 40 and f_hero.getlength(hero) > max_text_w:
        hero_sz -= 4
        f_hero = ImageFont.truetype(font_extrabold_path, hero_sz)

    text_w = max(f_kick.getlength(kicker), f_hero.getlength(hero))
    card_w = int(min(max_card_w, pad_l + icon_box + gap + text_w + pad_r))
    card_h = 228  # 114px at 1x
    x0 = x_left * 2
    y0 = 24
    x1, y1 = x0 + card_w, y0 + card_h

    sh = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + 14, x1, y1 + 14], radius=40, fill=(0, 0, 0, 175))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=16))
    img = Image.alpha_composite(img, sh)

    card = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    d_card = ImageDraw.Draw(card)
    d_card.rounded_rectangle([x0, y0, x1, y1], radius=40, fill=(15, 23, 42, 236))
    d_card.rounded_rectangle([x0 + 6, y0 + 5, x1 - 6, y0 + 80], radius=34, fill=(255, 255, 255, 16))
    d_card.rounded_rectangle([x0, y0, x1, y1], radius=40, outline=(250, 204, 21, 255), width=5)

    ix0 = x0 + pad_l
    iy0 = y0 + (card_h - icon_box) // 2
    d_card.rounded_rectangle([ix0, iy0, ix0 + icon_box, iy0 + icon_box], radius=30, fill=(255, 214, 10, 255))
    draw_vector_icon(d_card, icon_kind, ix0 + icon_box // 2, iy0 + icon_box // 2, 62, col=(17, 24, 39, 255))

    tx = ix0 + icon_box + gap
    d_card.text((tx, y0 + 40), kicker, font=f_kick, fill=(250, 204, 21, 255), anchor="lt")
    hero_y = y0 + 106 + (62 - hero_sz) // 2
    d_card.text((tx, hero_y), hero, font=f_hero, fill=(255, 255, 255, 255), anchor="lt")

    img = Image.alpha_composite(img, card)
    return img.resize((1080, 160), Image.Resampling.LANCZOS)


def render_cta_card_img(line1: str, line2: str, font_extrabold_path: str, center_x: int = 475) -> Image.Image:
    W2, H2 = 2160, 440
    img = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    f_cta = ImageFont.truetype(font_extrabold_path, 70)

    card_w, card_h = 1480, 260
    x0 = center_x * 2 - card_w // 2
    y0 = (H2 - card_h) // 2
    x1, y1 = x0 + card_w, y0 + card_h

    sh = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([x0, y0 + 16, x1, y1 + 16], radius=52, fill=(0, 0, 0, 185))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=22))
    img = Image.alpha_composite(img, sh)

    card = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    d_c = ImageDraw.Draw(card)
    d_c.rounded_rectangle([x0, y0, x1, y1], radius=52, fill=(255, 214, 10, 255))
    d_c.rounded_rectangle([x0, y0, x1, y1], radius=52, outline=(255, 255, 255, 230), width=6)

    ix0, iy0 = x0 + 44, y0 + (card_h - 168) // 2
    d_c.rounded_rectangle([ix0, iy0, ix0 + 168, iy0 + 168], radius=36, fill=(17, 24, 39, 255))
    draw_vector_icon(d_c, "chat", ix0 + 84, iy0 + 84, 70, col=(255, 214, 10, 255))

    tx = ix0 + 168 + 44
    d_c.text((tx, y0 + 46), line1, font=f_cta, fill=(17, 24, 39, 255), anchor="lt")
    d_c.text((tx, y0 + 134), line2, font=f_cta, fill=(17, 24, 39, 255), anchor="lt")

    img = Image.alpha_composite(img, card)
    return img.resize((1080, 220), Image.Resampling.LANCZOS)


def render_karaoke_strip_img(
    words: list[str],
    active_idx: int,
    font_extrabold_path: str,
    font_size: int = 66,
    center_x: int = 500,
    bottom_y: int = 280,
    max_width: int = 840,
    max_words: int = 5,
    active_bg: tuple = (255, 214, 10, 255),
    active_fg: tuple = (17, 24, 39, 255),
) -> Image.Image:
    assert 1 <= len(words) <= max_words, f"Chunk exceeds max_words={max_words}: {words}"
    W, H = 1080, 300
    font = ImageFont.truetype(font_extrabold_path, font_size)
    ascent, descent = font.getmetrics()
    line_h = ascent + descent
    pad_x, pad_y = 18, 10
    radius, word_gap, line_gap = 16, 20, 22

    def line_width(w_list):
        if not w_list:
            return 0
        return sum(font.getlength(w) for w in w_list) + word_gap * (len(w_list) - 1) + pad_x * 2

    if line_width(words) <= max_width or len(words) <= 2:
        lines = [(0, words)]
    else:
        split_at = (len(words) + 1) // 2
        lines = [(0, words[:split_at]), (split_at, words[split_at:])]

    shadow_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_sh = ImageDraw.Draw(shadow_layer)
    fg_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_fg = ImageDraw.Draw(fg_layer)

    num_lines = len(lines)
    total_block_h = num_lines * (line_h + pad_y * 2) + (num_lines - 1) * line_gap
    top_start = bottom_y - total_block_h

    for line_i, (start_word_idx, w_list) in enumerate(lines):
        widths = [font.getlength(w) for w in w_list]
        slots = []
        for local_i, w in enumerate(w_list):
            g_idx = start_word_idx + local_i
            extra = pad_x * 2 if g_idx == active_idx else 0
            slots.append((g_idx, w, widths[local_i], extra))

        row_w = sum(s[2] + s[3] for s in slots) + word_gap * (len(slots) - 1)
        cur_x = center_x - row_w / 2.0
        box_top = top_start + line_i * (line_h + pad_y * 2 + line_gap)
        box_bot = box_top + line_h + pad_y * 2
        baseline_y = box_top + pad_y + ascent

        for g_idx, w, tw, _ in slots:
            if g_idx == active_idx:
                bx0, bx1 = cur_x, cur_x + tw + pad_x * 2
                draw_sh.rounded_rectangle([bx0, box_top + 6, bx1, box_bot + 6],
                                          radius=radius, fill=(0, 0, 0, 175))
                draw_fg.rounded_rectangle([bx0, box_top, bx1, box_bot],
                                          radius=radius, fill=active_bg)
                draw_fg.text((bx0 + pad_x, baseline_y), w, font=font, fill=active_fg, anchor="ls")
                cur_x = bx1 + word_gap
            else:
                tx = cur_x
                draw_sh.text((tx, baseline_y + 4), w, font=font, fill=(0, 0, 0, 200),
                             stroke_width=7, stroke_fill=(0, 0, 0, 200), anchor="ls")
                draw_fg.text((tx, baseline_y), w, font=font, fill=(255, 255, 255, 255),
                             stroke_width=6, stroke_fill=(0, 0, 0, 255), anchor="ls")
                cur_x += tw + word_gap

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=4))
    return Image.alpha_composite(shadow_layer, fg_layer)


def scale_alpha(img: Image.Image, factor: float) -> Image.Image:
    if factor >= 0.999:
        return img
    out = img.copy()
    r, g, b, a = out.split()
    a = a.point(lambda v: int(round(v * factor)))
    return Image.merge("RGBA", (r, g, b, a))


def measure_ebur128(
    media_path: str | Path,
    start_sec: float | None = None,
    dur_sec: float | None = None,
    pre_af: str | None = None,
) -> dict:
    """Measure EBU R128 loudness, true peak, and noise floor estimate via FFmpeg."""
    ffmpeg = find_ffmpeg()
    cmd = [ffmpeg, "-hide_banner", "-vn"]
    if start_sec is not None:
        cmd.extend(["-ss", f"{start_sec:.3f}"])
    if dur_sec is not None:
        cmd.extend(["-t", f"{dur_sec:.3f}"])
    af = f"{pre_af},ebur128=peak=true" if pre_af else "ebur128=peak=true"
    cmd.extend(["-i", str(media_path), "-af", af, "-f", "null", "-"])
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    stderr = res.stderr

    # Parse Summary block (last occurrence)
    def _last_float(pattern: str, default: float) -> float:
        matches = re.findall(pattern, stderr)
        if not matches:
            return default
        try:
            return float(matches[-1])
        except ValueError:
            return default

    integrated_lufs = _last_float(r"Integrated loudness:\s*\r?\n\s*I:\s*([-\d.]+)\s*LUFS", -70.0)
    lra = _last_float(r"Loudness range:\s*\r?\n\s*LRA:\s*([-\d.]+)\s*LU", 0.0)
    lra_low = _last_float(r"LRA low:\s*([-\d.]+)\s*LUFS", -70.0)
    lra_high = _last_float(r"LRA high:\s*([-\d.]+)\s*LUFS", -70.0)
    true_peak_dbtp = _last_float(r"True peak:\s*\r?\n\s*Peak:\s*([-\d.]+)\s*dBFS", -70.0)

    momentary_vals = []
    for m in re.finditer(r"\bM:\s*([-\d.]+)", stderr):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        if val > -65.0:
            momentary_vals.append(val)

    if len(momentary_vals) >= 5:
        momentary_vals.sort()
        idx_10 = max(0, int(0.10 * (len(momentary_vals) - 1)))
        noise_floor_lufs = round(momentary_vals[idx_10], 1)
    else:
        noise_floor_lufs = -60.0

    estimated_snr_db = round(integrated_lufs - noise_floor_lufs, 1)
    return {
        "integrated_lufs": round(integrated_lufs, 1),
        "lra": round(lra, 1),
        "lra_low": round(lra_low, 1),
        "lra_high": round(lra_high, 1),
        "true_peak_dbtp": round(true_peak_dbtp, 1),
        "noise_floor_lufs": noise_floor_lufs,
        "estimated_snr_db": estimated_snr_db,
    }


def measure_channel_balance(media_path: str | Path, dur_sec: float | None = None) -> dict:
    """Detect stereo channel imbalance or single-channel mic capture."""
    ffmpeg = find_ffmpeg()
    info = probe_media(media_path)
    channels = int(info.get("channels", 2))

    cmd = [ffmpeg, "-hide_banner", "-vn"]
    if dur_sec is not None:
        cmd.extend(["-t", f"{dur_sec:.3f}"])
    cmd.extend([
        "-i", str(media_path),
        "-af", "astats=reset=0:measure_overall=RMS_level+Peak_level",
        "-f", "null", "-",
    ])
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")

    ch_rms: dict[int, float] = {}
    cur_ch = None
    for line in res.stderr.splitlines():
        m_ch = re.search(r"Channel:\s*(\d+)", line)
        if m_ch:
            cur_ch = int(m_ch.group(1))
            continue
        if "Overall" in line:
            cur_ch = None
            continue
        if cur_ch is not None:
            m_rms = re.search(r"RMS level dB:\s*([-\d.inf]+)", line)
            if m_rms:
                raw = m_rms.group(1).lower()
                ch_rms[cur_ch] = -120.0 if "inf" in raw else float(raw)

    ch1_rms = round(ch_rms.get(1, -120.0), 1)
    ch2_rms = round(ch_rms.get(2, ch1_rms if channels == 1 else -120.0), 1)
    diff_db = round(abs(ch1_rms - ch2_rms), 1)

    if channels == 1:
        channel_status = "mono"
        center_pan_filter = "pan=stereo|c0=c0|c1=c0"
    elif (ch1_rms - ch2_rms) >= 10.0 or (ch2_rms <= -60.0 and ch1_rms > -50.0):
        channel_status = "left_only"
        center_pan_filter = "pan=stereo|c0=c0|c1=c0"
    elif (ch2_rms - ch1_rms) >= 10.0 or (ch1_rms <= -60.0 and ch2_rms > -50.0):
        channel_status = "right_only"
        center_pan_filter = "pan=stereo|c0=c1|c1=c1"
    else:
        channel_status = "balanced"
        center_pan_filter = "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1"

    return {
        "channels": channels,
        "ch1_rms_db": ch1_rms,
        "ch2_rms_db": ch2_rms,
        "diff_db": diff_db,
        "channel_status": channel_status,
        "center_pan_filter": center_pan_filter,
    }


def analyze_mc_audio(mc_path: str | Path, dur_sec: float | None = None) -> dict:
    """Analyze MC audio loudness, SNR, and channel balance to recommend a voice profile."""
    ebur = measure_ebur128(mc_path, dur_sec=dur_sec)
    bal = measure_channel_balance(mc_path, dur_sec=dur_sec)

    if ebur["noise_floor_lufs"] > -38.0 or ebur["estimated_snr_db"] < 14.0:
        rec_profile = "noisy"
    else:
        rec_profile = "clarity"

    notes = []
    if bal["channel_status"] in ("left_only", "right_only"):
        notes.append(f"Single-channel mic detected ({bal['channel_status']}); auto-center will duplicate active channel.")
    if ebur["integrated_lufs"] < -18.0:
        notes.append(f"Raw MC voice is quiet ({ebur['integrated_lufs']:.1f} LUFS); 2-pass loudnorm will boost to -14.0 LUFS.")
    if rec_profile == "noisy":
        notes.append(f"Elevated background noise (floor={ebur['noise_floor_lufs']:.1f} LUFS, SNR={ebur['estimated_snr_db']:.1f} dB); recommend voice_profile='noisy'.")

    return {
        **ebur,
        **bal,
        "recommended_voice_profile": rec_profile,
        "notes": notes,
    }


def build_voice_prechain(
    profile: str,
    center_pan_filter: str | None = None,
    auto_center: bool = True,
) -> str:
    """Build FFmpeg audio filter prechain for MC voice clarity before loudnorm."""
    prof = profile.lower()
    if prof not in VALID_VOICE_PROFILES:
        raise ValueError(f"Invalid voice_profile '{profile}' (valid: {sorted(VALID_VOICE_PROFILES)})")

    filters = []
    if auto_center and center_pan_filter:
        filters.append(center_pan_filter)
        filters.append(f"aresample={AUDIO_SAMPLE_RATE}")
    else:
        filters.append(f"aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo")

    if prof == "clarity":
        filters.extend([
            "highpass=f=85:p=2",
            "afftdn=nr=7:nf=-45:nt=w",
            "equalizer=f=280:t=q:w=1.2:g=-2.5",
            "equalizer=f=3200:t=q:w=1.1:g=2.5",
            "equalizer=f=5500:t=q:w=1.2:g=1.5",
            "deesser=i=0.25:m=0.5:f=0.5:s=o",
            "acompressor=threshold=0.08:ratio=2.5:attack=12:release=140:knee=4:makeup=1:detection=rms",
        ])
    elif prof == "noisy":
        filters.extend([
            "highpass=f=105:p=2",
            "afftdn=nr=13:nf=-40:nt=w",
            "agate=threshold=0.012:ratio=2.0:attack=15:release=180:range=0.25",
            "equalizer=f=260:t=q:w=1.1:g=-3.0",
            "equalizer=f=3300:t=q:w=1.1:g=3.0",
            "equalizer=f=5500:t=q:w=1.2:g=1.5",
            "deesser=i=0.30:m=0.5:f=0.5:s=o",
            "acompressor=threshold=0.07:ratio=3.0:attack=10:release=140:knee=4:makeup=1:detection=rms",
        ])
    else:  # raw
        filters.append("highpass=f=70:p=2")

    return ",".join(filters)
