// Verify the matching library/header pair in WASM. No platform file I/O.
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <setjmp.h>
#include <type_traits>
#include <jpeglib.h>
#include "units/jpeg_reader.inl"

int main()
{
    jpeg_error_mgr errors {};
    jpeg_compress_struct enc {};
    enc.err = jpeg_std_error(&errors);
    jpeg_create_compress(&enc);
    unsigned char* data = nullptr;
    size_t bytes = 0;
    jpeg_mem_dest(&enc, &data, &bytes);
    enc.image_width = 8;
    enc.image_height = 8;
    enc.input_components = 3;
    enc.in_color_space = JCS_RGB;
    jpeg_set_defaults(&enc);
    jpeg_start_compress(&enc, TRUE);
    unsigned char row[8 * 3];
    for (auto& component : row) component = 73;
    JSAMPROW rows[] = {row};
    while (enc.next_scanline < enc.image_height) {
        if (jpeg_write_scanlines(&enc, rows, 1) != 1) return 1;
    }
    jpeg_finish_compress(&enc);
    jpeg_destroy_compress(&enc);
    if (!data || !bytes) return 2;

    jpeg_decompress_struct dec {};
    dec.err = jpeg_std_error(&errors);
    jpeg_create_decompress(&dec);
    jpeg_mem_src(&dec, data, bytes);
    if (jpeg_read_header(&dec, TRUE) != JPEG_HEADER_OK || !jpeg_start_decompress(&dec)) return 3;
    if (dec.output_width != 8 || dec.output_height != 8 || dec.output_components != 3) return 4;
    while (dec.output_scanline < dec.output_height) {
        for (auto& component : row) component = 0;
        if (jpeg_read_scanlines(&dec, rows, 1) != 1) return 5;
        for (const auto component : row) if (component < 72 || component > 74) return 6;
    }
    if (!jpeg_finish_decompress(&dec)) return 7;
    jpeg_destroy_decompress(&dec);
    JpegReader original;
    if (!original.decode(data, bytes, 0, 0) || original.width != 8 || original.height != 8)
        return 8;
    JpegReader scaled;
    if (!scaled.decode(data, bytes, 3, 5) || scaled.width != 3 || scaled.height != 5)
        return 9;
    for (const auto* reader : {&original, &scaled}) {
        for (unsigned i = 0; i < reader->width * reader->height; ++i) {
            u16 packed;
            std::memcpy(&packed, reader->pixels.get() + i * 2, sizeof(packed));
            if (packed != 0x4a49) return 10;
        }
    }
    JpegReader broken;
    if (broken.decode(data, 1, 0, 0)) return 11;
    std::free(data);
    std::printf("JPEG ABI %d memory round trip, RGB565 resize and truncated input passed\n", JPEG_LIB_VERSION);
    return 0;
}
