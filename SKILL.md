---
name: edit-video-sale
description: >-
  Dựng video bán hàng dọc 9:16 (1080x1920 @ 30fps) kết hợp video MC nói chính (giữ 100% giọng nói gốc và luôn hiện diện MC thu/phóng mượt góc dưới bên trái) với kho B-roll quay máy 4K, thẻ đồ họa HUD icon vector và phụ đề Karaoke bo hộp vàng tối đa 5 chữ. Kích hoạt khi người dùng yêu cầu dựng video sale từ video MC gốc + thư mục footage máy, lên Storyboard video 9:16, hoặc chỉnh sửa/xuất video bán hàng theo phong cách B300.
---

# 🎬 Edit Video Sale — Dựng Video Bán Hàng 9:16 Chuẩn Studio

Skill đóng gói quy trình dựng video bán hàng dọc `1080×1920` (30fps) dùng **Engine Python JSON-driven** (`PIL` + `FFmpeg/NVENC`), tối ưu cho chuỗi video sale máy móc nông – công nghiệp.

> Chi tiết cấu trúc `project.json`, tọa độ 3 tầng an toàn và danh sách 9 icon HUD xem tại:
> [project_schema.md](./references/project_schema.md) | Mẫu thực tế: [lanh_b300_project.json](./examples/lanh_b300_project.json)

---

## 🧭 1. MÔI TRƯỜNG & CƠ CHẾ DUYỆT

- **Python thực thi bắt buộc**: `D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe` (có sẵn `PIL` + `numpy`).
- **FFmpeg / FFprobe**: Tự động tìm qua `common.py` (`FFMPEG_BIN` → `D:\Tool\AutoVideoEditor\bin` → `PATH`).
- **Cache Contact Sheet**: `D:\Tool\temp\edit_video_sale_cache\<ten_thu_muc_may>\` (không ghi file tạm vào kho footage gốc).

### Cơ chế 2 tốc độ (Approval Gate):
- **Mặc định (không có `/goal`)**: **Preview-First 2 bước** — Trình bày bảng Storyboard + ảnh `storyboard_sheet_part*.jpg` (đã ghép thử PiP MC góc dưới trái) để người dùng duyệt/đổi cảnh trước, rồi mới chạy `render_video.py`.
- **Khi người dùng gọi kèm `/goal`**: Chạy trọn gói từ Bước 1 đến Bước 4 không dừng hỏi giữa chừng.

---

## 🎨 2. BỘ THÔNG SỐ MẶC ĐỊNH (PRESET V2)

1. **MC 100% luôn hiện diện (Góc trên trái)**: Toàn màn hình ở Hook mở đầu & CTA cuối; chuyển cảnh thu/phóng mượt (`0.35s`) lên **góc trên bên trái** (`240×292px`, `x: 56..296, y: 270..562`, viền trắng + bóng đổ), nằm ngay dưới thanh header `269px` của TikTok/Reels để mở thoáng hoàn toàn vùng giữa khoe máy hoạt động.
2. **Phụ đề Karaoke kiểu CapCut**: `BeVietnamPro-ExtraBold 66px`, **tối đa 5 chữ/lần**, từ đang đọc bo hộp chữ nhật vàng `#FFD60A` chữ đen `#111827`, các từ còn lại chữ trắng viền đen `6px` + bóng đổ, căn giữa ở 1/3 dưới (`center_x = 500`, `y_bottom = 1460`, chừa `460px` đáy an toàn trên caption TikTok/Reels).
3. **Thẻ HUD & CTA**: Thẻ HUD mảnh gọn `114px` đặt bên phải cạnh MC (`x: 320..990, y: 278..392`, `fade 0.20s`), chỉ bật ở **8–10 thông số chốt đơn chính** (**không gắn watermark thương hiệu góc trên trái**); thẻ CTA vàng ở đoạn kết (`y: 1080..1210`, `x: 105..845`).
4. **Âm thanh rõ giọng chuẩn Studio (Voice-First V3)**: **Không nhạc nền, không SFX**; tự động căn tâm 2 kênh (chống lỗi mic thu lệch 1 bên tai), xử lý giọng MC theo `voice_profile` (`clarity` mặc định / `noisy` / `raw`) chuẩn hóa 2-pass về **`-14.0 LUFS` / `-1.0 dBTP`**. Tiếng máy B-roll được tự động chuẩn hóa *sau* EQ khoét dải tần giọng nói (`2.4 kHz`) về **`-24.0 LUFS`** và dùng **sidechain ducking nhẹ** (`~ -13 đến -15 dB` dưới giọng khi MC nói, `~ -10 dB` ở khoảng nghỉ).

---

## 🛠️ 3. QUY TRÌNH THỰC THI 4 BƯỚC

### Bước 1: Quét video MC & Kho footage (`prepare_project.py`)
```powershell
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\prepare_project.py" --mc "<MC_VIDEO>" --footage "<FOOTAGE_DIR>" --scratch "<SCRATCH>"
```
- Mở `<SCRATCH>\mc_proxy.mp4` bằng `read_file` để nghe chính xác từng câu chị/anh MC nói.
- Mở `<SCRATCH>\mc_crop_guide.jpg` bằng `read_file` để kiểm tra khung `mc_crop` mặc định `[840, 1024, 120, 280]` có ôm gọn mặt & vai MC mới không (nếu lệch thì chỉnh tọa độ `mc_crop` trong `project.json`).
- Kiểm tra `audio_health` trong `<SCRATCH>\mc_analysis.json` (và dòng `MC_AUDIO` in ra) để lấy `recommended_voice_profile` (`clarity` hoặc `noisy`) điền vào `project.json`.
- Mở các ảnh sheet được in ra (từ cache `D:\Tool\temp\edit_video_sale_cache\...`) để chọn đúng file & mốc `IN–OUT` khớp lời nói.

### Bước 2: Lập `project.json` & Dựng ảnh Storyboard (`render_storyboard.py`)
- Tạo `<SCRATCH>\project.json` theo đúng [project_schema.md](./references/project_schema.md) (chú ý cắt trước outro CapCut theo `recommended_end_sec` trong `mc_analysis.json`, mỗi cụm phụ đề `1..5` chữ).
- Chạy kiểm tra khô + dựng bảng ảnh Storyboard:
```powershell
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\render_video.py" --project "<SCRATCH>\project.json" --scratch "<SCRATCH>" --dry-run
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\render_storyboard.py" --project "<SCRATCH>\project.json" --out-dir "<ARTIFACT_OR_SCRATCH>"
```
- *(Nếu không có `/goal`)*: Mở kiểm tra `storyboard_sheet_part*.jpg`, viết Storyboard kèm ảnh để người dùng nhắn **Duyệt** trước khi sang Bước 3.

### Bước 3: Kiểm tra thử 1 khung hình / âm thanh & Render Final (`render_video.py`)
```powershell
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\render_video.py" --project "<SCRATCH>\project.json" --scratch "<SCRATCH>" --preview-frame 16.0
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\render_video.py" --project "<SCRATCH>\project.json" --scratch "<SCRATCH>" --preview-audio
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\render_video.py" --project "<SCRATCH>\project.json" --scratch "<SCRATCH>"
```
- Mở `<SCRATCH>\preview_16.0.jpg` xác nhận HUD + Karaoke không chồng lấn; tùy chọn nghe `<SCRATCH>\preview_audio.m4a` kiểm tra độ rõ giọng & tiếng máy trước khi chạy render đầy đủ (xuất mặc định `<mc_dir>\<mc_stem>_final.mp4`).

### Bước 4: Hậu kiểm toàn diện (`verify_video.py`)
```powershell
& "D:\PhanHoangDuc\tools\vieneu-tts-venv\Scripts\python.exe" "<SKILL_DIR>\scripts\verify_video.py" --video "<FINAL_MP4>" --scratch "<SCRATCH>" --expected-dur <DUR_SEC>
```
- Kiểm tra `VERIFY PASS` (`1080×1920`, `30fps`, chuẩn EBU R128 **`-14.0 ± 1.5 LUFS`**, `True Peak <= -0.5 dBTP`, không vỡ/không im lặng).
- Mở `<SCRATCH>\verify_grid.jpg` và `<SCRATCH>\verify_end.jpg` bằng `read_file` xác nhận 100% khung hình sạch, không dính outro CapCut.

---

## 🚫 4. RANH GIỚI AN TOÀN
1. **Không bao giờ sửa, xóa hay ghi đè** file MC gốc và kho `D:\Tool\KHO_FOOTAGE`.
2. **Không đặt file tạm** trong thư mục video của người dùng — mọi file build/preview đặt trong `<SCRATCH>`, cache sheet đặt trong `D:\Tool\temp\edit_video_sale_cache\`.
3. **Không tự ý thêm nhạc nền, SFX hay watermark** trừ khi người dùng yêu cầu rõ trong `project.json`.
