# Node B: ML-KEM-768 Encaps trên PS Cortex-A9

Node B nhận `pk.bin` của Node A, chạy Encaps trên PS của Zynq-7010 (EBAZ4205), trả `ct.bin`, rồi giải mã `packet.json` bằng AES-256-GCM trên PC.

```text
Node A: KeyGen (PL) --pk.bin--> Node B: Encaps (PS)
Node A: Decaps (PS) <--ct.bin-- Node B: giữ shared secret
Node A: AES-256-GCM --packet.json--> Node B: kiểm tra tag, giải mã
```

Phần dùng chung với Node A, không sửa đổi: `sw/mlkem` (thuật toán), `app/protocol.c` và `app/firmware_loop.c` (khung UART), `drivers/uart_transport.c`, `launch_mlkem.tcl`, `gui/nodeA/{protocol,board_client,aes_service}.py`. Firmware Node B không truy cập PL.

## Lệnh UART

Khung dữ liệu theo [uart_protocol.md](../nodeA/docs/uart_protocol.md). Node B hỗ trợ PING `01` và lệnh mới:

| Lệnh | Yêu cầu | Phản hồi sau byte trạng thái |
|---|---|---|
| ENCAPS `05` | `pk[1184] \|\| m[32]` | `ct[1088] \|\| ss[32] \|\| ticks_le32 \|\| ticks_hz_le32` |

Trạng thái mới `08` INVALID_PK. `m` là 32 byte ngẫu nhiên do PC sinh cho mỗi lần chạy. `ticks` chỉ đo phép Encaps (gồm kiểm tra `pk`), không gồm UART.

## Build và nạp (Vitis 2022.2)

```powershell
python vitis_workspace\mlkem_ps_nodeB\build.py
```

Nạp qua JTAG vào DDR (mất khi tắt nguồn). Mở `hw_server` ở một cửa sổ, rồi chạy:

```powershell
xsdb vitis_workspace\mlkem_ps_nodeB\run_nodeB.tcl --standalone
```

## Sử dụng

```powershell
python -m pip install -r gui\nodeA\requirements.txt
python gui\nodeB\cli.py --port COMx ping
python gui\nodeB\cli.py --port COMx self-test
python gui\nodeB\cli.py --port COMx bench -n 100
python gui\nodeB\gui.py
```

Trong giao diện: kết nối, mở `pk.bin`, lưu `ct.bin` gửi Node A, rồi mở `packet.json` nhận được. Lệnh `cli.py run` làm cùng quy trình. Shared secret chỉ nằm trong RAM của PC, không ghi ra file.

## Trao đổi qua TCP

Giao thức: [peer_protocol.md](../nodeA/docs/peer_protocol.md). Cách chép file vẫn dùng được.

1. Node B: kết nối board, nhập địa chỉ nhận (`127.0.0.1` nếu cùng máy, `0.0.0.0` nếu khác máy), cổng `8765`, bấm **Nhận qua TCP**. Không dùng giao diện: `python gui
odeB\cli.py --port COMx serve --host 0.0.0.0`.
2. Node A (cần bản có ô **Send to Node B over TCP**, nhánh `feat/peer-tcp`): `python gui
odeA\main.py`, kết nối board, chọn **Send to Node B over TCP**, nhập IP máy Node B, gõ tin nhắn, bấm **Start KeyGen**.
3. Node B hiện tin nhắn. Node A hiện "Bên nhận đã giải mã và xác thực thành công".

Khác mạng thì dùng VPN (Tailscale, ZeroTier). Cho phép cổng trên Windows Firewall với mạng Private. Chưa có TLS hay xác thực danh tính.

## Kiểm thử

```powershell
python gui\nodeB\test_nodeB.py
python gui\nodeB\test_nodeB.py --qemu
```

Chế độ đầu biên dịch mã firmware bằng GCC trên PC. `--qemu` chạy ELF Cortex-A9 thật trong QEMU Zynq đi kèm Vitis 2022.2. Cả hai kiểm tra 25 vector Encaps và 10 vector kiểm tra khóa của NIST, trao đổi đầy đủ với KeyGen/Decaps và gói AES của Node A, dữ liệu sai và phục hồi.

## Kết quả trên EBAZ4205 (03/12/2026)

Build `-O2` bằng Vitis 2022.2, nạp qua JTAG-SMT2, UART CP210x 115200: PING, 25/25 vector Encaps, 10/10 vector kiểm tra khóa. KeyGen/Decaps phía Node A chạy bằng thư viện trên PC.

| 100 lần | Trung bình | Trung vị | Min | Max |
|---|---:|---:|---:|---:|
| Encaps trên PS (ms) | 1,3836 | 1,3806 | 1,3765 | 1,4154 |
| Vòng UART (ms) | 212,95 | 212,54 | 208,70 | 228,24 |

## Giới hạn

- TCP đã test trên một máy với board Node B thật (EBAZ4205, 03/12/2026) và giao diện Node A dùng board Node A giả lập; chưa chạy giữa hai máy.
- Chưa ghép với board Node A. QEMU không mô phỏng thời gian; chỉ dùng số đo trên board.
- Chưa build bằng Vitis mới hơn 2022.2.
- Khóa công khai chưa được xác thực danh tính; `ss` và `m` đi qua UART cục bộ.
- Một board không thể đóng vai cả hai node trong cùng phiên: nạp Node B làm mất khóa bí mật của Node A trong RAM.
