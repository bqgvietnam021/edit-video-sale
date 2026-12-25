import argparse
import json
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

from common import find_ffmpeg, find_fonts_dir


def resolve_mc_state(timeline_runs: list[dict], frame_idx: int) -> str:
    for run in timeline_runs:
        s = run["start_frame"]
        e = s + run["frames"]
        if s <= frame_idx < e:
            if run["type"] == "TRANS":
                return run["to"]
            return run["type"]
    return "PIP_STD"


def main():
    ap = argparse.ArgumentParser(description="Render 9:16 visual storyboard sheets with real mini-PiP mockups.")
    ap.add_argument("--project", required=True, help="Path to project.json")
    ap.add_argument("--out-dir", required=True, help="Output directory for storyboard sheets")
    args = ap.parse_args()

    proj = json.loads(Path(args.project).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "storyboard_frames"
    frames_dir.mkdir(exist_ok=True)

    ffmpeg = find_ffmpeg()
    fonts_dir = find_fonts_dir()
    f_top = ImageFont.truetype(str(fonts_dir / "BeVietnamPro-Bold.ttf"), 20)
    f_bot = ImageFont.truetype(str(fonts_dir / "BeVietnamPro-Bold.ttf"), 17)

    mc_video = proj["mc_video"]
    mc_crop = proj.get("mc_crop", [840, 1024, 120, 280])
    footage_dir = Path(proj["footage_dir"])
    fps = int(proj.get("fps", 30))
    runs = proj["timeline_runs"]

    cw, ch, cx, cy = mc_crop
    cur_f = 0
    labeled_imgs = []

    for shot in proj["shots"]:
        sid = shot["id"]
        n_f = int(shot["frames"])
        mid_f = cur_f + n_f // 2
        mid_timeline_s = mid_f / fps
        start_s = cur_f / fps
        end_s = (cur_f + n_f) / fps
        cur_f += n_f

        state = resolve_mc_state(runs, mid_f)
        if shot.get("file") is None:
            src = mc_video
            src_mid_s = mid_timeline_s
        else:
            src = str(footage_dir / shot["file"])
            src_mid_s = float(shot["in_sec"]) + (n_f / fps) / 2.0

        raw_jpg = frames_dir / f"{sid}_raw.jpg"
        subprocess.run([
            ffmpeg, "-y", "-ss", f"{src_mid_s:.3f}", "-i", src,
            "-frames:v", "1",
            "-vf", "scale=360:640:force_original_aspect_ratio=increase,crop=360:640",
            "-q:v", "3", str(raw_jpg)
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        im = Image.open(raw_jpg).convert("RGBA")

        if state in ("PIP_STD", "PIP_SMALL"):
            mc_jpg = frames_dir / f"{sid}_mc.jpg"
            subprocess.run([
                ffmpeg, "-y", "-ss", f"{mid_timeline_s:.3f}", "-i", mc_video,
                "-frames:v", "1",
                "-vf", f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,crop={cw}:{ch}:{cx}:{cy}",
                "-q:v", "3", str(mc_jpg)
            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            mc_im = Image.open(mc_jpg).convert("RGBA")
            if state == "PIP_STD":
                pw, ph, px, py = 80, 97, 19, 90
                bcol = (255, 255, 255, 255)
            else:
                pw, ph, px, py = 67, 81, 19, 90
                bcol = (250, 204, 21, 255)

            mc_im = mc_im.resize((pw, ph), Image.Resampling.LANCZOS)
            d_pip = ImageDraw.Draw(im)
            d_pip.rounded_rectangle([px - 2, py - 2, px + pw + 2, py + ph + 2], radius=8, fill=bcol)
            im.paste(mc_im, (px, py))

        # Draw top & bottom labels
        overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        d.rectangle([0, 0, 360, 44], fill=(0, 0, 0, 185))
        d.rectangle([0, 602, 360, 640], fill=(0, 0, 0, 185))

        badge = "FULL MC" if state == "FULL" else ("PiP NHỎ" if state == "PIP_SMALL" else "PiP")
        b_col = (56, 189, 248, 255) if state == "FULL" else ((250, 204, 21, 255) if state == "PIP_SMALL" else (74, 222, 128, 255))
        d.text((180, 22), f"{sid} | {badge}", font=f_top, fill=b_col, anchor="mm")

        m1, s1 = divmod(start_s, 60)
        m2, s2 = divmod(end_s, 60)
        t_lbl = f"{int(m1):02d}:{s1:04.1f}-{int(m2):02d}:{s2:04.1f}"
        d.text((180, 621), t_lbl, font=f_bot, fill=(255, 255, 255, 255), anchor="mm")

        final_card = Image.alpha_composite(im, overlay).convert("RGB")
        final_card.save(frames_dir / f"{sid}.jpg", quality=90)
        labeled_imgs.append(final_card)
        print(f"Storyboard frame {sid} ({badge}) OK")

    # Pack into sheets of up to 12 frames (6x2)
    per_sheet = 12
    for part_i in range(0, len(labeled_imgs), per_sheet):
        chunk = labeled_imgs[part_i:part_i + per_sheet]
        cols = 5 if len(chunk) <= 10 else 6
        rows = (len(chunk) + cols - 1) // cols
        pad = 8
        canvas = Image.new("RGB", (cols * 360 + (cols + 1) * pad, rows * 640 + (rows + 1) * pad), (17, 24, 39))
        for idx, card in enumerate(chunk):
            r, c = divmod(idx, cols)
            canvas.paste(card, (pad + c * (360 + pad), pad + r * (640 + pad)))
        sheet_p = out_dir / f"storyboard_sheet_part{part_i // per_sheet + 1}.jpg"
        canvas.save(sheet_p, quality=92)
        print(f"SHEET OK -> {sheet_p}")


if __name__ == "__main__":
    main()
