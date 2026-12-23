# Hướng dẫn nạp ROM Khanh Router OS cho Xiaomi Mi Router 3 Pro (R3P)

Bộ file ROM được build riêng cho **Xiaomi Mi Router 3 Pro (MT7621A · 512MB RAM · 256MB NAND)** — đã tích hợp sẵn **Khanh Router OS** (bỏ sạch LuCI và bỏ nút Reset về OpenWrt), cài sẵn `Python3 + Flask + Waitress`, `Xray`, `Tailscale`, trọn bộ **driver 4G/5G + `sms-tool` (eko.one.pl)**, đã **gỡ `usb-modeswitch`** và **vá sẵn lỗi `PIN2`** cho Dell DW5821e.

---

## Thông tin truy cập sau khi nạp ROM
- **Địa chỉ quản trị (IP mặc định)**: **`http://192.168.5.1`**
- **Wi-Fi mặc định**: `KhanhRouter_2G` / `KhanhRouter_5G` — Mật khẩu: `12345678`
- **Mật khẩu SSH root** (nếu cần cứu hộ): `@Khanh2001`

---

## Cách 1: Nạp 1 file `breed-factory.bin` thẳng qua BreedWeb (Khuyên dùng!)

File **`khanh-router-r3p-*-breed-factory.bin`** đã được ghép chuẩn bố cục NAND R3P của Breed:
- `0x200000` (0–4MB): `kernel0` (`uImage`)
- `0x600000` (4–8MB): `kernel1` (`uImage`)
- `0xA00000` (từ 8MB): phân vùng `UBI` rootfs (khớp tuyệt đối từng byte với bảng phân vùng Xiaomi R3P — khởi động được ở cả `bootfw=1` lẫn `bootfw=2`!).

### Các bước nạp trên BreedWeb:
1. Rút nguồn router, nhấn giữ nút **Reset**, cắm nguồn giữ ~5–8 giây đến khi đèn nhấp nháy → mở **`http://192.168.1.1`** (IP của BreedWeb).
2. Vào **固件更新 (Firmware Update)**.
3. Chọn **闪存布局 (Flash Layout)**: **`小米路由器 3 Pro (R3P)`** (hoặc layout mặc định nạp từ `0x200000` / `Firmware`).
4. Tích ô **固件 (Firmware)** → chọn file **`khanh-router-r3p-*-breed-factory.bin`**.
5. Bấm **上传 (Upload)** → **更新 (Update)** → chờ router tự khởi động lại khoảng **60–90 giây**.
6. Đổi máy tính sang nhận IP tự động (DHCP) → mở trình duyệt vào **`http://192.168.5.1`** để vào thẳng **Khanh Router OS**!

*(Lưu ý: Nếu trước đó bạn từng sửa biến môi trường `autoboot.command` trên BreedWeb, hãy đảm bảo không trỏ sai địa chỉ — hoặc để mặc định / `boot flash 0x600000` / `xiaomi.r3g.bootfw=2` đều khởi động bình thường vì cả `0x200000` và `0x600000` đều có kernel chuẩn!)*

---

## Cách 2: Nâng cấp từ OpenWrt / Khanh Router OS đang chạy (`sysupgrade.bin`)
```sh
sysupgrade -n /tmp/khanh-router-r3p-*-sysupgrade.bin
```
Chờ ~90 giây rồi truy cập **`http://192.168.5.1`**.
