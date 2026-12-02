/* Lop UART/JSON/Base64 do project tich hop, khong phai thuat toan ML-KEM.
 * Moi yeu cau Encaps bat buoc co m[32] moi do PC lay tu os.urandom.
 * Ban F405 cung dung nguon nay; chua bat bo RNG phan cung. */
#include "encaps_service.h"
#include <string.h>
#include "../../third_party/mlkem-native/upstream/mlkem/mlkem_native.h"

typedef struct { const char *p; size_t n; } span;
typedef struct { const char *p, *end; } reader;
typedef struct { span type, session, ek, m; unsigned seen; } request_fields;
typedef struct { char *p; size_t used, capacity; int bad; } writer;
static uint8_t ek[1184], seed[32], ct[1088], ss[32];
static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static void ws(reader *r)
{
    while (r->p < r->end && (*r->p == ' ' || *r->p == '\r' || *r->p == '\n' || *r->p == '\t')) { ++r->p; }
}
static int take(reader *r, char c)
{
    ws(r);
    if (r->p == r->end || *r->p != c) { return 0; }
    ++r->p; return 1;
}
static int string(reader *r, span *s)
{
    if (!take(r, '"')) { return 0; }
    s->p = r->p;
    while (r->p < r->end && *r->p != '"') {
        unsigned char c = (unsigned char)*r->p++;
        /* Truong giao thuc chi can ASCII; tu choi escape va JSON long nhau. */
        if (c < 0x20 || c > 0x7e || c == '\\') { return 0; }
    }
    s->n = (size_t)(r->p - s->p);
    if (r->p == r->end) { return 0; }
    ++r->p; return 1;
}
static int equals(span s, const char *text)
{
    return s.n == strlen(text) && memcmp(s.p, text, s.n) == 0;
}
static int parse_request(const char *data, size_t length, request_fields *f)
{
    reader r = {data, data + length};
    unsigned i;
    memset(f, 0, sizeof(*f));
    if (!take(&r, '{')) { return 0; }
    for (;;) {
        span name = {0};
        unsigned bit;
        span *value = NULL;
        if (!string(&r, &name) || !take(&r, ':')) { return 0; }
        if (equals(name, "v")) { bit = 1; }
        else if (equals(name, "type")) { bit = 2; value = &f->type; }
        else if (equals(name, "session")) { bit = 4; value = &f->session; }
        else if (equals(name, "ek")) { bit = 8; value = &f->ek; }
        else if (equals(name, "m")) { bit = 16; value = &f->m; }
        else { return 0; }
        if (f->seen & bit) { return 0; }
        f->seen |= bit;
        if (value != NULL) {
            if (!string(&r, value)) { return 0; }
        } else if (!take(&r, '1')) { return 0; }
        if (take(&r, '}')) { break; }
        if (!take(&r, ',')) { return 0; }
    }
    ws(&r);
    if (r.p != r.end || (f->seen & 7U) != 7U || f->session.n != 32) { return 0; }
    for (i = 0; i < 32; ++i) {
        char c = f->session.p[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) { return 0; }
    }
    return 1;
}
static int digit(char c)
{
    if (c >= 'A' && c <= 'Z') { return c - 'A'; }
    if (c >= 'a' && c <= 'z') { return c - 'a' + 26; }
    if (c >= '0' && c <= '9') { return c - '0' + 52; }
    if (c == '+') { return 62; }
    if (c == '/') { return 63; }
    return -1;
}
static int decode64(span s, uint8_t *out, size_t expected)
{
    size_t i, written = 0;
    if (s.n != 4U * ((expected + 2U) / 3U)) { return 0; }
    for (i = 0; i < s.n; i += 4) {
        int a = digit(s.p[i]), b = digit(s.p[i + 1]);
        int c = digit(s.p[i + 2]), d = digit(s.p[i + 3]);
        size_t remain = expected - written;
        if (a < 0 || b < 0) { return 0; }
        if (remain == 1) {
            if (s.p[i + 2] != '=' || s.p[i + 3] != '=' || (b & 15)) { return 0; }
        } else if (remain == 2) {
            if (c < 0 || s.p[i + 3] != '=' || (c & 3)) { return 0; }
        } else if (c < 0 || d < 0) { return 0; }
        out[written++] = (uint8_t)((a << 2) | (b >> 4));
        if (remain > 1) { out[written++] = (uint8_t)((b << 4) | (c >> 2)); }
        if (remain > 2) { out[written++] = (uint8_t)((c << 6) | d); }
    }
    return written == expected;
}
static void append(writer *w, const char *p, size_t n)
{
    if (w->bad || n >= w->capacity - w->used) { w->bad = 1; return; }
    memcpy(w->p + w->used, p, n); w->used += n; w->p[w->used] = '\0';
}
static void text(writer *w, const char *p) { append(w, p, strlen(p)); }
static void encode64(writer *w, const uint8_t *p, size_t n)
{
    size_t i;
    for (i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)p[i] << 16;
        char out[4];
        if (i + 1 < n) { v |= (uint32_t)p[i + 1] << 8; }
        if (i + 2 < n) { v |= p[i + 2]; }
        out[0] = alphabet[(v >> 18) & 63]; out[1] = alphabet[(v >> 12) & 63];
        out[2] = i + 1 < n ? alphabet[(v >> 6) & 63] : '=';
        out[3] = i + 2 < n ? alphabet[v & 63] : '=';
        append(w, out, 4);
    }
}
static void number(writer *w, size_t n)
{
    char digits[20]; size_t i = 0;
    do { digits[i++] = (char)('0' + n % 10U); n /= 10U; } while (n);
    while (i) { append(w, &digits[--i], 1); }
}
static void header(writer *w, const char *type, span session)
{
    text(w, "{\"v\":1,\"type\":\""); text(w, type);
    text(w, "\",\"session\":\""); append(w, session.p, session.n); text(w, "\"");
}
size_t bridge_handle(const char *request, size_t length, char *response, size_t capacity)
{
    request_fields f;
    writer w = {response, 0, capacity, 0};
    const char *error = NULL;
    int valid = 0;
    if (response == NULL || capacity == 0) { return 0; }
    response[0] = '\0';
    if (capacity < BRIDGE_RESPONSE_CAP) { return 0; }
    if (request == NULL || length > BRIDGE_REQUEST_CAP ||
        !(valid = parse_request(request, length, &f))) {
        error = "BAD_REQUEST";
    } else if (equals(f.type, "ping") && f.seen == 7U) {
        header(&w, "pong", f.session);
        text(&w, ",\"board\":\"" BRIDGE_BOARD "\",\"entropy\":\"pc-os-urandom\",\"clock_hz\":");
        number(&w, BOARD_SYSCLK_HZ);
        text(&w, ",\"uart\":\"" BRIDGE_UART_NAME "\",\"baud\":"); number(&w, BRIDGE_BAUD);
        text(&w, ",\"opt\":\"" BRIDGE_OPT "\",\"arena_bytes\":"); number(&w, STM32_ARENA_CAP);
        text(&w, ",\"arena_peak\":"); number(&w, stm32_arena_peak()); text(&w, "}\n");
    } else if (!equals(f.type, "encaps_request")) { error = "BAD_REQUEST"; }
    else if (!(f.seen & 16U)) { error = "ENTROPY_REQUIRED"; }
    else if (f.seen != 31U || !decode64(f.ek, ek, sizeof(ek)) || !decode64(f.m, seed, sizeof(seed))) {
        error = "BAD_ENCODING";
    } else {
        uint32_t start, cycles;
        int rc;
        stm32_arena_reset();
        /* Chi do phan tinh toan Encaps (gom ca kiem tra ek theo FIPS 203),
         * khong gom thoi gian nhan/gui UART hay giai ma Base64. */
        start = bridge_cycles();
        rc = stm32_mlkem_enc_derand(ct, ss, ek, seed);
        cycles = bridge_cycles() - start;
        if (rc != 0) { error = "ENCAPS_FAILED"; }
        else {
            header(&w, "encaps_result", f.session);
            text(&w, ",\"ct\":\""); encode64(&w, ct, sizeof(ct));
            text(&w, "\",\"ss\":\""); encode64(&w, ss, sizeof(ss));
            text(&w, "\",\"encaps_cycles\":"); number(&w, cycles);
            text(&w, ",\"clock_hz\":"); number(&w, BOARD_SYSCLK_HZ); text(&w, "}\n");
        }
    }
    if (error != NULL) {
        if (valid) { header(&w, "error", f.session); }
        else { text(&w, "{\"v\":1,\"type\":\"error\""); }
        text(&w, ",\"code\":\""); text(&w, error); text(&w, "\"}\n");
    }
    /* Xoa du lieu trung gian ke ca khi parser/backend gap loi. */
    stm32_arena_reset();
    bridge_wipe(seed, sizeof(seed)); bridge_wipe(ss, sizeof(ss));
    bridge_wipe(ek, sizeof(ek)); bridge_wipe(ct, sizeof(ct));
    if (w.bad) { bridge_wipe(response, capacity); return 0; }
    return w.used;
}

int bridge_rx_push(bridge_rx *rx, unsigned char byte, int uart_error, uint32_t now_us)
{
    /* Qua 500 ms giua hai byte thi bo dong do cho toi LF, khong ghep nua goi. */
    if (uart_error || (rx->used && (uint32_t)(now_us - rx->last_us) > 500000U)) { rx->dropping = 1; }
    rx->last_us = now_us;
    if (byte == '\n') {
        int result = rx->dropping ? -1 : 1;
        if (rx->dropping) { bridge_wipe(rx->bytes, rx->used); rx->used = 0; }
        rx->dropping = 0;
        return result;
    }
    if (rx->dropping) { return 0; }
    if (rx->used == BRIDGE_REQUEST_CAP - 1U) { rx->dropping = 1; return 0; }
    rx->bytes[rx->used++] = (char)byte;
    return 0;
}
