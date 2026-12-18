#include <mem/cmd_param-inl.h>
#include "agi/pipeline.h"
#include "agi/surface.h"
#include "data7/ipc.h"
#include <miniz.h>
#include <cstdio>
#include <cstring>

struct Capture : agiPipeline {
    using agiPipeline::SaveScreenShot;
    using agiPipeline::ScreenShotRequested;
};

static bool pixelsMatch(const char* path)
{
    auto* stream = std::fopen(path, "rb");
    if (!stream) return false;
    unsigned char png[256] {};
    const auto size = std::fread(png, 1, sizeof(png), stream);
    std::fclose(stream);
    if (size < 57 || std::memcmp(png, "\x89PNG\r\n\x1a\n", 8) ||
        std::memcmp(png + 37, "IDAT", 4) || png[19] != 2 || png[23] != 2) return false;
    const unsigned bytes = png[36];
    if (png[33] || png[34] || png[35] || size != bytes + 57) return false;
    unsigned char data[14] {};
    mz_ulong count = sizeof(data);
    const unsigned char expected[] = {0,255,0,0, 0,255,0, 0,0,0,255, 255,255,255};
    return mz_uncompress(data, &count, png + 41, bytes) == MZ_OK && count == sizeof(data) &&
           std::memcmp(data, expected, sizeof(data)) == 0;
}

int main()
{
    // The two synthetic BGR rows are bottom-up and have two padding
    // bytes each. The result must be an upright, tightly packed PNG.
    GFXPAGER.Init(4, IPC_QUEUE_MODE_SYNC);
    Capture::RequestScreenShot(ConstString("cancel.png"));
    Capture::SaveScreenShot(nullptr);
    if (Capture::ScreenShotRequested()) return 1;
    for (const char* name : {"screen/SHOT0001.PNG", "screen/SHOT0002.PNG"}) {
        Capture::RequestScreenShot(ConstString(nullptr));
        if (!Capture::ScreenShotRequested()) return 2;
        auto image = arnew agiSurfaceDesc();
        image->Width = image->Height = 2;
        image->Pitch = 8;
        image->PixelFormat = PixelFormat_B8G8R8;
        image->Surface = new u8[16] {255,0,0, 255,255,255, 17,19, 0,0,255, 0,255,0, 23,29};
        Capture::SaveScreenShot(std::move(image));
        if (Capture::ScreenShotRequested() || !pixelsMatch(name)) return 3;
    }
    GFXPAGER.Shutdown();
    std::puts("Two synthetic PNGs passed pixel checks");
    return 0;
}
