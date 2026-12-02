# Firmware Encaps STM32F411/F405

Firmware C bare-metal thực hiện ML-KEM-768 Encaps theo yêu cầu UART từ ứng dụng PC. Nhóm dùng **STM32F405** (profile mặc định của `build.py`); mã nguồn vẫn dùng chung với profile F411. Thuật toán được tích hợp từ mlkem-native v2.0.0 portable C; lớp UART, parser JSON/Base64, startup và cấu hình bộ nhớ thuộc phần triển khai của dự án.

## Thiết kế

```text
USART2 -> ghep dong JSON -> kiem tra ek/m -> Encaps -> ct/ss -> JSON -> USART2
```

Đầu vào gồm ek 1184 byte, m 32 byte và session 32 ký tự hex. Đầu ra gồm ct 1088 byte, ss 32 byte và session tương ứng. Backend kiểm tra khóa công khai trước khi thực hiện Encaps. Vùng nhớ tạm được xóa sau mỗi yêu cầu.

F411 không có RNG phần cứng; F405 có RNG nhưng chưa được sử dụng trong cấu hình hiện tại. Cả hai profile nhận m mới từ `os.urandom` trên PC. Thiếu m bị từ chối bằng `ENTROPY_REQUIRED`. Seed cố định chỉ được dùng trong kiểm thử vector NIST.

## Cấu hình phần cứng

| Thông số | F411 | F405 |
|---|---|---|
| Profile | `f411` | `f405` |
| Clock mặc định (`--clock pll`) | 84 MHz (PLL từ HSI) | 168 MHz (PLL từ HSI) |
| Clock dự phòng (`--clock hsi`) | HSI 16 MHz | HSI 16 MHz |
| UART | USART2, PA2 TX / PA3 RX | USART2, PA2 TX / PA3 RX |
| Định dạng | 115200 (đổi bằng `--baud`), 8N1, không flow control | Như F411 |
| Bộ nhớ linker | 256 KiB Flash, 128 KiB SRAM | 256 KiB Flash, 128 KiB SRAM |
| Arena / stack dự trù | 32 KiB / 16 KiB | 32 KiB / 16 KiB |

PLL lấy nguồn từ HSI nên không phụ thuộc tần số thạch anh ngoài trên board (Black Pill 25 MHz, Nucleo 8 MHz…). Khi bật PLL, firmware tăng wait state Flash (2 WS cho F411, 5 WS cho F405) và bật prefetch + I/D cache trước khi chuyển xung nhịp; APB1 (USART2, TIM2) giữ 42 MHz cho cả hai chip. Bộ đếm DWT `CYCCNT` được bật để đo riêng phép Encaps. Vùng CCM bổ sung của F405 không được sử dụng. Trường board trong phản hồi `pong` là nhãn build, không phải nhận dạng silicon tự động.

### Kết nối UART và SWD

| Thiết bị ngoài | Chân STM32 |
|---|---|
| USB–UART TXD | PA3 / RX |
| USB–UART RXD | PA2 / TX |
| USB–UART GND | GND |
| ST-LINK SWDIO | PA13 |
| ST-LINK SWCLK | PA14 |
| ST-LINK GND | GND |
| ST-LINK NRST, nếu có | NRST |

UART sử dụng mức logic 3,3 V và chung GND. Khi board được cấp nguồn qua USB, VCC nguồn ra của adapter UART không nối vào board. Chân VTref/VAPP đầu vào tham chiếu của ST-LINK được nối theo tài liệu bộ nạp; chân này khác chân cấp nguồn ra trên một số bản clone. BOOT0 bằng 0 khi chạy chương trình trong Flash. Firmware chưa có USB CDC; COM dữ liệu đến từ adapter USB–UART. Vị trí chân F405 phụ thuộc board, kết nối dựa trên nhãn PA2/PA3.

## Build và nạp

Compiler: Arm GNU GCC hỗ trợ Cortex-M4. Các lệnh thực thi tại thư mục gốc repository:

```powershell
python firmware\stm32_encaps\build.py --board all
```

Compiler được chọn qua `--compiler`, biến `ARM_GCC` hoặc PATH. Cờ build: `-mcpu=cortex-m4 -mthumb -mfloat-abi=soft -O2` (mặc định). Không sử dụng HAL, RTOS hoặc heap.

| Tùy chọn | Giá trị | Ghi chú |
|---|---|---|
| `--clock` | `pll` (mặc định), `hsi` | `hsi` = 16 MHz, dùng khi board không lên với PLL |
| `--opt` | `O2` (mặc định), `Os`, `O3` | Kích thước text: Os 11,4 KB, O2 13,7 KB, O3 16,3 KB |
| `--uart` | `usart1` (mặc định), `usart2` | USART1 = PA9 TX / PA10 RX (APB2 84 MHz, BRR 729, +0,02%); USART2 = PA2 TX / PA3 RX |
| `--baud` | `115200` (mặc định) | Script từ chối baud có sai số trên 2% so với APB1 |

Nếu thư mục dự án có ký tự Unicode (ví dụ `dự án`), script tự sao mã nguồn sang thư mục tạm không dấu để biên dịch rồi chép sản phẩm về `build_artifacts/`.

Sản phẩm build nằm tại `build_artifacts/stm32_encaps/f411/` và `f405/`: `mlkem_bridge.hex`, `.bin`, `.elf`, `.map`, log, metadata và báo cáo stack từng hàm `.su`. Các file này không thuộc source Git.

Quy trình nạp bằng STM32CubeProgrammer:

1. Kết nối ST-LINK qua SWD và kiểm tra mã chip nhận được.
2. Chọn file HEX của đúng profile. Địa chỉ Flash đã có trong HEX, bắt đầu tại `0x08000000`.
3. Download với Verify, sau đó Run hoặc reset board với BOOT0 = 0.

Nạp firmware thay chương trình trong vùng Flash tương ứng. Không cần thay đổi option bytes hoặc khóa đọc cho cấu hình này.

## Giao tiếp và kiểm thử thiết bị

Lệnh `ping` trả thông tin profile/clock/baud/mức tối ưu/arena. Lệnh `encaps_request` thực hiện Encaps. Firmware không phát banner hoặc log debug trên UART dữ liệu. Đặc tả đầy đủ tại [PROTOCOL.md](../../apps/receiver_app/PROTOCOL.md).

```powershell
python firmware\stm32_encaps\board_test.py --list
python firmware\stm32_encaps\board_test.py --port COMx
python firmware\stm32_encaps\board_test.py --port COMx --self-test --pipeline
python firmware\stm32_encaps\board_test.py --port COMx --bench 100
```

`COMx` là cổng adapter nối STM32. `--self-test` đối chiếu đủ ct và ss của 25 vector NIST. `--pipeline` thực hiện 8 lượt KeyGen PC → Encaps UART → Decaps PC với đầu vào mới; chế độ này cần DLL host được tạo bởi `tests/host/verify_acvp.py`. `--bench N` chạy N lần Encaps với 25 khóa NIST (mỗi lần đều đối chiếu kết quả), ghi file `.csv` từng lần đo và in bảng Markdown gồm chu kỳ MCU, ms trên MCU, thời gian vòng UART và Encaps trên PC để so sánh. Nếu build với `--baud` khác 115200 thì thêm cùng `--baud` cho probe.

Tiêu chí đạt dự kiến trên thiết bị: `UART PING PASS`, `ACVP Encaps 25/25 PASS` và `PIPELINE ... 8/8 PASS`. Đây là tiêu chí kiểm thử, chưa phải kết quả đo trên MCU.

Mỗi yêu cầu phải chờ phản hồi trước khi gửi tiếp. Gói UART giới hạn 4096 byte gồm LF. Lỗi UART, tràn buffer hoặc khoảng cách giữa hai byte vượt 500 ms làm bỏ dòng đến LF. Khi mất nửa gói, reset khôi phục trạng thái nhận.

Probe ghi báo cáo có thời điểm UTC, thông tin cổng và số lượt đạt trong `build_artifacts/stm32_encaps/`. Lượt lỗi không tạo báo cáo PASS mới. Cổng giả lập cũng có thể trả lời nên báo cáo giao thức không tự chứng minh phần cứng vật lý.

Sau khi xác nhận UART, app chạy ở chế độ **STM32 qua UART**; nút **Gửi bản tin demo** trong app đóng vai phía FPGA. Cũng có thể chạy demo peer riêng:

```powershell
python apps\receiver_app\app.py
python apps\receiver_app\sender_simulator.py --host 127.0.0.1 --port 8765 --text "Thu nghiem STM32"
```

Hai lệnh chạy ở hai terminal riêng, app mở server trước khi peer kết nối.

## Kiểm chứng trên PC

```powershell
python tests\host\verify_acvp.py
python firmware\stm32_encaps\test_firmware.py
```

Test host biên dịch cùng handler C và backend bằng GCC trên PC, kiểm tra vector NIST, parser, tràn buffer, timeout/phục hồi, pipeline và từ chối dữ liệu sai. Các test không mô phỏng thanh ghi/startup hay tốc độ CPU STM32. Kết quả và số liệu bộ nhớ được tổng hợp trong [VALIDATION.md](../../VALIDATION.md).

## Cấu trúc source

| File | Chức năng |
|---|---|
| `main.c` | Clock (PLL/HSI), DWT, UART, vòng nhận/gửi |
| `board_config.h` | Tham số xung nhịp, baud, nhãn build theo profile |
| `encaps_service.c`, `encaps_service.h` | JSON/Base64, framing, ping và Encaps |
| `kem_backend.c`, `stm32_mlkem_config.h` | Tích hợp mlkem-native và cấu hình MCU |
| `arena.c` | Bộ nhớ tạm và xóa dữ liệu |
| `startup.c`, `stm32.ld` | Vector, khởi tạo và bố trí bộ nhớ |
| `build.py`, `test_firmware.py`, `board_test.py` | Build, test host và test qua UART |

Tài liệu tham chiếu: [ST F411](https://www.st.com/resource/en/datasheet/stm32f411ce.pdf), [ST F405](https://www.st.com/resource/en/datasheet/stm32f405rg.pdf), [CMSIS F411](https://github.com/STMicroelectronics/cmsis-device-f4/blob/master/Include/stm32f411xe.h), [CMSIS F405](https://github.com/STMicroelectronics/cmsis-device-f4/blob/master/Include/stm32f405xx.h).
