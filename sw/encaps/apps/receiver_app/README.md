# Ứng dụng PC

Ứng dụng Python đảm nhiệm kết nối TCP phía gửi, điều phối Encaps qua UART và giải mã AES-256-GCM. Giao diện Tkinter hiển thị trạng thái kết nối, các bước trao đổi khóa, thời gian xử lý và văn bản đã xác thực.

## Chế độ hoạt động

| Chức năng | Demo PC | STM32 UART |
|---|---|---|
| KeyGen/Decaps | Demo peer dùng DLL ML-KEM | Demo peer PC hoặc phân hệ FPGA/PS bên gửi |
| Encaps | DLL ML-KEM trên PC | Firmware STM32 nhận ek và m |
| HKDF/AES-GCM | Thư viện cryptography | Thư viện cryptography |
| Kênh mạng | TCP loopback hoặc LAN/VPN | TCP và UART cục bộ |

Thời gian hiển thị ở mục Encaps/UART bao gồm thời gian truyền và chờ thiết bị, không phải thời gian tính toán thuần trên MCU. Khóa bí mật dk không truyền đến app nhận; ss không truyền qua TCP.

## Môi trường thực thi

Python có Tkinter, dependency trong `requirements.txt` và DLL `build_artifacts/host/mlkem_api.dll` cho chế độ demo. DLL được build bằng GCC/MinGW-w64. Các lệnh chạy từ thư mục gốc repository:

```powershell
python -m pip install -r apps\receiver_app\requirements.txt
python tests\host\verify_acvp.py
python apps\receiver_app\app.py
```

`run_receiver.cmd` tại thư mục gốc và `start.cmd` tại thư mục app khởi chạy cùng giao diện. Chế độ UART không cần DLL ở máy nhận; demo peer và kiểm thử trên PC cần DLL.

## Luồng xử lý

1. Máy nhận tạo session và gửi `hello`.
2. Máy gửi cung cấp ek 1184 byte từ KeyGen.
3. Backend thực hiện Encaps; chế độ UART gửi ek và m 32 byte mới từ `os.urandom` đến STM32.
4. Máy nhận gửi ct 1088 byte qua TCP. Máy gửi Decaps để khôi phục ss.
5. Hai phía dùng HKDF-SHA256 để suy ra khóa AES 256 bit từ ss và session.
6. Máy nhận xác thực tag AES-GCM, giải mã UTF-8 và hiển thị nội dung hợp lệ.

Mỗi phiên xử lý một bản tin. Tùy chọn **Thử sửa bản mã** trong demo kiểm tra việc từ chối tag sai. Nội dung lỗi không được đưa vào ô kết quả và không tăng bộ đếm bản tin hợp lệ.

## Cấu hình kết nối

Mặc định server nhận tại `127.0.0.1:8765`. Kết nối LAN sử dụng địa chỉ listen `0.0.0.0` trên máy nhận và địa chỉ IP thực của máy nhận trên máy gửi. `0.0.0.0` không phải địa chỉ đích kết nối. Firewall và VPN thuộc cấu hình hạ tầng mạng.

Lệnh chạy phía gửi trên cùng máy:

```powershell
python apps\receiver_app\sender_simulator.py --host 127.0.0.1 --port 8765 --text "Thu nghiem ML-KEM"
```

Chế độ **STM32 qua UART** sử dụng cổng COM của adapter nối MCU, baud mặc định 115200 (phải trùng `build.py --baud`) và firmware trong [phân hệ STM32](../../firmware/stm32_encaps/README.md). Cổng COM chỉ được mở bởi một chương trình tại một thời điểm. Nút **Gửi bản tin demo** dùng được ở cả hai chế độ: ở chế độ STM32, PC đóng vai phía FPGA (KeyGen/Decaps) còn Encaps chạy trên STM32 thật.

Giao diện hiển thị hai số đo riêng: **Encaps (tổng vòng)** là thời gian từ lúc gửi yêu cầu UART tới khi nhận đủ kết quả; **Encaps thuần trên MCU** là `encaps_cycles / clock_hz` do firmware đo bằng DWT. Hiệu hai số chủ yếu là thời gian truyền UART.

## Cấu trúc module

| File | Trách nhiệm |
|---|---|
| `app.py` | Giao diện, điều khiển luồng chạy và hiển thị |
| `receiver_server.py` | TCP server, trình tự phiên và giải mã |
| `protocol.py` | JSON, framing, kiểm tra trường, HKDF và AAD |
| `kem_backends.py` | Backend DLL và backend UART |
| `sender_simulator.py` | Máy gửi mô phỏng phân hệ KeyGen/Decaps |
| `test_receiver.py` | Kiểm thử chức năng và trường hợp lỗi |

Đặc tả gói tin nằm trong [PROTOCOL.md](PROTOCOL.md). ML-KEM tái sử dụng mlkem-native; AES-GCM/HKDF sử dụng cryptography/OpenSSL. Giao diện, giao thức và adapter thuộc phần tích hợp của dự án.

## Kiểm chứng và giới hạn

Bộ kiểm thử app ghi nhận 11/11 PASS ngày 23/11/2026, gồm Unicode, nội dung rỗng/64 KiB, phiên mới, sửa tag, UART giả lập, timeout, hủy, sai phiên/độ dài, TCP phân mảnh và dừng kết nối. Lệnh tái lập:

```powershell
python apps\receiver_app\test_receiver.py
```

UART vật lý đã kiểm chứng với STM32F405; chưa kiểm chứng hai PC vật lý hoặc Internet/NAT. Giao thức chưa xác thực danh tính đối tác bằng TLS/chứng thư. ACK chưa có MAC riêng. Log không chứa khóa, seed hay bản rõ; nội dung giải mã chỉ hiển thị trên giao diện. Python không bảo đảm xóa mọi bản sao khóa trong bộ nhớ.
