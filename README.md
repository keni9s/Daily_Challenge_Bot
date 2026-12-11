# TDS Randomizer Discord Bot

Bot Discord lấy dữ liệu trực tiếp từ **[TDS Randomizer (tools.tds.wiki)](https://tools.tds.wiki/misc/randomizer/)** để random ngẫu nhiên **5 Tower** (tên + ảnh), **Map** (tên + ảnh), và **Gamemode** (tên + ảnh), gửi vào channel Discord qua Slash Command hoặc tự động hằng ngày (Daily Challenge).

## Tính năng
- **`/random`**: Random loadout 5 Tower, Map và Gamemode kèm bộ lọc trực tiếp:
  - Chọn cố định `mode` hoặc `map_name` (có autocomplete).
  - Lọc `map_category` (`Regular`, `Community`, `Hardcore`, `Special`, `Event`, `Story`, `PVP`, `Sandbox`, `All`) và `map_difficulty`.
  - Bật/tắt loại bỏ Tower: `exclude_removed`, `exclude_golden`, `exclude_exclusive`, `exclude_evolved`.
  - Đính kèm link kết quả mở trực tiếp trên `tools.tds.wiki/misc/randomizer/?...`.
- **Daily Challenge tự động**: Tự động gửi thử thách mới mỗi ngày theo giờ cấu hình (`DAILY_HOUR`, `DAILY_MINUTE`, `TIMEZONE`) vào `DAILY_CHANNEL_ID`.
- **`/daily-now`**: Gửi ngay Daily Challenge (dành cho thành viên có quyền *Manage Channels*).
- **`/refresh-data`**: Làm mới cache dữ liệu từ `tools.tds.wiki` (dành cho *Manage Server*).
- **Render-ready**: Chạy sẵn HTTP health check (`GET /health`) trên `$PORT` để deploy miễn phí lên Render.

---

## 1. Tạo Discord Bot & Lấy Token
1. Truy cập [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. Vào tab **Bot** → bấm **Reset Token** và copy `DISCORD_TOKEN`.
   - Không cần bật Privileged Gateway Intents vì bot dùng Slash Commands (`/`).
3. Vào tab **OAuth2 → URL Generator**:
   - Scopes: chọn `bot` và `applications.commands`.
   - Bot Permissions: chọn `Send Messages`, `Embed Links`, `View Channel`.
   - Mở URL được tạo để mời bot vào server Discord của bạn.
4. Lấy **Channel ID** để gửi Daily Challenge: trong Discord bật *Developer Mode* (Cài đặt → Nâng cao), chuột phải vào channel → **Copy Channel ID**.

---

## 2. Chạy thử trên máy (Local)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```
Mở `.env` điền `DISCORD_TOKEN` và `DAILY_CHANNEL_ID`, sau đó chạy:
```powershell
python -m bot.main
```

---

## 3. Deploy miễn phí lên Render
1. Push thư mục project này lên GitHub repo.
2. Trên [Render](https://render.com/), chọn **New + → Blueprint** (hoặc **Web Service**) và kết nối tới GitHub repo của bạn (`render.yaml` đã được cấu hình sẵn).
3. Trong mục **Environment Variables** trên Render, điền:
   - `DISCORD_TOKEN`: Token bot Discord của bạn.
   - `DAILY_CHANNEL_ID`: ID channel nhận Daily Challenge.
   - (Tuỳ chọn) `DAILY_HOUR`, `DAILY_MINUTE`, `TIMEZONE` (mặc định `8`, `0`, `Asia/Ho_Chi_Minh`).
4. **Giữ bot online 24/7 trên gói Free**: Gói Web Service miễn phí của Render sẽ tự ngủ sau 15 phút không có request HTTP. Bạn hãy tạo một monitor miễn phí trên [UptimeRobot](https://uptimerobot.com/) hoặc [cron-job.org](https://cron-job.org/) để ping `https://<ten-app-cua-ban>.onrender.com/health` mỗi 5–10 phút.
