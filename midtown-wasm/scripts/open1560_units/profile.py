"""Stage Open1560 player profile controls, graphics, views, and file codecs.

The original audio accessors stay external. The config codec preserves their
opaque stored fields in their original position in the version 18 record.
"""

from hashlib import sha256
import re


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 profile source")
    # The binary record orders PhysicsRealism ahead of the control flags,
    # unlike the in-memory layout. Verify both reader and writer.
    fields = {
        0x1A0: "InputType", 0x1A4: "Transmission", 0x1A8: "AutoReverseEnabled",
        0x1AC: "UsePOVHat", 0x1B0: "UseForceFeedback", 0x1B4: "ForceFeedbackScale",
        0x1B8: "RoadForceScale", 0x1BC: "PhysicsRealism", 0x1C0: "MouseSensitivity",
        0x1C4: "JoyDeadZone", 0x1C8: "DiscreteSteeringDelta", 0x1CC: "DiscreteSteeringLimit",
        0x1D0: "UserSteeringSensitivity",
    }
    orders = []
    for method in ("LoadBinary", "SaveBinary"):
        symbol = f"?{method}@mmPlayerConfig@@QAEHPAD@Z"
        body = assembly.split(symbol + " PROC PUBLIC\n", 1)[1].split(symbol + " ENDP", 1)[0]
        order = [int(n, 16) for n in re.findall(r"lea \w+, \[ebx\+(1[ABCD][0-9A-F])h\]", body)]
        if len(order) != 14 or set(order[:-1]) != set(fields) or order[-1] != 0x1D8:
            raise ValueError("Unsupported control profile layout")
        orders.append(order[:-1])
    if orders[0] != orders[1] or "?ParticleMultiplier@@3MA dd 03F800000r" not in assembly:
        raise ValueError("Inconsistent profile metadata")
    calls = " &&\n           ".join(f"io(ctrl.{fields[offset]})" for offset in orders[0])
    return PRELUDE + CONFIG + FILES.replace("@CONTROL_FIELDS@", calls) + DIRECTORY + _metadata(assembly)


PRELUDE = r"""// Generated from the pinned GPL-3.0 Open1560 sources.
#include <cfloat>
#include "agiworld/quality.h"
#include "memory/allocator.h"
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "mmbangers/active.h"
#include "mmcityinfo/playercfg.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/playerdir.h"
#include "mmcityinfo/state.h"
#include "mminput/input.h"
#include "stream/stream.h"
#include "profile_write.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <new>

static_assert(sizeof(mmStatePack) == 0x2F8 && sizeof(agiWorldRenderQuality) == 0x28);
static_assert(sizeof(mmAudioCFG) == 0xDC && offsetof(mmAudioCFG, DeviceName) == 20);
static_assert(sizeof(mmGfxCFG) == 0x34 && sizeof(mmViewCFG) == 10);
static_assert(sizeof(mmCtrlCFG) == 0x6C80 && sizeof(mmIODev) == 0xA8);
static_assert(sizeof(mmPlayerConfig) == 0x6E30 && sizeof(mmPlayerDirectory) == 0xE4);
static_assert(offsetof(mmPlayerConfig, MyVersion) == 0x88 && offsetof(mmPlayerConfig, Graphics) == 0x8C);
static_assert(offsetof(mmPlayerConfig, Audio) == 0xC0 && offsetof(mmPlayerConfig, Controls) == 0x1A0);
static_assert(offsetof(mmCtrlCFG, IODev) == 0x38 && offsetof(mmPlayerConfig, ViewSettings) == 0x6E20);
static_assert(offsetof(mmStatePack, CameraIndex) == 0x2E0 && offsetof(mmStatePack, DisablePeds) == 0x2EC);
static_assert(IODEV_NUM_CONFIGS * IOID_COUNT == 165 && sizeof(mmCtrlCFG::IODev) == 165 * sizeof(mmIODev));

f32 ParticleMultiplier = 1.0f;

namespace {
constexpr i32 configVersion = 18;

bool profilePath(char (&path)[256], const char* dir, const char* name, const char* ext)
{
    if (!name)
        return false;
    const int bytes = *dir ? std::snprintf(path, sizeof(path), "%s\\%s.%s", dir, name, ext)
                           : std::snprintf(path, sizeof(path), "%s.%s", name, ext);
    return bytes >= 0 && usize(bytes) < sizeof(path);
}
} // namespace
"""

CONFIG = r"""
char* mmPlayerData::GetFileName()
{
    return FileName;
}

i32 mmPlayerData::GetCheckpointProgress(i32 event)
{
    return (static_cast<u32>(Progress) >> (static_cast<u32>(event) & 31u)) & 1u;
}

mmPlayerConfig::mmPlayerConfig() : MyVersion(configVersion), Audio{}, Controls{}, ViewSettings{}
{
    GetAudio();
    GetGraphics();
    GetControls();
    GetViewSettings();
}

void mmGfxCFG::Get()
{
    Tex = agiRQ.TextureQuality;
    Obj = agiRQ.TerrainQuality;
    Shadows = agiRQ.Shadow;
    EnvMap = agiRQ.EnvMap;
    SphrMap = agiRQ.SphMap;
    FarClip = agiRQ.FarClip;
    LightQuality = static_cast<f32>(agiRQ.LightQuality);
    Sky = agiRQ.TexturedSky;
    Interlaced = MMSTATE.Interlaced;
    Particles = ParticleMultiplier;
    DisablePeds = MMSTATE.DisablePeds;
    SpeedLoading = MMSTATE.EnablePaging;
    TexFilter = agiRQ.TexFilter;
}

void mmGfxCFG::Set()
{
    agiRQ.TextureQuality = Tex;
    agiRQ.TerrainQuality = Obj;
    agiRQ.Shadow = Shadows;
    agiRQ.EnvMap = EnvMap;
    agiRQ.SphMap = SphrMap;
    agiRQ.FarClip = FarClip;
    agiRQ.LightQuality = static_cast<i32>(LightQuality);
    agiRQ.TexturedSky = Sky;
    MMSTATE.Interlaced = Interlaced;
    ParticleMultiplier = Particles;
    MMSTATE.DisablePeds = DisablePeds;
    MMSTATE.EnablePaging = SpeedLoading;
    agiRQ.TexFilter = TexFilter;
}

void mmPlayerConfig::GetGraphics() { Graphics.Get(); }
void mmPlayerConfig::SetGraphics() { Graphics.Set(); }

void mmPlayerConfig::GetControls()
{
    const auto& input = *GameInputPtr;
    Controls.InputType = static_cast<i32>(MMSTATE.InputType);
    Controls.PhysicsRealism = MMSTATE.PhysicsRealism;
    Controls.Transmission = MMSTATE.AutoTransmission;
    Controls.AutoReverseEnabled = input.AutoReverse;
    Controls.UsePOVHat = input.HasCoolie;
    Controls.UseForceFeedback = MMSTATE.EnableFF;
    Controls.ForceFeedbackScale = input.ForceFeedbackScale;
    Controls.RoadForceScale = input.RoadForceScale;
    Controls.MouseSensitivity = input.MouseSensitivity;
    Controls.DiscreteSteeringLimit = input.DiscreteSteeringLimit;
    Controls.JoyDeadZone = input.JoyDeadZone;
    Controls.UserSteeringSensitivity = input.UserSteeringSensitivity;
    std::copy_n(IODev, ARTS_SIZE(Controls.IODev), Controls.IODev);
}

void mmPlayerConfig::SetControls()
{
    auto& input = *GameInputPtr;
    MMSTATE.InputType = Controls.InputType > 0 && !input.DeviceConnected()
        ? mmInputType::Keyboard : static_cast<mmInputType>(Controls.InputType);
    MMSTATE.AutoTransmission = Controls.Transmission;
    MMSTATE.PhysicsRealism = Controls.PhysicsRealism;
    input.AutoReverse = Controls.AutoReverseEnabled;
    input.HasCoolie = Controls.UsePOVHat;
    MMSTATE.EnableFF = Controls.UseForceFeedback;
    input.ForceFeedbackScale = Controls.ForceFeedbackScale;
    input.RoadForceScale = Controls.RoadForceScale;
    input.MouseSensitivity = Controls.MouseSensitivity;
    input.DiscreteSteeringLimit = Controls.DiscreteSteeringLimit;
    input.JoyDeadZone = Controls.JoyDeadZone;
    input.UserSteeringSensitivity = Controls.UserSteeringSensitivity;
    std::copy_n(Controls.IODev, ARTS_SIZE(Controls.IODev), IODev);
    input.Init(static_cast<i32>(MMSTATE.InputType));
}

void mmPlayerConfig::DefaultControls()
{
    Controls.InputType = 0;
    Controls.UsePOVHat = Controls.UseForceFeedback = 0;
    Controls.Transmission = Controls.AutoReverseEnabled = 1;
    Controls.ForceFeedbackScale = Controls.RoadForceScale = 1.0f;
    Controls.MouseSensitivity = 1.0f;
    Controls.JoyDeadZone = 0.1f;
    Controls.DiscreteSteeringLimit = GameInputPtr->DiscreteSteeringLimit;
    Controls.UserSteeringSensitivity = 1.0f;
}

void mmPlayerConfig::Reset()
{
    Controls.PhysicsRealism = 0.75f;
    DefaultViewSettings();
}

void mmPlayerConfig::GetViewSettings()
{
    // v1560 also copies the reserved tenth byte following MapRes.
    std::memcpy(&ViewSettings, reinterpret_cast<const u8*>(&MMSTATE) + 0x2E0, sizeof(ViewSettings));
}

void mmPlayerConfig::SetViewSettings()
{
    MMSTATE.CameraIndex = ViewSettings.CameraIndex;
    MMSTATE.HudmapMode = ViewSettings.HudmapMode;
    MMSTATE.WideFov = ViewSettings.WideView != 0;
    MMSTATE.DashView = ViewSettings.DashView != 0;
    MMSTATE.EnableMirror = ViewSettings.EnableMirror != 0;
    MMSTATE.ExternalView = ViewSettings.ExternalView != 0;
    MMSTATE.XcamView = ViewSettings.XcamView != 0;
    MMSTATE.ShowPositions = ViewSettings.IconsState != 0;
    MMSTATE.MapRes = ViewSettings.MapRes;
    std::memcpy(reinterpret_cast<u8*>(&MMSTATE) + 0x2E9, &ViewSettings.byte9, 1);
}
"""

FILES = r"""
namespace {
template<class Transfer>
bool controlFields(mmCtrlCFG& ctrl, Transfer io)
{
    return @CONTROL_FIELDS@;
}
} // namespace

i32 mmIODev::ReadBinary(Stream* file)
{
    i32 fields[3];
    if (!file || file->Read(fields, sizeof(fields)) != sizeof(fields))
        return 0;
    IoType = fields[0];
    Device = fields[1];
    Component = fields[2];
    return 1;
}

i32 mmIODev::WriteBinary(Stream* file)
{
    const i32 fields[] = {IoType, Device, Component};
    return file && file->Write(fields, sizeof(fields)) == sizeof(fields);
}

i32 mmPlayerConfig::Load(char* name)
{
    ALLOCATOR.SanityCheck();
    i32 loaded = LoadBinary(name);
    ALLOCATOR.SanityCheck();
    if (!loaded)
    {
        char path[256];
        loaded = profilePath(path, FilePath, name, "cfg") && mmInfoBase::Load(path);
    }
    if (loaded && MyVersion != configVersion)
    {
        GetControls();
        GetAudio();
        GetGraphics();
        GetViewSettings();
        MyVersion = configVersion;
    }
    GameInputPtr->FlagIODevChanged();
    return loaded;
}

b32 mmPlayerConfig::Save(char* name, b32 binary)
{
    if (binary)
        return SaveBinary(name);
    char path[256];
    return profilePath(path, FilePath, name, "cfg") && mmInfoBase::Save(path);
}

i32 mmPlayerConfig::LoadBinary(char* name)
{
    char path[256];
    if (!profilePath(path, FilePath, name, "cfg"))
        return 0;
    Ptr<Stream> file {arts_fopen(path, "r")};
    if (!file)
        return 0;
    const auto read = [&](auto& field) { return file->Read(&field, sizeof(field)) == sizeof(field); };
    i32 type, version;
    if (!read(type) || type != Type || !read(version))
        return 0;
    // Load resets incompatible versions to the current engine settings.
    if (version != configVersion)
    {
        MyVersion = version;
        return 1;
    }

    // Commit only after a complete record. The control array contains live
    // polymorphic objects, so transfer only the three persisted fields per device.
    mmAudioCFG audio {};
    mmGfxCFG gfx;
    mmViewCFG view;
    i32 length;
    constexpr isize prefix = offsetof(mmAudioCFG, DeviceName);
    if (file->Read(&audio, prefix) != prefix || !read(length) ||
        length < 0 || usize(length) > sizeof(audio.DeviceName))
        return 0;
    if (length && (file->Read(audio.DeviceName, length) != length || audio.DeviceName[length - 1]))
        return 0;
    Ptr<mmCtrlCFG> controls = arnew mmCtrlCFG(Controls);
    if (!read(gfx) || !controlFields(*controls, read))
        return 0;
    for (auto& device : controls->IODev)
        if (!device.ReadBinary(file.get()))
            return 0;
    if (!read(view))
        return 0;
    MyVersion = version;
    Audio = audio;
    Graphics = gfx;
    Controls = *controls;
    ViewSettings = view;
    return 1;
}

i32 mmPlayerConfig::SaveBinary(char* name)
{
    char path[256];
    const char* end = static_cast<const char*>(std::memchr(Audio.DeviceName, 0, sizeof(Audio.DeviceName)));
    if (!end || !profilePath(path, FilePath, name, "cfg"))
        return 0;
    mm1::ProfileOutput file {path};
    if (!file)
        return 0;
    const auto write = [&](const auto& value) { return file->Write(&value, sizeof(value)) == sizeof(value); };
    const i32 length = static_cast<i32>(end - Audio.DeviceName) + 1;
    constexpr isize prefix = offsetof(mmAudioCFG, DeviceName);
    if (!write(Type) || !write(MyVersion) || file->Write(&Audio, prefix) != prefix ||
        !write(length) || file->Write(Audio.DeviceName, length) != length ||
        !write(Graphics) || !controlFields(Controls, write))
        return 0;
    for (auto& device : Controls.IODev)
        if (!device.WriteBinary(file.get()))
            return 0;
    if (!write(ViewSettings))
        return 0;
    // The save buffer holds the whole v18 record.
    constexpr isize fixed = 8 + prefix + 4 + sizeof(mmGfxCFG) + 13 * 4 + 165 * 12 + sizeof(mmViewCFG);
    static_assert(fixed + sizeof(Audio.DeviceName) < 4096);
    return file.commit(fixed + length);
}
"""

DIRECTORY = r"""
namespace {
// PlayerCreate compares the count with 0x12. A v4 directory stores exactly
// 40 bytes per name and filename, then an 80-byte last-player field.
constexpr i32 playerLimit = 18;
constexpr i32 directoryType = 4;
struct PlayerIndex
{
    i32 count {};
    char** names {};
    char** files {};
};
static_assert(sizeof(PlayerIndex) == 12 && offsetof(PlayerIndex, names) == 4);

PlayerIndex indexOf(const u8* storage)
{
    PlayerIndex result;
    std::memcpy(&result, storage, sizeof(result));
    return result;
}

char* lastPlayer(u8* storage)
{
    return reinterpret_cast<char*>(storage + sizeof(PlayerIndex));
}

bool validEntry(const char* text)
{
    return text && std::strlen(text) < 40;
}

// The original destructor frees the table at 0x8c. Keep both pointer arrays
// and their fixed-width strings in that allocation, including on replacement.
class NewDirectoryIndex
{
    PlayerIndex next_;

public:
    explicit NewDirectoryIndex(i32 count)
    {
        ArAssert(count >= 0 && count <= playerLimit, "Invalid directory count");
        if (!count)
            return;
        const usize bytes = count * (2 * sizeof(char*) + 80);
        auto* rows = static_cast<char**>(::operator new(bytes));
        std::memset(rows, 0, bytes);
        next_ = {count, rows, rows + count};
        char* entry = reinterpret_cast<char*>(rows + 2 * count);
        for (i32 i = 0; i < count; ++i, entry += 80)
        {
            next_.names[i] = entry;
            next_.files[i] = entry + 40;
        }
    }

    NewDirectoryIndex(const NewDirectoryIndex&) = delete;
    NewDirectoryIndex& operator=(const NewDirectoryIndex&) = delete;
    ~NewDirectoryIndex() { ::operator delete(next_.names); }

    PlayerIndex& rows() { return next_; }

    void commit(u8* storage)
    {
        const auto old = indexOf(storage);
        std::memcpy(storage, &next_, sizeof(next_));
        next_.names = old.names;
    }
};
} // namespace

mmPlayerDirectory::mmPlayerDirectory() : gap88{}
{
    Type = directoryType;
}

void mmPlayerDirectory::NewDirectory(i32 count)
{
    NewDirectoryIndex(count).commit(gap88);
}

i32 mmPlayerDirectory::GetNumPlayers()
{
    return indexOf(gap88).count;
}

void mmPlayerDirectory::SetPlayer(i32 index, char* name, char* file)
{
    const auto table = indexOf(gap88);
    if (index < 0 || index >= table.count || !validEntry(name) || !validEntry(file))
        return;
    std::memmove(table.names[index], name, std::strlen(name) + 1);
    std::memmove(table.files[index], file, std::strlen(file) + 1);
}

char* mmPlayerDirectory::GetPlayer(i32 index)
{
    const auto table = indexOf(gap88);
    return index >= 0 && index < table.count ? table.names[index] : nullptr;
}

i32 mmPlayerDirectory::FindPlayer(char* name)
{
    const auto table = indexOf(gap88);
    if (name)
        for (i32 i = 0; i < table.count; ++i)
            if (!std::strcmp(table.names[i], name))
                return i;
    return -1;
}

char* mmPlayerDirectory::GetFileName(char* name)
{
    return GetFileName(FindPlayer(name));
}

char* mmPlayerDirectory::GetFileName(i32 index)
{
    const auto table = indexOf(gap88);
    return index >= 0 && index < table.count ? table.files[index] : nullptr;
}

void mmPlayerDirectory::SetLastPlayer(char* name)
{
    if (name && *name && std::strlen(name) < 80)
        std::memmove(lastPlayer(gap88), name, std::strlen(name) + 1);
}

char* mmPlayerDirectory::GetLastPlayer()
{
    char* name = lastPlayer(gap88);
    return FindPlayer(name) != -1 ? name : GetPlayer(GetNumPlayers() - 1);
}

char* mmPlayerDirectory::MakeFileName()
{
    const auto table = indexOf(gap88);
    char file[40];
    for (i32 number = 0; number <= table.count; ++number)
    {
        std::snprintf(file, sizeof(file), "player%d", number);
        i32 i = 0;
        while (i < table.count && std::strcmp(file, table.files[i]))
            ++i;
        if (i == table.count)
            return arts_strdup(file);
    }
    return nullptr;
}

i32 mmPlayerDirectory::AddPlayer(char* name)
{
    const auto old = indexOf(gap88);
    if (!validEntry(name) || old.count >= playerLimit || FindPlayer(name) >= 0)
        return 0;
    NewDirectoryIndex next(old.count + 1);
    for (i32 i = 0; i < old.count; ++i)
        std::memcpy(next.rows().names[i], old.names[i], 80);
    char* file = MakeFileName();
    if (!file)
        return 0;
    std::memcpy(next.rows().names[old.count], name, std::strlen(name) + 1);
    std::memcpy(next.rows().files[old.count], file, std::strlen(file) + 1);
    arts_free(file);
    next.commit(gap88);
    return 1;
}

i32 mmPlayerDirectory::RemovePlayer(char* name)
{
    const i32 index = FindPlayer(name);
    if (index < 0)
        return 0;
    const auto old = indexOf(gap88);
    NewDirectoryIndex next(old.count - 1);
    for (i32 i = 0, target = 0; i < old.count; ++i)
        if (i != index)
            std::memcpy(next.rows().names[target++], old.names[i], 80);
    next.commit(gap88);
    return 1;
}

i32 mmPlayerDirectory::Load(char* name)
{
    return LoadBinary(name) && Type == directoryType;
}

i32 mmPlayerDirectory::Save(char* name, i32 binary)
{
    if (binary)
        return SaveBinary(name);
    char path[256];
    return profilePath(path, FilePath, name, "dir") && mmInfoBase::Save(path);
}

i32 mmPlayerDirectory::LoadBinary(char* name)
{
    char path[256];
    if (!profilePath(path, FilePath, name, "dir"))
        return 0;
    Ptr<Stream> file {arts_fopen(path, "r")};
    i32 type, count;
    if (!file || file->Read(&type, 4) != 4 || type != directoryType ||
        file->Read(&count, 4) != 4 || count <= 0 || count > playerLimit)
        return 0;
    NewDirectoryIndex next(count);
    for (i32 i = 0; i < count; ++i)
    {
        char* row = next.rows().names[i];
        if (file->Read(row, 80) != 80 || !std::memchr(row, 0, 40) || !std::memchr(row + 40, 0, 40))
            return 0;
    }
    char last[80];
    if (file->Read(last, sizeof(last)) != sizeof(last) || !std::memchr(last, 0, sizeof(last)))
        return 0;
    next.commit(gap88);
    std::memcpy(lastPlayer(gap88), last, sizeof(last));
    return 1;
}

i32 mmPlayerDirectory::SaveBinary(char* name)
{
    char path[256];
    if (!profilePath(path, FilePath, name, "dir"))
        return 0;
    mm1::ProfileOutput file {path};
    if (!file)
        return 0;
    Type = directoryType;
    const auto table = indexOf(gap88);
    if (file->Write(&Type, 4) != 4 || file->Write(&table.count, 4) != 4)
        return 0;
    for (i32 i = 0; i < table.count; ++i)
        if (file->Write(table.names[i], 80) != 80)
            return 0;
    return file->Write(lastPlayer(gap88), 80) == 80 && file.commit(88 + 80 * table.count);
}
"""


def _metadata(assembly):
    """Follow the exact labels, field order and primitive type selection in the two factories."""
    labels = dict(re.findall(r"^(asc_643\w+) db '([\w.]+)',0$", assembly, re.M))
    result = [META]
    for name, count in (("mmPlayerConfig", 34), ("mmPlayerDirectory", 3)):
        symbol = f"?DeclareFields@{name}@@SAXXZ"
        src = assembly.split(symbol + " PROC PUBLIC\n", 1)[1].split(symbol + " ENDP", 1)[0]
        fields = re.findall(r"(?:push offset \?(\w+)Inst@@[^\n]*\n    )?push ([\dA-F]+)h\n"
                            r"    push offset (asc_643\w+)\n    call \?DeclareNamedTypedField", src)
        if len(fields) != count:
            raise ValueError(f"Unexpected {name} text fields")
        special = {"Controls.IODev": "&profileDevices", "PlayerNames": "&profileNames",
                   "LastPlayer": "&profileLast", "Audio.DeviceName": "&profileDeviceName"}
        primitive = {"Float": "floatType", "SignedInt": "intType", "SignedChar": "&profileByte"}
        declarations = []
        for kind, offset, label in fields:
            field = labels[label]
            field_type = special[field] if field in special else primitive[kind]
            declarations.append(f'    MetaClass::DeclareNamedTypedField("{field}", 0x{offset}, {field_type});')
        result.append(f"""
void {name}::DeclareFields()
{{
    GetMetaClass<mmInfoBase>()->DeclareFields();
    auto* intType = const_cast<MetaType*>(CreateMetaType<i32>());
""")
        if name == "mmPlayerConfig":
            result.append("    auto* floatType = const_cast<MetaType*>(CreateMetaType<f32>());\n")
        result.append("\n".join(declarations))
        result.append(f"""
}}

MetaClass {name}MetaClass {{"{name}", sizeof({name}), MetaNew<{name}>, MetaDelete<{name}>,
    {name}::DeclareFields, GetMetaClass<mmInfoBase>()}};

template <> MetaClass* GetMetaClass<{name}>() {{ return &{name}MetaClass; }}
MetaClass* {name}::GetClass() {{ return &{name}MetaClass; }}
""")
    return "".join(result)


META = r"""
// Profile reflection for the original non-binary mmInfoBase paths. The byte
// fields, inline text, reference list and fixed device array are not scalar
// MetaTypeFactory specializations in the supplied standalone source.
namespace {
template<class Element, isize Count = 1>
struct ProfileField : MetaType
{
    static isize elements(isize count)
    {
        return Count == 1 ? count : Count * (count ? count : 1);
    }

    usize SizeOf() override { return Count * sizeof(Element); }
    void* New(isize count) override { return MetaNew<Element>(elements(count)); }
    void Delete(void* ptr, isize count) override { MetaDelete<Element>(ptr, elements(count)); }
};

struct ProfileByte final : ProfileField<i8>
{
    void Save(MiniParser* p, void* ptr) override { p->Printf("%d ", int(*static_cast<i8*>(ptr))); }
    void Load(MiniParser* p, void* ptr) override { *static_cast<i8*>(ptr) = static_cast<i8>(p->IntVal()); }
} profileByte;

// In the supplied playercfg.h the device name is a 200-byte inline buffer,
// not a char* slot. Keep the token format without treating its bytes as a pointer.
template<isize Size>
struct ProfileText final : ProfileField<char, Size>
{
    void Save(MiniParser* p, void* ptr) override
    {
        p->PrintString(static_cast<const char*>(ptr), Size);
    }
    void Load(MiniParser* p, void* ptr) override
    {
        const auto token = p->NextToken();
        const char* text = token == MiniParser::LabelRefToken ? "" : p->GetBuffer();
        if (std::strlen(text) >= Size)
            p->Errorf("Profile text is too long");
        else
            std::memcpy(ptr, text, std::strlen(text) + 1);
    }
};

ProfileText<200> profileDeviceName;
ProfileText<80> profileLast;

struct ProfileDevices final : ProfileField<mmIODev, 165>
{
    void Save(MiniParser* p, void* ptr) override
    {
        p->Printf("[\n");
        p->Indent(1);
        for (i32 i = 0; i < 165; ++i)
        {
            GetMetaClass<mmIODev>()->Save(p, static_cast<mmIODev*>(ptr) + i);
            p->PutCh('\n');
        }
        p->Indent(-1);
        p->Printf("]");
    }
    void Load(MiniParser* p, void* ptr) override
    {
        p->Match('[');
        for (i32 i = 0; i < 165; ++i)
            GetMetaClass<mmIODev>()->Load(p, static_cast<mmIODev*>(ptr) + i);
        p->Match(']');
    }
} profileDevices;

struct ProfileNames final : ProfileField<char**>
{
    void Save(MiniParser* p, void* ptr) override
    {
        const auto table = indexOf(static_cast<u8*>(ptr) - offsetof(PlayerIndex, names));
        if (!table.names)
        {
            p->Printf("$0");
            return;
        }
        p->Printf("[\n");
        p->Indent(1);
        for (i32 i = 0; i < table.count; ++i)
        {
            p->PrintString(table.names[i], 40);
            p->PutCh('\n');
        }
        p->Indent(-1);
        p->Printf("]");
    }
    void Load(MiniParser* p, void* ptr) override
    {
        auto* storage = static_cast<u8*>(ptr) - offsetof(PlayerIndex, names);
        const i32 count = indexOf(storage).count;
        const auto token = p->NextToken();
        if (token == MiniParser::LabelRefToken || count < 0 || count > playerLimit)
        {
            NewDirectoryIndex(0).commit(storage);
            if (count)
                p->Errorf("Invalid profile list");
            return;
        }
        p->PutBack(token);
        p->Match('[');
        NewDirectoryIndex next(count);
        for (i32 i = 0; i < count; ++i)
        {
            p->Match(MiniParser::StringToken);
            const char* name = p->GetBuffer();
            if (validEntry(name))
                std::memcpy(next.rows().names[i], name, std::strlen(name) + 1);
            else
                p->Errorf("Profile name is too long");
        }
        p->Match(']');
        next.commit(storage);
    }
} profileNames;
} // namespace
"""
