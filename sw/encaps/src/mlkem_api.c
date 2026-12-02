/* GIAO DIEN ML-KEM-768 CUA PROJECT
 * Day la lop noi giua ung dung nhung va thu vien mlkem-native tai su dung.
 * Cac ham o day chuan bi dau vao, goi thuat toan va don bo nho tam;
 * khong phai toan bo thuat toan mat ma duoc tu viet trong file nay.
 * Luong goi: main -> selftest/benchmark -> file nay -> mlkem-native.
 * Thuat toan day du: third_party/mlkem-native/upstream/mlkem/src/kem.c.inc;
 * phan K-PKE ben trong: src/indcpa.c.inc cua cung thu vien.
 */
#include <string.h>
#include "mlkem_api.h"
#include "mlkem_workspace.h"
#include "../third_party/mlkem-native/upstream/mlkem/mlkem_native.h"
/* KEYGEN: sinh mot cap khoa, chua tao khoa chung dung cho phien trao doi.
 * Vao: d[32] de sinh cap khoa; z[32] duoc giu trong sk cho nhanh Decaps du phong.
 * Ra : pk[1184] la khoa cong khai (FIPS goi ek), sk[2400] la khoa bi mat (dk).
 * Ben trong thu vien: mo rong d -> lay mau -> NTT -> nhan/cong -> dong goi.
 * sk co cau truc dkPKE || pk || H(pk) || z; ky hieu || nghia la noi cac byte.
 * d/z o bai test la du lieu cong khai xac dinh, khong phai RNG dung thuc te.
 */
int mlkem_keygen(uint8_t pk[1184], uint8_t sk[2400], const uint8_t d[32], const uint8_t z[32])
{
    uint8_t coins[64];
    volatile uint8_t *wipe = coins;
    unsigned i;
    int rc;
    /* Backend nhan mot mang 64 byte: d o nua dau, z o nua sau.
     * Ten coins chi du lieu dau vao; memcpy khong tao so ngau nhien moi. */
    memcpy(coins, d, 32); memcpy(coins + 32, z, 32);
    /* Xoa vung scratch da dung va dua bo cap phat ve dau vung nho chung. */
    mlkem_workspace_reset();
    /* derand: dau vao da duoc cap tuong minh, ham khong tu lay entropy. */
    rc = mlkem_native_backend_keypair_derand(pk, sk, coins);
    /* Xoa du lieu trung gian sau loi goi, ke ca khi backend tra loi.
     * pk/sk la buffer rieng cua nguoi goi, khong bi reset nay xoa di. */
    mlkem_workspace_reset();
    /* Xoa ban sao d/z tren stack; volatile buoc thuc hien cac lan ghi nay. */
    for (i = 0; i < sizeof(coins); ++i) { wipe[i] = 0; }
    return rc;
}
/* ENCAPS: phia gui dung khoa cong khai de tao ban ma va khoa chung.
 * Vao: pk[1184] cua phia nhan, m[32] la dau vao ngau nhien cua Encaps.
 *      Trong test, m duoc cap co dinh de doi chieu vector; khong phai van ban.
 * Ra : ct[1088] co the gui qua kenh cong khai; ss[32] phai giu bi mat.
 * Backend kiem tra pk, suy ra khoa chung va du lieu dung ma hoa K-PKE.
 * ML-KEM thiet lap khoa chung, khong truc tiep ma hoa du lieu ung dung.
 */
int mlkem_encaps(uint8_t ct[1088], uint8_t ss[32], const uint8_t pk[1184], const uint8_t m[32])
{
    int rc;
    mlkem_workspace_reset();
    rc = mlkem_native_backend_enc_derand(ct, ss, pk, m);
    mlkem_workspace_reset();
    return rc;
}
/* DECAPS: phia nhan dung khoa bi mat de xu ly ban ma.
 * Vao: ct[1088] nhan duoc va sk[2400] do KeyGen tao ra.
 * Ra : ss[32]; voi ban ma hop le, phai bang ss do Encaps tao.
 * Backend giai ma K-PKE, ma hoa lai de kiem tra va chon khoa dau ra.
 * Neu ban ma khong khop, tra khoa du phong J(z || ct), khong lo co bao
 * ban ma sai (implicit rejection). Vi vay rc == 0 KHONG chung minh ct hop le
 * hoac hai phia da co cung khoa; bai test phai so sanh du 32 byte ss.
 * Loi kiem tra khoa/bo nho la loai loi khac va co the tra rc khac 0.
 */
int mlkem_decaps(uint8_t ss[32], const uint8_t ct[1088], const uint8_t sk[2400])
{
    int rc;
    mlkem_workspace_reset();
    rc = mlkem_native_backend_dec(ss, ct, sk);
    mlkem_workspace_reset();
    return rc;
}
/* Kiem tra bieu dien he so trong khoa cong khai co hop le khong.
 * Khong xac thuc danh tinh nguoi so huu khoa. */
int mlkem_check_pk(const uint8_t pk[1184])
{
    int rc;
    mlkem_workspace_reset(); rc = mlkem_native_backend_check_pk(pk); mlkem_workspace_reset();
    return rc;
}
/* Doi chieu H(pk) voi hash duoc luu trong khoa bi mat.
 * Day khong phai phep chung minh toan bo cap pk/sk khop nhau. */
int mlkem_check_sk(const uint8_t sk[2400])
{
    int rc;
    mlkem_workspace_reset(); rc = mlkem_native_backend_check_sk(sk); mlkem_workspace_reset();
    return rc;
}
