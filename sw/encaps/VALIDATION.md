# Kiểm chứng hệ thống

## Môi trường và phương pháp

Kết quả gần nhất được ghi nhận ngày 02/12/2026 trên Windows x64, chạy trong thư mục có dấu tiếng Việt. Mã C host được build bằng GCC/MinGW-w64; firmware được cross-compile cho Cortex-M4 bằng GCC 11.2.0. Vector kỳ vọng lấy từ bộ NIST ACVP đã ghim tại `tests/acvp/`, không được sinh bởi implementation đang kiểm tra.

| Kiểm tra | Kết quả | Phạm vi |
|---|---|---|
| KeyGen / Encaps / Decaps NIST | 25/25, 25/25, 10/10 PASS | DLL PC |
| Kiểm tra khóa NIST | 20/20 PASS | DLL PC |
| Bộ kiểm thử app | 14/14 PASS | TCP loopback, UART giả lập, tách thời gian MCU, vector ghép nối |
| Bộ kiểm thử firmware | 10/10 PASS | Handler C chạy trên PC, benchmark giả lập |
| Encaps / kiểm tra ek qua handler C | 25/25, 10/10 PASS | Nằm trong bộ firmware |
| Probe qua handler C | 8/8 pipeline ngẫu nhiên PASS | UART giả, KeyGen/Decaps PC |
| Build F411 và F405 | PASS | PLL 84/168 MHz và HSI 16 MHz; -Os/-O2/-O3 |
| STM32F405 thật: thanh ghi qua SWD | PASS | PLL 168 MHz, Flash 5 WS + cache, DWT chạy, USART1 BRR 729 |
| STM32F405 thật: UART COM5 (CP2102) | PASS | Ping, ACVP Encaps 25/25, pipeline 8/8 |
| STM32F405 thật: benchmark 100 lần | PASS | Xem mục Hiệu năng đo trên phần cứng |

Thử nghiệm âm gồm sửa tag AES-GCM, sửa khóa chung, sai session, JSON trùng trường, Base64 lỗi, cắt gói, vượt giới hạn, timeout và phục hồi. Kết quả được kiểm tra bằng giá trị đầu ra, không chỉ bằng chuỗi thông báo PASS từ backend.

## Bộ nhớ firmware

| Đại lượng | F411 / F405 |
|---|---|
| Text/rodata | 11396 byte (-Os), 13732 byte (-O2, mặc định), 16260–16324 byte (-O3) |
| Data | 0 byte |
| BSS | 41268 byte |
| Arena cấp phát | 32768 byte |
| Arena peak trong test host | 15904 byte |
| Stack dự trù | 16384 byte; hàm lớn nhất 1448 byte theo `-fstack-usage`, chưa đo trên MCU |

Arena backend PC dùng cho toàn bộ KeyGen/Encaps/Decaps có peak 19232 byte; đây là cấu hình khác arena firmware Encaps. Không so sánh hai giá trị như số đo stack hoặc tốc độ phần cứng.

## Dữ liệu kết quả

- [Kết quả NIST ACVP host](results/host/acvp.json).
- [Kết quả kiểm thử firmware host](results/host/firmware.json).
- [Tóm tắt build Cortex-M4](results/host/cortex_m4_build.json).

Log đầy đủ được sinh cục bộ trong `build_artifacts/`; không commit file nhị phân hoặc đường dẫn môi trường máy phát triển. Các lệnh tái lập tại thư mục gốc:

```powershell
python tests\host\verify_acvp.py
python apps\receiver_app\test_receiver.py
python firmware\stm32_encaps\test_firmware.py
python firmware\stm32_encaps\build.py --board all
```

## Hiệu năng đo trên phần cứng

Đo ngày 02/12/2026 trên STM32F405 (ST-LINK V2, Device ID 0x413), firmware `-O2`, PLL 168 MHz từ HSI, USART1 115200 baud qua CP2102. 100 lần Encaps dùng 25 khóa NIST lặp vòng; mọi lần đều đối chiếu `ct`/`ss` với đáp án NIST. Dữ liệu gốc: [`results/stm32f405/`](results/stm32f405/).

| Đại lượng | Trung bình | Trung vị | Min | Max |
|---|---:|---:|---:|---:|
| Encaps trên MCU (chu kỳ DWT) | 1 415 340 | 1 411 099 | 1 410 225 | 1 454 530 |
| Encaps trên MCU (ms) | 8,42 | 8,40 | 8,39 | 8,66 |
| Vòng UART đầy đủ (ms) | 300,86 | 300,86 | 300,61 | 301,21 |
| Thời gian bit trên dây UART, lý thuyết (ms) | 290,71 | 290,71 | 290,71 | 290,71 |
| Encaps trên PC x86-64, cùng khóa (ms) | 0,062 | 0,058 | 0,052 | 0,111 |

Khoảng 97% thời gian một vòng là truyền UART ở 115200 baud; tính toán Encaps trên MCU chỉ khoảng 8,4 ms.

## Giới hạn kiểm chứng

Chưa đo stack thực tế trên MCU, chưa tích hợp FPGA và chưa thử hai PC qua Internet. Test host không thực thi startup/thanh ghi MCU. Build thành công chỉ xác nhận việc biên dịch/liên kết. Kết quả không được xem là chứng nhận FIPS cho toàn bộ ứng dụng hoặc giao thức.
