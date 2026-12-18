"""Open1560 launcher sound options and the two menus' volume callbacks."""

from hashlib import sha256
import re


def _audio_layout(source):
    marker = "u8 gap6EC8[0x38];"
    if source.count(marker) != 1:
        raise ValueError("Unsupported Open1560 AudioOptions layout")
    return source.replace(marker, """string stereo_labels_;
    i32 device_ {};
    i32 device_count_ {};
    string device_labels_;
    UITextDropdown* device_dropdown_ {};
    i32 field_6EE4 {};
    i32 quality_ {};
    i32 effects_ {};
    i32 music_ {};
    i32 stereo_ {};
    i32 commentary_ {};
    Ptr<char*[]> device_names_;

private:
    void RefreshDevices();
    void Reopen(i16 effects, i16 music);""")


def _dispatch_types(source):
    # MixerCTL's declaration inherits Dispatchable. The controller only
    # calls SetDeviceNum. Keep its 32-bit interface without Win32 headers.
    marker = '#include "core/minwin.h"'
    if source.count(marker) != 1:
        raise ValueError("Unsupported Open1560 Dispatchable declaration")
    return source.replace(marker, """struct HWND__;
using HWND = HWND__*;
using UINT = u32;
using WPARAM = u32;
using LPARAM = i32;
using LRESULT = i32;""")


PORTS = {
    "eventq7/dispatchable.h": ("ecaf1045106784193c1617ad11eefdb089abb124e5065e85d6b8ddc50c880347", _dispatch_types),
    "mmui/audio.h": ("2119a6c51152efa3cbfc6dd4d04a18795ce6f7f0c97f46fd1e94e8366b04320e", _audio_layout),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 audio options assembly")
    text = HEADERS + LAYOUT + ACTIONS + COMMIT
    for menu in ("AudioOptions", "PUAudioOptions"):
        text += SLIDERS.replace("$menu", menu)
    labels = dict(re.findall(r"^((?:sym|asc)_[0-9A-F]+) db '([A-Za-z0-9 _:|%]+)',0$", assembly, re.M))
    return re.sub(r"\$((?:sym|asc)_[0-9A-F]+)", lambda match: labels[match[1]], text)


HEADERS = r"""
#include "localize/localize.h"
#include "memory/allocator.h"
#include "mmaudio/manager.h"
#include "mmaudio/mixer.h"
#include "mmcityinfo/state.h"
#include "mmui/audio.h"
#include "mmui/pu_audio.h"
#include "mmwidget/manager.h"
#include "mmwidget/textdrop.h"
#include <cstring>
"""


LAYOUT = r"""
void AudioOptions::RefreshDevices()
{
    // The manager returns a new pointer array. Each description remains borrowed.
    device_names_.reset(AudMgr()->GetDeviceNames());
    device_count_ = AudMgr()->GetNumDevices();
    if (device_ < 0 || device_ >= device_count_) device_ = 0;
    device_labels_.Init(1000);
    device_labels_ = "";
    for (i32 i = 0; device_names_ && i < device_count_; ++i)
    {
        if (i)
            device_labels_ += "$asc_640600";
        if (device_names_[i])
            device_labels_ += device_names_[i];
    }
    if (device_dropdown_)
        device_dropdown_->AssignString(device_labels_);
}

AudioOptions::AudioOptions(i32 id) : OptionsBase(id)
{
    ResetStereo();
    ResetSoundFX();
    ResetCDMusic();
    ResetCommentary();
    RefreshDevices();
    quality_ = 2;
    field_6EE4 = 1;
    AssignName(LOC_TEXT("$sym_6405E4"));
    constexpr char navigation[] = "$asc_6405F4";
    static_assert(sizeof(navigation) <= 20);
    std::memcpy(field_44, navigation, sizeof(navigation));

    const i32 saved = FindDevice(MMSTATE.AudDeviceName);
    if (saved != -1)
    {
        device_ = saved;
        if (auto* mixer = AudMgr()->GetMixerPtr())
            mixer->SetDeviceNum(device_);
    }
    else if (device_names_ && device_count_ > 0)
    {
        if (const auto* active = AudMgr()->GetActiveDeviceName())
            for (i32 i = 0; i < device_count_; ++i)
                if (device_names_[i] && std::strcmp(active, device_names_[i]) == 0)
                    device_ = i;
    }
    Displayf("$asc_640604", device_labels_.get());
    device_dropdown_ = AddTextDropdown(-1, LOC_TEXT("$asc_640618"), &device_, .1f, .1f, .5f, .5f,
                                       device_labels_, 10, 0, 20, nullptr, nullptr);
    SetFocusWidget(-1);

    stereo_labels_.Init(1000);
    stereo_labels_ = LOC_STR(MM_IDS_302);
    stereo_labels_ += "$asc_640620";
    stereo_labels_ += LOC_STR(MM_IDS_303);
    const auto buffers = AudMgr()->GetNum3DHalBufs();
    if (buffers >= 8)
    {
        stereo_labels_ += "$asc_640624";
        stereo_labels_ += buffers < 16 ? LOC_STR(MM_IDS_304) : LOC_STR(MM_IDS_305);
    }
    Displayf("$asc_64062C", stereo_labels_.get());
    AddTextDropdown(-1, LOC_STRING(MM_IDS_306), &stereo_, .1f, .1f, .5f, .5f,
                    stereo_labels_, 15, 0, 24, nullptr, nullptr);
    AddTextDropdown(-1, LOC_TEXT("$asc_640644"), &quality_, .1f, .1f, .5f, .5f,
                    MenuMgr()->string74, 15, 0, 24, [this] { SetQuality(); }, nullptr);

    AddBMButton(-1, "$asc_640654"_xconst, UI_LEFT_MARGIN2, .2f, 6, nullptr, &effects_, -1, 0);
    AddBMButton(-1, "$asc_640660"_xconst, UI_LEFT_MARGIN2, .3f, 6, nullptr, &music_, -1, 0);
    AddBMButton(-1, "$asc_64066C"_xconst, UI_LEFT_MARGIN2, .4f, 6, nullptr, &commentary_, -1, 0);
    AddSlider(-1, LOC_TEXT("$asc_640678"), &MMSTATE.WaveVolume, UI_LEFT_MARGIN, .5f,
              WIDGET_WIDTH, .05f, 0, 1, 16, 0, 24, 0, [this] { SetWaveVolume(); });
    AddSlider(-1, LOC_TEXT("$asc_640684"), &MMSTATE.CDVolume, UI_LEFT_MARGIN, .6f,
              WIDGET_WIDTH, .05f, 0, 1, 16, 0, 24, 0, [this] { SetCDVolume(); });
    AddSlider(-1, LOC_TEXT("$asc_640690"), &MMSTATE.AudBalance, UI_LEFT_MARGIN, .7f,
              WIDGET_WIDTH, .05f, -1, 1, 16, 0, 24, 1, [this] { SetBalance(); });
    SetBstate(0);
}

AudioOptions::~AudioOptions() = default;

i32 AudioOptions::FindDevice(char* name)
{
    if (name && device_names_)
        for (i32 i = 0; i < device_count_; ++i)
            if (device_names_[i] && std::strcmp(device_names_[i], name) == 0)
                return i;
    return -1;
}

char* AudioOptions::GetCurrentDeviceName()
{
    return device_names_ && device_ >= 0 && device_ < device_count_ ? device_names_[device_] : nullptr;
}
"""


SLIDERS = r"""
void $menu::SetWaveVolume()
{
    AudMgr()->AssignWaveVolume(MMSTATE.WaveVolume);
}

void $menu::SetCDVolume()
{
    AudMgr()->AssignCDVolume(MMSTATE.CDVolume);
}

void $menu::SetBalance()
{
    AudMgr()->AssignWaveBalance(MMSTATE.AudBalance);
    AudMgr()->AssignCDBalance(MMSTATE.AudBalance);
}
"""


ACTIONS = r"""
namespace {
i32 defaultAudioQuality()
{
    // Both supplied procedures compare raw dwTotalPhys bytes to 30h / 40h.
    // The portable engine exposes its allocated heap in bytes.
    const auto bytes = ALLOCATOR.GetHeapSize();
    return bytes >= 0x40 ? 2 : bytes >= 0x30 ? 1 : 0;
}

void setAudioFlag(u32 mask, bool enabled)
{
    if (enabled)
        MMSTATE.AudFlags |= mask;
    else
        MMSTATE.AudFlags &= ~mask;
}

void rememberDevice(const char* name)
{
    if (!name) return;
    auto& output = MMSTATE.AudDeviceName;
    size_t n = 0;
    while (n + 1 < sizeof(output) && name[n])
    {
        output[n] = name[n];
        ++n;
    }
    output[n] = '\0';
}
} // namespace

void mmPlayerConfig::DefaultAudio()
{
    Audio.WavVol = 1.f;
    Audio.CDVol = .737f;
    Audio.Bal = 0.f;
    const i32 quality = defaultAudioQuality();
    const auto sample = AudManager::GetHiSampleSizeMask();
    const auto resolution = AudManager::GetHiResMask();
    const auto stereo = AudManager::GetStereoOnMask();
    const auto modes = quality == 2 ? (sample | resolution | stereo)
                     : quality == 1 ? ((~sample & resolution) | stereo)
                                    : (~sample & ~resolution & stereo);
    Audio.Flags = modes | AudManager::GetCDMusicOnMask() | AudManager::GetSoundFXOnMask() |
                  AudManager::GetCommentaryOnMask();
    Audio.Channels = 8u << quality;
    std::memset(Audio.DeviceName, 0, sizeof(Audio.DeviceName));
}

void AudioOptions::PreSetup()
{
    StoreCurrentSetup();
}

void AudioOptions::StoreCurrentSetup()
{
    Config.GetAudio();
}

void AudioOptions::DoneAction()
{
    SetAudioState();
}

void AudioOptions::ResetDefaultAction()
{
    Config.DefaultAudio();
    Config.SetAudio();
    music_ = effects_ = stereo_ = commentary_ = 1;
    quality_ = defaultAudioQuality();
}

void AudioOptions::CancelAction()
{
    Config.SetAudio();
    ResetStereo();
    ResetSoundFX();
    ResetCDMusic();
    ResetSoundQuality();
    ResetCommentary();
    const auto index = FindDevice(MMSTATE.AudDeviceName);
    if (index != -1)
        SetDevice(index);
    else
        rememberDevice(GetCurrentDeviceName());
}

void AudioOptions::ResetStereo()
{
    stereo_ = (MMSTATE.AudFlags & AudManager::GetStereoOnMask()) != 0;
}

void AudioOptions::ResetSoundFX()
{
    effects_ = (MMSTATE.AudFlags & AudManager::GetSoundFXOnMask()) != 0;
}

void AudioOptions::ResetCDMusic()
{
    music_ = (MMSTATE.AudFlags & AudManager::GetCDMusicOnMask()) != 0;
}

void AudioOptions::ResetCommentary()
{
    commentary_ = (MMSTATE.AudFlags & AudManager::GetCommentaryOnMask()) != 0;
}

void AudioOptions::ResetSoundQuality()
{
    // The first lookup is present in the original, but the second replaces
    // its return value. Channel count distinguishes the two high-res modes.
    AudManager::GetHiSampleSizeMask();
    const auto high = i16(MMSTATE.AudFlags & AudManager::GetHiResMask());
    quality_ = !high ? 0 : MMSTATE.AudNumChannels == 32 ? 2 : MMSTATE.AudNumChannels == 16 ? 1 : 0;
}

void AudioOptions::SetCDMusic()
{
    setAudioFlag(AudManager::GetCDMusicOnMask(), music_);
}

void AudioOptions::SetSoundFX()
{
    setAudioFlag(AudManager::GetSoundFXOnMask(), effects_);
}

void AudioOptions::SetCommentary()
{
    setAudioFlag(AudManager::GetCommentaryOnMask(), commentary_);
}

void AudioOptions::SetQuality()
{
    if (quality_ < 0 || quality_ > 2) return;
    const bool high = quality_ == 2 && AudMgr()->Supports16Bit();
    setAudioFlag(AudManager::GetHiSampleSizeMask(), high);
    MMSTATE.AudNumChannels = i16(8 << quality_);
    setAudioFlag(AudManager::GetHiResMask(), quality_ > 0);
}

void AudioOptions::SetStereoFX()
{
    if (stereo_ == 0 || stereo_ == 1)
    {
        setAudioFlag(AudManager::GetStereoOnMask(), stereo_);
        setAudioFlag(AudManager::GetDSound3DMask(), false);
    }
    else if (stereo_ == 2)
    {
        setAudioFlag(AudManager::GetDSound3DMask(), true);
        setAudioFlag(AudManager::GetStereoOnMask(), true);
    }
    AudMgr()->SteroOn = MMSTATE.AudFlags & AudManager::GetStereoOnMask();
}
"""


COMMIT = r"""
void AudioOptions::Reopen(i16 effects, i16 music)
{
    AudMgr()->Disable(1, 1);
    AudMgr()->Enable(MMSTATE.AudDeviceName, effects, music);
    RefreshDevices();
}

void AudioOptions::SetDevice(i32 index)
{
    if (index < 0 || index >= device_count_ || !device_names_ || !device_names_[index])
        return;
    if (index != device_)
    {
        const auto effects = i16(MMSTATE.AudFlags & AudManager::GetSoundFXOnMask());
        const auto music = i16(MMSTATE.AudFlags & AudManager::GetCDMusicOnMask());
        device_ = index;
        Reopen(effects, music);
    }
    if (auto* mixer = AudMgr()->GetMixerPtr())
        mixer->SetDeviceNum(device_);
}

void AudioOptions::SetAudioState()
{
    const auto oldEffects = i16(MMSTATE.AudFlags & AudManager::GetSoundFXOnMask());
    const auto oldMusic = i16(MMSTATE.AudFlags & AudManager::GetCDMusicOnMask());
    SetCDMusic();
    SetSoundFX();
    SetStereoFX();
    SetQuality();
    SetCommentary();

    const auto effects = i16(MMSTATE.AudFlags & AudManager::GetSoundFXOnMask());
    const auto music = i16(MMSTATE.AudFlags & AudManager::GetCDMusicOnMask());
    const char* selected = GetCurrentDeviceName();
    const bool changed = selected && std::strcmp(MMSTATE.AudDeviceName, selected) != 0;
    if (effects != oldEffects || music != oldMusic || changed)
    {
        if (changed)
            rememberDevice(selected);
        Reopen(effects, music);
        if (music && !oldMusic && MMSTATE.HasMidtownCD)
        {
            AudMgr()->AssignCDVolume(MMSTATE.CDVolume);
            if (MMSTATE.HasMidtownCD && !AudMgr()->CDIsPlaying())
                AudMgr()->PlayCDTrack(3, 1);
        }
    }
    AudMgr()->SetNumChannels(MMSTATE.AudNumChannels);
    if (auto* mixer = AudMgr()->GetMixerPtr())
        mixer->SetDeviceNum(device_);
    rememberDevice(GetCurrentDeviceName());
}
"""
