// The application entry normally owns this implementation. The test runs
// without midtown.cpp, game data, a window or a display device.
#include <mem/cmd_param-inl.h>
#include <SDL3/SDL_surface.h>
#include "agi/surface.h"
#include "agisdl/sdl_pixel.inl"
#include "pcwindis/setupdata.h"
#include "data7/ipc.h"
#include "data7/pager.h"
#include "data7/printer.h"
#include "mmcityinfo/cityinfo.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcity/position.h"
#include "mmcity/positions.h"
#include "vector7/matrix34.h"
#include "stream/filestream.h"
#include "stream/hfsystem.h"
#include "stream/vfsystem.h"
#include "wasm_files.h"

static int callbacks;
static void delivered() { ++callbacks; }

static int testPositions()
{
    mmPositions table;
    Vector4 p {1, 2, 3, 90};
    Matrix34 m;
    i32 polygons;
    if (table.Register(p) != -1 || table.Recall(0, &m, nullptr, nullptr)) return 36;
    table.Init(3);
    if (table.Register(p, 77) || table.Register(p) != 1 || table.GetCount() != 3 ||
        table.Register(p) != -1 || table.Recall(-1, &m, nullptr, nullptr)) return 37;
    if (!table.Recall(0, &m, &polygons, nullptr) || polygons != 77 || m.m3.y != 2 ||
        std::abs(m.m0.z - 1) > 0.00001f || std::abs(m.m2.x + 1) > 0.00001f) return 38;
    table.Init(10);
    if (table.GetCount()) return 39;
    InitPositions();
    char comment[] = "point,one";
    if (RegisterPosition(p, 44, 3, 5, 7, comment) || GetPositionCount() != 1) return 40;
    DumpPositions("fixture.csv");
    if (GetPositionCount() != 0) return 41;
    // The engine enumerates this file through the active filesystem.
    {
        if (!table.Load("fixture.csv") || table.GetCount() != 1 ||
            std::strcmp(table.Positions[0]->Message.get(), "point,one") ||
            table.Positions[0]->PolyCount != 44 || table.Positions[0]->StateChanges != 5) return 42;
        LoadPositions("fixture.csv");
        if (GetPositionCount() != 1 || GetPositionVector4(0).w != 90) return 43;
        DontClearPositions = 1;
        DumpPositions("fixture.csv");
        if (GetPositionCount() != 1) return 44;
        DontClearPositions = 0;
        InitPositions();
        LoadPositions("fixture.csv");
        if (GetPositionCount() != 2) return 45;
        InitPositions();
        {
            const char data[] = "header\n1,2,3,4,5,6,7,8,valid\n1,2,3,bad\n";
            FileStream out(nullptr, 13, nullptr);
            if (out.Create("invalid.csv") != 1 || out.Write(data, sizeof(data)-1) != sizeof(data)-1) return 46;
        }
        if (table.Load("invalid.csv") || table.GetCount() != 1 || table.Positions[0]->PolyCount != 44)
            return 47;
    }
    return 0;
}

namespace mm1 {
bool decodeCityInfo(Stream&, mmCityInfo&);
bool decodeVehicleInfo(Stream&, mmVehInfo&);
}

static int testInfo()
{
    auto record = [](const char* data, auto decode, auto& result) {
        {
            const auto size = isize(std::strlen(data));
            FileStream output(nullptr, 17, nullptr);
            if (output.Create("record.txt") != 1 || output.Write(data, size) != size) return false;
        }
        FileStream stream(nullptr, 13, nullptr);
        return stream.Open("record.txt", true) == 1 && decode(stream, result);
    };
    mmCityInfo city;
    if (!record("LocalizedName=Fixture City\r\nMapName=world\r\nRaceDir=test\r\n"
                "BlitzCount=1\r\nCircuitCount=0\r\nCheckpointCount=2\r\n"
                "BlitzNames=First|Second\r\nCircuitNames=None\r\nCheckpointNames=One|Two|Three\r\n",
                mm1::decodeCityInfo, city)) return 30;
    if (std::strcmp(city.LocalizedName, "Fixture City") || city.BlitzCount != 2 ||
        city.CircuitCount || city.CircuitNames.get() || city.CheckpointCount != 3 ||
        std::strcmp(city.CheckpointNames.get(), "One|Two|Three")) return 31;
    if (record("LocalizedName=Incomplete\n", mm1::decodeCityInfo, city) || city.Loaded) return 32;

    mmVehInfo vehicle;
    if (!record("BaseName=test\nDescription=Fixture car\nColors=red|blue\n"
                "Flags=17\nOrder=4\nScoringBias=1.25\nUnlockScore=20\nUnlockFlags=8\n"
                "Horsepower=200\nTop Speed=150\nDurability=80\nMass=1700",
                mm1::decodeVehicleInfo, vehicle)) return 33;
    if (!vehicle.Valid || vehicle.Flags != 17 || vehicle.TopSpeed != 150 ||
        vehicle.UnlockFlags != 8 || vehicle.ScoringBias != 1.25f || vehicle.Mass != 1700 ||
        std::strcmp(vehicle.Description, "Fixture car")) return 34;
    if (record("BaseName=0123456789012345678901234567890123456789\n", mm1::decodeVehicleInfo, vehicle)
        || vehicle.Valid || std::strcmp(vehicle.BaseName, "test")) return 35;
    return 0;
}

static int testDisplay()
{
    // SDL surfaces only, no display, window, renderer or application.
    for (const auto* format : {&PixelFormat_R5G6B5, &PixelFormat_X1R5G5B5,
                               &PixelFormat_A1R5G5B5, &PixelFormat_A4R4G4B4}) {
        auto* pixels = SDL_CreateSurface(17, 9, GetSDLPixelFormat(*format));
        if (!pixels) return 21;
        SDL_Rect rect {2, 3, 5, 4};
        const bool filled = SDL_FillSurfaceRect(pixels, &rect, SDL_MapSurfaceRGBA(pixels, 255, 0, 255, 255));
        Uint8 r = 0, g = 0, b = 0, a = 0;
        const bool read = SDL_ReadSurfacePixel(pixels, 6, 6, &r, &g, &b, &a);
        SDL_DestroySurface(pixels);
        if (!filled || !read || r != 255 || g != 0 || b != 255 || a != 255) return 22;
    }
    dxiRendererCount = 1;
    dxiRendererChoice = 0;
    auto& display = GetRendererInfo();
    display.Type = dxiRendererType::SDL2;
    if (dxiResGetRecommended(0, 0) != -1) return 23;
    arts_strcpy(display.Name, "Test display");
    display.ResCount = 3;
    display.Resolutions[0] = {640, 480, 0};
    display.Resolutions[1] = {854, 480, 0};
    display.Resolutions[2] = {1920, 1080, 0};
    display.ResChoice = dxiResGetRecommended(0, 0);
    if (display.ResChoice != 1 || dxiResClosestMatch(0, 640, 480) != 0) return 24;
    display.HaveMipmaps = true;
    display.VertexFog = true;
    display.SDL.Width = 1920;
    display.SDL.Height = 1080;
    dxiWriteConfigFile();
    display = {};
    if (!dxiReadConfigFile() || std::strcmp(display.Name, "Test display") ||
        display.Type != dxiRendererType::SDL2 || display.ResChoice != 1 ||
        display.ResCount != 3 || display.SDL.Width != 1920 || display.SDL.Height != 1080 ||
        !display.VertexFog || !display.HaveMipmaps || display.MultiTexture || display.TexturePalette) return 25;
    display.ResChoice = display.ResCount;
    dxiWriteConfigFile();
    if (dxiReadConfigFile()) return 26;
    return 0;
}

static int testArchive()
{
    constexpr char names[] = "ONE\0TXT\0TWO";
    constexpr u32 start = sizeof(AresHeader) + 2 * sizeof(VirtualFileInode) + sizeof(names);
    const AresHeader header {AresMagic, 2, 2, sizeof(names)};
    const VirtualFileInode entries[] {{start, 3 | (4 << 23), 0}, {start + 3, 2 | (4 << 23), 8 << 14}};
    {
        auto output = HFS.CreateOn("SAMPLE.AR", nullptr, 7);
        if (!output || output->Write(&header, sizeof(header)) != sizeof(header) ||
            output->Write(entries, sizeof(entries)) != sizeof(entries) ||
            output->Write(names, sizeof(names)) != sizeof(names) || output->Write("abcde", 5) != 5) return 12;
    }
    for (bool mapping : {false, true}) {
        EnableBinaryFileMapping = mapping;
        auto input = HFS.OpenOn("sample.ar", true, nullptr, 8);
        if (!input) return 13;
        VirtualFileSystem archive(std::move(input));
        auto* first = archive.FirstEntry("");
        if (!first || std::strcmp(first->Path, "ONE.TXT")) return 14;
        auto* second = archive.NextEntry(first);
        if (!second || std::strcmp(second->Path, "TWO.TXT") || archive.NextEntry(second)) return 15;
        if (archive.OpenOn("one.txt", false, nullptr, 0) || archive.QueryOn("absent.txt")) return 16;
        auto a = FileSystem::OpenAny("One.Txt", true, nullptr, 2);
        auto b = archive.OpenOn("two.txt", true, nullptr, 2);
        if (!a || !b || a->GetCh() != 'a' || b->GetCh() != 'd' ||
            a->GetCh() != 'b' || a->GetCh() != 'c' || a->GetCh() != -1 || b->GetCh() != 'e') return 17;
        if (mapping && (!b->GetMapping() || std::memcmp(b->GetMapping(), "de", 2))) return 18;
        PagerInfo_t info {};
        if (!archive.PagerInfo("one.txt", info)) return 19;
        char data[4] {};
        info.Read(data, 1, 0);
        if (std::strcmp(data, "bc")) return 20;
    }
    return 0;
}

int main()
{
    ipcMessageQueue queue;
    for (int mode : {IPC_QUEUE_MODE_SYNC, IPC_QUEUE_MODE_ASYNC, IPC_QUEUE_MODE_BLOCKING}) {
        queue.Init(8, mode);
        queue.Send(&delivered);
        queue.Shutdown();
    }
    if (callbacks != 3) return 1;
    LogToFile("Drive.LOG");
    Displayf("Test %d", callbacks);
    CloseLogFile();
    for (bool mapping : {false, true}) {
        EnableBinaryFileMapping = mapping;
        FileStream stream(nullptr, 5, nullptr);
        if (stream.Open("drive.log", true) != 1 || stream.RawSize() != 8) return 2;
        char buffer[9] {};
        if (stream.Read(buffer, 8) != 8 || std::strcmp(buffer, "Test 3\r\n")) return 3;
        if (stream.Seek(1) != 1 || stream.GetCh() != 'e') return 4;
        if (!mm1::readPage(static_cast<int>(stream.GetPagerHandle()), buffer, 5, 3, 0, 3) ||
            std::memcmp(buffer, "3\r\n", 3)) return 5;
        if (stream.GetCh() != 's') return 6;
        if (mapping && (!stream.GetMapping() || std::memcmp(stream.GetMapping(), "Test 3\r\n", 8))) return 7;
        if (!mapping && stream.GetMapping()) return 8;
    }
    {
        FileStream output(nullptr, 4, nullptr);
        if (output.Create("Save.Dat") != 1 || output.Write("drive", 5) != 5) return 9;
    }
    FileStream input(nullptr, 0, nullptr);
    if (input.Open("missing.file", true) != -1 || input.Open("save.dat", true) != 1) return 10;
    char content[6] {};
    if (input.RawRead(content, 5) != 5 || std::strcmp(content, "drive")) return 11;
    if (int error = testArchive()) return error;
    if (int error = testInfo()) return error;
    if (int error = testPositions()) return error;
    return testDisplay();
}
