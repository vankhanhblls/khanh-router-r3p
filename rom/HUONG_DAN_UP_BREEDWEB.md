# KHANH OS v15.3.0 — Phiên bản Lite 4G & VPN (Xiaomi R3P & Xiaomi R3G)

Bản ROM độc lập siêu nhẹ chuyên dụng cho **Card 4G / USB 4G / USB Tethering / WAN** và **VPN toàn hệ thống**, tích hợp **mã hóa gói hệ thống (`HMAC-SHA256-CTR`)** và **chữ ký số `RSA-2048-SHA256`** chống bung sửa ROM.

Hỗ trợ đầy đủ 2 dòng phần cứng MT7621:
- **Xiaomi Mi Router 3 Pro (R3P):** MT7621A, 512MB RAM, 256MB NAND
- **Xiaomi Mi Router 3G (R3G v1 — bản 128MB NAND có cổng USB 3.0):** MT7621A, 256MB RAM, 128MB NAND

## Tính năng nổi bật bản v15.3.0
- **Fix lỗi xem camera DMSS & kết nối UltraViewer qua VPN/Proxy:** Hỗ trợ chuyển tiếp **UDP TPROXY** (`iptables-mod-tproxy` + `kmod-ipt-tproxy`) qua đường hầm VPN/Proxy cho P2P DMSS & UltraViewer UDP 2112 (không đụng DNS chống rò rỉ cổng 53, vẫn giữ nguyên chặn WebRTC & Kill-Switch); **tắt hoàn toàn sniffing** tránh treo giao thức nhị phân, tăng bộ đệm Xray (64 KB) và thời gian giữ kết nối (`handshake` 10s, `connIdle` 600s, `conntrack` UDP timeout).
- **Cập nhật hệ thống trực tuyến từ máy chủ (OTA):** Tự động thông báo khi có bản mới, hỗ trợ 2 chế độ **Cập nhật tự động** và **Cập nhật thủ công** (hoặc nạp file `.bin` trực tiếp), tự chọn đúng bản cho Xiaomi R3P / R3G, đối chiếu SHA-256 & tương thích phần cứng trước khi nâng cấp và giữ nguyên cấu hình người dùng.
- **Vòng quay xử lý & chống nhấn đúp toàn giao diện:** Mọi nút thao tác đều tự khóa & hiển thị vòng xoay chờ đến khi xử lý xong.
- **Khóa chặt chế độ kết nối đầu vào:** Chọn `Chỉ dùng Card 4G / USB 4G / USB Tethering` sẽ tắt hẳn cổng WAN dây (`disabled=1, auto=0`) để tránh cắm dây vẫn chạy nhầm; chế độ `Tự động` hiển thị đúng đường mạng đang hoạt động thực tế.
- **Tối ưu ẩn phát sóng Wi-Fi công suất cao (tương đương Padavan):** Mở ngưỡng công suất phần cứng tối đa (28 dBm), bật Beamforming / LDPC / STBC / Short-GI, kênh 5 GHz 149 (UNII-3 công suất đỉnh, 0 giây chờ DFS) cho cả Xiaomi R3P và R3G.
- **Nút Test Ping VPN ngay trang chủ**, **Sơ đồ trực quan giao diện mạng thời gian thực**, và **Mã hóa gói hệ thống + Chữ ký số RSA-2048** chống bung sửa ROM.

## Thông số mặc định sau khi nạp ROM
- **Địa chỉ quản trị:** `http://192.168.5.1`
- **Wi-Fi mặc định:** `KHANH` (2.4 GHz) và `KHANH_5G` (5 GHz)
- **Múi giờ:** Luôn cố định **GMT+7 (Asia/Ho_Chi_Minh)**, tự động lấy giờ từ sóng trạm 4G (NITZ) kể cả khi SIM không có data.

## Cách nạp 1 bước qua BreedWeb

### 1. Dành cho Xiaomi Mi Router 3 Pro (R3P)
1. Tắt nguồn router, giữ nút **Reset** rồi cắm nguồn ~5 giây cho tới khi đèn nháy, truy cập BreedWeb (`http://192.168.1.1`).
2. Vào mục **Cập nhật Firmware (固件更新)** → chọn file **`khanh-router-r3p-v15.3.0-breed-factory.bin`**.
3. Tích chọn **Flash Layout: Xiaomi R3P / 0x200000** và bấm **Upload / Update**.
4. Chờ 1–2 phút router khởi động xong → kết nối Wi-Fi **`KHANH`** → mở **`http://192.168.5.1`**.

### 2. Dành cho Xiaomi Mi Router 3G (R3G v1)
1. Vào BreedWeb (`http://192.168.1.1`) tương tự bước trên.
2. **Cách 1 (1 file):** Chọn mục cập nhật Firmware → chọn **`khanh-router-r3g-v15.3.0-breed-factory.bin`** với Flash Layout **`0x200000` (Xiaomi R3G)** → Upload.
3. **Cách 2 (tách 2 file nếu Breed yêu cầu):** Chọn **`khanh-router-r3g-v15.3.0-breed-kernel1.bin`** vào mục `kernel1` và **`khanh-router-r3g-v15.3.0-breed-rootfs0.bin`** vào mục `rootfs0` → Upload.
4. Nếu router đã chạy KHANH OS / firmware tương thích sẵn: nạp trực tiếp file **`khanh-router-r3g-v15.3.0-sysupgrade.bin`** (hoặc **`khanh-router-r3p-v15.3.0-sysupgrade.bin`** cho R3P) hoặc cập nhật trực tiếp từ mục **Hệ thống -> Cập nhật hệ thống**.

## Xác minh chữ ký số file ROM `.bin`
Mỗi tệp `.bin` đều kèm chữ ký số `.bin.sig` và khóa công khai `rom-signing-public.pem`:
```bash
openssl dgst -sha256 -verify rom-signing-public.pem -signature khanh-router-r3g-v15.3.0-breed-factory.bin.sig khanh-router-r3g-v15.3.0-breed-factory.bin
```
