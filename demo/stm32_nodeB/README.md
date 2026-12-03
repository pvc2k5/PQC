# Demo: Node B trên STM32F405

Bản demo thay tạm board FPGA thứ hai, vì nhóm chỉ có một kit. Bản chính của Node B là `vitis_workspace/mlkem_ps_nodeB`. Nhánh này chỉ để demo, không cần gộp vào `main`.

| Phần | Lấy từ đâu |
| --- | --- |
| Xử lý lệnh PING, ENCAPS | `vitis_workspace/mlkem_ps_nodeB/src/encaps_handler.c`, dùng chung |
| Khung UART | `vitis_workspace/mlkem_ps/src/app`, dùng chung |
| App PC | `gui/nodeB`, dùng chung |
| Clock, UART, bộ đếm | `src/main.c` |
| ML-KEM | `third_party/mlkem-native` (xem `SOURCE.md`), nối qua `src/kem_adapter.c` |

## Build và nạp

```powershell
python demo\stm32_nodeB\build.py
```

Nạp `demo\stm32_nodeB\build\stm32_nodeB.hex` bằng ST-LINK và STM32CubeProgrammer.

Nối dây: CP2102 TXD vào PA10, RXD vào PA9, chung GND, mức 3,3 V, 115200 baud.

## Test

```powershell
python demo\stm32_nodeB\test_stm32_nodeB.py
python demo\stm32_nodeB\test_stm32_nodeB.py --port COMx
python gui\nodeB\test_peer.py --port COMx
```

Lệnh đầu biên dịch mã firmware chạy trên PC, hai lệnh sau dùng board thật. Dòng lệnh và giao diện: xem `gui/nodeB/README.md`.

## Kết quả (03/12/2026)

STM32F405 168 MHz, `-O2`: 25/25 vector Encaps và 10/10 vector kiểm tra khóa của NIST. Trung bình 100 lần: Encaps 8,985 ms (gồm xóa vùng nhớ tạm), vòng UART 217,1 ms.

Luồng TCP 6 bước đã chạy 3 lượt với Node A thật trên EBAZ4205 (nhánh `feat/peer-tcp`), cùng một máy: 2 tin đúng được xác thực, 1 tin bị sửa bị từ chối.

Nhãn "Encaps trên board" trong app là thời gian của STM32, không phải của Zynq. Chưa đo stack thật và chưa thử hai máy.
