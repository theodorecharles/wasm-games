"""Adapt the supplied SDL renderer and display configuration for WASM."""

from open1560_startup import exact, section
from open1560_math import quality_layout, texture_queue


def display_list(source):
    source = section(source, "    arts_strncpy(info.Name", "    // Pipes are used",
                     '    std::snprintf(info.Name, sizeof(info.Name), "%s%s", name, is_software ? " (Software)" : "");\n\n')
    source = exact(source, '        arts_strncat(info.Name, " (Primary)", ARTS_TRUNCATE);',
                   '        const auto used = std::strlen(info.Name);\n'
                   '        std::snprintf(info.Name + used, sizeof(info.Name) - used, " (Primary)");')
    source = exact(source, "        info.Resolutions[info.ResCount++] =",
                   "        if (info.ResCount >= ARTS_SSIZE(info.Resolutions)) return false;\n"
                   "        info.Resolutions[info.ResCount++] =")
    # Integer fractions of the desktop miss 720p and 1080p on a 1728p
    # monitor. Advertise these before enumerating optional display modes.
    source = exact(source, "    add_height(480);", """    add_height(480);
    add_height(720);
    add_height(900);
    add_height(1080);
    add_height(1440);""")
    # The desktop GL 3.2 context is unavailable in the browser.
    source = exact(source, "    for (i32 i = 0; i < num_displays; ++i)\n"
                   "        AddVideoDisplay(displays[i], dxiRendererType::OpenGL);\n\n", "")
    return exact(source, "        if (!IsSDLRenderer(info.Type))", "        if (!IsSoftwareRenderer(info.Type))")


def software(source):
    source = exact(source, '#include "core/minwin.h"', "")
    source = exact(source, 'Quitf("Invalid Format %x / %x / %x / %s",',
                   'Quitf("Invalid Format %x / %x / %x / %x",')
    vsync = "    SDL_SetRenderVSync(sdl_renderer_, (device_flags_1_ & 0x1) ? 1 : 0);"
    source = exact(source, vsync + "\n", "")
    source = section(source, "    // FIXME: SDL_CreateRenderer can silently recreate", '    Displayf("Software Renderer:',
                     vsync + "\n\n")
    source = exact(source, "    SDL_GetCurrentRenderOutputSize(sdl_renderer_, &horz_res_, &vert_res_);",
                   """    if (!SDL_GetCurrentRenderOutputSize(sdl_renderer_, &horz_res_, &vert_res_) ||
        horz_res_ <= 0 || vert_res_ <= 0)
    {
        SDL_DestroyRenderer(sdl_renderer_);
        sdl_renderer_ = nullptr;
        return AGI_ERROR_NO_DEVICE;
    }""")
    return exact(source, "    SDL_SetTextureScaleMode(render_texture_, SDL_SCALEMODE_NEAREST);",
                 """    if (!render_surface_ || !render_texture_)
    {
        Errorf("Failed to allocate the SDL frame: %s", SDL_GetError());
        if (render_surface_) SDL_DestroySurface(render_surface_);
        if (render_texture_) SDL_DestroyTexture(render_texture_);
        SDL_DestroyRenderer(sdl_renderer_);
        render_surface_ = nullptr;
        render_texture_ = nullptr;
        sdl_renderer_ = nullptr;
        return AGI_ERROR_NO_DEVICE;
    }
    SDL_SetTextureScaleMode(render_texture_, SDL_SCALEMODE_NEAREST);""")


def split_pixel_format(source):
    start = source.index("static SDL_PixelFormat GetSDLPixelFormat(")
    stop = source.index("class agiSDLBitmap final", start)
    header = source[:source.index('define_dummy_symbol(')] if 'define_dummy_symbol(' in source else source[:source.index('#include')]
    return (source[:start] + '#include "sdl_pixel.inl"\n\n' + source[stop:],
            header + source[start:stop])


def pipeline(source):
    source = exact(source, '#include "core/minwin.h"', "")
    return section(source, "    // Set 24-bit float precision", "    PROBER = 0;",
                   "    static_assert(std::numeric_limits<f32>::digits == 24);\n\n")


def window(source):
    # Leave the input initialization call unresolved until the supplied
    # DirectInput layer is available. No fake device or success return.
    for header in ("pcwindis.h", "sdldinput.h", "agigl/glpipe.h"):
        source = exact(source, f'#include "{header}"\n', "")
    source = exact(source, "DXI_FLAG_FULL_SCREEN | DXI_FLAG_DOUBLE_BUFFER", "DXI_FLAG_DOUBLE_BUFFER")
    source = section(source, "template <typename T>", "void dxiInit(", "")
    source = section(source, "    // FIXME: Make these part of the actual exe", "    dxiRendererType type =", "")
    source = exact(source, "    SafeRelease(lpDI);\n\n", "")
    source = section(source, "static mem::cmd_param PARAM_legacygl", "static dxiRendererType s_WindowType", "")
    source = section(source, "    if (type == dxiRendererType::OpenGL)", "    if (!g_MainWindow)",
                     """    if (!IsSoftwareRenderer(type))
        Quitf("Unsupported browser renderer");
    g_MainWindow = SDL_CreateWindow(title, 640, 480, window_flags);

""")
    return section(source, "    hwndMain =", "    SDL_RaiseWindow(g_MainWindow);",
                   "    hwndMain = reinterpret_cast<HWND__*>(static_cast<usize>(SDL_GetWindowID(g_MainWindow)));\n")


def device_setup(source):
    source = exact(source, '#include "core/minwin.h"', "")
    source = exact(source, "    bool show_message = false;\n", "")
    source = exact(source, "        show_message = false;\n", "")
    source = section(source, "        if (show_message)", "        std::memset(dxiInfo", "")
    return section(source, "            MessageBoxA(NULL, LOC_STR(MM_IDS_NO_RENDERERS)", "        }\n\n",
                   '            Quitf("%s", LOC_STR(MM_IDS_NO_RENDERERS));\n')


def config(source):
    # Refresh video.cfg once when moving from the desktop mode table.
    source = exact(source, "ConfigFileVersion = 113;", "ConfigFileVersion = 114;")
    source = exact(source, "IsSoftwareRenderer(info.Type) ? 480 : 768", "1080")
    source = exact(source, "arts_sprintf(dst, dstlen,", "std::snprintf(dst, dstlen,")
    source = exact(source, "arts_sscanf(src,", "std::sscanf(src,")
    source = exact(source, "    if ((dxiRendererCount == 0) || (dxiRendererCount > ARTS_SSIZE(dxiInfo)))",
                   """    if (dxiRendererCount <= 0 || dxiRendererCount > ARTS_SSIZE(dxiInfo) ||
        dxiRendererChoice < 0 || dxiRendererChoice >= dxiRendererCount)""")
    source = exact(source, '        if (input->Scanf("Type=%d", &info.Type) != 1)',
                   """        int renderer_type = 0;
        if (input->Scanf("Type=%d", &renderer_type) != 1)
            return false;
        info.Type = static_cast<dxiRendererType>(renderer_type);
        if (!IsSoftwareRenderer(info.Type))""")
    for name in ("Interface", "Driver"):
        source = exact(source, f'"{name}Guid=%s", &{name.lower()}_guid',
                       f'"{name}Guid=%63s", {name.lower()}_guid')
    # Standalone b32 is bool. Scanning %d directly into it overwrites
    # adjacent flags and varies with the host ABI.
    source = exact(source, '        if (input->Scanf("bSmoothAlpha',
                   '        int flag;\n        if (input->Scanf("bSmoothAlpha')
    for flag in ("SmoothAlpha", "AdditiveBlending", "VertexFog", "MultiTexture", "TexturePalette", "HaveMipmaps"):
        source = exact(source, f'"b{flag}=%d", &info.{flag}) != 1)\n            return false;',
                       f'"b{flag}=%d", &flag) != 1)\n            return false;\n        info.{flag} = flag != 0;')
    source = exact(source, "        *std::strrchr(name, ']') = '\\0';",
                   """        char* end = std::strrchr(name, ']');
        if (!end || end - name > ARTS_SSIZE(info.Name) ||
            info.ResCount <= 0 || info.ResCount > ARTS_SSIZE(info.Resolutions))
            return false;
        *end = '\\0';""")
    source = exact(source, '            if (input->Scanf("%hd %hd %u", &res.uWidth, &res.uHeight, &res.uTexMem) != 3)',
                   """            if (input->Scanf("%hu %hu %u", &res.uWidth, &res.uHeight, &res.uTexMem) != 3 ||
                !res.uWidth || !res.uHeight || res.uWidth > 4096 || res.uHeight > 4096)""")
    source = exact(source, '        if (input->Scanf("ResChoice=%d", &info.ResChoice) != 1)',
                   """        if (input->Scanf("ResChoice=%d", &info.ResChoice) != 1 ||
            info.ResChoice < 0 || info.ResChoice >= info.ResCount)""")
    source = exact(source, "    i32 best_extra = INT32_MAX;", "    i64 best_extra = INT64_MAX;")
    source = exact(source, "        if (i32 extra = std::abs(width - res.uWidth) * height + std::abs(height - res.uHeight) * width;",
                   """        if (i64 extra = std::abs(i64(width) - res.uWidth) * height +
                           std::abs(i64(height) - res.uHeight) * width;""")
    return exact(source, "    u32 target_height = std::min<u32>",
                 "    if (!native_res) return -1;\n    u32 target_height = std::min<u32>")


def screenshot(source):
    source = exact(source, '#include "core/minwin.h"', '#include "wasm_files.h"\n#include <cstdio>')
    # The desktop clipboard is not part of this host. Keep the actual
    # game capture queue, row conversion, PNG encoder and release path.
    source = section(source, "    if (OpenClipboard(NULL))", "    char name_buffer[64];", "")
    source = section(source, "        i32 shot_num = 0;", "        file_name = name_buffer;",
                     """        if (::mkdir("screen", 0700) && errno != EEXIST)
            Errorf("Screenshot directory: %s", std::strerror(errno));
        unsigned shot_num = 1;
        do
        {
            arts_sprintf(name_buffer, "screen/SHOT%04u.PNG", shot_num++);
        }
        while (::access(mm1::mountedPath(name_buffer).c_str(), F_OK) == 0);
""")
    source = section(source, "        if (HANDLE file = CreateFileA(", "        mz_free(png_data);",
                     """        if (auto* file = std::fopen(mm1::mountedPath(file_name).c_str(), "wb"))
        {
            const auto written = std::fwrite(png_data, 1, png_size, file);
            if (std::fclose(file) != 0 || written != png_size)
                Errorf("Incomplete screenshot: %s", file_name);
        }
        else
            Errorf("Cannot create screenshot: %s", file_name);

""")
    source = exact(source, "        mz_free(png_data);\n    }",
                   '        mz_free(png_data);\n    }\n    else\n        Errorf("PNG encoding failed");')
    return exact(source, "    if (surface == nullptr)\n    {\n        ScreenShotStage = 0;",
                 "    if (surface == nullptr)\n    {\n        ScreenShotName = nullptr;\n        ScreenShotStage = 0;")


def auto_quality(source):
    # Only the SDL preset changes. Keep manual graphics settings intact.
    return exact(source, """        agiRQ.TextureQuality = AGI_QUALITY_VERY_HIGH;
        agiRQ.FarClip = 1000.0f;""", """        agiRQ.TextureQuality = AGI_QUALITY_VERY_HIGH;
        agiRQ.FarClip = 1600.0f;""")


VIDEO = {
    "agiworld/quality.cpp": ("a74d724d5f6c85632c48cbb5ddcf343e02085401392ee6e983d13e9d8c81aaa3",
        lambda source: exact(source, "MaxFarClip = 1000.0f;", "MaxFarClip = 2000.0f;")),
    "mmcity/cellrend.cpp": ("89df754a0a75acb271f587bbaba7b0f75e7e590756a8cf647693397dc873dda8",
        lambda source: exact(source, "ObjectMaxDist = 300.0f;", "ObjectMaxDist = 600.0f;")),
    "mmui/graphics.cpp": ("5d149d6ae466004eca557d63e73b6db3930c3a852374ea5c703b347a684e08e0", auto_quality),
    "agi/screenshot.cpp": ("dafa87c29bcc97e67faad45f8673b9ae8219d1480c7715d1ae75ebf4b95f575f", screenshot),
    "agiworld/quality.h": ("255f2812f475c515687abc4660fd95b02af5e2034784f7c906bd1026f7040e98", quality_layout),
    "agi/texdef.cpp": ("d958c9d5b86cc501624cd10f2af0a931edb613bec0df614132b2da2da0afe66e", texture_queue),
    "agi/surface.h": ("729fd5e38c63306a951c84a3328ec4caac14da79dd894fc44fef5c7fe404c4ce",
        lambda source: exact(source, "extern b32 AnnotateTextures;", "extern i32 AnnotateTextures;")),
    "agi/getdlp.cpp": ("9512b0e9d23379aeca7d48530bbc9334af67960a6209bb980b9994419d680ffa",
        lambda source: exact(source, '#include "getdlp.h"', '#include "getdlp.h"\n#include <sys/stat.h>')),
    "agi/pipeline.cpp": ("1bca3d0a438f25ecfd4e25c785019683a1e4332089e86855b3d88fac92d44f7b", pipeline),
    "agisdl/sdlsetup.cpp": ("cdc8286a2545e231e83a909b90563540e9b0d2d1508d4ebe2abf4538e3178184", display_list),
    "agisdl/sdlswpipe.cpp": ("15c9f52c6c0f626c79b1f8c15aa71d161a21aae09fe0eb67519b98708b1e8206", software),
    "pcwindis/dxinit.cpp": ("750cc1f34dbb8bfa0a6862cbe40bb4d02ef8f7ce6132fa2da701129cafc1527d", window),
    "pcwindis/dxsetup.cpp": ("f7066fb8d95aa2be53aaff69966ef3e01f5a2dc3162331baaf9aabec8cbeceb5", device_setup),
    "pcwindis/setupdata.cpp": ("e01a6fed94d48aa18414fba48d027f9f92830adb63e964528fa799f663ced6eb", config),
}
