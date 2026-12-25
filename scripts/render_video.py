import argparse
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from PIL import Image

from common import (
    AUDIO_SAMPLE_RATE,
    VALID_ICONS,
    VALID_VOICE_PROFILES,
    analyze_mc_audio,
    build_voice_prechain,
    find_ffmpeg,
    find_fonts_dir,
    has_nvenc,
    measure_ebur128,
    probe_media,
    render_cta_card_img,
    render_hud_card_img,
    render_karaoke_strip_img,
    scale_alpha,
)


def run_cmd(cmd, quiet=True):
    kwargs = {"check": True}
    if quiet:
        kwargs["stdout"] = subprocess.DEVNULL
        kwargs["stderr"] = subprocess.DEVNULL
    subprocess.run(cmd, **kwargs)


def enc_args(nvenc: bool, cq: int = 17):
    if nvenc:
        return [
            "-c:v", "h264_nvenc", "-cq", str(cq), "-preset", "p4",
            "-pix_fmt", "yuv420p", "-r", "30", "-video_track_timescale", "30000", "-g", "30"
        ]
    return [
        "-c:v", "libx264", "-crf", str(cq), "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-r", "30", "-video_track_timescale", "30000", "-g", "30"
    ]


def ease(u: float) -> float:
    return 3.0 * u * u - 2.0 * u * u * u


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def even(v: float) -> int:
    return max(2, int(round(v / 2.0)) * 2)


def syllable_weight(w: str) -> float:
    clean = w.strip(".,?!").lower()
    special = {
        "220v": 4.0, "b300": 3.0, "3.5": 3.0, "kw": 2.2,
        "200": 2.2, "250": 3.6, "12": 2.2, "kg": 3.0, "ok": 2.0,
        "aptomat": 2.8,
    }
    base = special.get(clean, 1.0)
    if w.endswith((".", "?")):
        base += 0.45
    elif w.endswith(","):
        base += 0.25
    return base


def get_layout_cfg(proj: dict) -> dict:
    mode = proj.get("safe_zone_mode", "organic").lower()
    return {
        "hud_y": 266,
        "sub_y": 1040 if mode == "ads" else 1180,
        "cta_y": 950 if mode == "ads" else 1035,
        "pip_std":   {"x": 56, "y": 270, "w": 240, "h": 292, "r": 20},
        "pip_small": {"x": 56, "y": 270, "w": 200, "h": 244, "r": 18},
    }


def build_states(proj: dict) -> dict:
    cw, ch, cx, cy = proj.get("mc_crop", [840, 1024, 120, 280])
    cfg = get_layout_cfg(proj)
    ps, pm = cfg["pip_std"], cfg["pip_small"]
    return {
        "FULL":      {"x": 0,       "y": 0,       "w": 1080,    "h": 1920,    "cx": 0,  "cy": 0,  "cw": 1080, "ch": 1920, "border": None},
        "PIP_STD":   {"x": ps["x"], "y": ps["y"], "w": ps["w"], "h": ps["h"], "cx": cx, "cy": cy, "cw": cw,   "ch": ch,   "border": "0xFFFFFF"},
        "PIP_SMALL": {"x": pm["x"], "y": pm["y"], "w": pm["w"], "h": pm["h"], "cx": cx, "cy": cy, "cw": cw,   "ch": ch,   "border": "0xFACC15"},
    }


def validate_project(proj: dict) -> tuple[bool, list[str], int]:
    errors = []
    fps = int(proj.get("fps", 30))
    mc_path = Path(proj["mc_video"])
    footage_dir = Path(proj["footage_dir"])
    out_path = Path(proj.get("output_video") or (mc_path.parent / f"{mc_path.stem}_final.mp4"))

    if not mc_path.exists():
        errors.append(f"Missing mc_video: {mc_path}")
    if out_path.resolve() == mc_path.resolve():
        errors.append("output_video must not overwrite mc_video")
    if not footage_dir.exists():
        errors.append(f"Missing footage_dir: {footage_dir}")

    mc_dur = probe_media(mc_path)["duration"] if mc_path.exists() else 0.0
    shot_frames = sum(int(s["frames"]) for s in proj.get("shots", []))
    total_dur = shot_frames / fps
    if mc_path.exists() and total_dur > mc_dur + 0.05:
        errors.append(f"Project duration {total_dur:.2f}s exceeds mc_video duration {mc_dur:.2f}s")

    dur_cache = {}
    for s in proj.get("shots", []):
        if s.get("file"):
            p = footage_dir / s["file"]
            if not p.exists():
                errors.append(f"Shot {s['id']} missing file: {p}")
            else:
                if str(p) not in dur_cache:
                    dur_cache[str(p)] = probe_media(p)["duration"]
                need_end = float(s["in_sec"]) + int(s["frames"]) / fps
                if need_end > dur_cache[str(p)] + 0.05:
                    errors.append(f"Shot {s['id']} IN+dur ({need_end:.2f}s) exceeds {s['file']} ({dur_cache[str(p)]:.2f}s)")

    # Validate timeline_runs coverage
    expected_start = 0
    for idx, r in enumerate(proj.get("timeline_runs", [])):
        if int(r["start_frame"]) != expected_start:
            errors.append(f"timeline_runs[{idx}] start_frame={r['start_frame']}, expected {expected_start}")
        expected_start += int(r["frames"])
    if expected_start != shot_frames:
        errors.append(f"timeline_runs total frames ({expected_start}) != shots total frames ({shot_frames})")

    # Validate HUD icons
    for idx, h in enumerate(proj.get("hud_cards", [])):
        if h.get("icon") not in VALID_ICONS:
            errors.append(f"hud_cards[{idx}] invalid icon '{h.get('icon')}' (valid: {sorted(VALID_ICONS)})")

    # Validate subtitle chunks <= max_words
    max_words = int(proj.get("subtitles", {}).get("max_words", 5))
    for i_idx, iv in enumerate(proj.get("speech_intervals", [])):
        for c_idx, chunk in enumerate(iv.get("chunks", [])):
            if not (1 <= len(chunk) <= max_words):
                errors.append(f"speech_intervals[{i_idx}].chunks[{c_idx}] has {len(chunk)} words (must be 1..{max_words}): {chunk}")

    # Validate audio configuration
    aud_cfg = proj.get("audio", {})
    voice_profile = str(aud_cfg.get("voice_profile", "clarity")).lower()
    if voice_profile not in VALID_VOICE_PROFILES:
        errors.append(f"audio.voice_profile '{voice_profile}' invalid (valid: {sorted(VALID_VOICE_PROFILES)})")
    target_lufs = float(aud_cfg.get("target_lufs", -14.0))
    if not (-24.0 <= target_lufs <= -9.0):
        errors.append(f"audio.target_lufs={target_lufs} out of range [-24.0, -9.0]")
    true_peak_db = float(aud_cfg.get("true_peak_db", -1.0))
    if not (-3.0 <= true_peak_db <= -0.5):
        errors.append(f"audio.true_peak_db={true_peak_db} out of range [-3.0, -0.5]")
    machine_vol = float(aud_cfg.get("machine_volume", 1.0))
    if machine_vol < 0.0:
        errors.append(f"audio.machine_volume={machine_vol} must be >= 0.0")

    return (len(errors) == 0, errors, shot_frames)


def build_word_timeline(proj: dict, total_frames: int) -> list:
    fps = int(proj.get("fps", 30))
    timeline = [None] * total_frames
    chunk_global_idx = 0
    for iv in proj.get("speech_intervals", []):
        f_start = max(0, int(round(float(iv["start"]) * fps)))
        f_end = min(total_frames, int(round(float(iv["end"]) * fps)))
        span_frames = f_end - f_start
        all_words = []
        for c_words in iv["chunks"]:
            for wi, w in enumerate(c_words):
                all_words.append((chunk_global_idx, c_words, wi, syllable_weight(w)))
            chunk_global_idx += 1
        if not all_words:
            continue
        total_w = sum(x[3] for x in all_words)
        acc = 0.0
        cur_f = f_start
        for idx_w, (c_idx, c_words, wi, wt) in enumerate(all_words):
            acc += wt
            next_f = f_end if idx_w == len(all_words) - 1 else min(
                f_end, f_start + int(round(span_frames * (acc / total_w)))
            )
            if next_f <= cur_f and cur_f < f_end:
                next_f = cur_f + 1
            for f in range(cur_f, min(f_end, next_f)):
                timeline[f] = (c_idx, c_words, wi)
            cur_f = next_f
    return timeline


def build_png_mov(ffmpeg: str, frame_paths: list[Path], out_mov: Path, list_txt: Path, total_frames: int):
    lines = []
    i = 0
    n = len(frame_paths)
    fps = 30
    while i < n:
        j = i + 1
        while j < n and frame_paths[j] == frame_paths[i]:
            j += 1
        dur = (j - i) / fps
        lines.append(f"file '{frame_paths[i].as_posix()}'")
        lines.append(f"duration {dur:.6f}")
        i = j
    lines.append(f"file '{frame_paths[-1].as_posix()}'")
    list_txt.write_text("\n".join(lines), encoding="utf-8")
    run_cmd([
        ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_txt),
        "-vf", "fps=30,format=rgba", "-frames:v", str(total_frames),
        "-c:v", "png", str(out_mov)
    ])


def render_preview_frame(proj: dict, scratch: Path, t_sec: float, total_frames: int):
    ffmpeg = find_ffmpeg()
    fonts_dir = find_fonts_dir()
    f_bold = str(fonts_dir / "BeVietnamPro-Bold.ttf")
    f_extra = str(fonts_dir / "BeVietnamPro-ExtraBold.ttf")
    fps = int(proj.get("fps", 30))
    f_idx = min(total_frames - 1, max(0, int(round(t_sec * fps))))

    # Resolve shot + MC state at f_idx
    cur_f = 0
    shot_match = proj["shots"][0]
    for s in proj["shots"]:
        if cur_f <= f_idx < cur_f + int(s["frames"]):
            shot_match = s
            shot_offset_s = (f_idx - cur_f) / fps
            break
        cur_f += int(s["frames"])
    else:
        shot_offset_s = 0.0

    state_name = "PIP_STD"
    for r in proj["timeline_runs"]:
        if r["start_frame"] <= f_idx < r["start_frame"] + r["frames"]:
            state_name = r["to"] if r["type"] == "TRANS" else r["type"]
            break

    base_p = scratch / f"_prev_base_{f_idx}.png"
    if shot_match.get("file") is None or state_name == "FULL":
        run_cmd([
            ffmpeg, "-y", "-ss", f"{t_sec:.3f}", "-i", proj["mc_video"],
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            "-frames:v", "1", str(base_p)
        ])
    else:
        b_src = str(Path(proj["footage_dir"]) / shot_match["file"])
        b_ts = float(shot_match["in_sec"]) + shot_offset_s
        cw, ch, cx, cy = proj.get("mc_crop", [840, 1024, 120, 280])
        st = build_states(proj)[state_name]
        mc_tmp = scratch / f"_prev_mc_{f_idx}.png"
        run_cmd([
            ffmpeg, "-y", "-ss", f"{b_ts:.3f}", "-i", b_src,
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            "-frames:v", "1", str(base_p)
        ])
        run_cmd([
            ffmpeg, "-y", "-ss", f"{t_sec:.3f}", "-i", proj["mc_video"],
            "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,crop={cw}:{ch}:{cx}:{cy},scale={st['w']}:{st['h']}",
            "-frames:v", "1", str(mc_tmp)
        ])
        bg = Image.open(base_p).convert("RGBA")
        mc_im = Image.open(mc_tmp).convert("RGBA")
        from PIL import ImageDraw
        d = ImageDraw.Draw(bg)
        bcol = (250, 204, 21, 255) if state_name == "PIP_SMALL" else (255, 255, 255, 255)
        d.rounded_rectangle([st["x"] - 3, st["y"] - 3, st["x"] + st["w"] + 3, st["y"] + st["h"] + 3], radius=22, fill=bcol)
        bg.paste(mc_im, (st["x"], st["y"]))
        bg.convert("RGB").save(base_p)
        mc_tmp.unlink(missing_ok=True)

    im = Image.open(base_p).convert("RGBA")
    cfg = get_layout_cfg(proj)

    # HUD card if active
    for h in proj.get("hud_cards", []):
        if float(h["start"]) <= t_sec <= float(h["end"]):
            hud_im = render_hud_card_img(h["icon"], h["kicker"], h["hero"], f_bold, f_extra)
            im.alpha_composite(hud_im, (0, cfg["hud_y"]))
            break

    # Karaoke subtitle
    tl = build_word_timeline(proj, total_frames)
    entry = tl[f_idx]
    if entry:
        sub_cfg = proj.get("subtitles", {})
        sub_im = render_karaoke_strip_img(
            entry[1], entry[2], f_extra,
            font_size=int(sub_cfg.get("font_size", 66)),
            max_words=int(sub_cfg.get("max_words", 5)),
        )
        im.alpha_composite(sub_im, (0, cfg["sub_y"]))

    # CTA if active
    cta = proj.get("cta_card")
    if cta and float(cta["start"]) <= t_sec <= float(cta["end"]):
        cta_im = render_cta_card_img(cta["line1"], cta["line2"], f_extra)
        im.alpha_composite(cta_im, (0, cfg["cta_y"]))

    out_jpg = scratch / f"preview_{t_sec:.1f}.jpg"
    im.convert("RGB").save(out_jpg, quality=93)
    base_p.unlink(missing_ok=True)
    print(f"PREVIEW FRAME OK -> {out_jpg}")


def resolve_shot_audio_gains(shots: list[dict]) -> tuple[dict[str, float], bool]:
    """Resolve per-shot B-roll gains with backward compatibility for legacy 0.08..0.14 values."""
    pos_gains = [float(s.get("audio_gain", 0.0)) for s in shots if float(s.get("audio_gain", 0.0)) > 0.0]
    legacy = bool(pos_gains and max(pos_gains) <= 0.30)
    scale = (1.0 / max(pos_gains)) if legacy else 1.0
    gain_map = {
        s["id"]: round(float(s.get("audio_gain", 0.0)) * scale, 4)
        for s in shots
    }
    return gain_map, legacy


def process_mc_voice_2pass(
    ffmpeg: str,
    mc_video: str,
    total_dur: float,
    aud_cfg: dict,
    out_wav: Path,
) -> dict:
    """Clean, center, and 2-pass EBU R128 normalize MC voice to 48 kHz stereo WAV."""
    voice_profile = str(aud_cfg.get("voice_profile", "clarity")).lower()
    target_lufs = float(aud_cfg.get("target_lufs", -14.0))
    true_peak_db = float(aud_cfg.get("true_peak_db", -1.0))
    auto_center = bool(aud_cfg.get("auto_center_voice", True))

    health = analyze_mc_audio(mc_video, dur_sec=total_dur)
    prechain = build_voice_prechain(
        voice_profile,
        center_pan_filter=health["center_pan_filter"],
        auto_center=auto_center,
    )

    ln_base = f"loudnorm=I={target_lufs:.1f}:TP={true_peak_db:.1f}:LRA=7"
    p1 = subprocess.run([
        ffmpeg, "-hide_banner", "-t", f"{total_dur:.3f}", "-i", mc_video, "-vn",
        "-af", f"{prechain},{ln_base}:print_format=json",
        "-f", "null", "-",
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")

    stats = None
    m_json = re.search(r"(\{[\s\S]*?\"input_i\"[\s\S]*?\})", p1.stderr)
    if m_json:
        try:
            cand = json.loads(m_json.group(1))
            vals = [cand.get(k, "") for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")]
            if all(str(v).lower() not in ("", "-inf", "inf", "nan") for v in vals):
                stats = cand
        except json.JSONDecodeError:
            stats = None

    if stats:
        ln_pass2 = (
            f"{ln_base}:measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
            f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
            f"offset={stats['target_offset']}:linear=true:print_format=summary"
        )
        measured_in = float(stats["input_i"])
    else:
        ln_pass2 = f"{ln_base}:print_format=summary"
        measured_in = health["integrated_lufs"]

    run_cmd([
        ffmpeg, "-y", "-t", f"{total_dur:.3f}", "-i", mc_video, "-vn",
        "-af", f"{prechain},{ln_pass2},aresample={AUDIO_SAMPLE_RATE}",
        "-t", f"{total_dur:.3f}", "-c:a", "pcm_s16le", "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2",
        str(out_wav),
    ])

    return {
        "voice_profile": voice_profile,
        "channel_status": health["channel_status"],
        "measured_input_i": round(measured_in, 1),
        "target_lufs": target_lufs,
    }


BROLL_EQ_CHAIN = "highpass=f=110:p=2,lowpass=f=5500:p=2,equalizer=f=2400:t=q:w=1.1:g=-4.5"


def build_normalized_broll_audio(
    ffmpeg: str,
    proj: dict,
    broll_aud_dir: Path,
    out_wav: Path,
    fps: int,
    force: bool,
) -> bool:
    """Normalize each active B-roll audio segment with voice-pocket EQ into a unified 48 kHz bed."""
    broll_aud_dir.mkdir(parents=True, exist_ok=True)
    sentinel = broll_aud_dir / ".pipeline_v3"
    rebuild = force or not sentinel.exists()

    aud_cfg = proj.get("audio", {})
    machine_target_lufs = float(aud_cfg.get("machine_target_lufs", -24.0))
    footage_dir = Path(proj["footage_dir"])
    gain_map, is_legacy = resolve_shot_audio_gains(proj["shots"])
    if is_legacy:
        print("INFO: Legacy small shot audio_gain detected; auto-scaled to normalized B-roll bed.")

    a_lines = []
    has_any_broll_audio = False
    media_has_audio_cache: dict[str, bool] = {}

    for s in proj["shots"]:
        sid = s["id"]
        fname = s.get("file")
        in_s = float(s["in_sec"])
        nf = int(s["frames"])
        dur = nf / fps
        rel_gain = gain_map[sid]
        a_out = broll_aud_dir / f"{sid}.wav"
        a_lines.append(f"file '{a_out.as_posix()}'")

        if fname is not None and rel_gain > 0.0:
            src = str(footage_dir / fname)
            if src not in media_has_audio_cache:
                media_has_audio_cache[src] = bool(probe_media(src)["has_audio"])
            clip_has_audio = media_has_audio_cache[src]
        else:
            src = ""
            clip_has_audio = False

        if clip_has_audio:
            has_any_broll_audio = True

        if rebuild or not a_out.exists():
            if not clip_has_audio:
                run_cmd([
                    ffmpeg, "-y", "-f", "lavfi",
                    "-i", f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=stereo:d={dur:.4f}",
                    "-t", f"{dur:.4f}", "-c:a", "pcm_s16le", str(a_out),
                ])
            else:
                seg_stats = measure_ebur128(src, start_sec=in_s, dur_sec=dur, pre_af=BROLL_EQ_CHAIN)
                if seg_stats["integrated_lufs"] <= -65.0:
                    run_cmd([
                        ffmpeg, "-y", "-f", "lavfi",
                        "-i", f"anullsrc=r={AUDIO_SAMPLE_RATE}:cl=stereo:d={dur:.4f}",
                        "-t", f"{dur:.4f}", "-c:a", "pcm_s16le", str(a_out),
                    ])
                else:
                    norm_db = max(-36.0, min(18.0, machine_target_lufs - seg_stats["integrated_lufs"]))
                    rel_db = 20.0 * math.log10(max(0.05, rel_gain))
                    total_db = norm_db + rel_db
                    fade_st = max(0.0, dur - 0.06)
                    af = (
                        f"aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo,"
                        f"{BROLL_EQ_CHAIN},"
                        f"volume={total_db:.2f}dB,"
                        f"afade=t=in:d=0.06,afade=t=out:st={fade_st:.3f}:d=0.06"
                    )
                    run_cmd([
                        ffmpeg, "-y", "-ss", f"{in_s:.3f}", "-t", f"{dur:.4f}", "-i", src,
                        "-vn", "-af", af, "-t", f"{dur:.4f}",
                        "-c:a", "pcm_s16le", "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2", str(a_out),
                    ])

    list_path = broll_aud_dir.parent / "ba.txt"
    list_path.write_text("\n".join(a_lines), encoding="utf-8")
    run_cmd([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_path), "-c", "copy", str(out_wav)])
    sentinel.write_text("v3", encoding="utf-8")
    return has_any_broll_audio


def mix_master_audio(
    ffmpeg: str,
    voice_wav: Path,
    broll_wav: Path | None,
    total_dur: float,
    aud_cfg: dict,
    master_wav: Path,
):
    """Mix processed MC voice with sidechain-ducked B-roll bed and true-peak limiter."""
    mach_vol = float(aud_cfg.get("machine_volume", 1.0))
    ducking = bool(aud_cfg.get("machine_ducking", True))
    true_peak_db = float(aud_cfg.get("true_peak_db", -1.0))
    tp_lin = 10.0 ** (true_peak_db / 20.0)
    lim = f"alimiter=limit={tp_lin:.4f}:level=false:attack=5:release=50"

    if broll_wav is None or not broll_wav.exists() or mach_vol <= 0.0:
        run_cmd([
            ffmpeg, "-y", "-t", f"{total_dur:.3f}", "-i", str(voice_wav),
            "-af", f"aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo,{lim}",
            "-t", f"{total_dur:.3f}", "-c:a", "pcm_s16le", str(master_wav),
        ])
        return

    if ducking:
        fc = (
            f"[0:a]aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo,asplit=2[v_mix][v_sc];"
            f"[1:a]aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo,volume={mach_vol:.4f}[m_raw];"
            f"[m_raw][v_sc]sidechaincompress=threshold=0.06:ratio=2.2:attack=18:release=240:knee=6:detection=rms:makeup=1[m_duck];"
            f"[v_mix][m_duck]amix=inputs=2:normalize=0:duration=first,{lim}[aout]"
        )
    else:
        fc = (
            f"[0:a]aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo[v_mix];"
            f"[1:a]aformat=sample_rates={AUDIO_SAMPLE_RATE}:channel_layouts=stereo,volume={mach_vol:.4f}[m_raw];"
            f"[v_mix][m_raw]amix=inputs=2:normalize=0:duration=first,{lim}[aout]"
        )

    run_cmd([
        ffmpeg, "-y", "-t", f"{total_dur:.3f}", "-i", str(voice_wav),
        "-t", f"{total_dur:.3f}", "-i", str(broll_wav),
        "-filter_complex", fc, "-map", "[aout]",
        "-t", f"{total_dur:.3f}", "-c:a", "pcm_s16le", str(master_wav),
    ])


def render_audio_preview(
    proj: dict,
    scratch: Path,
    total_frames: int,
    start_sec: float | None,
    dur_sec: float,
    force: bool,
):
    """Build voice + ducked B-roll master audio only and export a short preview M4A."""
    ffmpeg = find_ffmpeg()
    fps = int(proj.get("fps", 30))
    total_dur = total_frames / fps
    build_dir = scratch / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    adir = build_dir / "broll_aud"

    broll_audio = build_dir / "broll_audio.wav"
    has_broll = build_normalized_broll_audio(ffmpeg, proj, adir, broll_audio, fps, force)

    voice_wav = build_dir / "voice_processed.wav"
    aud_cfg = proj.get("audio", {})
    v_meta = process_mc_voice_2pass(ffmpeg, proj["mc_video"], total_dur, aud_cfg, voice_wav)

    master_wav = build_dir / "master_audio.wav"
    mix_master_audio(ffmpeg, voice_wav, broll_audio if has_broll else None, total_dur, aud_cfg, master_wav)
    ebur = measure_ebur128(master_wav)

    if start_sec is None:
        cur_f = 0
        picked = 0.0
        for s in proj.get("shots", []):
            if s.get("file") and float(s.get("audio_gain", 0.0)) > 0.0:
                picked = cur_f / fps
                break
            cur_f += int(s["frames"])
        start_sec = picked

    start_sec = max(0.0, min(max(0.0, total_dur - 1.0), start_sec))
    clip_dur = min(dur_sec, max(0.5, total_dur - start_sec))
    out_m4a = scratch / "preview_audio.m4a"
    run_cmd([
        ffmpeg, "-y", "-ss", f"{start_sec:.3f}", "-t", f"{clip_dur:.3f}", "-i", str(master_wav),
        "-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2", str(out_m4a),
    ])
    print(
        f"PREVIEW AUDIO OK -> {out_m4a} ({start_sec:.1f}s..{start_sec + clip_dur:.1f}s) | "
        f"profile={v_meta['voice_profile']} channels={v_meta['channel_status']} | "
        f"master I={ebur['integrated_lufs']:.1f} LUFS TP={ebur['true_peak_dbtp']:.1f} dBTP"
    )


def render_full(proj: dict, scratch: Path, total_frames: int, force: bool):
    ffmpeg = find_ffmpeg()
    nvenc = has_nvenc(ffmpeg)
    fonts_dir = find_fonts_dir()
    f_bold = str(fonts_dir / "BeVietnamPro-Bold.ttf")
    f_extra = str(fonts_dir / "BeVietnamPro-ExtraBold.ttf")
    fps = int(proj.get("fps", 30))
    total_dur = total_frames / fps

    build_dir = scratch / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    assets_dir = build_dir / "assets"
    assets_dir.mkdir(exist_ok=True)

    cfg = get_layout_cfg(proj)
    ps, pm = cfg["pip_std"], cfg["pip_small"]

    # Stage A: Rounded masks & borders
    for tag, w, h, r, bcol in [
        ("std", ps["w"], ps["h"], ps["r"], "0xFFFFFF"),
        ("small", pm["w"], pm["h"], pm["r"], "0xFACC15"),
    ]:
        mask_p = assets_dir / f"mask_{tag}.png"
        border_p = assets_dir / f"border_{tag}.png"
        if force or not mask_p.exists():
            d_expr = f"hypot(max(0,max({r}-X,X-(W-1-{r}))),max(0,max({r}-Y,Y-(H-1-{r}))))"
            run_cmd([
                ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d=1,format=gray",
                "-vf", f"geq=lum='if(lte({d_expr},{r}),255,0)'", "-frames:v", "1", str(mask_p)
            ])
        if force or not border_p.exists():
            bw, bh = w + 24, h + 24
            dx = f"max(0,max({12+r}-X,X-{12+w-1-r}))"
            dy = f"max(0,max({12+r}-Y,Y-{12+h-1-r}))"
            d_b = f"hypot({dx},{dy})"
            cr, cg, cb = int(bcol[2:4], 16), int(bcol[4:6], 16), int(bcol[6:8], 16)
            alpha_expr = f"if(lt({d_b},{r}),0,if(lte({d_b},{r+3}),255,if(lte({d_b},{r+12}),round(140*(1-({d_b}-{r+3})/9)),0)))"
            run_cmd([
                ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c=black@0.0:s={bw}x{bh}:d=1,format=rgba",
                "-vf", f"geq=r='if(lte({d_b},{r+3}),{cr},0)':g='if(lte({d_b},{r+3}),{cg},0)':b='if(lte({d_b},{r+3}),{cb},0)':a='{alpha_expr}'",
                "-frames:v", "1", str(border_p)
            ])
    print("Stage A OK")

    # Stage B: B-roll video + normalized audio + normalized MC track
    bdir, adir = build_dir / "broll_segs", build_dir / "broll_aud"
    bdir.mkdir(exist_ok=True)
    adir.mkdir(exist_ok=True)
    footage_dir = Path(proj["footage_dir"])
    v_lines = []
    for s in proj["shots"]:
        sid, fname, in_s, nf = s["id"], s.get("file"), float(s["in_sec"]), int(s["frames"])
        dur = nf / fps
        v_out = bdir / f"{sid}.mp4"
        v_lines.append(f"file '{v_out.as_posix()}'")
        if fname is None:
            if force or not v_out.exists():
                run_cmd([ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c=black:s=1080x1920:r=30:d={dur:.4f}",
                         "-frames:v", str(nf), *enc_args(nvenc, 17), str(v_out)])
        else:
            src = str(footage_dir / fname)
            if force or not v_out.exists():
                run_cmd([ffmpeg, "-y", "-ss", f"{in_s:.3f}", "-i", src,
                         "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1,eq=contrast=1.03:saturation=1.04",
                         "-frames:v", str(nf), "-an", *enc_args(nvenc, 16), str(v_out)])

    (build_dir / "bv.txt").write_text("\n".join(v_lines), encoding="utf-8")
    broll_track = build_dir / "broll_track.mp4"
    broll_audio = build_dir / "broll_audio.wav"
    mc_track = build_dir / "mc_track.mp4"
    run_cmd([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(build_dir / "bv.txt"), "-c", "copy", str(broll_track)])
    has_broll_audio = build_normalized_broll_audio(ffmpeg, proj, adir, broll_audio, fps, force)
    if force or not mc_track.exists():
        run_cmd([ffmpeg, "-y", "-i", proj["mc_video"],
                 "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1",
                 "-frames:v", str(total_frames), "-an", *enc_args(nvenc, 16), str(mc_track)])
    print("Stage B OK")

    # Stage C: Composite 100%-MC-visible video with smooth zoom transitions
    cdir = build_dir / "comp_segs"
    cdir.mkdir(exist_ok=True)
    states = build_states(proj)
    seg_files = []
    for idx, r in enumerate(proj["timeline_runs"]):
        kind, sf, nf = r["type"], int(r["start_frame"]), int(r["frames"])
        st_s = sf / fps
        out_p = cdir / f"seg_{idx:02d}_{kind}.mp4"
        seg_files.append(f"file '{out_p.as_posix()}'")
        if not force and out_p.exists():
            continue
        if kind == "FULL":
            run_cmd([ffmpeg, "-y", "-ss", f"{st_s:.4f}", "-i", str(mc_track),
                     "-frames:v", str(nf), "-an", *enc_args(nvenc, 17), str(out_p)])
        elif kind in ("PIP_STD", "PIP_SMALL"):
            tag = "std" if kind == "PIP_STD" else "small"
            st = states[kind]
            bx, by = st["x"] - 12, st["y"] - 12
            fc = (
                f"[1:v]crop={st['cw']}:{st['ch']}:{st['cx']}:{st['cy']},scale={st['w']}:{st['h']},format=rgba[mc];"
                f"[2:v]format=gray[msk];[mc][msk]alphamerge[mc_a];"
                f"[0:v][3:v]overlay={bx}:{by}:format=auto[bg_b];[bg_b][mc_a]overlay={st['x']}:{st['y']}:format=auto[out]"
            )
            run_cmd([
                ffmpeg, "-y", "-ss", f"{st_s:.4f}", "-i", str(broll_track),
                "-ss", f"{st_s:.4f}", "-i", str(mc_track),
                "-loop", "1", "-i", str(assets_dir / f"mask_{tag}.png"),
                "-loop", "1", "-i", str(assets_dir / f"border_{tag}.png"),
                "-filter_complex", fc, "-map", "[out]", "-frames:v", str(nf), "-an", *enc_args(nvenc, 17), str(out_p)
            ])
        elif kind == "TRANS":
            s_from, s_to = states[r["from"]], states[r["to"]]
            tdir = cdir / f"trans_{idx:02d}"
            tdir.mkdir(exist_ok=True)
            for k in range(nf):
                u = (k + 0.5) / nf
                t = ease(u)
                w, h = even(lerp(s_from["w"], s_to["w"], t)), even(lerp(s_from["h"], s_to["h"], t))
                x, y = int(round(lerp(s_from["x"], s_to["x"], t))), int(round(lerp(s_from["y"], s_to["y"], t)))
                cx, cy = int(round(lerp(s_from["cx"], s_to["cx"], t))), int(round(lerp(s_from["cy"], s_to["cy"], t)))
                cw = min(even(lerp(s_from["cw"], s_to["cw"], t)), 1080 - cx)
                ch = min(even(lerp(s_from["ch"], s_to["ch"], t)), 1920 - cy)
                f_ts = (sf + k) / fps
                bcol = "0xFACC15" if "PIP_SMALL" in (r["from"], r["to"]) and (t > 0.5 if r["to"] == "PIP_SMALL" else t < 0.5) else "0xFFFFFF"
                pad_f = f"pad={w+6}:{h+6}:3:3:color={bcol}" if w < 1070 else "null"
                ox, oy = (max(0, x - 3), max(0, y - 3)) if w < 1070 else (0, 0)
                fc = f"[1:v]crop={cw}:{ch}:{cx}:{cy},scale={w}:{h},{pad_f}[mc];[0:v][mc]overlay={ox}:{oy}[out]"
                run_cmd([ffmpeg, "-y", "-ss", f"{f_ts:.4f}", "-i", str(broll_track),
                         "-ss", f"{f_ts:.4f}", "-i", str(mc_track),
                         "-filter_complex", fc, "-map", "[out]", "-frames:v", "1", str(tdir / f"f_{k:03d}.png")])
            run_cmd([ffmpeg, "-y", "-framerate", "30", "-i", str(tdir / "f_%03d.png"),
                     "-frames:v", str(nf), *enc_args(nvenc, 17), str(out_p)])

    (build_dir / "clist.txt").write_text("\n".join(seg_files), encoding="utf-8")
    comp_vid = build_dir / "composited_video.mp4"
    run_cmd([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(build_dir / "clist.txt"), "-c", "copy", str(comp_vid)])
    print("Stage C OK")

    # Stage D: HUD (6f fade in/out), Karaoke Subtitles, CTA (6f fade in)
    ov_dir = build_dir / "overlays"
    hud_dir, sub_dir = ov_dir / "hud", ov_dir / "sub"
    hud_dir.mkdir(parents=True, exist_ok=True)
    sub_dir.mkdir(parents=True, exist_ok=True)

    blank_hud = hud_dir / "blank.png"
    Image.new("RGBA", (1080, 160), (0, 0, 0, 0)).save(blank_hud)
    hud_frames = [blank_hud] * total_frames
    fade_n = 6
    for idx, h in enumerate(proj.get("hud_cards", [])):
        base_im = render_hud_card_img(h["icon"], h["kicker"], h["hero"], f_bold, f_extra)
        p_full = hud_dir / f"hud_{idx:02d}_full.png"
        base_im.save(p_full)
        fs, fe = max(0, int(round(float(h["start"]) * fps))), min(total_frames, int(round(float(h["end"]) * fps)))
        for f in range(fs, fe):
            if f - fs < fade_n:
                step = f - fs + 1
                pf = hud_dir / f"hud_{idx:02d}_in_{step}.png"
                if not pf.exists():
                    scale_alpha(base_im, step / (fade_n + 1)).save(pf)
                hud_frames[f] = pf
            elif fe - 1 - f < fade_n:
                step = fe - f
                pf = hud_dir / f"hud_{idx:02d}_out_{step}.png"
                if not pf.exists():
                    scale_alpha(base_im, step / (fade_n + 1)).save(pf)
                hud_frames[f] = pf
            else:
                hud_frames[f] = p_full
    build_png_mov(ffmpeg, hud_frames, ov_dir / "hud_overlay.mov", ov_dir / "hud_list.txt", total_frames)

    blank_cta = ov_dir / "cta_blank.png"
    Image.new("RGBA", (1080, 220), (0, 0, 0, 0)).save(blank_cta)
    cta_frames = [blank_cta] * total_frames
    cta = proj.get("cta_card")
    if cta:
        cta_im = render_cta_card_img(cta["line1"], cta["line2"], f_extra)
        p_cta = ov_dir / "cta_full.png"
        cta_im.save(p_cta)
        cs, ce = max(0, int(round(float(cta["start"]) * fps))), min(total_frames, int(round(float(cta["end"]) * fps)))
        for f in range(cs, ce):
            if f - cs < fade_n:
                step = f - cs + 1
                pf = ov_dir / f"cta_in_{step}.png"
                if not pf.exists():
                    scale_alpha(cta_im, step / (fade_n + 1)).save(pf)
                cta_frames[f] = pf
            else:
                cta_frames[f] = p_cta
    build_png_mov(ffmpeg, cta_frames, ov_dir / "cta_overlay.mov", ov_dir / "cta_list.txt", total_frames)

    blank_sub = sub_dir / "blank.png"
    Image.new("RGBA", (1080, 300), (0, 0, 0, 0)).save(blank_sub)
    sub_cfg = proj.get("subtitles", {})
    timeline = build_word_timeline(proj, total_frames)
    cache = {}
    sub_frames = [blank_sub] * total_frames
    for f, entry in enumerate(timeline):
        if entry is None:
            continue
        c_idx, c_words, wi = entry
        key = (c_idx, wi)
        if key not in cache:
            p = sub_dir / f"sub_{c_idx:03d}_{wi}.png"
            render_karaoke_strip_img(
                c_words, wi, f_extra,
                font_size=int(sub_cfg.get("font_size", 66)),
                max_words=int(sub_cfg.get("max_words", 5)),
            ).save(p)
            cache[key] = p
        sub_frames[f] = cache[key]
    build_png_mov(ffmpeg, sub_frames, ov_dir / "sub_overlay.mov", ov_dir / "sub_list.txt", total_frames)
    print("Stage D OK")

    # Stage E: Voice-First 2-Pass Clarity Mix & Atomic Final Encode
    aud_cfg = proj.get("audio", {})
    voice_wav = build_dir / "voice_processed.wav"
    v_meta = process_mc_voice_2pass(ffmpeg, proj["mc_video"], total_dur, aud_cfg, voice_wav)
    master_wav = build_dir / "master_audio.wav"
    mix_master_audio(ffmpeg, voice_wav, broll_audio if has_broll_audio else None, total_dur, aud_cfg, master_wav)
    master_ebur = measure_ebur128(master_wav)
    print(
        f"AUDIO MASTER: profile={v_meta['voice_profile']} channels={v_meta['channel_status']} "
        f"voice_in={v_meta['measured_input_i']:.1f} LUFS -> master_I={master_ebur['integrated_lufs']:.1f} LUFS "
        f"TP={master_ebur['true_peak_dbtp']:.1f} dBTP"
    )

    mc_path = Path(proj["mc_video"])
    out_path = Path(proj.get("output_video") or (mc_path.parent / f"{mc_path.stem}_final.mp4"))
    tmp_out = out_path.with_suffix(".tmp.mp4")
    v_enc = ["-c:v", "h264_nvenc", "-cq", "19", "-preset", "p4"] if nvenc else ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast"]
    run_cmd([
        ffmpeg, "-y",
        "-i", str(comp_vid),
        "-i", str(ov_dir / "hud_overlay.mov"),
        "-i", str(ov_dir / "sub_overlay.mov"),
        "-i", str(ov_dir / "cta_overlay.mov"),
        "-i", str(master_wav),
        "-filter_complex",
        f"[0:v][1:v]overlay=0:{cfg['hud_y']}:format=auto[v1];"
        f"[v1][2:v]overlay=0:{cfg['sub_y']}:format=auto[v2];"
        f"[v2][3:v]overlay=0:{cfg['cta_y']}:format=auto[vout]",
        "-map", "[vout]", "-map", "4:a:0",
        *v_enc, "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2", "-movflags", "+faststart",
        "-t", f"{total_dur:.3f}", str(tmp_out)
    ], quiet=False)
    os.replace(tmp_out, out_path)
    print(f"Stage E OK -> {out_path}")


def main():
    ap = argparse.ArgumentParser(description="Render 9:16 sales video from project.json.")
    ap.add_argument("--project", required=True, help="Path to project.json")
    ap.add_argument("--scratch", required=True, help="Scratch build directory")
    ap.add_argument("--dry-run", action="store_true", help="Validate project.json only")
    ap.add_argument("--preview-frame", type=float, default=None, help="Render single preview JPG at timestamp (sec)")
    ap.add_argument("--preview-audio", action="store_true", help="Mix & export short preview_audio.m4a without rendering video")
    ap.add_argument("--preview-audio-start", type=float, default=None, help="Start timestamp (sec) for --preview-audio")
    ap.add_argument("--preview-audio-dur", type=float, default=15.0, help="Duration (sec) for --preview-audio")
    ap.add_argument("--force", action="store_true", help="Rebuild cached intermediate segments")
    args = ap.parse_args()

    proj = json.loads(Path(args.project).read_text(encoding="utf-8"))
    scratch = Path(args.scratch)
    scratch.mkdir(parents=True, exist_ok=True)

    ok, errors, total_frames = validate_project(proj)
    if not ok:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        print(f"DRY-RUN PASS: {len(proj['shots'])} shots | {total_frames} frames ({total_frames/30:.2f}s) | {len(proj.get('hud_cards', []))} HUD cards | {len(proj.get('speech_intervals', []))} speech intervals")
        return

    if args.preview_frame is not None:
        render_preview_frame(proj, scratch, args.preview_frame, total_frames)
        return

    if args.preview_audio:
        render_audio_preview(
            proj, scratch, total_frames,
            args.preview_audio_start, args.preview_audio_dur, args.force,
        )
        return

    render_full(proj, scratch, total_frames, args.force)


if __name__ == "__main__":
    main()
