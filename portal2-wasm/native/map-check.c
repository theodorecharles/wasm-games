// Structural check of a Source BSP directory. No game code, geometry or file I/O.
#include <stdint.h>
enum { LUMPS = 64, HEADER = 8 + LUMPS * 16 + 4 };
static uint8_t header[HEADER];

uint8_t *input(void) { return header; }
uint32_t header_size(void) { return HEADER; }

static uint32_t word(unsigned pos) {
    const uint8_t *p = header + pos;
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 |
           (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

// The caller supplies the length of the header read and the size of the whole file.
int check(uint32_t bytes, uint32_t file_size) {
    if (bytes != HEADER || file_size < HEADER) return 1;
    if (word(0) != 0x50534256u) return 2;
    if (word(4) < 19 || word(4) > 21) return 3;
    for (unsigned i = 0; i < LUMPS; ++i) {
        uint32_t offset = word(8 + i * 16);
        uint32_t length = word(12 + i * 16);
        if (length && (offset < HEADER || offset > file_size ||
                       length > file_size - offset)) return 4;
    }
    // The opening campaign requires entities, vertices, faces (including HDR) and a model.
    if (!word(12) || !word(12 + 3*16) || !(word(12 + 7*16) || word(12 + 58*16)) ||
        !word(12 + 14*16)) return 5;
    return 0;
}
