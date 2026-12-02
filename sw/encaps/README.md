# ML-KEM-768 Receiver (STM32 Encaps)

Ứng dụng trao đổi khóa ML-KEM-768 và giải mã AES-256-GCM, kết nối máy tính với STM32F405 qua UART (nhóm dùng F405; profile F411 vẫn được giữ). Đây là phân hệ phía nhận trong đồ án tăng tốc KeyGen ML-KEM-768 trên FPGA.

## Mục tiêu và phạm vi

Phân hệ thực hiện nhận khóa công khai qua TCP, chuyển yêu cầu Encaps đến STM32, trả bản mã KEM cho phía gửi và giải mã văn bản bằng khóa phiên. Hai chế độ hoạt động được triển khai:

- **Demo PC:** KeyGen, Encaps và Decaps chạy bằng thư viện C trên máy tính.
- **STM32 UART:** Encaps được giao cho firmware STM32; phía gửi sử dụng demo peer trên PC hoặc phân hệ FPGA/PS tương thích giao thức.

Repository chứa app Python, firmware STM32 và công cụ kiểm chứng. Accelerator PL, BSP và project Vitis của EBAZ4205 thuộc phân hệ khác.

## Kiến trúc

```text
Phia gui                                  Phia nhan
KeyGen -> ek, dk                           PC nhan + STM32
ek                  ----- TCP ----->      ek + m ----- UART -----> Encaps
ct                  <---- TCP ------      ct, ss <---- UART ------ STM32
Decaps(ct, dk) -> ss
HKDF(ss, session) -> khoa AES              HKDF(ss, session) -> khoa AES
AES-GCM(van ban)     ----- TCP ----->      Kiem tra tag -> giai ma -> hien thi
```

ML-KEM thiết lập khóa chung; AES-GCM mã hóa dữ liệu ứng dụng. Khóa bí mật `dk` được giữ ở phía gửi. Khóa chung `ss` và đầu vào ngẫu nhiên `m` chỉ truyền trên UART cục bộ, không đi qua TCP.

F411 không có RNG phần cứng. Cả hai cấu hình hiện nhận `m` 32 byte mới từ nguồn ngẫu nhiên hệ điều hành PC; RNG của F405 chưa được sử dụng. Mỗi kết nối TCP xử lý một lượt trao đổi khóa và một bản tin UTF-8 tối đa 64 KiB.

## Thành phần triển khai

| Thành phần | Chức năng | Mã nguồn |
|---|---|---|
| Giao diện | Cấu hình TCP/UART, tiến trình trao đổi, nội dung giải mã | `apps/receiver_app/app.py` |
| Máy nhận TCP | Điều phối phiên, HKDF và xác thực AES-GCM | `apps/receiver_app/receiver_server.py` |
| Giao thức | Framing, Base64, kích thước, mã phiên và AAD | `apps/receiver_app/protocol.py` |
| Backend | Gọi DLL trên PC hoặc gửi yêu cầu UART | `apps/receiver_app/kem_backends.py` |
| Firmware | USART2, PLL, đo chu kỳ DWT, parser JSON, Encaps và quản lý bộ nhớ | `firmware/stm32_encaps/` |
| Wrapper C | KeyGen, Encaps, Decaps và kiểm tra khóa trên PC | `src/` |
| Kiểm chứng | Vector NIST ACVP, thử lỗi, pipeline, giao tiếp và benchmark | `tests/`, các file `test_*.py`, `board_test.py` |
| Ghép nối | Vector cố định cho HKDF/AES-GCM/khung TCP | `apps/receiver_app/interop_vector.*` |
| Công cụ build | Biên dịch được trong thư mục có dấu tiếng Việt | `tools/ascii_build.py` |

ML-KEM tái sử dụng **mlkem-native v2.0.0 portable C**. AES-GCM/HKDF sử dụng `cryptography`, UART sử dụng `pySerial`, giao diện sử dụng Tkinter. Phần tích hợp của dự án gồm giao diện, giao thức, wrapper, firmware UART, cấu hình bộ nhớ và công cụ kiểm thử. Nguồn, phiên bản và giấy phép được giữ trong [third_party/mlkem-native](third_party/mlkem-native/README_INTEGRATION.md).

## Môi trường và thực thi

Môi trường đã kiểm tra: Windows x64, Python 3.11.9 có Tkinter, GCC/MinGW-w64 cho DLL PC và Arm GNU GCC 11.2.0 cho firmware. Các lệnh thực thi tại thư mục `sw/encaps`.

```powershell
python -m pip install -r apps\receiver_app\requirements.txt
python tests\host\verify_acvp.py
python apps\receiver_app\app.py
```

Lệnh `verify_acvp.py` tạo DLL và đối chiếu 80 ca NIST. Sau khi chuẩn bị môi trường, `run_receiver.cmd` khởi chạy giao diện. Chế độ **Demo trên PC** thực hiện toàn luồng bằng TCP loopback; tùy chọn **Thử sửa bản mã** kiểm tra nhánh từ chối tag không hợp lệ.

Kiểm thử phần mềm:

```powershell
python apps\receiver_app\test_receiver.py
python firmware\stm32_encaps\test_firmware.py
```

Build firmware khi `arm-none-eabi-gcc` có trong PATH:

```powershell
python firmware\stm32_encaps\build.py --board all
```

Compiler cũng có thể được chỉ định bằng `--compiler` hoặc biến môi trường `ARM_GCC`. Mặc định `build.py` chỉ build F405; `--board all` build thêm F411. File HEX/ELF/BIN được sinh tại `build_artifacts/stm32_encaps/f405` (và `f411` nếu có).

## Kết quả và giới hạn

| Nội dung | Kết quả đã ghi nhận ngày 02/12/2026 |
|---|---|
| NIST ACVP cho DLL PC | 80/80 PASS |
| Kiểm thử app | 14/14 PASS |
| Kiểm thử firmware C trên PC | 10/10 PASS |
| Build Cortex-M4 F411/F405 (PLL 84/168 MHz; Os, O2, O3) | PASS |
| STM32F405 thật (168 MHz, USART1 PA9/PA10, CP2102) | Ping, ACVP Encaps 25/25, pipeline 8/8 PASS |
| Encaps trên STM32F405 (100 lần) | 1 415 340 chu kỳ = 8,42 ms trung bình; vòng UART 115200 ≈ 301 ms ([số liệu](results/stm32f405/)) |
| Tích hợp FPGA và thử Internet thực tế | Chưa thực hiện |

Phạm vi kiểm chứng được trình bày trong [VALIDATION.md](VALIDATION.md). Kết quả host không thay cho kiểm thử phần cứng. Giao thức hiện chưa có TLS hoặc cơ chế xác thực danh tính đối tác; phạm vi thử nghiệm là localhost/LAN/VPN tin cậy. UART được coi là kết nối cục bộ tin cậy.

## Tổ chức repository

```text
apps/receiver_app/       App Python, demo peer, giao thuc va test
firmware/stm32_encaps/  Firmware C, linker/startup, build va probe
src/                   Wrapper ML-KEM va arena cho backend PC
third_party/           Thu vien goc, license va provenance
tests/                 Vector NIST va script build/kiem chung DLL
results/host/          Ket qua kiem thu da ghi nhan
README.md              Tong quan du an
VALIDATION.md          Phuong phap va ket qua kiem chung
```

Tài liệu thành phần: [Ứng dụng PC](apps/receiver_app/README.md), [Đặc tả giao thức](apps/receiver_app/PROTOCOL.md), [Firmware STM32](firmware/stm32_encaps/README.md).

Tài liệu theo vai trò:

- [Hướng dẫn phía nhận](docs/RECEIVER_GUIDE.md): vai trò, lộ trình đưa lên phần cứng, thí nghiệm đo cho báo cáo, kiến thức bảo vệ.
- [Hướng dẫn ghép nối cho phía FPGA](docs/FPGA_INTEGRATION.md): những gì máy gửi phải làm đúng và cách tự kiểm tra bằng [`interop_vector.json`](apps/receiver_app/interop_vector.json).

## Quản lý phiên bản

Mã nguồn, tài liệu, vector kiểm thử, kết quả tóm tắt và giấy phép thư viện được quản lý bằng Git. `build_artifacts/`, cache Python, môi trường ảo, manifest gói ZIP và header vector sinh tự động được loại trừ bằng `.gitignore`.

DLL/HEX/ELF/BIN là sản phẩm build; nếu phát hành sẵn, các file này được đính kèm GitHub Release thay vì commit vào source. Không có bộ cài Python, GCC hoặc Vitis trong repository.

Quy trình nhánh, commit và Pull Request theo README ở thư mục gốc repository.
