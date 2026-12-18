"""Local Open1560 arena roster, status text, ready indicators and chat history."""

from hashlib import sha256
import re


SOURCES = ("mmui/netarena.cpp",)


def _roster(header):
    marker = "    u8 gap48[0x48];"
    if header.count(marker) != 1:
        raise ValueError("Unexpected Open1560 roster layout")
    return header.replace(marker, """    ConstString name_, color_, vehicle_;
    f32 inset_ {}, columns_[3] {}, widths_[4] {};
    ConstString abbreviated_;
    i32 image_width_ {}, image_height_ {}, frame_height_ {};
    ulong player_id_ {};
    i32 ready_ {};
    class agiBitmap* icon_ {};""")


PORTS = {
    "mmwidget/comproster.h": ("a4f3b160bd4bf73e24fcead93e404ffc7fc873e098d44d15217799629d0bea02", _roster),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 arena assembly")
    labels = dict(re.findall(r"^(asc_[0-9A-F]+) db '([a-zA-Z0-9_ %>:.-]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda match: labels[match[1]], HEADERS + ARENA + ROWS + REFRESH)


HEADERS = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "core/string.h"
#include "data7/str.h"
#include "eventq7/event.h"
#include "eventq7/keys.h"
#include "localize/localize.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mmeffects/mmtext.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/cr_settings.h"
#include "mmui/driver.h"
#include "mmui/netarena.h"
#include "mmui/netselect.h"
#include "mmui/pu_chat.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/comproster.h"
#include "mmwidget/compscroll.h"
#include "mmwidget/manager.h"
#include "mmwidget/textfield.h"
#include "vector7/randmath.h"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <string>

static_assert(sizeof(mmCompRoster) == sizeof(mmCompBase) + 0x48);
"""


ARENA = r"""
// game.asm 201121-202914. All external dispatch stays in the launcher's callback.
NetArena::NetArena(i32 id) : UIMenu(id)
{
    AssignName(LOC_TEXT("$asc_640BC0"));
    chat_capacity_ = 6;
    roster_capacity_ = 8;
    std::snprintf(format_, sizeof(format_), "$asc_640BD0");
    input_ = ConstString(static_cast<usize>(61));
    input_[0] = 0;
    submitted_ = "";
    entry_ = AddTextField(-1, LOC_TEXT(""), input_.get(), .0875f, .8854f, .614f, .0375f, 60, 1,
                          39, 16, 0, [this] { ChatEntry(); });
    SetFocusWidget(-1);

    measure_ = new mmTextNode;
    measure_->Init(.3125f, .2479f, .3594f, .25f, roster_capacity_ * 3, 1);
    f32 sampleWidth, sampleHeight;
    measure_->GetTextDimensions(MenuMgr()->GetFont(16), LOC_TEXT("$asc_640BD8"), sampleWidth, sampleHeight);
    line_height_ = MenuMgr()->field_D4;
    for (i32 i = 0; i < roster_capacity_; ++i)
        for (f32 x : {.01f, .1f, .3f})
            measure_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_640BE0"), 0, x, sampleHeight * i);
    ResetRoster();

    chat_ = new mmTextNode;
    AddChild(chat_);
    chat_->Init(.0672f, .5833f, .6516f, .2729f, chat_capacity_, 1);
    for (i32 i = 0; i < chat_capacity_; ++i)
        chat_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_640BE4"), 0, 0, MenuMgr()->field_D4 * i);

    settings_ = new mmTextNode;
    AddChild(settings_);
    settings_->Init(.067f, .2479f, .2219f, .25f, 7, 1);
    for (i32 i = 0; i < 6; ++i)
        settings_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_640BE8"), 0, .01f, line_height_ * i);

    roster_ = AddCompScroll(-1, .6875f, .2479f, .2547f, .1833f, .0314f, 8, nullptr, 0, 14, nullptr);
    player_ = new mmTextNode;
    AddChild(player_);
    player_->Init(.6875f, .2479f, .2547f, .1833f, 5, 1);
    f32 y = .01f;
    for (i32 i = 0; i < 5; ++i)
    {
        player_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_640BEC"), 0, .01f, y);
        y += i == 0 ? .06f : .03f;
    }
    AddBMButton(100, "$asc_640BF0"_xconst, .7281f, .4646f, 4, nullptr, nullptr, -1, 0);
    ready_ = AddBMButton(9999, "$asc_640BFC"_xconst, field_60, field_64, 5, nullptr, nullptr, -1, 10);
    SetHost(0);
    SetBstate(0);
    prompt_ = LOC_STR(MM_IDS_378);
}

NetArena::~NetArena()
{
    ResetGameChat();
    delete[] chat_lines_;
    delete[] roster_names_;
    roster_->RemoveAllComponentChildren();
    while (row_count_)
        delete rows_[--row_count_];
    delete[] rows_;
    delete measure_;
    delete settings_;
    delete player_;
    delete chat_;
}

void NetArena::ResetGameChat()
{
    if (!chat_lines_)
        chat_lines_ = new ConstString[chat_capacity_];
    chat_count_ = chat_cursor_ = 0;
    for (i32 i = 0; i < chat_capacity_; ++i)
    {
        // The write cursor wraps. Release every slot even when the cursor is zero.
        chat_lines_[i].reset();
        chat_->SetString(i, LOC_TEXT(""));
    }
    if (state_ == 5)
        state_ = 2;
    submitted_ = "";
    entry_->SetField(prompt_.get());
}

void NetArena::AddGameChatLine(char* line)
{
    if (!chat_lines_ || !line || !*line)
        return;
    const usize bytes = std::strlen(line) + 2;
    ConstString text(bytes);
    std::snprintf(text.get(), bytes, format_, line);
    chat_lines_[chat_cursor_] = std::move(text);
    chat_cursor_ = (chat_cursor_ + 1) % chat_capacity_;
    PostChatMessages();
}

void NetArena::PostChatMessages()
{
    if (!chat_lines_)
        return;
    if (chat_count_ == chat_capacity_)
    {
        for (i32 i = 0; i < chat_capacity_; ++i)
        {
            const i32 slot = (chat_cursor_ + i) % chat_capacity_;
            chat_->SetString(i, LOC_TEXT(chat_lines_[slot].get()));
        }
        return;
    }
    const i32 last = chat_cursor_ ? chat_cursor_ - 1 : chat_capacity_ - 1;
    chat_->SetString(chat_count_++, LOC_TEXT(chat_lines_[last].get()));
}

void NetArena::ChatEntry()
{
    if (!std::strcmp(prompt_.get(), input_.get()))
        return;
    char line[sizeof(MMSTATE.NetName) + 64];
    std::snprintf(line, sizeof(line), "$asc_640C08", MMSTATE.NetName, input_.get());
    AddGameChatLine(line);
    submitted_ = input_.get();
    static char empty[] = "";
    entry_->SetField(empty);
    state_ = 5;
    on_chat_.Call(input_.get());
}

i32 NetArena::RetrieveChatLine(char* output)
{
    if (state_ != 5 || !output)
        return 0;
    std::memcpy(output, submitted_.get(), std::strlen(submitted_.get()) + 1);
    state_ = 2;
    return 1;
}

i32 NetArena::FindRosterName(char* name)
{
    if (!name)
        return -1;
    // Keep distinct full names when more than one player has the same six-byte prefix.
    for (i32 i = 0; i < row_count_; ++i)
        if (std::strcmp(name, rows_[i]->name_.get()) == 0)
            return i;
    for (i32 i = 0; i < row_count_; ++i)
        if (rows_[i]->abbreviated_ && std::strcmp(name, rows_[i]->abbreviated_.get()) == 0)
            return i;
    return -1;
}

void NetArena::AddRosterName(LocString* name, LocString* vehicle, LocString* color, ulong id)
{
    if (!name)
        return;
    auto* row = new mmCompRoster;
    row->SetGeometry(0, .1f, roster_->width_, MenuMgr()->field_D4);
    auto** rows = new mmCompRoster*[row_count_ + 1];
    for (i32 i = 0; i < row_count_; ++i)
        rows[i] = rows_[i];
    rows[row_count_++] = row;
    delete[] rows_;
    rows_ = rows;
    roster_->AddComponent(row);
    f32 width, height;
    measure_->GetTextDimensions(MenuMgr()->GetFont(16), name, width, height);
    row->Init(name->Text, vehicle ? vehicle->Text : nullptr, color ? color->Text : nullptr, id);
    if (width > .09f)
    {
        // Keep the original abbreviation while avoiding a split UTF-8 character.
        std::string label(row->name_.get());
        usize end = std::min<usize>(6, label.size());
        while (end && end < label.size() && (static_cast<u8>(label[end]) & 0xc0) == 0x80)
            --end;
        label.resize(end);
        label += "$asc_640C20";
        row->abbreviated_ = label.c_str();
    }
    roster_->Reset();
}

void NetArena::RemoveRosterEntry(i32 index)
{
    if (index < 0 || index >= row_count_)
        return;
    // Drop queued references to the ready indicator before freeing its row.
    CULLMGR->Reset();
    roster_->RemoveAllComponentChildren();
    delete rows_[index];
    --row_count_;
    for (i32 i = index; i < row_count_; ++i)
        rows_[i] = rows_[i + 1];
    rows_[row_count_] = nullptr;
    for (i32 i = 0; i < row_count_; ++i)
        roster_->AddComponent(rows_[i]);
    roster_->Reset();
}

void NetArena::ResetRoster()
{
    if (!roster_names_)
        roster_names_ = new ConstString[roster_capacity_];
    for (i32 i = 0; i < roster_capacity_; ++i)
        roster_names_[i].reset();
    roster_used_ = roster_cursor_ = 0;
    CULLMGR->Reset();
    if (roster_)
    {
        roster_->RemoveAllComponentChildren();
        while (row_count_)
            delete rows_[--row_count_];
        delete[] rows_;
        rows_ = nullptr;
        roster_->Clear();
    }
    row_count_ = 0;
}

void NetArena::SetReady(ulong id, i32 ready)
{
    for (i32 i = 0; i < row_count_; ++i)
        if (rows_[i]->player_id_ == id)
        {
            rows_[i]->SetReady(ready);
            return;
        }
}

char* NetArena::GetRaceName()
{
    const char* names = nullptr;
    switch (MMSTATE.GameMode)
    {
    case mmGameMode::Blitz: names = CityList()->GetCurrentCity()->BlitzNames.get(); break;
    case mmGameMode::Circuit: names = CityList()->GetCurrentCity()->CircuitNames.get(); break;
    case mmGameMode::Checkpoint: names = CityList()->GetCurrentCity()->CheckpointNames.get(); break;
    default:
        race_name_ = "$asc_640C24";
        return race_name_.get();
    }
    const string events(names ? names : "");
    race_name_ = events.SubString(MMSTATE.EventId + 1).get();
    return race_name_.get();
}

void NetArena::PostHostSettings()
{
    char line[256];
    std::snprintf(line, sizeof(line), "$asc_640C2C", LOC_STR(MM_IDS_379), CityList()->GetCurrentCity()->LocalizedName);
    settings_->SetString(0, LOC_TEXT(line));
    settings_->SetString(1, LOC_TEXT(GetRaceName()));
    LocString* weather[] = {LOC_STRING(MM_IDS_380), LOC_STRING(MM_IDS_381), LOC_STRING(MM_IDS_382), LOC_STRING(MM_IDS_383)};
    LocString* time[] = {LOC_STRING(MM_IDS_384), LOC_STRING(MM_IDS_385), LOC_STRING(MM_IDS_386), LOC_STRING(MM_IDS_387)};
    LocString* difficulty[] = {LOC_STRING(MM_IDS_388), LOC_STRING(MM_IDS_389)};
    auto show = [this](i32 index, u32 value, LocString** labels, u32 size) {
        if (value < size)
            settings_->SetString(index, labels[value]);
    };
    show(2, static_cast<u32>(MMSTATE.Weather), weather, 4);
    show(3, static_cast<u32>(MMSTATE.TimeOfDay), time, 4);
    show(4, static_cast<u32>(MMSTATE.Difficulty), difficulty, 2);
    // Clear the previous event's lap count when switching to an open session.
    line[0] = 0;
    if (MMSTATE.GameMode == mmGameMode::Circuit)
        std::snprintf(line, sizeof(line), "$asc_640C34", LOC_STR(MM_IDS_390), MMSTATE.NumLaps);
    if (MMSTATE.GameMode == mmGameMode::Blitz)
        std::snprintf(line, sizeof(line), "$asc_640C3C", LOC_STR(MM_IDS_391), MMSTATE.NumLaps);
    settings_->SetString(5, LOC_TEXT(line));
}

void NetArena::PostPlayerInfo(LocString* name, LocString* vehicle, LocString* color)
{
    char line[256];
    std::snprintf(line, sizeof(line), "$asc_640C44", LOC_STR(MM_IDS_392), name ? name->Text : "");
    player_->SetString(0, LOC_TEXT(line));
    std::snprintf(line, sizeof(line), "$asc_640C4C", LOC_STR(MM_IDS_393), vehicle ? vehicle->Text : "");
    player_->SetString(1, LOC_TEXT(line));
    std::snprintf(line, sizeof(line), "$asc_640C54", LOC_STR(MM_IDS_394), color ? color->Text : "");
    player_->SetString(2, LOC_TEXT(line));
}

void NetArena::SetHost(i32 host)
{
    host_ = host != 0;
    static char start[] = "$asc_640C5C", ready[] = "$asc_640C68";
    ready_->LoadBitmap(host_ ? start : ready);
}
"""


ROWS = r"""
// game.asm 228809-229204. The row owns its labels and a reference to the ready indicator.
mmCompRoster::mmCompRoster()
{
    selected_ = 1;
    static char ready[] = "$asc_641D1C";
    LoadBitmap(ready);
}

mmCompRoster::~mmCompRoster()
{
    if (icon_)
        icon_->Release();
}

void mmCompRoster::Init(char* name, char* vehicle, char* color, ulong id)
{
    name_ = name;
    color_ = color ? color : "";
    vehicle_ = vehicle ? vehicle : "$asc_641D24";
    abbreviated_.reset();
    SetReady(0);
    player_id_ = id;
}

void mmCompRoster::LoadBitmap(char* name)
{
    auto bitmap = Pipe()->GetBitmap(name, 0, 0, 1);
    if (icon_)
        icon_->Release();
    icon_ = bitmap.release();
    image_width_ = icon_ ? icon_->GetWidth() : 0;
    image_height_ = frame_height_ = icon_ ? icon_->GetHeight() : 0;
}

void mmCompRoster::Reset() { asNode::Reset(); }

void mmCompRoster::Update()
{
    if (ready_ && icon_)
        CULLMGR->DeclareBitmap(this, icon_);
    asNode::Update();
}

void mmCompRoster::SetReady(i32 value)
{
    ready_ = value != 0;
}

void mmCompRoster::SetSubwidgetGeometry()
{
    inset_ = 2.f / Pipe()->GetWidth();
    widths_[0] = 16.f / Pipe()->GetWidth();
    widths_[1] = widths_[2] = width_ * (1.f / 3.f);
    columns_[0] = inset_ + widths_[0];
    columns_[1] = columns_[0] + widths_[1];
    columns_[2] = columns_[1] + widths_[2];
    widths_[3] = width_ - columns_[2];
}

void mmCompRoster::SetPosition(mmTextNode* text, i32 line, f32 y)
{
    text->SetFGColor(MenuMgr()->GetFGColor(2));
    const char* values[] = {abbreviated_ ? abbreviated_.get() : name_.get(), vehicle_.get(), color_.get()};
    for (i32 i = 0; i < 3; ++i)
    {
        text->SetString(line + i, LOC_TEXT(values[i]));
        text->SetTextPosition(line + i, columns_[i], y);
    }
}

void mmCompRoster::SetGeometry(f32 x, f32 y, f32 w, f32 h)
{
    mmCompBase::SetGeometry(x, y, w, h);
    SetSubwidgetGeometry();
}

void mmCompRoster::SetBltXY(f32 x, f32 y)
{
    blt_x_ = i32((double(inset_) + x) * Pipe()->GetWidth());
    blt_y_ = i32(double(y) * Pipe()->GetHeight());
}

void mmCompRoster::Cull()
{
    if (icon_)
        Pipe()->CopyBitmap(blt_x_, blt_y_, icon_, 0, 0, image_width_, frame_height_);
}
"""


REFRESH = r"""
// game.asm 7780-7795.
void mmInterface::NetNameCB()
{
    MMCURRPLAYER.SetNetName(MenuNetSelect->net_name_);
    MenuDriver->SetNetName(MenuNetSelect->net_name_);
}

// game.asm 8944-9106. Refresh and initial team selection share the same list.
namespace {
struct ArenaPlayerData
{
    char vehicle[80];
    i32 color;
    i32 gridSlot;
    i32 team;
    char raceDir[80];
    i32 ready;
    i32 host;
};
static_assert(sizeof(ArenaPlayerData) == 0xb4 && offsetof(ArenaPlayerData, team) == 0x58 &&
              offsetof(ArenaPlayerData, raceDir) == 0x5c && offsetof(ArenaPlayerData, host) == 0xb0);

mmVehInfo* rosterVehicle(i32 index, ArenaPlayerData& data)
{
    if (!NETMGR.GetEnumPlayerData(index, &data, sizeof(data)))
        return nullptr;
    data.vehicle[sizeof(data.vehicle) - 1] = 0;
    return VehicleListPtr->GetVehicleInfo(data.vehicle);
}

i32 refreshTeams(CRSettings& menu, u32 (&ids)[8])
{
    menu.ResetPlayerRecord();
    for (auto& id : ids)
        id = 0;
    i32 balance = 0;
    const i32 count = NETMGR.GetPlayers(nullptr);
    for (i32 i = 0; i < count && i < 8; ++i)
    {
        ArenaPlayerData data {};
        auto* vehicle = rosterVehicle(i, data);
        if (!vehicle)
            continue;
        auto* name = NETMGR.GetEnumPlayer(i);
        if (!name)
            continue;
        const i32 row = menu.AddPlayerRecord(name, data.team, 0, vehicle->Description);
        if (row >= 0 && row < 8)
            ids[row] = NETMGR.GetPlayerID(i);
        balance += data.team ? -1 : 1;
    }
    return balance;
}
}

void mmInterface::RefreshCRPlayers()
{
    refreshTeams(*MenuCRSettings, PlayerIDs);
}

void mmInterface::FillCRRoster()
{
    const i32 balance = refreshTeams(*MenuCRSettings, PlayerIDs);
    MMSTATE.CRIsRobber = balance ? (balance > 0) : static_cast<i32>(frand());
    MenuCRSettings->SetTeamWidget();
    RequestProverb();
}

// game.asm 12839-13085. Keep all player data operations external.
void mmInterface::ChangePlayerData()
{
    if (MMSTATE.CRGameClass == mmCRGameClass::FreeForAll)
        MMSTATE.CRIsRobber = std::strncmp(MMSTATE.CarName, "$asc_635A18", 6) != 0;

    ArenaPlayerData data {};
    std::snprintf(data.vehicle, sizeof(data.vehicle), "%.*s",
                  static_cast<i32>(sizeof(data.vehicle) - 1), MMSTATE.CarName);
    data.color = MMSTATE.CurrentColor;
    data.gridSlot = MMSTATE.NetworkID;
    data.host = NETMGR.IsHost();
    const auto* city = CityList()->GetCurrentCity();
    std::snprintf(data.raceDir, sizeof(data.raceDir), "%.*s",
                  static_cast<i32>(sizeof(city->RaceDir)), city->RaceDir);
    data.team = MMSTATE.CRIsRobber;
    NETMGR.SetPlayerData(NETMGR.LocalPlayerID(), &data, sizeof(data));
}

void mmInterface::RefreshPlayers()
{
    NETMGR.GetPlayers(nullptr);
    MenuNetArena->ResetRoster();
    SendReadyReq();
    for (i32 i = 0; i < NETMGR.GetNumPlayers() && i < 8; ++i)
    {
        ArenaPlayerData data {};
        auto* vehicle = rosterVehicle(i, data);
        if (!vehicle)
            continue;
        const auto id = NETMGR.GetPlayerID(i);
        auto* name = NETMGR.GetEnumPlayer(i);
        if (!name)
            continue;
        if (id == NETMGR.LocalPlayerID())
        {
            const string colors(vehicle->Colors);
            const i32 index = data.color >= 0 && data.color < colors.NumSubStrings() ? data.color + 1 : 0;
            MenuNetArena->PostPlayerInfo(LOC_TEXT(name), LOC_TEXT(vehicle->Description),
                                         colors.SubString(index).get_loc());
        }
        MenuNetArena->AddRosterName(LOC_TEXT(name), LOC_TEXT(vehicle->Description), LOC_TEXT("$asc_635A24"), id);
        if (data.host)
            MenuNetArena->SetReady(id, 1);
    }
    MenuNetArena->SetReady(NETMGR.LocalPlayerID(), LobbyStatus);
}

// game.asm 210672-210712.
void PUChat::ChatEntry()
{
    if (field_->LastKey == EQ_VK_RETURN)
    {
        // The original pumped events until Enter was released. A browser cannot
        // deliver key-up during that wait. Consume just the menu's Enter latch.
        if (auto* queue = eqEventHandler::SuperQ)
            queue->key_states_[EQ_KEY_RETURN] = 0;
    }
    else if (field_->LastKey == EQ_VK_ESCAPE)
        ClearChat();
    else
        return;
    on_chat_.Call();
}
"""
