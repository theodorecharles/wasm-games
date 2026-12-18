// Offline PPU and CPU dispatch differential fixture. No cartridge, game,
// audio, SDL or JG startup. Test the pinned core before and after the patches.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include "cpu.hpp"
#include "memory.hpp"
#include "random.hpp"

using namespace SuperFamicom;
// Match jg.cpp vidhmax including the eight rows of overscan headroom.
static uint32_t pixels[512 * (240 + 8) * 2];

// Request exact PPU cycles just as the CPU does on writes to the PPU bus.
// Include every early/late edge in at least one line of each frame.
static void scan(unsigned line, unsigned mode) {
    const unsigned period = ppu.hperiod();
    unsigned previous = 0;
    while (previous < period) {
        const unsigned advance = line == 5 ? 2 : 2 * (1 + (line * 73 + previous * 17) % 133);
        const unsigned end = std::min(previous + advance, period);
        ppu.clock -= end - previous;
        cpu.synchronizePPU();
        if (ppu.clock || ppu.hcounter() != end % period) {
            std::fprintf(stderr, "bad timing mode=%u line=%u end=%u hperiod=%u h=%u clock=%lld\n",
                mode, line, end, period, ppu.hcounter(), static_cast<long long>(ppu.clock));
            std::abort();
        }
        bus.write(0x210d, (line + end * 19) & 255);
        bus.write(0x210e, (line * 23 + end) & 255);
        if (mode == 7) {
            // Check origin invalidation, affine coefficients, flips, mosaic
            // and EXTBG when changing registers between spans on one line.
            bus.write(0x211a, ((line & 3) << 6) | ((end >> 2) & 3));
            for (unsigned n = 0; n < 6; ++n) bus.write(0x211b + n, line + end * (n + 1));
            bus.write(0x2106, ((line & 15) << 4) | ((end >> 1) & 3));
        }
        previous = end;
    }
}

// The first read selects one operation. Remaining reads and writes use
// deterministic dummy data, never an executable image or a guest program.
struct DispatchProbe final : Processor::WDC65816 {
    uint8_t opcode = 0;
    bool first = true;
    uint32_t trace = 0;
    uint8_t read(unsigned address) override {
        trace = trace * 37 + address;
        if (!first) return (address * 57 + opcode) & 255;
        first = false;
        return opcode;
    }
    void write(unsigned address, uint8_t value) override {
        trace = trace * 47 + address * 17 + value;
    }
    void idle() override { trace = trace * 67 + 1; }
    void lastCycle() override { trace = trace * 67 + 2; }
    bool interruptPending() const override { return false; }
    bool synchronizing() const override { return true; }
};

static void checkDispatch() {
    for (unsigned flags : {0, 16, 32, 48, 52}) {
        for (unsigned op = 0; op < 256; ++op) {
            DispatchProbe probe{};
            probe.power();
            probe.opcode = op;
            probe.r.e = flags == 52;
            probe.r.p = flags;
            probe.r.a = 0x54;
            probe.r.x = 0x43;
            probe.r.y = 0x32;
            probe.instruction();
            serializer bytes(256);
            probe.serialize(bytes);
            for (unsigned i = 0; i < bytes.size(); ++i) {
                probe.trace = probe.trace * 97 + bytes.data()[i];
            }
            std::printf("flags=%02x opcode=%02x trace=%08x\n", flags, op, probe.trace);
        }
    }
}

int main() {
    checkDispatch();
    SuperFamicom::random.entropy(Random::Entropy::None);
    bus.reset();
    cpu.thread = co_active();
    ppu.load();
    ppu.power(false);
    ppu.setBuffer(pixels);
    for (unsigned i = 0; i < 32768; ++i) ppu.vram[i] = (i * 103 + 31) & 0xffff;
    bus.write(0x2100, 15);
    bus.write(0x212c, 31);
    bus.write(0x2121, 0);
    for (unsigned i = 0; i < 512; ++i) bus.write(0x2122, (i * 17) & 127);
    for (unsigned mode = 0; mode < 8; ++mode) {
        bus.write(0x2105, mode);
        for (unsigned geometry : {0, 5}) {  // progressive and interlaced overscan
            bus.write(0x2133, geometry | (mode == 7 && geometry ? 64 : 0));
            for (unsigned field = 0; field < 2; ++field) {
                unsigned lines = 0;
                do {
                    scan(lines++, mode);
                    if (lines > 263) {
                        std::fprintf(stderr, "bad frame mode=%u geometry=%u lines=%u vcounter=%u\n",
                            mode, geometry, lines, ppu.vcounter());
                        std::abort();
                    }
                } while (ppu.vcounter());
                uint32_t hash = 0;
                for (auto pixel : pixels) hash = hash * 117 + pixel;
                std::printf("mode=%u geometry=%u field=%u lines=%u pixels=%08x\n",
                    mode, geometry, field, lines, hash);
            }
        }
    }
}
