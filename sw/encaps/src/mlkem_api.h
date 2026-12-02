#ifndef MLKEM_MLKEM_H
#define MLKEM_MLKEM_H
#include <stdint.h>
/* Kich thuoc tinh bang BYTE, co dinh cho ML-KEM-768, khong phai so bit. */
#define MLKEM_PK_BYTES 1184U
#define MLKEM_SK_BYTES 2400U
#define MLKEM_CT_BYTES 1088U
#define MLKEM_SS_BYTES 32U
/* Backend tai su dung: mlkem-native v2.0.0 portable C, tham so ML-KEM-768.
 * API nhan seed tuong minh de tai lap kiem thu/benchmark, chua co RNG that.
 * Khi dung thuc te, d/z/m can duoc cap tu nguon ngau nhien mat ma phu hop.
 * Nguoi goi phai cap buffer du kich thuoc, khac NULL va khong chong lan.
 * Kich thuoc [N] trong tham so C chi mo ta yeu cau, khong tu kiem tra buffer.
 * Chi goi tuan tu: cac ham dung chung workspace, khong an toan khi goi dong thoi.
 * Tra 0 khi loi goi thanh cong, ma am cua backend khi khoa/cap phat co loi.
 * Xem mlkem_api.c de hieu y nghia tung dau vao va co che Decaps du phong.
 */
int mlkem_keygen(uint8_t pk[1184], uint8_t sk[2400], const uint8_t d[32], const uint8_t z[32]);
int mlkem_encaps(uint8_t ct[1088], uint8_t ss[32], const uint8_t pk[1184], const uint8_t m[32]);
int mlkem_decaps(uint8_t ss[32], const uint8_t ct[1088], const uint8_t sk[2400]);
int mlkem_check_pk(const uint8_t pk[1184]);
int mlkem_check_sk(const uint8_t sk[2400]);
#endif
