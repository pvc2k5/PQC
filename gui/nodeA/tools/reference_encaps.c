/*
 * Reference ML-KEM-768 encapsulation tool for the Node A round-trip check.
 *
 * Usage: reference_encaps <pk.bin> <m.bin> <ct.bin> <expected_key.bin>
 *
 * The public key file must hold exactly MLKEM768_PUBLIC_KEY_BYTES bytes and
 * the message file must hold exactly MLKEM768_MESSAGE_BYTES bytes. The tool
 * writes the ciphertext and the shared secret produced by the deterministic
 * encapsulation. The message and the shared secret are cleared before exit.
 */
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "mlkem768.h"
#include "mlkem768_internal.h"

#define EXIT_OK 0
#define EXIT_USAGE 2
#define EXIT_IO 3
#define EXIT_SIZE 4
#define EXIT_LIBRARY 5

#define ARG_COUNT 5
#define ARG_PUBLIC_KEY 1
#define ARG_MESSAGE 2
#define ARG_CIPHERTEXT 3
#define ARG_SHARED_SECRET 4

/*
 * Overwrites a buffer with zeros through a volatile pointer so that the
 * compiler cannot remove the stores as dead writes.
 *
 * buffer: Writable memory to clear. Its first length bytes are overwritten.
 * length: Number of bytes to clear.
 */
static void secure_zero(void *buffer, size_t length)
{
    volatile uint8_t *bytes = (volatile uint8_t *)buffer;
    size_t i;

    for (i = 0U; i < length; ++i)
        bytes[i] = 0U;
}

/*
 * Prints the command line syntax to standard error.
 */
static void print_usage(void)
{
    fprintf(stderr,
            "usage: reference_encaps <pk.bin> <m.bin> <ct.bin> "
            "<expected_key.bin>\n");
}

/*
 * Reads a file that must contain exactly size bytes.
 *
 * path: Null-terminated input file name.
 * buffer: Output buffer with capacity for size bytes. It receives the file
 *         contents only when the function returns EXIT_OK.
 * size: Required file length in bytes.
 *
 * Returns EXIT_OK when the file has exactly size bytes, EXIT_IO when the
 * file cannot be opened or read, and EXIT_SIZE when it is shorter or longer.
 */
static int read_exact_file(const char *path, uint8_t *buffer, size_t size)
{
    FILE *file;
    size_t count;
    int extra;
    int status;
    int closed;

    file = fopen(path, "rb");
    if (file == NULL) {
        fprintf(stderr, "error: cannot open input file %s\n", path);
        return EXIT_IO;
    }
    count = fread(buffer, 1U, size, file);
    if (count != size) {
        status = ferror(file) ? EXIT_IO : EXIT_SIZE;
    } else {
        extra = fgetc(file);
        if (extra != EOF)
            status = EXIT_SIZE;
        else
            status = ferror(file) ? EXIT_IO : EXIT_OK;
    }
    closed = fclose(file);
    if (status == EXIT_OK && closed != 0)
        status = EXIT_IO;
    if (status == EXIT_IO)
        fprintf(stderr, "error: cannot read input file %s\n", path);
    if (status == EXIT_SIZE)
        fprintf(stderr, "error: %s must be exactly %lu bytes\n", path,
                (unsigned long)size);
    return status;
}

/*
 * Writes size bytes to a new binary file. A partially written file is
 * removed before the function returns.
 *
 * path: Null-terminated output file name. An existing file is replaced.
 * buffer: Input buffer holding at least size readable bytes.
 * size: Number of bytes to write.
 *
 * Returns EXIT_OK when every byte and the close operation succeed, and
 * EXIT_IO otherwise.
 */
static int write_file(const char *path, const uint8_t *buffer, size_t size)
{
    FILE *file;
    size_t written;
    int closed;

    file = fopen(path, "wb");
    if (file == NULL) {
        fprintf(stderr, "error: cannot create output file %s\n", path);
        return EXIT_IO;
    }
    written = fwrite(buffer, 1U, size, file);
    closed = fclose(file);
    if (written != size || closed != 0) {
        fprintf(stderr, "error: cannot write output file %s\n", path);
        (void)remove(path);
        return EXIT_IO;
    }
    return EXIT_OK;
}

/*
 * Runs the deterministic encapsulation from the production library.
 *
 * ciphertext: Output buffer with capacity MLKEM768_CIPHERTEXT_BYTES.
 * shared_secret: Output buffer with capacity MLKEM768_SHARED_SECRET_BYTES.
 * public_key: Input buffer of MLKEM768_PUBLIC_KEY_BYTES bytes.
 * message: Input buffer of MLKEM768_MESSAGE_BYTES bytes.
 *
 * Returns EXIT_OK on success and EXIT_LIBRARY when the library rejects
 * the inputs.
 */
static int run_encaps(uint8_t *ciphertext, uint8_t *shared_secret,
                      const uint8_t *public_key, const uint8_t *message)
{
    int status;

    status = mlkem768_encaps_internal(ciphertext, shared_secret,
                                      public_key, message);
    if (status != MLKEM768_OK) {
        fprintf(stderr, "error: mlkem768_encaps_internal failed with status %d\n",
                status);
        return EXIT_LIBRARY;
    }
    return EXIT_OK;
}

/*
 * Reads the inputs, runs encapsulation, and writes both outputs.
 *
 * argc: Argument count, which must equal ARG_COUNT.
 * argv: Argument vector holding the four file names described in the file header.
 *
 * Returns EXIT_OK on success or the exit code of the first failed step.
 */
int main(int argc, char *argv[])
{
    uint8_t public_key[MLKEM768_PUBLIC_KEY_BYTES];
    uint8_t message[MLKEM768_MESSAGE_BYTES];
    uint8_t ciphertext[MLKEM768_CIPHERTEXT_BYTES];
    uint8_t shared_secret[MLKEM768_SHARED_SECRET_BYTES];
    int status;

    if (argc != ARG_COUNT) {
        print_usage();
        return EXIT_USAGE;
    }
    status = read_exact_file(argv[ARG_PUBLIC_KEY], public_key,
                             MLKEM768_PUBLIC_KEY_BYTES);
    if (status == EXIT_OK)
        status = read_exact_file(argv[ARG_MESSAGE], message,
                                 MLKEM768_MESSAGE_BYTES);
    if (status == EXIT_OK)
        status = run_encaps(ciphertext, shared_secret, public_key, message);
    if (status == EXIT_OK)
        status = write_file(argv[ARG_CIPHERTEXT], ciphertext,
                            MLKEM768_CIPHERTEXT_BYTES);
    if (status == EXIT_OK)
        status = write_file(argv[ARG_SHARED_SECRET], shared_secret,
                            MLKEM768_SHARED_SECRET_BYTES);
    secure_zero(message, sizeof message);
    secure_zero(shared_secret, sizeof shared_secret);
    return status;
}
