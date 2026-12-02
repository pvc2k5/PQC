# Phân hệ phía nhận: trạm nhận + STM32 Encaps

Tài liệu này giải thích phần việc phía nhận trong đồ án, các bước đưa lên phần cứng thật, số liệu cần thu cho báo cáo và kiến thức cần nắm khi bảo vệ.

## 1. Vai trò trong hệ thống

Đồ án có hai phía. Phía gửi (FPGA) sinh cặp khóa ML-KEM-768 bằng phần cứng và gửi văn bản đã mã hóa. Phía nhận gồm **PC phía nhận** và **STM32**:

```mermaid
sequenceDiagram
    participant E as Phía gửi (FPGA)
    participant P as PC phía nhận (app.py)
    participant S as STM32 (firmware)
    P-->>E: hello (session ngẫu nhiên)
    E->>P: key_offer: ek (1184 B)
    P->>S: UART: encaps_request (ek, m 32 B ngẫu nhiên)
    Note over S: ML-KEM.Encaps (FIPS 203)<br/>đo số chu kỳ bằng DWT
    S-->>P: UART: encaps_result (ct 1088 B, ss 32 B, số chu kỳ)
    P-->>E: kem_result: ct
    Note over E: Decaps(ct, dk) trên PS → ss
    Note over P,E: Hai bên: khóa AES = HKDF-SHA256(ss, session)
    E->>P: encrypted_text: AES-256-GCM(văn bản)
    Note over P: Kiểm tra tag → giải mã → hiển thị
    P-->>E: ack
```

| Thành phần | Bạn chịu trách nhiệm | File |
|---|---|---|
| Firmware STM32 | Nhận `ek, m` qua UART, chạy Encaps, trả `ct, ss` và số chu kỳ | `firmware/stm32_encaps/` |
| App trạm nhận | Server TCP, chuyển Encaps xuống STM32, HKDF, giải mã AES-GCM, giao diện | `apps/receiver_app/` |
| Giao thức | Định nghĩa gói tin mà phía FPGA phải tuân theo | `apps/receiver_app/PROTOCOL.md` |
| Kiểm thử | Vector NIST, test tự động, đo hiệu năng | `tests/`, `board_test.py`, `test_*.py` |

## 2. Chuẩn bị

- Python 3.11 có Tkinter, rồi `python -m pip install -r apps\receiver_app\requirements.txt`.
- GCC/MinGW-w64 cho DLL trên PC (máy hiện có `C:\mingw64`).
- Arm GNU GCC: `build.py` tự tìm trong PATH, biến `ARM_GCC`, hoặc bản đi kèm Vitis 2022.2 tại `F:\Xilinx\Vitis\2022.2\...`.
- STM32CubeProgrammer + ST-LINK để nạp firmware; adapter USB–TTL 3,3 V nếu board không có cổng COM ảo.

Thư mục dự án có dấu tiếng Việt (`dự án`) vẫn dùng được: các script tự sao mã nguồn sang thư mục tạm không dấu khi biên dịch (`tools/ascii_build.py`), vì GCC trên Windows không đọc được đường dẫn Unicode.

## 3. Lộ trình đưa lên phần cứng

Làm theo thứ tự; mỗi bước có tiêu chí đạt rõ ràng.

| Bước | Lệnh / việc làm | Đạt khi |
|---|---|---|
| 1. Kiểm tra trên PC | `python tests\host\verify_acvp.py`<br>`python apps\receiver_app\test_receiver.py`<br>`python firmware\stm32_encaps\test_firmware.py` | `"status": "PASS"`, 14/14 và 10/10 OK |
| 2. Build firmware | `python firmware\stm32_encaps\build.py` (mặc định `--board f405`) | In ra `Cau hinh: f405 168 MHz (pll)` và tạo `build_artifacts\stm32_encaps\f405\mlkem_bridge.hex` |
| 3. Nối dây | Xem mục 4 (mặc định PA9/PA10) | TX↔RX chéo, chung GND, có cổng COM của CP2102 |
| 4. Nạp | STM32CubeProgrammer → chọn `build_artifacts\stm32_encaps\f405\mlkem_bridge.hex` → Download + Verify → reset | Verify OK, chip nhận là STM32F405/407 |
| 5. Ping | `python firmware\stm32_encaps\board_test.py --list` rồi `--port COMx` | `UART PING PASS`, `board` = STM32F405, `clock_hz` = 168000000 |
| 6. Đúng chuẩn | `board_test.py --port COMx --self-test` | `ACVP Encaps 25/25 PASS` |
| 7. Toàn luồng | `board_test.py --port COMx --pipeline` | `PIPELINE ... 8/8 PASS` |
| 8. Đo hiệu năng | `board_test.py --port COMx --bench 100` | Bảng tóm tắt + file `.csv`/`.json` trong `build_artifacts\stm32_encaps\` |
| 9. Demo một mình | `python apps\receiver_app\app.py` → chọn **STM32 qua UART** → **Bắt đầu nhận** → **Gửi bản tin demo** | Văn bản hiện ở khung "Nội dung nhận được", dòng "Encaps thuần trên MCU" có số ms |
| 10. Ghép với phía gửi | Địa chỉ nhận `0.0.0.0`, phía gửi kết nối tới IP máy bạn (xem [FPGA_INTEGRATION.md](FPGA_INTEGRATION.md)) | Văn bản của phía gửi hiện trên app của bạn |

Ở bước 9, nút **Gửi bản tin demo** đóng vai phía FPGA ngay trên PC của bạn (KeyGen/Decaps bằng thư viện C), còn Encaps đi qua STM32 thật. Nhờ đó bạn demo và đo được phần của mình mà không phải chờ phía FPGA.

## 4. Nối dây

Mặc định firmware dùng **USART1 trên PA9/PA10** (theo dây nối của nhóm với adapter CP2102). Build với `--uart usart2` nếu muốn dùng PA2/PA3.

| Adapter CP2102 | STM32F405 (mặc định `--uart usart1`) | Nếu build `--uart usart2` |
|---|---|---|
| TXD | PA10 (USART1 RX) | PA3 |
| RXD | PA9 (USART1 TX) | PA2 |
| GND | GND | GND |

- TX của adapter nối vào RX của chip và ngược lại. Mức logic 3,3 V; nếu board đã cấp nguồn qua USB hoặc ST-LINK thì **không** nối chân 3V3/5V của adapter.
- CP2102 cần driver **CP210x USB to UART Bridge VCP** của Silicon Labs. Chưa có driver thì Device Manager báo lỗi và không có cổng COM.
- Cổng USB trên board F405 là USB của chính chip (PA11/PA12), **không** phải cổng COM của firmware này.
- Nạp bằng ST-LINK qua SWDIO (PA13), SWCLK (PA14), GND. Đã kiểm tra trên board của nhóm: ST-LINK V2 nhận chip STM32F405 (Device ID 0x413), nạp và verify thành công.

## 5. Tùy chọn build và thí nghiệm cho báo cáo

`build.py` có ba tùy chọn để làm thí nghiệm so sánh:

| Tùy chọn | Giá trị | Ý nghĩa |
|---|---|---|
| `--clock` | `pll` (mặc định), `hsi` | PLL: 168 MHz trên F405. HSI: 16 MHz, dùng khi PLL gặp lỗi trên board |
| `--opt` | `O2` (mặc định), `Os`, `O3` | Mức tối ưu GCC; kích thước code đo được: Os 11,4 KB, O2 13,7 KB, O3 16,3 KB |
| `--baud` | `115200` (mặc định), `460800`… | Tốc độ UART; `board_test.py`/app phải dùng **cùng** giá trị. Script từ chối baud sai số trên 2% |

Thí nghiệm gợi ý (mỗi cấu hình chạy `board_test.py --bench 100`, ghi lại trung bình và trung vị):

| # | Cấu hình | Mục đích |
|---|---|---|
| 1 | `--clock hsi --opt O2` | Mốc so sánh 16 MHz |
| 2 | `--clock pll --opt O2` | Tăng tốc nhờ xung nhịp: số **chu kỳ** gần như không đổi, **ms** giảm theo tỉ lệ tần số |
| 3 | `--clock pll --opt Os` và `--opt O3` | Đánh đổi kích thước code và tốc độ |
| 4 | `--clock pll --baud 460800` | Phần truyền UART giảm khoảng 4 lần; Encaps thuần không đổi |

Bảng mẫu cho báo cáo (điền số đo được; `board_test.py` in sẵn bảng dạng Markdown):

| Nền tảng | Phép toán | Chu kỳ | Thời gian | Ghi chú |
|---|---|---:|---:|---|
| FPGA (PL, 100 MHz) | KeyGen | `CYCLE_COUNT` | | Phần cứng của phía gửi |
| STM32F405 (@ 168 MHz, -O2) | Encaps | | | `board_test.py --bench` |
| PC (x86-64) | Encaps | — | | Cột `pc_encaps_ms` của `--bench` |
| UART 115200 | Truyền ~3,3 KB hai chiều | — | | Cột `roundtrip_ms` trừ `mcu_ms` |

Khi trình bày, nên tách rõ **thời gian tính toán** (chu kỳ DWT trên MCU) với **thời gian truyền** (UART chiếm phần lớn: khoảng 3,3 KB × 10 bit ÷ 115200 ≈ 0,29 s). Đây là điểm phiên bản đầu chưa tách được.

## 6. Xử lý sự cố

| Hiện tượng | Nguyên nhân thường gặp | Cách xử lý |
|---|---|---|
| Ping báo timeout | TX/RX không chéo, thiếu GND, sai COM | Kiểm tra dây; thử đảo TX/RX |
| Ping timeout dù dây đúng | Board chưa chạy chương trình (BOOT0 = 1), hoặc PLL không lên | Đặt BOOT0 = 0, reset; build lại với `--clock hsi` |
| Ký tự rác, `UART_FRAME` | Baud của firmware và PC khác nhau | Dùng cùng `--baud` cho `build.py` và `board_test.py`/app |
| `Access is denied` khi mở COM | Cổng đang mở trong app khác (Arduino, CubeIDE, app.py) | Đóng chương trình kia |
| `ENTROPY_REQUIRED` | Gửi yêu cầu không có `m` | Dùng app/probe của repo, không tự gõ JSON thiếu `m` |
| `Thieu ML-KEM DLL` | Chưa build DLL PC | Chạy `python tests\host\verify_acvp.py` |

## 7. Kiến thức cần nắm khi bảo vệ

**ML-KEM.Encaps (FIPS 203, Thuật toán 20 và 17)** với ML-KEM-768 (k = 3, η1 = η2 = 2, du = 10, dv = 4):

1. Kiểm tra đầu vào `ek`: đúng 1184 byte và mọi hệ số giải mã ra đều nhỏ hơn q = 3329 (modulus check). Khóa sai → firmware trả `ENCAPS_FAILED`.
2. Lấy `m` 32 byte ngẫu nhiên.
3. `(K, r) = G(m ‖ H(ek))`, với G là SHA3-512, H là SHA3-256.
4. `c = K-PKE.Encrypt(ek, m, r)` (Thuật toán 14): sinh lại ma trận Â từ `rho` bằng SHAKE128, lấy mẫu y, e1, e2 bằng SHAKE256 + CBD, tính `u = NTT⁻¹(Âᵀ·ŷ) + e1` và `v = NTT⁻¹(t̂ᵀ·ŷ) + e2 + Decompress(m)`, rồi nén `u` (10 bit) và `v` (4 bit) → `c` dài 3×320 + 128 = 1088 byte.
5. Trả về khóa chung `K` (32 byte, chính là `ss`) và bản mã `c`.

**Vì sao không dùng thẳng `ss` làm khóa AES?** HKDF gắn khóa với ngữ cảnh (`session`, tên giao thức), mỗi phiên ra khóa khác nhau và tách biệt mục đích sử dụng. Đây là cách làm chuẩn khi ghép KEM với mã hóa đối xứng.

**Vì sao AES-GCM?** Vừa mã hóa vừa xác thực: tag 16 byte bảo đảm bản mã không bị sửa. Tùy chọn "Thử sửa bản mã" trong app chứng minh bản tin bị sửa sẽ bị từ chối và không hiển thị.

**Implicit rejection:** nếu `ct` bị sửa, Decaps phía FPGA không báo lỗi mà trả về một khóa giả `J(z ‖ c)`. Kết quả là khóa AES hai bên khác nhau và tag GCM không hợp lệ, nên bản tin bị từ chối.

**Giới hạn cần nói thẳng (thầy cô hay hỏi):**

- Chưa xác thực danh tính: kẻ đứng giữa có thể thay `ek` bằng khóa của chúng. Cách khắc phục là ký `ek` bằng ML-DSA hoặc dùng TLS có chứng thư.
- `m` sinh trên PC và `ss` trả ngược về PC qua UART (vì AES-GCM chạy trên PC). STM32 ở đây là bộ tính toán Encaps để đánh giá hiệu năng trên vi điều khiển, không phải phần tử bảo mật. F405 có bộ sinh số ngẫu nhiên phần cứng, có thể dùng để sinh `m` ngay trên chip ở phiên bản sau.
- Thư viện ML-KEM là mlkem-native (tái sử dụng, có kiểm chứng hình thức); phần tích hợp của dự án là firmware UART/JSON, giao thức, app, đo đạc và tích hợp.

## 8. Thay đổi so với phiên bản đầu

| Thay đổi | Lý do |
|---|---|
| Build và test chạy được trong thư mục có dấu (`tools/ascii_build.py`) | GCC trên Windows không đọc được đường dẫn Unicode |
| Firmware đo chu kỳ Encaps bằng DWT, gửi `encaps_cycles`, `clock_hz` | Tách thời gian tính toán khỏi thời gian truyền UART |
| PLL 84/168 MHz, bật Flash prefetch + cache; tùy chọn `--clock hsi` dự phòng | Phiên bản đầu chạy 16 MHz, xung nhịp thấp hơn 5,25 lần (F411) / 10,5 lần (F405) |
| Tùy chọn `--opt`, `--baud`; ping báo `baud`, `opt` | Làm thí nghiệm so sánh cho báo cáo |
| `board_test.py --bench N`: CSV + JSON + bảng Markdown, kèm so sánh PC | Có số liệu thống kê đưa thẳng vào báo cáo |
| App hiện riêng "Encaps tổng vòng" và "Encaps thuần trên MCU"; nút demo dùng được ở chế độ STM32 | Demo được một mình với STM32 thật |
| `interop_vector.json` + [FPGA_INTEGRATION.md](FPGA_INTEGRATION.md) | Phía FPGA tự kiểm tra từng byte trước khi ghép |
| Thêm 5 test (14 test app, 10 test firmware) | Kiểm tra các tính năng mới |

PLL, DWT và USART1 đã được kiểm tra trên STM32F405 thật ngày 02/12/2026; số liệu tại [`results/stm32f405/`](../results/stm32f405/).
