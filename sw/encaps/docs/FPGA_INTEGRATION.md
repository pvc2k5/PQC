# Hướng dẫn ghép nối cho phía FPGA (máy gửi)

Tài liệu này dành cho bạn phụ trách phía gửi (FPGA). Mục tiêu: chương trình của phía FPGA nói chuyện được với trạm nhận ngay lần chạy đầu. Đặc tả đầy đủ nằm trong [PROTOCOL.md](../apps/receiver_app/PROTOCOL.md); ở đây chỉ tóm tắt những gì phía FPGA phải làm và cách tự kiểm tra.

## 1. Phía FPGA cần làm gì

```mermaid
sequenceDiagram
    participant FPGA as PL + PS (EBAZ4205)
    participant PCE as PC phía gửi
    participant PCT as PC phía nhận
    participant STM as STM32
    PCE->>FPGA: d, z (64 byte ngẫu nhiên) qua UART
    FPGA-->>PCE: ek (1184 B); dk (2400 B) giữ trên PS
    PCE->>PCT: kết nối TCP tới IP của phía nhận, cổng 8765
    PCT-->>PCE: hello (session)
    PCE->>PCT: key_offer (ek)
    PCT->>STM: encaps_request (ek, m)
    STM-->>PCT: encaps_result (ct, ss)
    PCT-->>PCE: kem_result (ct)
    PCE->>FPGA: ct
    FPGA-->>PCE: ss = Decaps(ct, dk) trên PS
    PCE->>PCT: encrypted_text (nonce, AES-GCM(văn bản))
    PCT-->>PCE: ack (verified)
```

Phía FPGA là **TCP client**, trạm nhận là **TCP server**.

## 2. Danh sách kiểm tra khi viết code

| Mục | Phải làm đúng | Lỗi hay gặp |
|---|---|---|
| Khung TCP | 4 byte độ dài **big-endian**, sau đó đúng N byte JSON, không có newline | Dùng little-endian; gửi kèm `\n` |
| JSON | `"v":1`, tên trường đúng như PROTOCOL.md, UTF-8 | Thiếu `v`, trùng trường |
| Dữ liệu nhị phân | Base64 chuẩn **có padding** (`=`) | Gửi hex; Base64 URL-safe |
| `session` | Lấy từ gói `hello`, trả lại nguyên văn ở mọi gói | Tự sinh session mới |
| `ek` | 1184 byte. Từ FPGA: đọc 296 word tại `0x40001000`, mỗi word tách **byte thấp trước** | Đảo thứ tự byte trong word |
| Decaps | `ss = ML-KEM.Decaps(dk, ct)` trên PS với `dk` 2400 byte đọc tại `0x400014A0` | Dùng thư viện Kyber cũ (round 3), không phải FIPS 203 |
| Khóa AES | HKDF-SHA256 đầy đủ: IKM = `ss`, salt = `bytes.fromhex(session)` (16 byte), info = `MLKEM-BRIDGE/1 AES-256-GCM`, dài 32 byte | Dùng thẳng `ss`; dùng chuỗi session ASCII làm salt; chỉ SHA256(ss) |
| AAD | Chuỗi ASCII `MLKEM-BRIDGE/1\|<session>\|text\|0` | Thiếu AAD hoặc sai dấu gạch đứng |
| Nonce | 12 byte ngẫu nhiên mới cho mỗi bản tin | Dùng nonce cố định |
| Bản mã | `ciphertext` = bản mã **nối tag 16 byte ở cuối**, rồi mới Base64 | Gửi tag ở trường riêng |
| Kết thúc | Đọc gói `ack` có `status: verified` | Đóng socket trước khi nhận ack |

Thư viện ML-KEM: thư mục `src/` của repo này (`mlkem_api.c` dùng mlkem-native v2.0.0, đã qua 80 vector NIST) có thể đưa thẳng vào project Vitis cho PS. Chỉ cần gọi `mlkem_decaps(ss, ct, sk)`.

## 3. Ba bước tự kiểm tra, không cần chờ phía nhận

**Bước 1. Đối chiếu từng byte bằng vector cố định.** File [`apps/receiver_app/interop_vector.json`](../apps/receiver_app/interop_vector.json) cho sẵn `ss`, `session`, `nonce` và văn bản cố định. Code của phía FPGA dùng đúng các đầu vào này phải ra **giống hệt**:

- `okm_aes_key_hex` (khóa AES sau HKDF),
- `ciphertext_hex` và `tag_hex`,
- `frame_hex` (cả khung TCP, gồm 4 byte độ dài).

Nếu khớp cả ba thì HKDF, AAD, AES-GCM và đóng gói đều đúng. Nếu lệch ở khóa AES thì sai HKDF; khóa đúng mà bản mã lệch thì sai AAD hoặc nonce; bản mã đúng mà khung lệch thì sai JSON hoặc tiền tố độ dài.

**Bước 2. Kiểm tra ML-KEM trên PS bằng vector NIST.** Dùng `tests/acvp/ML-KEM-keyGen-FIPS203` (với `d, z` cho trước, so `ek, dk` của FPGA) và `tests/acvp/ML-KEM-encapDecap-FIPS203` (nhóm `decapsulation`, so `ss` của Decaps trên PS). Chỉ lấy các nhóm có `parameterSet` là `ML-KEM-768`.

**Bước 3. Chạy thử với trạm nhận ở chế độ Demo PC.** Trên máy bất kỳ có repo này:

```powershell
python -m pip install -r apps\receiver_app\requirements.txt
python tests\host\verify_acvp.py
python apps\receiver_app\app.py
```

Chọn **Demo trên PC**, địa chỉ nhận `0.0.0.0`, bấm **Bắt đầu nhận**. Cho chương trình phía FPGA kết nối tới IP của máy đó, cổng 8765. Trạm nhận hiện văn bản và gửi `ack` nghĩa là phía FPGA đã đúng giao thức. Khi đó chỉ cần đổi sang máy của phía nhận (chế độ STM32) là chạy thật.

File [`apps/receiver_app/sender_simulator.py`](../apps/receiver_app/sender_simulator.py) là bản mẫu đầy đủ của máy gửi viết bằng Python (khoảng 30 dòng xử lý). Phía FPGA có thể sửa trực tiếp file này: thay `kem.keygen()` bằng lệnh lấy `ek` từ FPGA, thay `kem.decaps()` bằng lệnh gửi `ct` xuống PS và nhận `ss`.

## 4. Mạng

- Cùng mạng LAN: Phía nhận mở trạm nhận với địa chỉ `0.0.0.0`; phía FPGA kết nối tới IP LAN của máy phía nhận (xem bằng `ipconfig`). Mở cổng 8765 trên Windows Firewall của máy phía nhận.
- Khác mạng (qua Internet): cách đơn giản nhất là cả hai máy cài cùng một VPN mesh như Tailscale hoặc ZeroTier, rồi dùng địa chỉ VPN của máy phía nhận. Không cần mở port trên router.
- Giao thức chưa có TLS và chưa xác thực danh tính, nên chỉ dùng trong mạng tin cậy cho demo.
