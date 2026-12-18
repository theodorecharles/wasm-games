"""Stage the supplied Open1560 menu, text, load-progress and save-name routines.

The complete controller constructor is in the launcher unit.
"""

import hashlib
import re


SOURCES = ("mmeffects/mmtext.cpp", "mmwidget/manager.cpp", "mmwidget/pointer.cpp", "mmwidget/widget.cpp")


def _replace(source, marker, replacement):
    if source.count(marker) != 1:
        raise ValueError(f"Unexpected Open1560 menu declaration {marker}")
    return source.replace(marker, replacement)


def _records(source):
    # The six arrays at offsets 88, 3E68, 7C48, BA28, F808 and 135E8
    # are each constructed and destroyed by the compiler's array helpers.
    source = _replace(source, 'class mmRecord;', '#include "racerecord.h"')
    return _replace(source, 'u8 gap88[0x17340];', 'mmRecord records_[6][60];')


def _menu_access(source):
    # Use the named fields of the portable menu. The standalone build's base
    # node size differs from the retail layout.
    marker = 'class UIMenu : public asNode\n{'
    return _replace(source, marker + '\npublic:',
                    marker + '\n    friend class mmInterface;\n    friend class MenuManager;\n    friend class WArray;\n    friend class MArray;\npublic:')


def _navbar(source):
    # TurnOnPrev / TurnOffPrev access a widget pointer and a flag relative
    # to UIMenu's end. Use the standalone base-class size at compile time.
    return _replace(source, "u8 gap90[0x30];", """u8 gap90[0x18];
    uiWidget* previous_;
    UIBMButton* option_;
    f32 previous_x_, previous_y_;
    i32 previous_off_;
    i32 option_active_;""")


PORTS = {
    "mmwidget/navbar.h": ("001479eb234370d1d7ae24ca61c10633b61537552686c925bd3be52d9025ba16", _navbar),
    "mmcityinfo/miscdata.h": ("1fa7afb6fba6547c2f447764389197b227f0f5d3336deddd090d098d2b023933", _records),
    "mmwidget/menu.h": ("a30dd7a1577bd6feaeb818f695096e1523a987f80d9878f5d4e35c91f7026274", _menu_access),
}


def generate(assembly: str) -> str:
    # Includes the translated procedures, constants, and the null-initialized
    # Current, IntroFont and two empty strings passed to EndTask.
    digest = hashlib.sha256(assembly.encode("utf-8")).hexdigest()
    if digest != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 menu assembly")
    body = PRELUDE + DESTRUCTION + LOADER + INTERFACE + SAVE_NAME
    for label in re.findall(r"\$(asc_[0-9A-F]+)", body):
        value = re.search(rf"^{label} db '([a-z_]+)',0$", assembly, re.MULTILINE)
        if not value:
            raise ValueError(f"Missing Open1560 menu resource name {label}")
        body = body.replace("$" + label, value.group(1))
    return body


PRELUDE = r"""// Generated from the pinned GPL-3.0 Open1560 sources.
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/camera.h"
#include "arts7/cullmgr.h"
#include "arts7/lamp.h"
#include "arts7/linear.h"
#include "arts7/view.h"
#include "data7/str.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "midtown.h"
#include "mmaudio/sound.h"
#include "mmcity/loader.h"
#include "mmcityinfo/state.h"
#include "mmeffects/card2d.h"
#include "mmeffects/mmtext.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/main.h"
#include "mmui/netselect.h"
#include "mmui/options.h"
#include "mmui/race.h"
#include "mmwidget/manager.h"
#include "mmwidget/mstore.h"
#include "mmwidget/navbar.h"
#include "mmwidget/pointer.h"
#include "mmwidget/wstore.h"
#include <cstdio>
#include <cstring>
#include <string>
#include <string_view>

static_assert(sizeof(void*) == 4 && sizeof(string) == 8);
static_assert(sizeof(uiNavBar) == sizeof(UIMenu) + 0x30);
static_assert(sizeof(mmInfoBase) == 0x88 && sizeof(mmPlayerDirectory) == 0xE4);
static_assert(sizeof(mmRecord) == 0x108 && sizeof(mmMiscData) == 0x173C8);
static_assert(sizeof(mmIODev) == 0xA8 && sizeof(mmCtrlCFG) == 0x6C80);
static_assert(sizeof(mmTextData) == 0x110 && sizeof(WArray) == 12);
"""

DESTRUCTION = r"""
// These destructors consist solely of base/member cleanup in game.asm.
// Controls.IODev has 165 elements. Each mmMiscData owns six groups of 60.
mmCtrlCFG::~mmCtrlCFG() = default;
mmPlayerConfig::~mmPlayerConfig() = default;
mmMiscData::~mmMiscData() = default;

mmPlayerDirectory::~mmPlayerDirectory()
{
    // NewDirectory allocates a single pointer table at offset 0x8C.
    // Its entries are not individually owned by the directory.
    void* entries;
    std::memcpy(&entries, gap88 + 4, sizeof(entries));
    ::operator delete(entries);
}

WArray::~WArray() = default;

UIMenu::~UIMenu()
{
    if (enabled_ == 1)
        Disable();
    if (widget_count_ > 0 && widgets_)
    {
        while (widget_count_--)
            delete widgets_[widget_count_];
        widgets_.reset();
    }
}

MenuManager::~MenuManager()
{
    Kill();
    // In-game popup entries are non-owning references to mmPopup::Ptr
    // members. They may already have been destroyed with their parent.
    if (!borrows_popup_menus_ && menus_)
        while (num_menus_ > 0)
            delete menus_[--num_menus_];
    menus_.reset();
    if (Instance == this)
        Instance = nullptr;
    nav_bar_.reset();
    pointer_.reset();
    widget_array_.reset();
    delete active_widget_;
    ui_sounds_.reset();
    mmText::DeleteFont(font_size_24_);
    mmText::DeleteFont(font_size_20_);
    mmText::DeleteFont(font_size_16_);
    mmText::DeleteFont(font_size_32_);
    mmText::DeleteFont(font_size_48_);
    mmText::DeleteFont(font_size_64_);
}
"""

LOADER = r"""
// myFont is already emitted by open1560_math.globals_source.
mmLoader* mmLoader::Current = nullptr;
void* IntroFont = nullptr;

mmLoader::mmLoader()
{
    ArAssert(Current == nullptr, "Current == 0");
    myFont = mmText::CreateLocFont(LOC_STRING(MM_IDS_15), Pipe()->GetWidth());
    IntroFont = mmText::CreateLocFont(LOC_STRING(MM_IDS_16), Pipe()->GetWidth());
    bar_active_ = as_raw Pipe()->GetBitmap("$asc_63E19C", 248.0f, 12.0f, BITMAP_TRANSPARENT);
    if (Pipe()->GetWidth() >= 640)
        bar_inactive_ = as_raw Pipe()->GetBitmap("$asc_63E1A8", 248.0f, 12.0f, BITMAP_TRANSPARENT);
    Current = this;
}

mmLoader::~mmLoader()
{
    mmText::DeleteFont(myFont);
    Current = nullptr;
}

void mmLoader::SetIntroText(LocString* text)
{
    intro_text_.SetString(0, text);
    Update();
}

void mmLoader::BeginTask(LocString* name, f32 percent)
{
    // x87 JE skips the timing update both for zero and unordered values.
    if (percent < 0.0f || percent > 0.0f)
    {
        task_start_percent_ = percent < 0.0f ? 0.0f : percent >= 1.0f ? 1.0f : percent;
        task_start_time_ = timer_.Time();
    }
    task_text_.SetString(0, name);
    Update();
}

void mmLoader::EndTask(f32 percent)
{
    if (percent < 0.0f || percent > 0.0f)
    {
        task_start_percent_ = percent < 0.0f ? 0.0f : percent >= 1.0f ? 1.0f : percent;
        task_start_time_ = timer_.Time();
    }
    task_text_.SetString(0, LOC_TEXT(""));
    task_text_.SetString(1, LOC_TEXT(""));
    Update();
    task_percent_ = 0;
}

void mmLoader::Reset()
{
    task_start_percent_ = current_task_percent_ = task_start_time_ = 0.0f;
    timer_.Reset();
}

void mmLoader::Cull()
{
    if (!bar_x_)
        return;
    const i32 width = bar_active_->GetWidth();
    const i32 filled = static_cast<i32>(double(width) * current_task_percent_);
    const i32 clip = filled <= 1 ? 1 : filled >= width ? width : filled;
    if (bar_inactive_)
        Pipe()->CopyBitmap(bar_x_, bar_y_, bar_inactive_, 0, 0,
            bar_inactive_->GetWidth(), bar_inactive_->GetHeight());
    if (current_task_percent_ > 0.0f)
        Pipe()->CopyBitmap(bar_x_, bar_y_, bar_active_, 0, 0, clip, bar_active_->GetHeight());
}

i32 mmTextNode::AddText(void* font, LocString* text, i32 effects, f32 x, f32 y)
{
    ArAssert(line_count_ < max_lines_, "Count < Max");
    touched_ = 1;
    auto& line = lines_[line_count_];
    line.X = static_cast<i32>(double(Pipe()->GetWidth()) * x);
    line.Y = static_cast<i32>(double(Pipe()->GetHeight()) * y);
    line.Font = font;
    line.Effects = effects;
    if (text)
        std::strncpy(line.Text, text->Text, sizeof(line.Text) - 1);
    else
        line.Text[0] = '\0';
    return line_count_++;
}

void mmTextNode::Update()
{
    // SHL r32, CL uses the low five bits of the shift count.
    const u32 mask = (1u << (line_count_ & 31)) - 1u;
    if (enabled_lines_ & mask)
        CullMgr()->DeclareBitmap(this, text_bitmap_.get());
}
"""

INTERFACE = r"""
i32 MenuManager::FindMenu(i32 id)
{
    for (i32 i = 0; i < num_menus_; ++i)
        if (menus_[i] && menus_[i]->GetMenuID() == id)
            return i;
    return -1;
}

void MenuManager::OpenDialog(i32 id)
{
    const i32 index = FindMenu(id);
    if (index < 0)
        return;
    if (dialog_menu_)
        CloseDialog();
    underlay_menu_ = active_menu_;
    dialog_menu_ = active_menu_ = menus_[index];
    dialog_menu_->Enable();
    GetCurrentMenu()->ClearAction();
    GetCurrentMenu()->ClearToolTip();
}

void MenuManager::CloseDialog()
{
    if (dialog_menu_)
    {
        dialog_menu_->Disable();
        dialog_menu_ = nullptr;
        active_menu_ = underlay_menu_;
    }
}

void MenuManager::PlayMenuSwitchSound()
{
    if (!ui_sounds_)
        return;
    i32 sound;
    switch (active_menu_id_)
    {
    case IDM_DRIVER: sound = 0; break;
    case IDM_VEHICLE: sound = 1; break;
    case IDM_OPTIONS:
    case IDM_AUDIO:
    case IDM_GRAPHICS:
    case IDM_CONTROLS: sound = 2; break;
    case IDM_RACE: sound = 3; break;
    case IDM_NET_SELECT:
    case IDM_NET_ARENA: sound = 4; break;
    default: return;
    }
    ui_sounds_->ActiveSound = sound;
    if (!ui_sounds_->IsPlaying(0))
        ui_sounds_->PlayOnce(-1.0f, -1.0f);
}

void UIMenu::SetSelected()
{
    if (widget_count_ > 0 && !GetActiveWidget()->Active)
        GetActiveWidget()->Switch(true);
}

void uiNavBar::TurnOnPrev()
{
    previous_->TurnOn();
    previous_off_ = 0;
}

void uiNavBar::TurnOffPrev()
{
    previous_->TurnOff();
    previous_off_ = 1;
}

void MenuManager::EnableNavBar()
{
    if (nav_bar_)
    {
        nav_bar_->ActivateNode();
        nav_bar_->TurnOnPrev();
    }
}

void MenuManager::DisableNavBar()
{
    if (nav_bar_)
        nav_bar_->DeactivateNode();
}

void MenuManager::SetDefaultBackgroundImage(char* name)
{
    if (name)
    {
        // The original MenuManager allocation for this string is 0x50 bytes.
        default_background_ = background_storage_.get();
        ArAssert(default_background_ && std::strlen(name) < 0x50, "default_background_");
        std::memcpy(default_background_, name, std::strlen(name) + 1);
    }
    else
        default_background_ = nullptr;
    SetBackgroundImage(name);
}

void MenuManager::SetBackgroundImage(char* name)
{
    GetCamera()->SetUnderlay(name ? name : default_background_);
    if (!GetCamera()->GetUnderlayBitmap() && !is_3D_)
        GetCamera()->SetUnderlay("$asc_64196C");
}

void MenuManager::CheckBG(UIMenu* menu)
{
    SetBackgroundImage(menu->background_name_.get());
}

void mmInterface::Reset()
{
    asNode::Reset();
}

void mmInterface::ShowMain(i32 returning)
{
    static char background[] = "$asc_6355A4";
    MenuMgr()->SetDefaultBackgroundImage(background);
    MenuMgr()->AddPointer();
    MenuMgr()->EnableNavBar();
    if (!returning)
    {
        MenuMgr()->Switch(IDM_MAIN);
        MenuMgr()->SetFocus(MenuMain);
    }
    else if (MMSTATE.NetworkStatus)
    {
        MenuMgr()->Switch(IDM_NET_SELECT);
        MenuMgr()->SetFocus(MenuNetSelect);
    }
    else if (GraphicsChange)
    {
        PlayerSetState();
        MenuMgr()->Switch(IDM_OPTIONS);
        MenuMgr()->SetFocus(MenuOptions);
        MenuOptions->prev_menu_id_ = GraphicsPreviousMenu;
        GraphicsChange = 0;
    }
    else
    {
        MenuMgr()->Switch(IDM_RACE);
        MenuMgr()->SetFocus(MenuRace);
    }

    if (NETMGR.InLobby())
    {
        if (NETMGR.IsHost())
            LobbySwitch(IDM_HOST_RACE, 0);
        else
            MenuMgr()->OpenDialog(IDD_RETRIEVE);
        MMSTATE.NetworkStatus = 2;
    }
    if (MMSTATE.NetworkStatus == 1)
    {
        MenuNetSelect->prev_menu_id_ = IDM_MAIN;
        Switch(IDM_NET_SELECT, IDM_MAIN);
    }
}
"""

SAVE_NAME = r"""
// The pinned English build has no DBCS lead bytes. Use the original one-based
// pipe-separated substring rules only for this supported localization.
static_assert(ARTS_LOCALIZE_MODE == 0 && std::string_view(ARTS_LANG_HEADER) == "lang_english.h");

i32 string::NumSubStrings() const
{
    i32 count = 1;
    for (const char* p = data_; *p; ++p)
        if (*p == '|')
            ++count;
    return count;
}

string string::SubString(i32 index) const
{
    std::string_view rest(data_);
    if (index < 1)
        return string("");
    while (--index)
    {
        const auto split = rest.find('|');
        if (split == std::string_view::npos)
            return string("");
        rest.remove_prefix(split + 1);
    }
    return string(std::string(rest.substr(0, rest.find('|'))).c_str());
}

i32 string::Contains(string& item) const
{
    const i32 count = NumSubStrings();
    for (i32 i = 1; i <= count; ++i)
        if (std::strcmp(item.get(), SubString(i).get()) == 0)
            return 1;
    return 0;
}

void string::Init(i32 length)
{
    if (length + 50 > capacity_)
    {
        if (capacity_)
            delete[] data_;
        capacity_ = length + 50;
        data_ = new char[capacity_];
    }
}

void string::operator=(const char* value)
{
    const i32 bytes = static_cast<i32>(std::strlen(value)) + 1;
    if (bytes >= capacity_)
        Init(bytes);
    std::memcpy(data_, value, bytes);
}

void string::operator+=(char value)
{
    // The single-character overload reserves 50 more bytes after growth.
    const auto used = data_ ? std::strlen(data_) : 0;
    if (used > 0x7fffffffU - 51U)
        return;
    const i32 length = static_cast<i32>(used);
    if (length + 1 >= capacity_)
    {
        char* next = new char[length + 51];
        if (length)
            std::memcpy(next, data_, used);
        delete[] data_;
        data_ = next;
        capacity_ = length + 51;
    }
    data_[length] = value;
    data_[length + 1] = '\0';
}

void string::operator+=(const char* value)
{
    const i32 first = static_cast<i32>(std::strlen(data_));
    const i32 second = static_cast<i32>(std::strlen(value));
    if (first + second >= capacity_)
    {
        capacity_ = first + second + 50;
        char* next = new char[capacity_];
        std::memcpy(next, data_, first);
        std::memcpy(next + first, value, second + 1);
        delete[] data_;
        data_ = next;
    }
    else
        std::memmove(data_ + first, value, second + 1);
}

void string::DirFileExt(string& directory, string& file, string& extension) const
{
    directory = "";
    extension = "";
    file = data_;
    if (const char* slash = std::strrchr(data_, '\\'))
    {
        directory = data_;
        directory.data_[slash - data_] = '\0';
        file = slash + 1;
    }
    if (char* dot = std::strrchr(file.data_, '.'))
    {
        extension = dot;
        *dot = '\0';
    }
}

void string::SaveName(const string& name, i32 index, const string& directories, const string& extensions)
{
    string directory, file, extension;
    name.DirFileExt(directory, file, extension);
    if (index >= 1 && index <= 9999)
    {
        char suffix[6];
        std::snprintf(suffix, sizeof(suffix), ".%04d", index);
        file += suffix;
    }
    *this = *directory.get() ? directory.get() : directories.SubString(1).get();
    *this += "/";
    *this += file.get();
    *this += extension.get();
    if (!extensions.Contains(extension))
        *this += extensions.SubString(1).get();
}
"""
