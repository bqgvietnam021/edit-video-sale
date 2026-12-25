# Schema `project.json` & Bản Đồ Tọa Độ 9:16

## 1. Cấu trúc `project.json`

```json
{
  "mc_video": "D:\\PhanHoangDuc\\Video Sale06\\Nguyen Lanh\\V01\\Lanh_b300.mov",
  "footage_dir": "D:\\Tool\\KHO_FOOTAGE\\may_dua_b300",
  "output_video": "D:\\PhanHoangDuc\\Video Sale06\\Nguyen Lanh\\V01\\Lanh_b300_final.mp4",
  "fps": 30,
  "mc_crop": [840, 1024, 120, 280],
  "shots": [
    {"id": "S01", "file": null, "in_sec": 0.0, "frames": 165, "audio_gain": 0.0},
    {"id": "S02", "file": "20230529_085848.mp4", "in_sec": 0.2, "frames": 135, "audio_gain": 0.9}
  ],
  "timeline_runs": [
    {"type": "FULL", "start_frame": 0, "frames": 165},
    {"type": "TRANS", "start_frame": 165, "frames": 11, "from": "FULL", "to": "PIP_STD"},
    {"type": "PIP_STD", "start_frame": 176, "frames": 487}
  ],
  "hud_cards": [
    {"start": 0.3, "end": 5.4, "icon": "bolt", "kicker": "CƠ HỘI TẠI NHÀ", "hero": "ĐIỆN 220V • KIẾM THU NHẬP"}
  ],
  "cta_card": {"start": 70.6, "end": 76.0, "line1": "BÌNH LUẬN BÊN DƯỚI", "line2": "ĐỂ NHẬN BÁO GIÁ"},
  "subtitles": {"font_size": 66, "max_words": 5},
  "speech_intervals": [
    {"start": 0.0, "end": 9.59, "chunks": [["Nếu", "nhà", "bác", "nào"], ["chỉ", "có", "điện", "gia", "đình"]]}
  ],
  "audio": {
    "voice_profile": "clarity",
    "target_lufs": -14.0,
    "true_peak_db": -1.0,
    "auto_center_voice": true,
    "machine_volume": 1.0,
    "machine_target_lufs": -24.0,
    "machine_ducking": true,
    "bgm_path": null
  }
}
```

### Giải thích khối `audio` & `shots[].audio_gain`
- `voice_profile`: `"clarity"` (mặc định: lọc ù + khử ồn nhẹ + EQ tôn phụ âm + de-esser + nén nhẹ), `"noisy"` (quay xưởng/ngoài trời ồn), hoặc `"raw"` (chỉ lọc ù 70 Hz + chuẩn hóa loudness).
- `target_lufs` / `true_peak_db`: Mục tiêu chuẩn hóa 2-pass EBU R128 (`-14.0 LUFS` / `-1.0 dBTP`).
- `auto_center_voice`: `true` — tự phát hiện mic thu lệch 1 bên tai (`left_only`/`right_only`) để nhân đôi chuẩn tâm 2 kênh.
- `machine_volume`: Hệ số tổng cho lớp tiếng máy B-roll (`1.0` = mức nền chuẩn, `0.0` = tắt toàn bộ tiếng máy).
- `machine_target_lufs` & `machine_ducking`: Mỗi shot B-roll có `audio_gain > 0` được tự động chuẩn hóa *sau* EQ khoét giọng (`2.4 kHz`) về `-24.0 LUFS`, sau đó sidechain ducking nhẹ tự hạ êm `~3–5 dB` (`~ -13 đến -15 dB` dưới giọng khi MC nói).
- `shots[].audio_gain`: `0.0` = tắt tiếng shot đó, `0.8..1.0` = trọng số tương đối trên nền máy chuẩn (tự động tương thích ngược nếu file cũ dùng `0.08..0.14`).
- `bgm_path`: Luôn giữ `null` (không chèn nhạc nền).

---

## 2. Bản đồ tọa độ 3 tầng (`1080×1920` — Bố cục V5 Chuẩn TikTok & Reels)

Hỗ trợ `"safe_zone_mode": "organic"` (mặc định, chừa `460px` đáy & `270px` trên) hoặc `"ads"` (đẩy phụ đề lên `y_bottom = 1320` để né nút CTA quảng cáo).

| Thành phần | Tọa độ X (`organic`) | Tọa độ Y (`organic`) | Ghi chú |
| :--- | :--- | :--- | :--- |
| **MC PiP (`PIP_STD` góc trên trái)** | `x: 56..296` | `y: 270..562` | `240×292px`, viền trắng `#FFFFFF`, `r=20` |
| **Thẻ HUD (góc trên phải cạnh MC)** | `x: 320..990` (`max_w=670`) | `y: 278..392` (`hud_y=266`) | Cao `114px`, tự co chữ nếu dài, chỉ bật ở ~9 thông số chính |
| **Vùng khoe máy (Toàn trung tâm)** | `0..1080` | `y: 410..1260` | Khoảng thoáng `~850px` không chữ không PiP để ngắm trọn máy |
| **Phụ đề Karaoke (Kiểu CapCut)** | Căn giữa `x=500` (`80..920`) | `y_bottom = 1460` (`sub_y=1180`) | Tối đa 5 chữ/cụm, `font_size=66`, bo hộp vàng `#FFD60A` |
| **Thẻ CTA cuối (`S17`)** | Căn giữa `x=475` (`105..845`) | `y: 1080..1210` (`cta_y=1035`) | Nằm gọn giữa cằm MC và phụ đề CapCut |
| **Vùng UI nền tảng** | `x > 890` ở nửa dưới | `y < 270` trên / `y > 1460` đáy | Để trống cho Header, Cột nút phải & Caption đáy |

---

## 3. Danh sách 9 Icon Vector HUD hỗ trợ

- `bolt`: Điện 220V, 1 pha, aptomat
- `gear`: Động cơ, công suất kW, cấu tạo máy
- `gauge`: Năng suất kg/giờ, tốc độ
- `blade`: Dao băm, buồng nghiền
- `layers`: Mặt sàng, phụ kiện tặng kèm, tháo lắp vệ sinh
- `leaf`: Nguyên liệu nông sản (vỏ dừa, mùn mịn, xơ tơi)
- `factory`: Xưởng sản xuất, công ty Bình Quân
- `shield`: An toàn vận hành, bảo hành
- `chat`: CTA bình luận nhận báo giá

---

## 4. Hướng dẫn chỉnh `mc_crop` cho MC mới

`mc_crop` có định dạng `[cw, ch, cx, cy]` trên khung hình MC đã chuẩn hóa `1080×1920`.
- Mặc định: `[840, 1024, 120, 280]` (tỷ lệ `~320:390`).
- Bước 1 (`prepare_project.py`) luôn xuất `<SCRATCH>\mc_crop_guide.jpg` có vẽ sẵn khung xanh và thước đo 200px. Nếu đầu MC cao hơn/thấp hơn, chỉ cần dời `cy` lên/xuống trong `project.json`.
