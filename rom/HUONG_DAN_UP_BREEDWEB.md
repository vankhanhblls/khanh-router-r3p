# KHANH OS v15.7.0 — Phiên bản Lite 4G & VPN (Đa dòng máy: Xiaomi, Newifi, JCG, HiWiFi, x86/x64 & ARM64)

Bản ROM độc lập siêu nhẹ chuyên dụng cho **Card 4G / USB 4G / USB Tethering / WAN** và **VPN toàn hệ thống** (hỗ trợ xem camera **DMSS**, **UltraViewer** qua UDP TPROXY + tắt hoàn toàn sniffing).

## Danh sách thiết bị hỗ trợ & cập nhật OTA ngay trong Cài đặt
Tất cả các dòng máy dưới đây đều **tự nhận diện bo mạch** (bao gồm tự phân biệt **Legacy BIOS vs UEFI** trên x86/x64) để cập nhật trực tiếp trong **Hệ thống → Cập nhật hệ thống** (Tự động / Thủ công / Tải lên tệp `.bin` hoặc `.img.gz`):

### 1. Dòng Xiaomi (MT7621 NAND 128MB–256MB)
- **Xiaomi Mi Router 3 Pro (R3P):** `khanh-router-r3p-v15.7.0-breed-factory.bin` (BreedWeb 1 file) · `khanh-router-r3p-v15.7.0-sysupgrade.bin` (OTA / nâng cấp)
- **Xiaomi Mi Router 3G (R3G v1):** `khanh-router-r3g-v15.7.0-breed-factory.bin` (BreedWeb 1 file, layout `0x200000`) · `breed-kernel1.bin` + `breed-rootfs0.bin` · `sysupgrade.bin`
- **Xiaomi Mi Router 4:** `khanh-router-mi4-v15.7.0-breed-factory.bin` · `breed-kernel1.bin` + `breed-rootfs0.bin` · `sysupgrade.bin`
- **Xiaomi Mi Router AC2100 (Trụ đen):** `khanh-router-mi-ac2100-v15.7.0-breed-factory.bin` · `breed-kernel1.bin` + `breed-rootfs0.bin` · `sysupgrade.bin`
- **Xiaomi Redmi Router AC2100 (6 râu):** `khanh-router-redmi-ac2100-v15.7.0-breed-factory.bin` · `breed-kernel1.bin` + `breed-rootfs0.bin` · `sysupgrade.bin`

### 2. Dòng Newifi & Router MT7621 phổ biến (32MB NOR / 128MB NAND)
- **Newifi D2 (Newifi 3 — 32MB Flash, 512MB RAM, USB 3.0):** `khanh-router-newifi-d2-v15.7.0-sysupgrade.bin` (nạp trực tiếp 1 file qua BreedWeb & dùng cho OTA!)
- **Newifi D1 (32MB Flash, 256MB RAM, USB 3.0):** `khanh-router-newifi-d1-v15.7.0-sysupgrade.bin` (nạp trực tiếp 1 file qua BreedWeb & dùng cho OTA!)
- **JCG Q20 (Wi-Fi 6 MT7621 — 128MB NAND):** `khanh-router-jcg-q20-v15.7.0-factory.bin` · `sysupgrade.bin`
- **HiWiFi HC5962 / B70 (128MB NAND):** `khanh-router-hiwifi-hc5962-v15.7.0-factory.bin` · `sysupgrade.bin`

### 3. PC / Mini PC / Máy ảo x86_64 & x86 32-bit (tích hợp sẵn driver Intel I211/I219/I225, Realtek, VMware, 4G USB/M.2)
- **x86_64 Legacy BIOS:** `khanh-router-x86-64-v15.7.0-combined.img.gz`
- **x86_64 UEFI:** `khanh-router-x86-64-v15.7.0-combined-efi.img.gz`
- **x86 32-bit Legacy BIOS:** `khanh-router-x86-32-v15.7.0-combined.img.gz`
- **x86 32-bit UEFI:** `khanh-router-x86-32-v15.7.0-combined-efi.img.gz`
> **Cách cài lần đầu trên PC / Mini PC / VM:** Giải nén hoặc ghi trực tiếp `.img.gz` ra ổ cứng / USB bằng **BalenaEtcher**, **Rufus** hoặc `gzip -dc file.img.gz | dd of=/dev/sdX bs=4M status=progress`. Các lần cập nhật sau chỉ cần bấm **Cập nhật ngay** ngay trong Cài đặt web (hệ thống tự nhận đúng bản BIOS hoặc UEFI)!

### 4. Soft Router ARM64
- **NanoPi R2S:** `khanh-router-nanopi-r2s-v15.7.0-sysupgrade.img.gz` (ghi ra thẻ nhớ MicroSD bằng BalenaEtcher / Rufus; cập nhật sau qua OTA trong Cài đặt)
- **Raspberry Pi 4:** `khanh-router-rpi4-v15.7.0-sysupgrade.img.gz` (ghi ra thẻ nhớ MicroSD bằng BalenaEtcher / Rufus; cập nhật sau qua OTA trong Cài đặt)

## Tính năng nổi bật bản v15.7.0
- **Bật / Tắt Tăng tốc phần cứng NAT (Hardware NAT Offloading):** Thêm nút bật/tắt trực tiếp trong mục **Hệ thống** giúp giảm tải CPU và tăng tối đa tốc độ truyền tải Internet WAN / 4G.
- **Popup thông tin tác giả kèm mã QR ngân hàng:** Hiển thị mã QR MB Bank sắc nét ngay trên popup khởi động 5 giây và trang Thông tin nhà phát triển.
- **Wi-Fi mặc định mở sẵn:** Tự động phát Wi-Fi `Van Khanh` (2.4 GHz) và `Van Khanh 5G` (5 GHz) **không mật khẩu** để kết nối nhanh ngay sau khi nạp ROM.
- **Hợp nhất 100% khối Test VPN (Trang chủ & Tab VPN) + Fix thêm Link Sub khi đang bật VPN:** Mỗi đường hầm VPN đang chạy mở sẵn cổng HTTP cục bộ `127.0.0.1:30000+slot` để Test VPN, tải/thêm Link Sub và kiểm tra IPv4/Ping đi trực tiếp qua đường hầm VPN đang sống (0ms khởi động, không cần mở tiến trình phụ, tự vượt chứng chỉ CA cũ & captive portal 4G).
- **Nâng cấp tab Kiểm tra Ping trực quan & Kiểm tra IPv4 thực tế:** Hiển thị rõ IPv4 công khai thực tế qua VPN và mạng gốc WAN/4G (kèm Quốc gia, ISP, trạng thái Ẩn IP gốc), đo trực quan từng gói tin TCP (qua VPN hoặc WAN) + ICMP với biểu đồ cột độ trễ, Min/TB/Max/Jitter và giải thích rõ khi nhà mạng chặn ICMP.
- **Fix lỗi Test đường hầm VPN/Proxy & gọn nút Test trong Tab VPN:** Tự động thử chế độ tương thích (`compat=True` cho VLESS/VMess, `socks5://` cho SOCKS5, `--proxy-insecure` cho HTTPS) và ưu tiên kiểm tra qua IP trực tiếp `1.1.1.1` (không phụ thuộc DNS) để khắc phục triệt để lỗi báo `TCP mở nhưng đường hầm không phản hồi`; mỗi máy chủ trong tab VPN chỉ hiển thị nút **Test** gọn nhẹ (bỏ bước test DNS).
- **Thêm tab Kiểm tra Ping:** Cho phép nhập tên miền hoặc địa chỉ IP bất kỳ để đo Ping ICMP (min/avg/max, tỉ lệ mất gói) kèm kiểm tra cổng TCP ngay trên giao diện router.
- **Hỗ trợ đa nền tảng & OTA tự động theo đúng bo mạch:** Tự nhận diện phần cứng + chế độ khởi động BIOS/UEFI, hỗ trợ nâng cấp trực tuyến hoặc tải lên thủ công cả `.bin` lẫn `.img.gz`, đối chiếu SHA-256 & `sysupgrade -T` và giữ nguyên cấu hình 4G, VPN, Wi-Fi.
- **Fix lỗi xem camera DMSS & kết nối UltraViewer qua VPN/Proxy:** Hỗ trợ chuyển tiếp **UDP TPROXY** qua đường hầm VPN/Proxy cho P2P DMSS & UltraViewer UDP 2112 (không đụng DNS chống rò rỉ cổng 53, vẫn giữ nguyên chặn WebRTC & Kill-Switch); **tắt hoàn toàn sniffing** tránh treo giao thức nhị phân, tăng bộ đệm Xray (64 KB) và thời gian giữ kết nối.
- **Tối ưu 4G / USB 4G / USB Tethering / WAN & Wi-Fi công suất cao** cùng **Sơ đồ mạng thời gian thực** và **Test Ping VPN trang chủ**.

## Thông số mặc định sau khi nạp ROM
- **Địa chỉ quản trị:** `http://192.168.5.1`
- **Wi-Fi mặc định:** `Van Khanh` (2.4 GHz) và `Van Khanh 5G` (5 GHz) — **Không mật khẩu**
- **Múi giờ:** Luôn cố định **GMT+7 (Asia/Ho_Chi_Minh)**, tự động lấy giờ từ sóng trạm 4G (NITZ) kể cả khi SIM không có data.
