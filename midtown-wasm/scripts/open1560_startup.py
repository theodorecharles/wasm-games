"""Adapt the pinned C++ desktop entry and timers in the build directory."""

from open1560_math import state_layout


def section(source, first, after, replacement):
    start = source.index(first)
    stop = source.index(after, start + len(first))
    return source[:start] + replacement + source[stop:]


def exact(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Missing unique Open1560 startup context {before!r}")
    return source.replace(before, after)


def startup(source):
    source = exact(source, "    CloseLogFile();", "    CloseLogFile();\n    mm1::complete();")
    # The browser owns the process, pre-mounted owner data, and argv.
    # Preserve the engine's archive list, startup order and media checks.
    source = exact(source, '#include "pcwindis/pcwindis.h"', '#include "browser_host.h"')
    source = exact(source, '#include "core/minwin.h"\n\n#include <shellapi.h>', '')
    source = exact(source, '#include <SDL3/SDL_main.h>', '')
    # Only SDL's software display path is enumerated in this build. Keep
    # unsupported desktop GL configs out of both renderer selection paths.
    desktop_gl = '            case dxiRendererType::OpenGL: pipe = as_ptr glCreatePipeline(argc, argv); break;'
    if source.count(desktop_gl) != 2:
        raise ValueError("Unexpected Open1560 graphics path")
    source = source.replace(desktop_gl, '            case dxiRendererType::OpenGL: Quitf("Desktop OpenGL is unavailable in this build");')
    source = exact(source, '#ifdef ARTS_DEV_BUILD\n#    include "toolmgr/toolmgr.h"\n#endif',
                   '#include "toolmgr/toolmgr.h"')
    source = section(source, "static void CheckSystem()", "struct ArchiveFileList",
                     "static void CheckSystem()\n{\n"
                     "    if (emscripten_get_heap_max() < (80u << 20))\n"
                     '        Quitf("%s", LOC_STR(MM_IDS_LOW_MEMORY));\n}\n\n')
    source = section(source, "    char module_path[ARTS_MAX_PATH];", "    ArchiveFileList files;",
                     '    if (!base_path) base_path = ".";\n\n')
    source = exact(source, "    if (asArg* city = GBArgs['l'])",
                   "    if (asArg* city = GBArgs['l']; city && city->sValues[0][0])")
    source = exact(source, 'static void GameLoop(',
                   'static mem::cmd_param PARAM_frameheapcheck {"frameheapcheck"};\n\nstatic void GameLoop(')
    source = exact(source, "if (GetAsyncKeyState(VK_SCROLL) & 0x8000)", "if (PARAM_frameheapcheck)")
    # Asyncify retains MainPhase's automatic objects and original teardown.
    source = exact(source, "                Sim()->Simulate();",
                   "                Sim()->Simulate();\n"
                   "                if (MMSTATE.GameState == mmGameState::Running) { mm1::reportFrame(game_manager != nullptr); mm1::nextFrame(); }")
    source = exact(source, "    if (!SDL_Init(SDL_INIT_EVENTS))",
                   '    SDL_SetHint(SDL_HINT_EMSCRIPTEN_CANVAS_SELECTOR, "#game-canvas");\n'
                   '    if (!SDL_Init(SDL_INIT_EVENTS))')
    for message in ("LOW_VRAM", "GRAPHICS_ERROR", "REDETECT_VIDEO"):
        source = exact(source, f"MessageBoxA(NULL, LOC_STR(MM_IDS_{message}), APPTITLE, MB_ICONERROR);",
                       f'Errorf("%s", LOC_STR(MM_IDS_{message}));')
    source = exact(source, "            replay_name = argv[i++];",
                   '            if (i >= argc) Quitf("-crash requires a file name");\n'
                   "            replay_name = argv[i++];")
    source = exact(source, "            ar_path = argv[i++];",
                   '            if (i >= argc) Quitf("-adir requires a directory");\n'
                   "            ar_path = argv[i++];")
    source = exact(source, "            priority = std::atoi(argv[i++]);",
                   '            if (i >= argc) Quitf("-prio requires a value");\n'
                   "            priority = std::atoi(argv[i++]);")
    source = section(source, "    if (priority >= 0 && priority < 4)", "    GBArgs.ParseArgs(",
                     '    if (priority != 2) Warningf("Browser controls process priority.");\n\n')
    source = section(source, '    SDL_SetHint(SDL_HINT_WINDOWS_CLOSE_ON_ALT_F4,',
                     "    if (!SDL_InitSubSystem(SDL_INIT_VIDEO))",
                     '    SDL_SetHint(SDL_HINT_RENDER_DRIVER, "opengles2");\n\n')
    source = section(source, "static char** GetCommandLineUTF8(", "static mem::cmd_param PARAM_help", "")
    source = section(source, "    u32 affinity = PARAM_affinity.get_or<u32>(0);",
                     "static mem::cmd_param PARAM_tool",
                     '    if (PARAM_affinity) Warningf("Browser controls processor affinity.");\n'
                     "    SynchronousMessageQueues = true;\n}\n\n")
    source = section(source, "    SDL_SetWindowsMessageHook(", "    mem::cmd_param::init(argc, argv);", "")
    source = section(source, "#ifdef ARTS_FINAL\n    if (PARAM_clean_dir", "    return 0;\n}", "")
    return source


def split_options(source):
    # Reuse the application-owned state variables in the isolated option
    # test. Both targets link the same definitions. The test excludes main.
    preamble = source[:source.index("*/") + 2]
    definitions = []
    for prefix in ("b32 AllCars =", "i32 BlitzCheatTime =", "f32 GlobalDamageScale ="):
        line, = (line for line in source.splitlines() if line.startswith(prefix))
        definitions.append(line)
        source = exact(source, line + "\n", "")
    return source, preamble + '\n#include "midtown.h"\n' + "\n".join(definitions) + "\n"


def state_options(source):
    source = exact(source, "            if (asArg* veh = GBArgs['v'])",
                   "            if (asArg* veh = GBArgs['v']; veh && veh->sValues[0][0])")
    source = exact(source, "        // FIXME: Extra args may read out of bounds\n", "")
    return exact(source, "        char* arg = argv[i++];",
                 """        char* arg = argv[i++];
        if (ARG("-ambient") || ARG("-blitztime") || ARG("-race") || ARG("-circuit") ||
            ARG("-blitz") || ARG("-damagescale"))
        {
            if (i >= argc || !argv[i] || !argv[i][0] ||
                (argv[i][0] == '-' && (argv[i][1] < '0' || argv[i][1] > '9')))
            {
                Warningf("Ignoring missing value for %s", arg);
                continue;
            }
        }""")


def arguments(source):
    source = exact(source, '#include "args.h"', '#include "args.h"\n\nstatic char EmptyValue[] = "";')
    source = exact(source, 'sValues[i] = const_cast<char*>("");', 'sValues[i] = EmptyValue;')
    source = section(source, "    // NOTE: Leaks \x60Path\x60", "void ArgSet::ParseArgs(",
                     """    arts_free(Path);
    for (asArg* arg : Args)
    {
        if (!arg) continue;
        for (char* value : arg->sValues)
            if (value != EmptyValue) arts_free(value);
        arts_free(arg->Usage);
        delete arg;
    }
}

""")
    source = exact(source, "    if (!argv || Path != nullptr)", "    if (argc < 1 || !argv || !argv[0] || Path != nullptr)")
    # Multi-character switches belong to the state and command parsers.
    # A long switch sharing a leading letter with -v or -l must not
    # register as or overwrite that single-letter argument.
    source = section(source, "        asArg* value = Args[", "        i32 count = 0;",
                     """        if (arg[2] != '\\0')
        {
            while (index < argc && (argv[index][0] != '-' || IsDigit(argv[index][1]))) ++index;
            continue;
        }
        auto& value = Args[static_cast<u8>(arg[1] & 0x7F)];
        if (!value) value = new asArg(arg[1], nullptr);

""")
    return exact(source, "            // NOTE: Leaks sValues if overwritten",
                 "            if (value->sValues[count] != EmptyValue) arts_free(value->sValues[count]);")


def simulation(source):
    source = exact(source, "PGRAPH->Key(vkey);", "if (PGRAPH) PGRAPH->Key(vkey);")
    source = exact(source, "#include <crtdbg.h>", '#include "browser_host.h"')
    source = exact(source, "    [[maybe_unused]] i32 dbg_flags = _CRTDBG_ALLOC_MEM_DF;", "")
    source = section(source, '        else if (ARG("-heapdbg"))', "    if (fsVerbose)",
                     "    }\n\n#undef ARG\n\n")
    for arg in ("path", "record", "playback", "archive"):
        before = f'else if (ARG("-{arg}"))\n        {{'
        source = exact(source, before, before + f'\n            if (i >= argc) Quitf("-{arg} requires a path");')
    source = exact(source, "        Widgets();\n    }\n\n    frame_timer_.Reset();",
                   "        Widgets();\n        if (!done) mm1::nextFrame();\n    }\n\n    frame_timer_.Reset();")
    source = section(source, "    volatile char* volatile addr =", "const char* asNode::VerifyTree()",
                     "    // WASM has a single read/write linear memory, without Win32 SEH.\n"
                     "    return mm1::containsRange(address, size);\n}\n\n")
    source = exact(source, "IsValidPointer(void* address, usize size, bool access)",
                   "IsValidPointer(void* address, usize size, bool /*access*/)")
    return source


def timer(source):
    source = section(source, '#include "core/minwin.h"', "f32 Timer::TicksToSeconds",
                     '#include <emscripten/emscripten.h>\n\n')
    # Keep the engine's public tick units and subtraction, using a
    # microsecond counter. Round sleep times up instead of busy-waiting.
    source = section(source, "        if (wait >= 0.0015f)", "void Timer::Sleep(i32 ms)",
                     "        emscripten_sleep(static_cast<unsigned>(std::ceil(wait * 1000.0f)));\n"
                     "    }\n}\n\n")
    source = exact(source, "    SDL_Delay(ms);", "    if (ms >= 0) emscripten_sleep(static_cast<unsigned>(ms));")
    source = exact(source, "static_cast<ulong>(SDL_GetPerformanceCounter())",
                   "static_cast<ulong>(static_cast<u64>(emscripten_get_now() * 1000.0))")
    return exact(source, "u64 frequency = SDL_GetPerformanceFrequency();", "constexpr u64 frequency = 1000000;")


def utimer(source):
    source = section(source, '#include "core/minwin.h"', "utimer_t adjust_utimer(",
                     "f32 ut2float = 0.001f; // Timer::Ticks uses microseconds.\n\n")
    source = section(source, "    if (utimer_mode == 2)", "    if (prev)",
                     "    ulong now = Timer::Ticks();\n\n")
    source = exact(source, "    if (prev)", "    if (prev && now != prev)")
    source = source[:source.index("static ARTS_NOINLINE utimer_t init_utimer()")]
    return source + "ARTS_NOINLINE utimer_t utimer()\n{\n    return Timer::Ticks();\n}\n"


def sdl_input(source):
    source = exact(source, '#include "core/minwin.h"', '#include "browser_host.h"')
    dispatch = "void SDLEventHandler::HandleEvent(const SDL_Event& event)\n{"
    source = exact(source, dispatch, "void MM1ObserveWindowInput(const SDL_Event&);\n\n" +
                   dispatch + "\n    MM1ObserveWindowInput(event);")
    # A software display change may detach the SDL canvas mouse callbacks.
    # Feed a single coalesced browser sample through the same event handler.
    source = exact(source, "    SDL_Event events[32];", """    SDL_Event events[32];
    float pointer[3]{};
    const int sample = mm1::pollPointer(pointer);""")
    source = exact(source, "            HandleEvent(events[i]);", """        {
            const auto type = events[i].type;
            if (sample >= 0 && (type == SDL_EVENT_MOUSE_MOTION || type == SDL_EVENT_MOUSE_BUTTON_DOWN ||
                    type == SDL_EVENT_MOUSE_BUTTON_UP))
                continue;
            HandleEvent(events[i]);
        }""")
    source = exact(source, "    if (mouse_moved_)", """    if (sample > 0 && g_MainWindow && mouse_width_ > 0 && mouse_height_ > 0)
    {
        SDL_Event input {};
        const auto window = SDL_GetWindowID(g_MainWindow);
        const float x = pointer[0] * (mouse_width_ - 1);
        const float y = pointer[1] * (mouse_height_ - 1);
        input.type = SDL_EVENT_MOUSE_MOTION;
        input.motion.windowID = window;
        input.motion.x = x;
        input.motion.y = y;
        input.motion.xrel = x - mouse_x_;
        input.motion.yrel = y - mouse_y_;
        HandleEvent(input);
        const u32 next = static_cast<u32>(pointer[2]);
        const u32 edges = buttons_ ^ next;
        for (const auto bit : {EQ_BUTTON_LEFT, EQ_BUTTON_RIGHT, EQ_BUTTON_MIDDLE})
        {
            if (!(edges & bit)) continue;
            input = {};
            input.type = (next & bit) ? SDL_EVENT_MOUSE_BUTTON_DOWN : SDL_EVENT_MOUSE_BUTTON_UP;
            input.button.windowID = window;
            input.button.x = x;
            input.button.y = y;
            input.button.down = (next & bit) != 0;
            input.button.button = bit == EQ_BUTTON_LEFT ? SDL_BUTTON_LEFT :
                bit == EQ_BUTTON_RIGHT ? SDL_BUTTON_RIGHT : SDL_BUTTON_MIDDLE;
            HandleEvent(input);
        }
    }

    if (mouse_moved_)""")
    # Keyboard navigation can warp the virtual cursor without moving
    # Chrome's pointer. Dispatch the button's SDL position before its press,
    # even if motion and click were queued in the same animation frame.
    press = "            SendMousePress(window_id(event.button.windowID), button, event.button.down);"
    source = exact(source, press, """            if ((tracked_events_ & 0x1) && button)
            {
                const auto x = std::clamp(static_cast<i32>(event.button.x), 0, mouse_width_);
                const auto y = std::clamp(static_cast<i32>(event.button.y), 0, mouse_height_);
                if (mouse_moved_ || x != mouse_x_ || y != mouse_y_)
                {
                    mouse_x_ = x;
                    mouse_y_ = y;
                    tracking_x_ = tracking_y_ = 0;
                    EQ_SEND(Mouse, 0, 0, 0, buttons_, mouse_x_, mouse_y_, 0, 0);
                    mouse_moved_ = false;
                }
            }
""" + press)
    # SDL_WaitEvent blocks the main thread when a browser tab loses focus.
    # Yield and pump again so refocus and close events can arrive.
    source = exact(source, "            count = SDL_WaitEvent(events);",
                   "            mm1::nextFrame();\n            SDL_PumpEvents();\n            continue;")
    source = exact(source, "        case SDL_EVENT_WINDOW_CLOSE_REQUESTED:",
                   "        case SDL_EVENT_QUIT:\n        case SDL_EVENT_WINDOW_CLOSE_REQUESTED:")
    source = exact(source, "            for (const char* text = event.text.text;",
                   "            if (!event.text.text) break;\n            for (const char* text = event.text.text;")
    source = exact(source, "        vsc = MapVirtualKeyA(vkey, MAPVK_VK_TO_VSC) & 0xFF;",
                   "        vsc = VirtualKeyToScanCode(vkey);")
    source = exact(source, "    if (vsc && vkey == 0)\n        vkey = MapVirtualKeyA(vsc, MAPVK_VSC_TO_VK);",
                   "    if (vsc && vkey == 0)\n    {\n"
                   "        switch (vsc)\n        {\n"
                   "            case EQ_KEY_EQUALS: vkey = EQ_VK_OEM_PLUS; break;\n"
                   "            case EQ_KEY_LBRACKET: vkey = EQ_VK_OEM_4; break;\n"
                   "            case EQ_KEY_RBRACKET: vkey = EQ_VK_OEM_6; break;\n"
                   "            case EQ_KEY_BACKSLASH: vkey = EQ_VK_OEM_5; break;\n"
                   "            case EQ_KEY_SEMICOLON: vkey = EQ_VK_OEM_1; break;\n"
                   "            case EQ_KEY_APOSTROPHE: vkey = EQ_VK_OEM_7; break;\n"
                   "            case EQ_KEY_GRAVE: vkey = EQ_VK_OEM_3; break;\n"
                   "            case EQ_KEY_SLASH: vkey = EQ_VK_OEM_2; break;\n"
                   "            case EQ_KEY_KANA: vkey = EQ_VK_KANA; break;\n"
                   "            case EQ_KEY_CONVERT: vkey = EQ_VK_CONVERT; break;\n"
                   "            case EQ_KEY_NOCONVERT: vkey = EQ_VK_NONCONVERT; break;\n"
                   "        }\n    }")
    return source


def split_input(source):
    # Test the same private SDL translator compiled into the event queue,
    # without linking a window or starting main().
    signature = "static void TranslateScancode(SDL_Scancode scan, i32& vkey, u8& vsc)"
    body = source.index(signature + "\n{")
    header = source[:source.index('#include "sdlevent.h"')] + source[body:]
    return exact(source[:body], signature + ";", '#include "sdl_translate.inl"'), header


def guard_widgets(source):
    return exact(source, "if (MIDGETSPTR->IsOpen())", "if (MIDGETSPTR && MIDGETSPTR->IsOpen())")


def cull_manager(source):
    # Release builds do not construct the developer overlays.
    source = guard_widgets(source)
    source = exact(source, "    PGRAPH->Update();", "    if (PGRAPH) PGRAPH->Update();")
    pages = ("            else if (current_page_)\n            {\n"
             "                page_callbacks_[current_page_ - 1].Call();\n            }")
    if source.count(pages) != 2:
        raise ValueError("Missing Open1560 2D or 3D debug page")
    return source.replace(pages, "#ifdef ARTS_DEV_BUILD\n" + pages + "\n#endif")


def metatype(source):
    # Match MetaType's isize overloads, as the integral types already do.
    source = exact(source, "Delete(void* ptr, i32 len) override", "Delete(void* ptr, isize len) override")
    return exact(source, "New(i32 count) override", "New(isize count) override")


def simd(source):
    # Only the WASM SIMD rendering path is compiled. Report its available
    # SSE subset without trying CPUID or advertising unsupported MMX.
    source = exact(source, "#include <intrin.h>", "")
    return section(source, "    int values[4];", "initHaveMMX::initHaveMMX()",
                   "#ifdef __wasm_simd128__\n    return 1 << 25;\n#else\n    return 0;\n#endif\n}\n\n")


def synchronous_queue(source):
    # The supplied engine has a synchronous callback path. Use it for
    # every queue, including GFXPAGER which otherwise requests a worker.
    source = section(source, '#include "core/minwin.h"', "ipcMessageQueue::ipcMessageQueue()",
                     '#include <emscripten/emscripten.h>\n\n'
                     "b32 SynchronousMessageQueues = true;\n\n"
                     "void ipcYield()\n{\n    emscripten_sleep(0);\n}\n\n")
    source = section(source, "    if (mode == IPC_QUEUE_MODE_SYNC)", "void ipcMessageQueue::Send(",
                     """    if (mode != IPC_QUEUE_MODE_SYNC)
        Displayf("Using synchronous callbacks for a %i-entry queue", max_messages);
    if (initialized_)
        Quitf("ipcMessageQueue::Init - didn't Shutdown first?");
    initialized_ = true;
    blocking_ = true;
}

""")
    source = section(source, "    if (!initialized_)", "void ipcMessageQueue::Shutdown()",
                     "    cb.Call();\n}\n\n")
    return source[:source.index("    if (!initialized_)")] + "    initialized_ = false;\n    blocking_ = false;\n}\n"


def printer(source):
    source = exact(source, '#include "core/platform.h"', '#include <cstdio>\n#include <cstdlib>\n#include <exception>')
    source = exact(source, "    ArAbort();", "    std::abort();")
    source = source.replace("strerror_s(error, errno)", "mm1::copy(error, std::strerror(errno))")
    source = exact(source, "static HANDLE DebugLogFile = INVALID_HANDLE_VALUE;",
                   "static std::FILE* DebugLogFile = nullptr;")
    source = section(source, "static constexpr u8 PrinterColors", "void DefaultPrinter(", "")
    source = section(source, "    char buffer[4096];", "#ifdef ARTS_DEV_BUILD\n    arts_strncpy",
                     """    char buffer[4096] {};
    level = std::clamp(level, 0, 4);
    const auto prefix = std::strlen(PrinterPrefixes[level]);
    std::memcpy(buffer, PrinterPrefixes[level], prefix);
    std::vsnprintf(buffer + prefix, sizeof(buffer) - prefix - 2, format, args);

""")
    source = section(source, "    if (EnableNormalOutput)", "void LogToFile()",
                     """    if (EnableNormalOutput || level >= 3 || (!DebugLogFile && EnableDebugOutput))
        std::fputs(buffer, level >= 1 ? stderr : stdout);
    if (DebugLogFile)
    {
        std::fputs(buffer, DebugLogFile);
        if (level >= 3)
            std::fflush(DebugLogFile);
    }
    if (level >= 3)
        std::terminate();
}

""")
    source = exact(source, "    if (localtime_s(&tm, &time) != 0)", "    if (!localtime_r(&time, &tm))")
    # A browser tab has its own virtual filesystem. No cross-process
    # crash lock or console attachment is available.
    source = section(source, "    HANDLE lock_file =", "void Quit(const char* message)",
                     """    DebugLogFile = std::fopen(file, "w");
    if (!DebugLogFile)
        std::perror(file);
}

void CloseLogFile()
{
    if (DebugLogFile)
    {
        std::fclose(DebugLogFile);
        DebugLogFile = nullptr;
    }
}

void LogToConsole()
{
    EnableNormalOutput = true;
}

""")
    return source.replace("DebugLogFile != INVALID_HANDLE_VALUE", "DebugLogFile")


def environment(source):
    source = source[:source.index("    char* buffer;\n\n    if (_dupenv_s")]
    # ConstString copies the supplied value. getenv's pointer stays owned
    # by libc. It must not be passed to free().
    return source + "    return ConstString {name ? ::getenv(name) : nullptr};\n}\n"


def allocator(source):
    source = exact(source, '#include "core/minwin.h"', '#include "browser_host.h"')
    source = section(source, "        u8 v;\n\n        __try", "        const u32 j =",
                     "        const u8 v = mm1::containsRange(data, i + 1) ? data[i] : 0;\n\n")
    source = section(source, "    bool is_invalid = false;\n\n    __try", "    if (is_invalid)",
                     "    const bool is_invalid = !mm1::containsRange(heap_, heap_size_) || DoSanityCheck();\n\n")
    source = exact(source, "    unsigned long index;\n    _BitScanReverse(&index, size);",
                   "    const u32 index = 31u - __builtin_clz(size);")
    source = exact(source, "        if (unsigned long index; _BitScanForward(&index, live_buckets_[i / 32] >> (i % 32)))\n"
                   "        {\n            i += index;",
                   "        if (const u32 live = live_buckets_[i / 32] >> (i % 32))\n"
                   "        {\n            i += __builtin_ctz(live);")
    source = exact(source, "ARTS_PRAGMA(init_seg(lib));", "")
    return source


def heap(source):
    source = exact(source, '#include "core/minwin.h"', '#include "browser_host.h"\n#include <cstdlib>')
    source = section(source, "    SYSTEM_INFO sys_info;", "    Activate();",
                     """    // Linear memory has 64 KiB pages and cannot reserve inaccessible
    // address ranges. Retain the original heap rotation and restart logic.
    constexpr usize page = 65536;
    if (heap_ || heap_size <= 0 || num_heaps < 0)
        Quitf("Invalid heap initialization");
    heap_size_ = (static_cast<usize>(heap_size) + page - 1) & ~(page - 1);
    heap_index_ = 0;
    num_heaps_ = (num_heaps > 1) ? num_heaps : 0;
    const usize count = num_heaps_ ? num_heaps_ : 1;
    if (heap_size_ > emscripten_get_heap_max() / count)
        Quitf("Heap reservation exceeds WASM memory");
    heap_ = static_cast<u8*>(std::aligned_alloc(64, heap_size_ * count));
    if (!heap_)
        Quitf("Unable to allocate game heap");

""")
    source = section(source, "        if (num_heaps_)", "        heap_ = nullptr;",
                     "        if (CURHEAP == &ALLOCATOR) CURHEAP = StaticAllocator();\n"
                     "        std::free(heap_);\n        heap_index_ = 0;\n")
    source = section(source, "    if (num_heaps_)\n    {\n        VirtualAlloc(", "    ALLOCATOR.Init(", "")
    source = section(source, "    if (num_heaps_)\n    {\n        // VirtualFree", "    current_heap_ = 0;",
                     "    if (num_heaps_) std::memset(current_heap_, 0xDD, heap_size_);\n")
    return source


def allocation_hooks(source):
    source = exact(source, "        result = CURHEAP;", "        result = CURHEAP ? CURHEAP : StaticAllocator();")
    return exact(source, "    std::size_t len = num * size;",
                 "    if (size && num > SIZE_MAX / size) return nullptr;\n    std::size_t len = num * size;")


PORTS = {
    "data7/args.cpp": ("e56cefce5379ba230d2c59af45ef8f3c5cf69b86ba81e8a4ccb76bf9d726369c", arguments),
    "mmcityinfo/state.cpp": ("960f298bda9deacf4222fed79d2cba473473caefee66962209d67d8380e14808", state_options),
    "mmcityinfo/state.h": ("0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout),
    "core/string.cpp": ("1444f18a47629d6c6c5960661e53fb6cbd87755375cc27d893fd33cf5bf9cbef", environment),
    "memory/allocator.cpp": ("72b2979ab9e8c9a1fe0221ee212faafaea5d626601ccdb38e0a3419dd5ae4715", allocator),
    "memory/valloc.cpp": ("4cc333229fefad3c41258edc34ecaaf5637fe4fa7baa8c59e84747fd8913e316", heap),
    "memory/stub.cpp": ("53f18fe5e98904275cfbd44ed8485a4977dc329d1fa4f3e3795841451cd9cb9c", allocation_hooks),
    "core/assert.cpp": ("70e684b8412a91815a680e263aa315c16cd2598dafab8ff14100fe4981e54eb3",
        lambda text: exact(text, '#include "platform.h"', '#include "data7/printer.h"')),
    "data7/printer.cpp": ("8237af882604de00f67f2005988a61251f19f8838dce7274e9adde9ba97254bd", printer),
    "data7/mmx.cpp": ("8a70d1821c5a322b66c102076b47e92a236bf196cb1e3af3b21723396775d17d", simd),
    "data7/ipc.cpp": ("95e0545f32e5de20eecf7e7af1f3ea04d7002b6935887e8a8ff9740ce20cf2b1", synchronous_queue),
    "eventq7/sdlevent.cpp": ("c3e7ec031aec242cc0e096d1ae1fb46fbe7f9bbedab38dfe286b135e3df585c3", sdl_input),
    "mmwidget/menu.cpp": ("bf2576d05f5ef92950e2c68edf688ea5e8abf8f5975e21cc8b79e4ae54bea5cd", guard_widgets),
    "arts7/cullmgr.cpp": ("4e8100fce357536c027997bc41a5d0f47f8847200a374c89882d40d109dd71be", cull_manager),
    "arts7/midgets.cpp": ("d31f7cde000353019304b12cbf4fea6e2bcb8a99efb5446401ab74f75cadbdef",
        lambda text: exact(text, "    node->AddWidgets(this);",
                           "#ifdef ARTS_DEV_BUILD\n    node->AddWidgets(this);\n#endif")),
    "data7/metatype.cpp": ("5ac0032d10d551cdd999c13e1f27de5791dc9377ab212845925ef42f69f591a4", metatype),
    "stream/stream.cpp": ("5fc662983fd39a4512638494c4ae1b4dbb1680041802acd449445e6baf6dab54",
        lambda text: exact(text, "    strerror_s(buf, usize(buf_len), error);",
                           "    if (buf && buf_len > 0) mm1::copy(buf, usize(buf_len), std::strerror(error));")),
    "midtown.cpp": ("f290b73d4430682da48b01c6d1e2e7755259ddbb78e86c13ed1cd48c7dc2dfbd", startup),
    "arts7/sim.cpp": ("594ecea18f20e52a2f5d4001b023f93311c5bdd87a3db79c52afe7909a5cc2d2", simulation),
    "data7/timer.cpp": ("5d75b513fa01bcf806dba7e1af8921767b411dfaa80c141c64376aa0691453aa", timer),
    "data7/utimer.cpp": ("5e30d5df3670d5223f03866c966f1205b222de372fab156fe83345580a50f099", utimer),
}
