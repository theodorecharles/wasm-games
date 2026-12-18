#include <array>
#include <cstdio>
#include <emscripten/html5.h>
#include "AppConfig.h"
#include "gs/GSH_OpenGL/GSH_OpenGL.h"
#include "gs/GsPixelFormats.h"

fs::path CAppConfig::GetBasePath() const {
    return "/ps2";
}

class CanvasGS final : public CGSH_OpenGL {
public:
    CanvasGS() : CGSH_OpenGL(false) {}
    void releaseOnCanvas() { ReleaseImpl(); }
private:
    void PresentBackbuffer() override { glFlush(); }
};

int main() {
    EmscriptenWebGLContextAttributes attributes;
    emscripten_webgl_init_context_attributes(&attributes);
    attributes.majorVersion = 2;
    attributes.alpha = false;
    attributes.antialias = false;
    attributes.preserveDrawingBuffer = true;
    const auto context = emscripten_webgl_create_context("#canvas", &attributes);
    if (context <= 0 || emscripten_webgl_make_context_current(context) != EMSCRIPTEN_RESULT_SUCCESS) {
        std::fprintf(stderr, "Unable to initialize WebGL 2\n");
        return 1;
    }
    constexpr unsigned size = 64;
    emscripten_set_canvas_element_size("#canvas", size, size);
    bool passed = false;
    {
        CanvasGS gs;
        gs.Initialize();
        gs.SetPresentationParams({size, size, CGSHandler::PRESENTATION_MODE_FILL});
        CGsPixelFormats::CPixelIndexorPSMCT32 pixels(gs.GetRam(), 0, 1);
        for (unsigned y = 0; y < size; ++y) {
            for (unsigned x = 0; x < size; ++x) {
                pixels.SetPixel(x, y, x < size / 2 ? 0x800000ff : 0x8000ff00);
            }
        }
        gs.WritePrivRegister(CGSHandler::GS_PMODE, 1);
        gs.WritePrivRegister(CGSHandler::GS_SMODE2, 0);
        gs.WritePrivRegister(CGSHandler::GS_DISPFB1, 1u << 9);
        gs.WritePrivRegister(CGSHandler::GS_DISPFB1 + 4, 0);
        gs.WritePrivRegister(CGSHandler::GS_DISPLAY1, 0);
        gs.WritePrivRegister(CGSHandler::GS_DISPLAY1 + 4, ((size - 1) << 12) | (size - 1));
        gs.Flip(CGSHandler::FLIP_FLAG_FORCE);
        gs.ProcessSingleFrame();
        std::array<unsigned char,4> left{}, right{};
        glReadPixels(16, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, left.data());
        glReadPixels(48, 32, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, right.data());
        passed = glGetError() == GL_NO_ERROR && left[0] > 200 && left[1] < 20 &&
                 right[0] < 20 && right[1] > 200;
        std::printf("GS readback RGB %u,%u,%u and %u,%u,%u: %s\n", left[0], left[1], left[2],
                    right[0], right[1], right[2], passed ? "passed" : "failed");

        // Exercise a real untextured draw in addition to the RAM upload.
        // Sampling only one row misses accidental interlaced half-height crops.
        gs.WriteRegister({GS_REG_FRAME_1, 1 << 16});
        gs.WriteRegister({GS_REG_ZBUF_1, (1ULL << 32) | 160});
        gs.WriteRegister({GS_REG_XYOFFSET_1, 0});
        gs.WriteRegister({GS_REG_SCISSOR_1, (63ULL << 48) | (63ULL << 16)});
        gs.WriteRegister({GS_REG_PRMODECONT, 1});
        gs.WriteRegister({GS_REG_COLCLAMP, 1});
        gs.WriteRegister({GS_REG_TEST_1, 3 << 16});
        gs.WriteRegister({GS_REG_PRIM, 6});
        gs.WriteRegister({GS_REG_RGBAQ, 0x80ff0000});
        gs.WriteRegister({GS_REG_XYZ2, 32 << 20});
        gs.WriteRegister({GS_REG_XYZ2, (32 << 4) | (64 << 20)});
        gs.WriteRegister({GS_REG_RGBAQ, 0x80ffffff});
        gs.WriteRegister({GS_REG_XYZ2, (32 << 4) | (32 << 20)});
        gs.WriteRegister({GS_REG_XYZ2, (64 << 4) | (64 << 20)});
        gs.ProcessWriteBuffer(nullptr);
        gs.Finish();
        gs.Flip(CGSHandler::FLIP_FLAG_FORCE);
        gs.ProcessSingleFrame();
        std::array<unsigned char,4> blue{}, white{};
        glReadPixels(16, 48, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, left.data());
        glReadPixels(48, 48, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, right.data());
        glReadPixels(16, 16, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, blue.data());
        glReadPixels(48, 16, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, white.data());
        passed = passed && glGetError() == GL_NO_ERROR &&
                 left[0] > 200 && left[1] < 20 && left[2] < 20 &&
                 right[0] < 20 && right[1] > 200 && right[2] < 20 &&
                 blue[0] < 20 && blue[1] < 20 && blue[2] > 200 &&
                 white[0] > 200 && white[1] > 200 && white[2] > 200;
        std::printf("GS untextured sprites and full display height: %s\n", passed ? "passed" : "failed");
        gs.releaseOnCanvas();
    }
    emscripten_webgl_destroy_context(context);
    return passed ? 0 : 1;
}
