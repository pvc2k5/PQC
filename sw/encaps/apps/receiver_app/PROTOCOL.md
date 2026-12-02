# Đặc tả giao thức MLKEM-BRIDGE/1

Phiên bản 1 định nghĩa trao đổi giữa máy gửi, ứng dụng PC nhận và firmware STM32. TCP dùng JSON có tiền tố độ dài; UART dùng JSON kết thúc dòng. Giao thức ứng dụng này độc lập với định dạng log benchmark của phân hệ EBAZ4205.

## Quy tắc chung

- JSON UTF-8, object, trường `v` là số nguyên 1. Trường nhị phân mã hóa Base64 chuẩn có padding; không phải chuỗi hex.
- `session`: 16 byte ngẫu nhiên do **PC nhận** tạo, biểu diễn bằng 32 ký tự hex thường. Phải trả lại đúng session ở mọi gói trong phiên.
- TCP: **4 byte unsigned big-endian** chỉ độ dài JSON N, sau đó đúng N byte JSON. N từ 1 tới 131072. Không thêm newline ở TCP. Không giả định một recv trả đủ gói.
- UART: **một dòng JSON kết thúc LF (`0A`)**, cho phép CR trước LF. Tối đa 4096 byte tính cả kết thúc dòng. Mặc định 115200 baud (đổi bằng `build.py --baud`, PC phải dùng cùng giá trị), 8N1, không flow control. Không thêm prefix 4 byte của TCP vào UART.
- Thời hạn nhận một frame TCP mặc định 20 giây; phản hồi UART 15 giây. App chỉ phục vụ một phiên tại một thời điểm.
- Mỗi kết nối TCP chứa đúng một lượt KEM và một bản tin AES với `seq=0`. Gửi tiếp phải tạo kết nối/phiên/KEM mới; app đóng socket sau ACK.

Các JSON dưới là **mẫu cấu trúc**: thay các chuỗi mô tả bằng dữ liệu thật trước khi gửi.

## 1. PC nhận → PC phía FPGA: hello

Ngay khi accept kết nối, máy nhận gửi:

```json
{"v":1,"type":"hello","session":"32_ky_tu_hex_thuong","kem":"ML-KEM-768"}
```

## 2. PC phía FPGA → PC nhận: khóa công khai

Phía FPGA/PS sinh cặp khóa từ d/z, giữ dk cục bộ và gửi:

```json
{"v":1,"type":"key_offer","session":"cung_session","ek":"BASE64_1184_BYTE"}
```

Không gửi dk, d hoặc z qua mạng. App nhận kiểm tra kích thước ek, rồi backend ML-KEM hoặc firmware STM32 phải kiểm tra giá trị khóa khi Encaps.

## 3. PC nhận → STM32 qua UART

```json
{"v":1,"type":"encaps_request","session":"cung_session","ek":"BASE64_1184_BYTE","m":"BASE64_32_BYTE"}
```

Thêm LF sau dấu `}`. PC cấp m 32 byte mới bằng `os.urandom(32)`. STM32 giải mã ek/m và chạy **ML-KEM-768 Encaps theo FIPS 203**. Không mặc định code Kyber cũ tương thích. m không phải nội dung văn bản và không được gửi qua TCP.

STM32 trả đúng một dòng:

```json
{"v":1,"type":"encaps_result","session":"cung_session","ct":"BASE64_1088_BYTE","ss":"BASE64_32_BYTE","encaps_cycles":123456,"clock_hz":84000000}
```

`encaps_cycles` là số chu kỳ CPU của riêng phép Encaps (đếm bằng DWT `CYCCNT`, gồm cả kiểm tra `ek`, không gồm nhận/gửi UART và giải mã Base64); `clock_hz` là tần số CPU lúc đo. Thời gian tính toán trên MCU = `encaps_cycles / clock_hz`. Hai trường này tùy chọn: app vẫn chấp nhận firmware cũ không gửi chúng; nếu có thì phải là số nguyên không âm. Bản firmware build cho PC (test) gửi 0.

Nếu Encaps thất bại, có thể trả `{"v":1,"type":"error","session":"...","code":"ENCAPS_FAILED"}`; app coi đây là phiên lỗi và không giải mã. Phiên tiếp theo là yêu cầu mới. Mỗi yêu cầu dùng đầu vào ngẫu nhiên mới; không tái sử dụng m cố định từ test vector.

Cập nhật cho F411/F405: **m là bắt buộc trong yêu cầu UART**. F411 không có RNG phần cứng; bản F405 hiện dùng cùng cách cấp m từ PC, chưa bật RNG phần cứng. Yêu cầu cũ thiếu m bị từ chối với `ENTROPY_REQUIRED`. Demo hoàn toàn trên PC cũng dùng `os.urandom`. Chỉ công cụ self-test dùng seed NIST cố định để đối chiếu.

Firmware hỗ trợ kiểm tra kết nối:

```json
{"v":1,"type":"ping","session":"32_ky_tu_hex_thuong"}
```

Phản hồi `pong` có cùng session và các trường `board`, `entropy`, `clock_hz`, `baud`, `opt`, `arena_bytes`, `arena_peak`. `board`, `baud` và `opt` (mức tối ưu GCC) là nhãn build, không phải nhận dạng chip tự động. Lệnh ping không làm Encaps và không trả khóa. `board_test.py` hỗ trợ gửi ping.

Parser STM32 chấp nhận các trường theo bất kỳ thứ tự nào, khoảng trắng JSON và CR trước LF; chỉ dùng chuỗi ASCII không escape cho tên trường/giá trị giao thức. Từ chối trường lạ, trùng trường, JSON lồng nhau, phiên không phải 32 hex thường, Base64 không đúng padding. Gửi đúng cấu trúc ở trên; không gửi JSON có tên trường viết dạng Unicode escape.

Các mã lỗi: `BAD_REQUEST`, `ENTROPY_REQUIRED`, `BAD_ENCODING`, `ENCAPS_FAILED`, `UART_FRAME`. Lỗi chưa đọc được session trả object lỗi không có session; lỗi sau khi đọc được session hợp lệ sẽ kèm session đó. Không có trường ct/ss khi lỗi. Hết 500 ms giữa hai byte, tràn buffer hoặc lỗi phần cứng UART làm bỏ phần còn lại tới LF. Chỉ gửi một yêu cầu rồi chờ phản hồi; khi mất nửa gói, reset board trước khi thử lại. Firmware không in log/banner vào UART dữ liệu.

## 4. PC nhận → PC phía FPGA: bản mã KEM

```json
{"v":1,"type":"kem_result","session":"cung_session","ct":"BASE64_1088_BYTE"}
```

Gói TCP này **không chứa ss**. Phía FPGA/PS gọi Decaps(ct, dk) để lấy ss của mình. Hai bên suy ra khóa AES giống nhau theo công thức:

```text
HKDF-SHA256
  input key material = ss (32 byte)
  salt               = bytes.fromhex(session) (16 byte)
  info               = ASCII("MLKEM-BRIDGE/1 AES-256-GCM")
  output length      = 32 byte
```

Phải dùng HKDF đầy đủ (extract + expand), không chỉ SHA256(ss), không dùng chuỗi session ASCII làm salt. Khóa AES có 256 bit.

## 5. PC phía FPGA → PC nhận: văn bản mã hóa

Văn bản được mã hóa UTF-8 trước khi đưa vào AES. Tối đa 65536 byte bản rõ, có thể rỗng. Tạo nonce 12 byte mới. Không tái dùng cặp khóa/nonce.

```text
AAD = ASCII("MLKEM-BRIDGE/1|" + session + "|text|0")
ciphertext_field = AES-256-GCM.encrypt(nonce, plaintext_utf8, AAD)
```

`ciphertext_field` gồm ciphertext **nối tag 16 byte**, theo API AESGCM của thư viện cryptography. Nếu bên gửi dùng API tách tag, phải nối tag vào cuối trước Base64.

```json
{"v":1,"type":"encrypted_text","session":"cung_session","seq":0,"nonce":"BASE64_12_BYTE","ciphertext":"BASE64_CIPHERTEXT_NOI_TAG"}
```

App chỉ hiển thị khi GCM hợp lệ và bản rõ giải mã được UTF-8. Sai session, seq, kích thước, tag hoặc UTF-8 đều làm phiên thất bại.

## 6. PC nhận → PC gửi: xác nhận

```json
{"v":1,"type":"ack","session":"cung_session","seq":0,"status":"verified"}
```

Khi lỗi, phản hồi mạng chung `{"v":1,"type":"error","code":"SESSION_FAILED"}` rồi đóng socket. Không gửi khóa hoặc nội dung exception chi tiết qua mạng. ACK chỉ phục vụ điều khiển demo và chưa được xác thực riêng bằng MAC/TLS; nó không phải bằng chứng xác thực danh tính người nhận.

## Ghép với firmware/app khác

Hai bên cần thống nhất cả framing TCP/UART, endian prefix, tên trường, kích thước dữ liệu, HKDF, nonce và AAD. Chỉ nói “cùng dùng AES-256-GCM” là chưa đủ để giao tiếp được. Chạy `sender_simulator.py` đối chiếu trước khi thay dần bằng FPGA và STM32 thật.
