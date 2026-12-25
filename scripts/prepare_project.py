import argparse
import json
import os
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from common import (
    DEFAULT_CACHE_ROOT,
    VIDEO_EXTS,
    analyze_mc_audio,
    detect_silences,
    find_ffmpeg,
    find_fonts_dir,
    probe_media,
)

FOOTAGE_CURATOR_SCAN = Path(r"C:\Users\H SKY\.gemini\config\skills\footage-curator\scripts\scan_and_sheets.py")


def build_mc_crop_guide(mc_path: Path, out_jpg: Path, default_crop=(840, 1024, 120, 280)):
    ffmpeg = find_ffmpeg()
    tmp_png = out_jpg.with_suffix(".raw.png")
    subprocess.run([
        ffmpeg, "-y", "-ss", "2.5", "-i", str(mc_path),
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
        "-frames:v", "1", str(tmp_png)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    im = Image.open(tmp_png).convert("RGBA")
    draw = ImageDraw.Draw(im)
    cw, ch, cx, cy = default_crop
    # Draw green PiP crop box
    draw.rectangle([cx, cy, cx + cw, cy + ch], outline=(74, 222, 128, 255), width=6)

    font_path = str(find_fonts_dir() / "BeVietnamPro-Bold.ttf")
    f_lbl = ImageFont.truetype(font_path, 26)
    draw.rectangle([cx, max(0, cy - 42), cx + 470, cy], fill=(17, 24, 39, 210))
    draw.text((cx + 12, max(0, cy - 35)), f"DEFAULT mc_crop: [{cw}, {ch}, {cx}, {cy}]",
              font=f_lbl, fill=(74, 222, 128, 255))

    # Draw 200px ruler ticks along left & top edges
    f_tick = ImageFont.truetype(font_path, 20)
    for y in range(200, 1920, 200):
        draw.line([(0, y), (24, y)], fill=(250, 204, 21, 255), width=3)
        draw.text((28, y - 12), str(y), font=f_tick, fill=(250, 204, 21, 255))
    for x in range(200, 1080, 200):
        draw.line([(x, 0), (x, 24)], fill=(250, 204, 21, 255), width=3)
        draw.text((x - 18, 28), str(x), font=f_tick, fill=(250, 204, 21, 255))

    im.convert("RGB").save(out_jpg, quality=90)
    tmp_png.unlink(missing_ok=True)


def scan_footage_files(footage_dir: Path) -> list[dict]:
    files = []
    for p in sorted(footage_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
            files.append({
                "rel_path": p.relative_to(footage_dir).as_posix(),
                "size_bytes": p.stat().st_size,
            })
    return files


def cache_matches(cache_dir: Path, current_files: list[dict]) -> bool:
    meta_p = cache_dir / "meta.json"
    sheets_dir = cache_dir / "sheets"
    if not meta_p.exists() or not sheets_dir.exists():
        return False
    if not list(sheets_dir.glob("*.jpg")):
        return False
    try:
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        cached = [
            {"rel_path": item.get("rel_path", item.get("file", "")), "size_bytes": int(item.get("size_bytes", 0))}
            for item in meta.get("active", [])
        ]
        cached_sorted = sorted(cached, key=lambda x: x["rel_path"])
        curr_sorted = sorted(current_files, key=lambda x: x["rel_path"])
        return cached_sorted == curr_sorted
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser(description="Inspect MC video and scan/cache B-roll footage library.")
    ap.add_argument("--mc", required=True, help="Main MC video path")
    ap.add_argument("--footage", required=True, help="Footage directory path")
    ap.add_argument("--scratch", required=True, help="Scratch directory for proxy & analysis JSON")
    ap.add_argument("--cache-root", default=str(DEFAULT_CACHE_ROOT), help="Contact sheet cache root")
    ap.add_argument("--force-rescan", action="store_true", help="Force re-scanning footage sheets")
    args = ap.parse_args()

    mc_path = Path(args.mc)
    footage_dir = Path(args.footage)
    scratch = Path(args.scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    cache_dir = Path(args.cache_root) / footage_dir.name
    cache_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg = find_ffmpeg()

    # 1. Inspect MC video
    mc_info = probe_media(mc_path)
    sil_info = detect_silences(mc_path)
    audio_health = analyze_mc_audio(mc_path, dur_sec=sil_info["recommended_end_sec"])
    analysis = {
        "mc_video": str(mc_path),
        "mc_info": mc_info,
        "silence_analysis": sil_info,
        "audio_health": audio_health,
        "default_output_video": str(mc_path.parent / f"{mc_path.stem}_final.mp4"),
    }
    (scratch / "mc_analysis.json").write_text(json.dumps(analysis, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        f"MC: {mc_path.name} | {mc_info['disp_w']}x{mc_info['disp_h']} | "
        f"dur={mc_info['duration']:.2f}s | recommended_end={sil_info['recommended_end_sec']:.2f}s | "
        f"silences={len(sil_info['silences'])}"
    )
    print(
        f"MC_AUDIO: I={audio_health['integrated_lufs']:.1f} LUFS | "
        f"TP={audio_health['true_peak_dbtp']:.1f} dBTP | "
        f"noise_floor={audio_health['noise_floor_lufs']:.1f} LUFS | "
        f"SNR={audio_health['estimated_snr_db']:.1f} dB | "
        f"channels={audio_health['channel_status']} | "
        f"recommended_voice_profile={audio_health['recommended_voice_profile']}"
    )
    for note in audio_health.get("notes", []):
        print(f"  NOTE: {note}")

    proxy_p = scratch / "mc_proxy.mp4"
    if not proxy_p.exists():
        subprocess.run([
            ffmpeg, "-y", "-i", str(mc_path),
            "-vf", "scale=480:-2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-c:a", "aac", "-b:a", "96k", str(proxy_p)
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"MC_PROXY: {proxy_p}")

    crop_guide = scratch / "mc_crop_guide.jpg"
    build_mc_crop_guide(mc_path, crop_guide)
    print(f"MC_CROP_GUIDE: {crop_guide}")

    # 2. Check / Build Footage Cache
    curr_files = scan_footage_files(footage_dir)
    if not args.force_rescan and cache_matches(cache_dir, curr_files):
        print(f"CACHE HIT: {cache_dir} ({len(curr_files)} clips)")
    else:
        print(f"CACHE MISS: scanning {len(curr_files)} clips into {cache_dir}...")
        env = os.environ.copy()
        env["FFMPEG_BIN"] = str(Path(ffmpeg).parent)
        if FOOTAGE_CURATOR_SCAN.exists():
            subprocess.run([
                "python", str(FOOTAGE_CURATOR_SCAN),
                "--src", str(footage_dir),
                "--dest", str(cache_dir / "_dummy_dest"),
                "--scratch", str(cache_dir),
                "--mode", "raw"
            ], check=True, env=env)
        else:
            raise FileNotFoundError(f"footage-curator scan script not found: {FOOTAGE_CURATOR_SCAN}")

    sheets = sorted((cache_dir / "sheets").glob("*.jpg"))
    print(f"SHEETS ({len(sheets)}):")
    for s in sheets:
        print(f"  {s}")


if __name__ == "__main__":
    main()
