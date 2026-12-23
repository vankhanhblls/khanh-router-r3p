# Hướng dẫn nạp ROM Khanh Router OS cho Xiaomi Mi Router 3 Pro (R3P)

Bộ file ROM được build tự động cho **Xiaomi Mi Router 3 Pro (MT7621A · 512MB RAM · 256MB NAND)** — đã tích hợp sẵn **Khanh Router OS** (bỏ hoàn toàn giao diện LuCI), `Python3 + Flask + Waitress`, `Xray-core`, `Tailscale`, trọn bộ **driver 4G/5G + `sms-tool` (eko.one.pl)**, đã **gỡ `usb-modeswitch`** và **vá sẵn lỗi `PIN2` (`required pin: 3 - pin2`)** cho card **Dell DW5821e**.

---

## Thông tin đăng nhập sau khi nạp ROM
- **Địa chỉ quản trị**: `http://192.168.1.1`
- **Wi-Fi mặc định**: `KhanhRouter_2G` / `KhanhRouter_5G` — Mật khẩu: `12345678`
- **Mật khẩu SSH root** (nếu cần cứu hộ): `@Khanh2001`

---

## Cách 1: Nạp qua BreedWeb (Khuyên dùng — An toàn nhất cho Xiaomi R3P)

> **Lưu ý cực kỳ quan trọng về Breed trên Xiaomi R3P (NAND 256MB)**:
> BreedWeb trên R3P hỗ trợ 2 kiểu nạp. **Nên ưu tiên Cách 1A (2 file `kernel1.bin` + `rootfs0.bin`)** nếu BreedWeb của bạn có mục **小米 R3P / 小米路由器3Pro (Dual partition)** để tránh lỗi bootloop do lệch phân vùng UBI!

### Cách 1A: Nạp 2 file `kernel1.bin` + `rootfs0.bin` qua BreedWeb
1. Rút nguồn router, nhấn giữ nút **Reset**, cắm nguồn giữ ~5–8 giây đến khi đèn nhấp nháy → mở trình duyệt vào **`http://192.168.1.1`**.
2. Vào mục **固件更新 (Firmware Update)**.
3. Chọn **闪存布局 (Flash Layout)**: **`小米路由器 3 Pro (R3P)`** (hoặc `小米 R3P 闪存布局`).
4. Tích chọn và nạp:
   - Ô **Firmware / Kernel (`kernel1`)**: chọn file **`khanh-router-r3p-*-breed-kernel1.bin`**
   - Ô **Rootfs (`rootfs0`)**: chọn file **`khanh-router-r3p-*-breed-rootfs0.bin`**
5. Vào mục **环境变量编辑 (Environment Variables)** trên BreedWeb, kiểm tra/thêm biến:
   - Tên biến: `xiaomi.r3g.bootfw` → Giá trị: `2` (nếu Breed là bản R3G/R3P dùng biến này để boot từ `kernel1`/`rootfs0`).
6. Bấm **更新 (Update)** → chờ router tự khởi động lại khoảng 60–90 giây → truy cập `http://192.168.1.1` là vào thẳng **Khanh Router OS**!

### Cách 1B: Nạp 1 file `factory.bin` qua BreedWeb (nếu BreedWeb chỉ có 1 ô Firmware)
1. Vào BreedWeb (`http://192.168.1.1`) → **固件更新 (Firmware Update)**.
2. Chọn **闪存布局**: `小米路由器 3 Pro` (R3P).
3. Tích ô **固件 (Firmware)** → chọn file **`khanh-router-r3p-*-breed-factory.bin`**.
4. Bấm **上传 (Upload)** → **更新 (Update)** và chờ router khởi động lại (~60–90 giây).

---

## Cách 2: Nâng cấp trực tiếp từ OpenWrt đang chạy (`sysupgrade.bin`)
Nếu Xiaomi R3P hiện đang chạy sẵn OpenWrt (như máy hiện tại của bạn), đây là cách **nhanh & an toàn 100% nhất**:
1. Copy file **`khanh-router-r3p-*-sysupgrade.bin`** vào `/tmp/` trên router (qua WinSCP / SCP).
2. SSH vào router và chạy:
   ```sh
   sysupgrade -n /tmp/khanh-router-r3p-*-sysupgrade.bin
   ```
3. Chờ router tự flash và khởi động lại (~90 giây) → mở `http://192.168.1.1` để đăng nhập thẳng **Khanh Router OS**!
