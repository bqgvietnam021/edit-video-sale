import argparse
import re
import subprocess
import sys
from pathlib import Path

from common import find_ffmpeg, measure_ebur128, probe_media


def main():
    ap = argparse.ArgumentParser(description="Verify final rendered 9:16 sales video.")
    ap.add_argument("--video", required=True, help="Path to final MP4")
    ap.add_argument("--scratch", required=True, help="Scratch directory for verification grid")
    ap.add_argument("--expected-dur", type=float, default=None, help="Expected duration in seconds")
    ap.add_argument("--target-lufs", type=float, default=-14.0, help="Target integrated loudness (LUFS)")
    ap.add_argument("--lufs-tol", type=float, default=1.5, help="Allowed LUFS tolerance (+/-)")
    ap.add_argument("--max-tp", type=float, default=-0.5, help="Maximum allowed true peak (dBTP)")
    args = ap.parse_args()

    vid = Path(args.video)
    scratch = Path(args.scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    if not vid.exists():
        print(f"VERIFY FAIL: File not found: {vid}", file=sys.stderr)
        sys.exit(1)

    info = probe_media(vid)
    print(
        f"FFPROBE: {info['width']}x{info['height']} fps={info['fps']} codec={info['video_codec']} "
        f"pix_fmt={info['pix_fmt']} audio={info['audio_codec']} {info['sample_rate']}Hz/{info['channels']}ch "
        f"dur={info['duration']:.3f}s size={info['size_bytes']/1024/1024:.2f}MB"
    )

    errors = []
    if info["width"] != 1080 or info["height"] != 1920:
        errors.append(f"Expected 1080x1920, got {info['width']}x{info['height']}")
    if not info["has_audio"]:
        errors.append("Missing audio stream")
    if args.expected_dur is not None and abs(info["duration"] - args.expected_dur) > 0.25:
        errors.append(f"Duration mismatch: expected {args.expected_dur:.2f}s, got {info['duration']:.2f}s")

    ffmpeg = find_ffmpeg()
    res = subprocess.run([
        ffmpeg, "-i", str(vid), "-af", "volumedetect", "-vn", "-f", "null", "-"
    ], capture_output=True, text=True, encoding="utf-8", errors="replace")
    m_mean = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", res.stderr)
    m_max = re.search(r"max_volume:\s*([-\d.]+)\s*dB", res.stderr)
    mean_db = float(m_mean.group(1)) if m_mean else -99.0
    max_db = float(m_max.group(1)) if m_max else 0.0
    ebur = measure_ebur128(vid)
    print(
        f"AUDIO EBU-R128: I={ebur['integrated_lufs']:.1f} LUFS | LRA={ebur['lra']:.1f} LU | "
        f"TP={ebur['true_peak_dbtp']:.1f} dBTP | mean={mean_db:.1f} dB | max={max_db:.1f} dB"
    )

    if mean_db < -50.0:
        errors.append(f"Audio too quiet/silent: mean_volume={mean_db:.1f} dB")
    if max_db > -0.1:
        errors.append(f"Audio clipping detected: max_volume={max_db:.1f} dB")
    min_lufs = args.target_lufs - args.lufs_tol
    max_lufs = args.target_lufs + args.lufs_tol
    if ebur["integrated_lufs"] < min_lufs:
        errors.append(f"Audio too quiet: I={ebur['integrated_lufs']:.1f} LUFS < {min_lufs:.1f} LUFS")
    if ebur["integrated_lufs"] > max_lufs:
        errors.append(f"Audio too loud: I={ebur['integrated_lufs']:.1f} LUFS > {max_lufs:.1f} LUFS")
    if ebur["true_peak_dbtp"] > args.max_tp:
        errors.append(f"True peak exceeds ceiling: TP={ebur['true_peak_dbtp']:.1f} dBTP > {args.max_tp:.1f} dBTP")

    # Extract 16-frame verification grid + end frame
    vdir = scratch / "verify_frames"
    vdir.mkdir(exist_ok=True)
    dur = info["duration"]
    for i in range(16):
        t = max(0.2, min(dur - 0.3, (i + 0.5) * dur / 16.0))
        subprocess.run([
            ffmpeg, "-y", "-ss", f"{t:.2f}", "-i", str(vid),
            "-frames:v", "1", "-vf", "scale=270:480", "-q:v", "3",
            str(vdir / f"f_{i:02d}.jpg")
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    end_t = max(0.0, dur - 0.2)
    end_img = scratch / "verify_end.jpg"
    subprocess.run([
        ffmpeg, "-y", "-ss", f"{end_t:.2f}", "-i", str(vid),
        "-frames:v", "1", "-vf", "scale=360:640", "-q:v", "3", str(end_img)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    grid_img = scratch / "verify_grid.jpg"
    subprocess.run([
        ffmpeg, "-y", "-i", str(vdir / "f_%02d.jpg"),
        "-vf", "tile=8x2:padding=6:margin=6:color=0x111827",
        "-frames:v", "1", "-q:v", "2", str(grid_img)
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    print(f"GRID: {grid_img}")
    print(f"END:  {end_img}")

    if errors:
        for e in errors:
            print(f"VERIFY FAIL: {e}", file=sys.stderr)
        sys.exit(1)

    print("VERIFY PASS")


if __name__ == "__main__":
    main()
