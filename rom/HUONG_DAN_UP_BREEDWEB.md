# KHANH OS — Phiên bản Lite 4G & VPN (Xiaomi Mi Router 3 Pro — R3P)

Bản ROM độc lập siêu nhẹ chuyên dụng cho **Card 4G / USB 4G** và **VPN**, tối ưu hiệu năng tối đa cho phần cứng Xiaomi R3P (MT7621A, 512MB RAM, 256MB NAND).

## Thông số mặc định sau khi nạp ROM
- **Địa chỉ quản trị:** `http://192.168.5.1`
- **Tài khoản đăng nhập mặc định:** `admin` / `admin`
- **Wi-Fi mặc định:** `KHANH` (2.4 GHz) và `KHANH_5G` (5 GHz) — Mật khẩu: `12345678`
- **Múi giờ:** Luôn cố định **GMT+7 (Asia/Ho_Chi_Minh)**, tự động lấy giờ từ trạm phát sóng 4G (NITZ) kể cả khi SIM 4G không có data.

## Cách nạp 1 bước qua BreedWeb
1. Tắt nguồn router, giữ nút **Reset** rồi cắm nguồn ~5 giây cho tới khi đèn nháy, truy cập BreedWeb (`http://192.168.1.1`).
2. Vào mục **Cập nhật Firmware (固件更新)** → chọn file **`khanh-router-r3p-v13.0.0-breed-factory.bin`**.
3. Tích chọn **Flash Layout: Xiaomi R3P / 0x200000** và bấm **Upload / Update**.
4. Chờ 1–2 phút router khởi động xong → kết nối Wi-Fi **`KHANH`** (hoặc cắm dây LAN) → mở **`http://192.168.5.1`** và đăng nhập **`admin` / `admin`**.
