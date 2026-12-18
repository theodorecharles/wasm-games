"""Menu startup and the driver selector from the supplied Open1560 source.

Keep the original cached playback condition. Audio, lobby and network
implementations are external to this unit.
"""

import hashlib
import re


SOURCES = ("mmui/main.cpp", "mmui/driver.cpp")


def _layout(marker, replacement):
    # Use typed callbacks. The standalone base classes need not have the
    # same size as the retail classes whose offsets identify these members.
    def patch(source):
        if source.count(marker) != 1:
            raise ValueError("Unsupported launcher layout " + marker)
        return source.replace(marker, replacement)
    return patch


PORTS = {
    "mmui/graphics.h": ("d7613e454115a8e155096bcef2f0be8f4ca8b5b7d16fd73e6d651d2034df7c2c",
        _layout("    Callback OnRendererChanged {};", """    friend class mmInterface;
    Callback OnRendererChanged {};""")),
    "mmui/driver.h": ("e162fca1d3c347064bd44834ced9b25f50e775d74e9cc56e514339e6bf177e4a",
        _layout("u8 gap90[0x9C];", """Callback on_pick_;
    Callback on_delete_;
    Callback callback_B8_;
    i32 selected_ {};
    string field_D0;
    string names_;
    class mmTextNode* info_;
    u8 gapE4[4];
    UITextDropdown* dropdown_;
    i32 count_ {};
    u8 gapF0[4];
    char placeholder_[40];
    f32 left_, span_, top_, height_;""")),
    "mmui/dlg_newp.h": ("d5ddc2e79806ee6ad75e0f0fc728df5be6c88862a63ed57d7c99d33ba67ead12",
        _layout("u8 gapC0[0x50];", """char name_[40] {};
    i32 field_E8 {};
    UITextField* input_ {};
    UIBMButton* amateur_ {};
    UIBMButton* professional_ {};
    i32 field_F8 {};
    Callback on_create_;""")),
    "mmui/netselect.h": ("efd3378c6839f23c2cc3c81b460ab0812b9b4cf75962e2b664b3bdfd5d31bd77",
        _layout("u8 gap90[0x1EC];", """char net_name_[40] {}, initial_text_[40] {};
    Callback on_protocol_;
    Callback on_join_;
    Callback on_name_;
    i32 protocol_ {};
    string field_120, modem_options_;
    u8 gap130[0x14] {};
    i32 host_join_ {}, description_index_ {};
    char other_text_[40] {};
    u8 gap174[0xC] {};
    i32 modem_index_ {}, session_id_ {};
    u8 gap188[4] {};
    UITextScroll* sessions_ {};
    UITextField* name_field_ {};
    uiWidget* previous_ {};
    UIBMButton *ipx_ {}, *local_ {}, *tcp_ {}, *serial_ {}, *modem_ {}, *host_ {}, *join_ {};
    i32 group_ {};
    Ptr<class mmTextNode> description_;
    char session_label_[80] {};
    u8 gap20C[0x68] {};
    f32 previous_x_ {}, previous_y_ {};""")),
    "mmui/netarena.h": ("c39d9dca924fff0659935111dec006878e95e69da0a064841a1d8afc3a912955",
        _layout("u8 gap90[0xA0];", """string race_name_;
    class mmTextNode* measure_ {};
    mmTextNode* chat_ {};
    mmTextNode* settings_ {};
    mmTextNode* player_ {};
    u8 gapA8[0x1C] {};
    i32 chat_capacity_ {}, roster_capacity_ {}, host_ {};
    f32 line_height_ {};
    ConstString* chat_lines_ {};
    ConstString* roster_names_ {};
    ConstString input_, submitted_;
    char format_[16] {};
    ConstString prompt_;
    UITextField* entry_ {};
    Callback on_chat_;
    i32 chat_count_ {}, roster_used_ {}, chat_cursor_ {}, roster_cursor_ {}, row_count_ {};
    UIBMButton* ready_ {};
    UICompositeScroll* roster_ {};
    class mmCompRoster** rows_ {};""")),
    "mmui/cr_settings.h": ("a2b5a1c0627eab79ba660161e1502296e5b48bce29325f70e54b23a078f7bae3",
        _layout("u8 gap90[0xB0];", """i32 host_ {};
    i32 field_94 {};
    i32 limit_mode_ {};
    u8 gap9C[0xC] {};
    i32 team_ {};
    i32 mass_index_ {}, points_index_ {}, time_index_ {};
    UIBMButton* continue_button_;
    UIBMButton* mode_buttons_[3];
    UIBMButton* limit_buttons_[3];
    UIBMButton* red_team_;
    UIBMButton* blue_team_;
    UIBMLabel* session_label_;
    u8 gapE0[4] {};
    UIIcon* left_bracket_ {};
    UIIcon* right_bracket_ {};
    UICompositeScroll* players_;
    class mmCompCRPlayer** records_ {};
    i32 count_ {};
    string mass_values_, point_values_, time_values_;
    UITextDropdown* limit_;
    UITextDropdown* mass_;
    Callback on_request_;
    Callback on_request2_;""")),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 launcher assembly")
    body = HEADERS + STARTUP + DRIVER + COMMON_UI + HOST_UI + UPDATE + NAVIGATION + REPORTS + LOCALIZATION
    labels = set(re.findall(r"\$(asc_[0-9A-F]+)", body))
    resources = dict(re.findall(r"^(asc_[0-9A-F]+) db '([A-Za-z0-9 _%|,.=]+)',(?:0|0Dh,0Ah)(?: ; .*)?$", assembly, re.M))
    if labels - resources.keys():
        raise ValueError("Missing Open1560 launcher resources")
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda m: resources[m[1]], body)


HEADERS = r"""
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agisw/swrend.h"
#include "agiworld/meshlight.h"
#include "agiworld/meshset.h"
#include "arts7/camera.h"
#include "arts7/lamp.h"
#include "arts7/sim.h"
#include "arts7/view.h"
#include "data7/timer.h"
#include "eventq7/active.h"
#include "eventq7/event.h"
#include "eventq7/keys.h"
#include "localize/localize.h"
#include "midtown.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mmeffects/mmtext.h"
#include "mmgame/interface.h"
#include "mminput/iodev.h"
#include "mminput/localize.h"
#include "mmnetwork/network.h"
#include "mmui/about.h"
#include "mmui/audio.h"
#include "mmui/control.h"
#include "mmui/cr_settings.h"
#include "mmui/dlg_city.h"
#include "mmui/dlg_ctrl.h"
#include "mmui/dlg_drec.h"
#include "mmui/dlg_hoff.h"
#include "mmui/dlg_msg.h"
#include "mmui/dlg_newp.h"
#include "mmui/dlg_password.h"
#include "mmui/dlg_renv.h"
#include "mmui/dlg_serial.h"
#include "mmui/dlg_tcpip.h"
#include "mmui/driver.h"
#include "mmui/graphics.h"
#include "mmui/main.h"
#include "mmui/netarena.h"
#include "mmui/netselect.h"
#include "mmui/options.h"
#include "mmui/race.h"
#include "mmui/racehost.h"
#include "mmui/vehicle.h"
#include "mmui/vshow.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/bm_label.h"
#include "mmwidget/manager.h"
#include "mmwidget/navbar.h"
#include "mmwidget/mstore.h"
#include "mmwidget/textdrop.h"
#include "mmwidget/wstore.h"
#include "pcwindis/dxinit.h"
#include "stream/stream.h"
#include <cstdio>
#include <string>
"""


STARTUP = r"""
char defcarname[80] {};

mmInterface::mmInterface()
{
    // The manager owns registered menus. mmInterface::~mmInterface
    // deletes the manager, the vehicle list and the city list.
    MenuManager::Instance = new MenuManager();
    arts_sprintf(defcarname, "$asc_6352B4", LOC_STR(MM_IDS_98));
    (new mmVehList())->LoadAll();
    (new mmCityList())->LoadAll();
    CityList()->SetCurrentCity(CityName);
    ARTSPTR->AddChild(MenuMgr());
    MenuMgr()->AllocateMenuSwitchAudio();
    char frame[] = "$asc_6352B8";
    MenuMgr()->Init(40, 1, frame);
    MenuMgr()->DisableNavBar();
    ReportTimeAlloc(1.0f);

    MenuMain = new MainMenu(IDM_MAIN);
    MenuAbout = new AboutMenu(IDM_ABOUT);
    MenuDriver = new DriverMenu(IDM_DRIVER);
    ReportTimeAlloc(1.01f);
    MenuVehicle = new Vehicle(IDM_VEHICLE);
    ReportTimeAlloc(1.02f);
    MenuVehShowcase = new VehShowcase(IDM_SHOWCASE);
    MenuRace = new RaceMenu(IDM_RACE);
    MenuNetSelect = new NetSelectMenu(IDM_NET_SELECT);
    MenuOptions = new OptionsMenu(IDM_OPTIONS);
    MenuGraphicsOptions = new GraphicsOptions(IDM_GRAPHICS);
    MenuAudioOptions = new AudioOptions(IDM_AUDIO);
    MenuControlSetup = new ControlSetup(IDM_CONTROLS);
    MenuHostRace = new HostRaceMenu(IDM_HOST_RACE);
    MenuNetArena = new NetArena(IDM_NET_ARENA);
    MenuCRSettings = new CRSettings(IDM_CNR);

    // The owner data specifies pixel dimensions for the early dialogs,
    // including a zero width for serial and new-player at flt_61A298.
    const auto w = [](f32 pixels) { return pixels / Pipe()->GetWidth(); };
    const auto h = [](f32 pixels) { return pixels / Pipe()->GetHeight(); };
    DlgTCPIP = new Dialog_TCPIP(IDD_TCP, 0.5f, 0.2f, w(200), h(200), const_cast<char*>("$asc_6352C0"));
    DlgControlAssign = new Dialog_ControlAssign(IDD_CTRL, 0.5f, 0.2f, w(300), h(100), const_cast<char*>("$asc_6352C8"));
    DlgSerial = new Dialog_Serial(IDD_SERIAL, 0.5f, 0.1f, w(0), h(330), const_cast<char*>("$asc_6352D4"));
    DlgNewPlayer = new Dialog_NewPlayer(IDD_NEWP, 0.3f, 0.1f, w(0), h(330), const_cast<char*>("$asc_6352E0"));
    DlgRetreive = new Dialog_Message(IDD_RETRIEVE, 0.3f, 0.1f, w(300), h(330), const_cast<char*>("$asc_6352EC"));
    DlgRetreive->Init(100, const_cast<char*>("$asc_6352FC"), nullptr);
    DlgDriverRec = new Dialog_DriverRec(IDD_DREC, 0.3f, 0.1f, w(300), h(400), const_cast<char*>("$asc_635308"));
    DlgHallOfFame = new Dialog_HallOfFame(IDD_HOFF, 0.1f, 0.1f, w(540), h(460), const_cast<char*>("$asc_635314"));
    DlgHallOfFame->InitRaceRecord();

    DlgLocked = new Dialog_Message(IDD_LOCKED, 0.3f, 0.3f, 0.625f, 0.1583f, const_cast<char*>("$asc_635320"));
    DlgLocked->Init(100, const_cast<char*>("$asc_63532C"), nullptr);
    DlgBadPass = new Dialog_Message(IDD_BADPASS, 0.3f, 0.1f, w(300), h(150), const_cast<char*>("$asc_635334"));
    DlgBadPass->Init(100, const_cast<char*>("$asc_635340"), nullptr);
    DlgRaceEnvironment = new Dialog_RaceEnvironment(IDD_RENV, 0.2f, 0.2f, w(300), h(330), const_cast<char*>("$asc_635348"));
    DlgPassword = new Dialog_Password(IDD_PASSWORD, 0.3f, 0.1f, w(300), h(150), const_cast<char*>("$asc_635354"));
    DlgQuit = new Dialog_Message(IDD_QUIT, 0.3f, 0.3f, 0.625f, 0.1583f, const_cast<char*>("$asc_635364"));
    DlgQuit->Init(101, const_cast<char*>("$asc_635378"), const_cast<char*>("$asc_635370"));
    DlgDelete = new Dialog_Message(IDD_DELP, 0.3f, 0.3f, 0.625f, 0.1583f, const_cast<char*>("$asc_635380"));
    DlgDelete->Init(101, const_cast<char*>("$asc_635394"), const_cast<char*>("$asc_63538C"));
    DlgAlreadyExists = new Dialog_Message(IDD_DUPP, 0.3f, 0.3f, 0.46875f, 0.46875f, const_cast<char*>("$asc_63539C"));
    DlgAlreadyExists->Init(100, const_cast<char*>("$asc_6353A8"), nullptr);
    DlgCannotAssign = new Dialog_Message(IDD_XASSIGN, 0.3f, 0.3f, 0.46875f, 0.46875f, const_cast<char*>("$asc_6353B0"));
    DlgCannotAssign->Init(100, const_cast<char*>("$asc_6353BC"), nullptr);
    DlgPlayerLimit = new Dialog_Message(IDD_PLIM, 0.3f, 0.3f, 0.46875f, 0.46875f, const_cast<char*>("$asc_6353C4"));
    DlgPlayerLimit->Init(100, const_cast<char*>("$asc_6353D0"), nullptr);
    DlgLastPlayer = new Dialog_Message(IDD_LASTP, 0.3f, 0.3f, 0.625f, 0.1583f, const_cast<char*>("$asc_6353D8"));
    DlgLastPlayer->Init(100, const_cast<char*>("$asc_6353E4"), nullptr);
    DlgZone = new Dialog_Message(IDD_ZONE, 0.3f, 0.3f, 0.625f, 0.1583f, const_cast<char*>("$asc_6353EC"));
    DlgZone->Init(100, const_cast<char*>("$asc_6353F8"), nullptr);
    DlgOriginalSettings = new Dialog_Message(IDD_ODEF, 0.3f, 0.3f, 0.46875f, 0.46875f, const_cast<char*>("$asc_635404"));
    DlgOriginalSettings->Init(101, const_cast<char*>("$asc_635418"), const_cast<char*>("$asc_635410"));
    DlgCity = new Dialog_City(IDD_CENV, 0.3f, 0.3f, 0.625f, 0.1583f, const_cast<char*>("$asc_635420"));

    MenuDriver->AssignBackground("$asc_63542C"_xconst);
    MenuHostRace->AssignBackground("$asc_635438"_xconst);
    MenuNetSelect->AssignBackground("$asc_635444"_xconst);
    MenuNetArena->AssignBackground("$asc_635450"_xconst);
    MenuRace->AssignBackground("$asc_63545C"_xconst);
    MenuVehicle->AssignBackground("$asc_635468"_xconst);
    MenuGraphicsOptions->AssignBackground("$asc_635474"_xconst);
    MenuControlSetup->AssignBackground("$asc_635480"_xconst);
    MenuAudioOptions->AssignBackground("$asc_63548C"_xconst);
    MenuMain->AssignBackground("$asc_635498"_xconst);
    MenuAbout->AssignBackground("$asc_6354A4"_xconst);
    MenuCRSettings->AssignBackground("$asc_6354B0"_xconst);
    MenuOptions->AssignBackground("$asc_6354B8"_xconst);
    MenuDriver->prev_menu_id_ = IDM_MAIN;
    MenuHostRace->prev_menu_id_ = IDM_NET_SELECT;
    MenuNetSelect->prev_menu_id_ = IDM_MAIN;
    MenuNetArena->prev_menu_id_ = IDM_NET_SELECT;
    MenuRace->prev_menu_id_ = IDM_DRIVER;
    MenuVehicle->prev_menu_id_ = IDM_RACE;
    MenuControlSetup->prev_menu_id_ = IDM_OPTIONS;
    MenuGraphicsOptions->prev_menu_id_ = IDM_OPTIONS;
    MenuAudioOptions->prev_menu_id_ = IDM_OPTIONS;
    MenuVehShowcase->prev_menu_id_ = IDM_VEHICLE;
    MenuMgr()->widget_array_->Write(const_cast<char*>("$asc_6354C4"));
    MenuMgr()->menu_array_->Write(const_cast<char*>("$asc_6354D0"));
    ReportTimeAlloc(2.0f);

    MenuDriver->on_pick_ = [this] { PlayerLoadCB(); };
    MenuDriver->on_delete_ = [this] { PlayerRemoveCB(); };
    MenuGraphicsOptions->OnRendererChanged = [this] { PlayerGraphicsCB(); };
    DlgNewPlayer->on_create_ = [this] { PlayerCreateCB(); };
    MenuNetSelect->on_protocol_ = [this] { SetProtocol(); };
    MenuNetSelect->on_join_ = [this] { NetJoinCB(); };
    MenuNetSelect->on_name_ = [this] { NetNameCB(); };
    MenuNetArena->on_chat_ = [this] { SendChatMessage(nullptr); };
    MenuCRSettings->on_request_ = [this] { RequestProverb(); };
    MenuCRSettings->on_request2_ = [this] { RequestProverb(); };
    MenuRace->on_city_setup_ = [this] { CitySetupCB(); };
    MenuHostRace->on_city_setup_ = [this] { CitySetupCB(); };
    NeedsRefresh = 0;
    ReportTimeAlloc(2.5f);
    InitPlayerInfo();
    const i32 device = MenuAudioOptions->FindDevice(MMSTATE.AudDeviceName);
    if (device != -1)
        MenuAudioOptions->SetDevice(device);
    else if (const char* name = MenuAudioOptions->GetCurrentDeviceName())
        arts_strcpy(MMSTATE.AudDeviceName, name);
    MenuAudioOptions->ResetCDMusic();
    MenuAudioOptions->ResetSoundFX();
    MenuAudioOptions->ResetSoundQuality();
    MenuAudioOptions->ResetStereo();
    MenuAudioOptions->ResetCommentary();
    ReportTimeAlloc(2.6f);
    if (MMSTATE.HasMidtownCD)
    {
        AudMgr()->AssignCDVolume(MMSTATE.CDVolume);
        AudMgr()->PlayCDTrack(3, 1);
    }
    InitLobby();
    ReportTimeAlloc(3.0f);
    agiCurState.SetTexFilter(agiCurState.GetSoftwareRendering() ? agiTexFilter::Point : agiTexFilter::Bilinear);
    agiMeshLighterReset();
    swSetInterlace(0);
    agiCurState.SetFogMode(agiFogMode::None);
    agiCurState.SetFogColor(0);
    agiMeshSet::SetFog(0.0f, 0);
    CheckpointScore = BlitzScore = CircuitScore = LobbyStatus = 0;
    NETMGR.SetState(0);
    if (!MMSTATE.CarName[0])
    {
        arts_strcpy(MMSTATE.CarName, VehList()->GetVehicleInfo(0)->BaseName);
        MMSTATE.CurrentColor = 0;
        MenuVehicle->AllSetCar(MMSTATE.CarName, 0);
    }
}
"""

DRIVER = r"""
void UIMenu::SetFocusWidget(i32 id)
{
    if (id < 0)
        id = widget_count_ - 1;
    for (i32 i = 0; i < widget_count_; ++i)
        if (widgets_[i]->WidgetID == id)
        {
            focus_widget_index_ = i;
            return;
        }
}

char* MenuManager::GetControllerName(i32 index)
{
    // Keep shared return storage outside the heap reset at each MainPhase.
    static char name[512];
    if (index > controller_names_.NumSubStrings())
        std::snprintf(name, sizeof(name), "%s", "$asc_641960");
    else
        std::snprintf(name, sizeof(name), "%s", controller_names_.SubString(index + 1).get());
    return name;
}

DriverMenu::DriverMenu(i32 id)
    : UIMenu(id), left_(0.3469f), span_(static_cast<f32>(WIDGET_WIDTH + 0.05)),
      top_(0.2833f), height_(0.05f)
{
    AssignName(LOC_TEXT("$asc_641084"));
    InitPlayerSelection();
    SetBstate(0);
}

DriverMenu::~DriverMenu() = default;

void DriverMenu::InitPlayerSelection()
{
    arts_strcpy(placeholder_, "$asc_641098");
    const f32 y = static_cast<f32>(top_ - (WIDGET_HEIGHT + 0.5 * MenuMgr()->field_D4));
    dropdown_ = AddTextDropdown(-1, LOC_TEXT("$asc_64109C"), &selected_, left_, y, WIDGET_WIDTH,
                                height_, names_, 10, 0, 18, [this] { TDPickCB(); }, nullptr);
    SetFocusWidget(-1);

    info_ = new mmTextNode();
    AdoptChild(Ptr<asNode>(info_));
    info_->Init(dropdown_->X, dropdown_->Y + dropdown_->GetScreenHeight(),
                static_cast<f32>(WIDGET_WIDTH - 0.01), 12 * MenuMgr()->field_D4, 12, 1);
    for (i32 i = 0; i < 12; i += 2)
    {
        info_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_6410A4"), 0, 0.01f, 0.03333f * i);
        info_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_6410A4"), 0, 0.06f, 0.03333f * (i + 1));
    }
    info_->SetString(0, LOC_STRING(MM_IDS_365));
    info_->SetString(2, LOC_STRING(MM_IDS_366));
    info_->SetString(4, LOC_STRING(MM_IDS_367));
    info_->SetString(6, LOC_STRING(MM_IDS_368));
    info_->SetString(8, LOC_STRING(MM_IDS_369));

    const f32 row = static_cast<f32>(static_cast<double>(span_) + top_ + 0.05);
    UIBMButton* create = AddBMButton(50, "$asc_6410A8"_xconst, UI_LEFT_MARGIN, row, 4, nullptr, nullptr, -1, 0);
    f32 width, height;
    create->GetHitArea(width, height);
    const f32 step = (WIDGET_WIDTH - width) * 0.5f;
    const f32 middle = UI_LEFT_MARGIN + step;
    AddBMButton(51, "$asc_6410B4"_xconst, middle, row, 4, nullptr, nullptr, -1, 9);
    AddBMButton(52, "$asc_6410C0"_xconst, middle + step, row, 4, nullptr, nullptr, -1, 9);
    AddBMButton(9999, "$asc_6410CC"_xconst, field_60, field_64, 5);
}

void DriverMenu::PreSetup()
{
    SetController(MenuMgr()->GetControllerName(static_cast<i32>(MMSTATE.InputType)));
    SetNetName(MMCURRPLAYER.GetNetName());
}

void DriverMenu::AddPlayer(char* name)
{
    if (count_)
    {
        names_ += "$asc_6410DC";
        names_ += name;
    }
    else
        names_ = name;
    dropdown_->AssignString(names_);
    selected_ = count_++;
}

void DriverMenu::RemoveAllPlayers()
{
    count_ = 0;
}

void DriverMenu::RemovePlayer(char* name)
{
    // Build a bounded replacement using the engine string. The original
    // temporary buffer has no room for the terminator if no entry matches.
    string remaining;
    i32 kept = 0;
    for (i32 i = 1; i <= count_; ++i)
    {
        string entry = names_.SubString(i);
        if (std::strcmp(name, entry.get()) == 0)
            continue;
        if (kept++)
            remaining += "$asc_6410D8";
        remaining += entry.get();
    }
    if (kept == count_)
        return;
    names_ = remaining.get();
    dropdown_->AssignString(names_);
    count_ = kept;
    selected_ = selected_ > 0 ? selected_ - 1 : 0;
}

void DriverMenu::SetPlayerPick(i32 pick)
{
    selected_ = pick;
}

void DriverMenu::TDPickCB()
{
    on_pick_.Call();
}

void DriverMenu::DeleteCB()
{
    on_delete_.Call();
}

void DriverMenu::DisplayDriverInfo(char* rank, char* race, char* vehicle, char* controller,
                                   char* net_name, i32 points)
{
    if (points >= 0)
    {
        char score[12];
        arts_sprintf(score, "$asc_6410E0", points);
        info_->SetString(10, LOC_STRING(MM_IDS_370));
        info_->SetString(11, LOC_TEXT(score));
    }
    else
    {
        info_->SetString(10, LOC_TEXT(""));
        info_->SetString(11, LOC_TEXT(""));
    }
    info_->SetString(1, LOC_TEXT(rank));
    info_->SetString(3, LOC_TEXT(race));
    info_->SetString(5, LOC_TEXT(vehicle));
    SetNetName(net_name);
    SetController(controller);
}

void DriverMenu::SetController(char* controller)
{
    info_->SetString(7, LOC_TEXT(controller));
}

void DriverMenu::SetNetName(char* name)
{
    info_->SetString(9, LOC_TEXT(name ? name : "$asc_6410E4"));
}
"""

LOCALIZATION = r"""
LocString* AngelReadKeyString(u32 key)
{
    // DI_KEYS.DLL is unavailable on wasm. Reuse the SDL key translation
    // and numeric fallback from the supplied input unit.
    static char buffer[64];
    ConvertDItoString(static_cast<i32>(key), buffer, sizeof(buffer));
    return LOC_TEXT(buffer);
}

void MenuManager::LoadRaceNames()
{
    const mmCityInfo* city = CityList()->GetCurrentCity();
    string7C = city && city->CheckpointCount ? city->CheckpointNames.get() : "";
    string9C = city && city->CircuitCount ? city->CircuitNames.get() : "";
    stringA4 = city && city->BlitzCount ? city->BlitzNames.get() : "";
}

void MenuManager::InitGlobalStrings()
{
    // Keep the original list order. Several option menus use the index
    // into these localized strings as the value of the setting.
    const auto fill = [](string& target, u32 first, u32 last)
    {
        target = AngelReadString(first)->Text;
        for (u32 id = first + 1; id <= last; ++id)
        {
            target += "$asc_641900";
            target += AngelReadString(id)->Text;
        }
    };
    fill(string74, MM_IDS_482, MM_IDS_484);
    string6C = string74.get();
    string6C += "$asc_641908";
    string6C += LOC_STR(MM_IDS_485);
    fill(string64, MM_IDS_486, MM_IDS_487);
    fill(controller_names_, MM_IDS_488, MM_IDS_492);
    LoadRaceNames();
    fill(string84, MM_IDS_493, MM_IDS_497);
    fill(string8C, MM_IDS_498, MM_IDS_505);
    string94 = string8C.get();
    string94 += "$asc_64194C";
    string94 += LOC_STR(MM_IDS_506);
    string94 += "$asc_641950";
    string94 += LOC_STR(MM_IDS_507);
    fill(stringAC, MM_IDS_508, MM_IDS_511);
}
"""

NAVIGATION = r"""
void MenuManager::Init(i32 count, i32 flags, char* frame)
{
    menu_camera_ = arnew asCamera();
    menu_camera_->SetView(0.87266463f, 1.25f, 1.0f, 100.0f);
    menu_camera_->bg_color_ = {0, 0, 0};
    menu_camera_->float_80 = 24;
    menu_cs_ = arnew asViewCS();
    menu_cs_->polar_ = {5, 0, 0, 0};
    menu_cs_->AddChild(menu_camera_.get());
    AddChild(menu_cs_.get());

    lamps_ = arnewa asLamp[2];
    lcss_ = arnewa asLinearCS[2];
    lcss_[0].Matrix.m3 = {16, 16, 32};
    lcss_[0].AddChild(&lamps_[0]);
    AddChild(&lcss_[0]);
    lcss_[1].Matrix.m3 = {-100, 100, 100};
    lamps_[0].SetColor({0.2f, 0.2f, 0.4f}, 0.2f);
    lcss_[1].AddChild(&lamps_[1]);
    AddChild(&lcss_[1]);

    SetDefaultBackgroundImage(frame);
    InitCommonStuff(count, flags);
    font_size_12_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_466), Pipe()->GetWidth());
    font_size_14_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_467), Pipe()->GetWidth());
    font_size_16_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_468), Pipe()->GetWidth());
    font_size_20_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_469), Pipe()->GetWidth());
    font_size_24_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_470), Pipe()->GetWidth());
    font_size_32_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_471), Pipe()->GetWidth());
    font_size_48_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_472), Pipe()->GetWidth());
    font_size_64_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_473), Pipe()->GetWidth());
    nav_bar_ = arnew uiNavBar(0);
    AddChild(nav_bar_.get());
}

UIBMButton* UIMenu::AddBMButton(i32 id, aconst char* name, f32 x, f32 y, i32 layout,
                                Callback action, i32* value, i32 choice, i32 sound, Callback switched)
{
    auto button = arnew UIBMButton();
    f32 width = 0, height = 0;
    ScaleWidget(x, y, width, height);
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, width, height))
    {
        x += menu_x_;
        y += menu_y_;
    }
    button->Init(const_cast<char*>(name), x, y, layout, choice >= 0, value, choice < 0 ? 0 : choice,
                 sound, nullptr, action, switched);
    button->GetHitArea(width, height);
    AddWidget(button.get(), name, x, y, width, height, id, nullptr);
    AddChild(button.get());
    return button.release();
}

UIBMLabel* UIMenu::AddBMLabel(i32 id, char* label, string* names, f32 x, f32 y, i32* index)
{
    f32 width = 0, height = 0;
    ScaleWidget(x, y, width, height);
    auto bitmap = arnew UIBMLabel();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, width, height))
    {
        x += menu_x_;
        y += menu_y_;
    }
    bitmap->Init(names, x, y, index);
    AddWidget(bitmap.get(), label, x, y, width, height, id, nullptr);
    AddChild(bitmap.get());
    return bitmap.release();
}

uiNavBar::uiNavBar(i32 id)
    : UIMenu(id), previous_off_(0), option_active_(0)
{
    AssignName(LOC_STRING(MM_IDS_NAVIGATION_BAR));
    option_ = AddBMButton(100, "$asc_641B14"_xconst, 0.65f, 0.005f, 5, nullptr, nullptr, -1, 0);
    auto* help = AddBMButton(102, "$asc_641B20"_xconst, 0.65f, 0.005f, 3, nullptr, nullptr, -1, 0);
    f32 width, height;
    help->GetHitArea(width, height);
    const f32 after_help = 0.65f + width;
    auto* stow = AddBMButton(101, "$asc_641B2C"_xconst, 0.7f, 0.005f, 3, nullptr, nullptr, -1, 0);
    stow->GetHitArea(width, height);
    AddBMButton(103, "$asc_641B38"_xconst, after_help + width, 0.005f, 3, nullptr, nullptr, -1, 0);
    previous_ = AddBMButton(104, "$asc_641B44"_xconst, 0.9f, 0.9f, 5);
    previous_x_ = previous_->X;
    previous_y_ = previous_->Y;
    SetBstate(0);
}

void uiNavBar::SetPrevPos(f32 x, f32 y)
{
    if (x == 0)
        previous_->SetPosition(previous_x_, previous_y_);
    else
        previous_->SetPosition(x, y);
}

void uiNavBar::Update()
{
    if (option_active_)
    {
        if (option_->state_ == 0)
            option_->state_ = 2;
        if (option_->state_ == 1)
            option_->state_ = 3;
    }
    else if (option_->state_ == 2)
        option_->state_ = 0;

    UIMenu* current = MenuMgr()->GetCurrentMenu();
    if (current && current->GetPreviousMenuID() >= 0 && !previous_off_)
        previous_->TurnOn();
    else
        previous_->TurnOff();
    UIMenu::Update();
}

void uiNavBar::Help()
{
    MenuMgr()->Help();
}
"""

REPORTS = r"""
namespace {
Ptr<Stream> OpenLayoutReport(const char* name, const char* expected)
{
    // Only the two fixed layout dumps requested by mmInterface are
    // supported. Use the engine's VFS and propagate failure to the caller.
    if (!name || std::strcmp(name, expected))
        return nullptr;
    string file;
    file.SaveName(expected, 0, "$asc_6415DC", "$asc_6415D4");
    std::printf("Saving file \x60%s'\n", file.get());
    return Ptr<Stream> {arts_fopen(file.get(), "$asc_6415F8")};
}

template <typename... Args>
void WriteLayoutRow(Stream* stream, const char* format, Args... args)
{
    // Allow localization text to grow beyond the old fixed stack buffers.
    const int size = std::snprintf(nullptr, 0, format, args...);
    if (size < 0)
        return;
    std::string line(static_cast<usize>(size) + 1, '\0');
    std::snprintf(line.data(), line.size(), format, args...);
    stream->Write(line.data(), size);
}
}

void MArray::Write(char* name)
{
    auto file = OpenLayoutReport(name, "$asc_6354D0");
    if (!file)
    {
        Errorf("Can't open menu data file '%s'", name ? name : "");
        return;
    }
    constexpr char header[] = "$asc_6415FC\r\n";
    file->Write(header, sizeof(header) - 1);
    for (i32 i = 0; i < MenuMgr()->num_menus_; ++i)
    {
        UIMenu* menu = MenuMgr()->GetMenuAt(i);
        const char* label = menu->menu_name_.get();
        const char* background = menu->background_name_.get();
        f32 x, y, width, height;
        menu->GetDimensions(x, y, width, height);
        const double w = Pipe()->GetWidth(), h = Pipe()->GetHeight();
        WriteLayoutRow(file.get(), "$asc_641630\r\n", label ? label : "$asc_641620",
                       background ? background : "$asc_641628", menu->GetMenuID(),
                       static_cast<i32>(x*w), static_cast<i32>(y*h),
                       static_cast<i32>(width*w), static_cast<i32>(height*h));
    }
}

void WArray::Write(char* name)
{
    auto file = OpenLayoutReport(name, "$asc_6354C4");
    if (!file)
    {
        Errorf("Can't open widget data file '%s'", name ? name : "");
        return;
    }
    constexpr char header[] = "$asc_641714\r\n";
    file->Write(header, sizeof(header) - 1);
    if (auto* nav = MenuMgr()->GetNavBar())
        DumpMenu(file.get(), nav);
    for (i32 i = 0; i < MenuMgr()->num_menus_; ++i)
        DumpMenu(file.get(), MenuMgr()->GetMenuAt(i));
}

void WArray::DumpMenu(Stream* stream, UIMenu* menu)
{
    const char* name = menu->menu_name_.get();
    if (!name)
        name = "$asc_641764";
    for (i32 i = 0; i < menu->GetWidgetCount(); ++i)
    {
        uiWidget* widget = menu->GetWidget(i);
        std::string label = widget->Label && *widget->Label ? widget->Label : "$asc_641774";
        if (auto end = label.find('\n'); end != std::string::npos)
            label.resize(end);
        const double w = Pipe()->GetWidth(), h = Pipe()->GetHeight();
        const i32 x = static_cast<i32>(w * widget->X + 0.5);
        const i32 y = static_cast<i32>(h * widget->Y + 0.5);
        const i32 width  = widget->field_6C ? 0 : static_cast<i32>(w * widget->Width + 0.5);
        const i32 height = widget->field_6C ? 0 : static_cast<i32>(h * widget->Height + 0.5);
        if (const char* description = widget->ReturnDescription())
            WriteLayoutRow(stream, "$asc_64177C\r\n", name, menu->GetMenuID(), label.c_str(),
                           i, x, y, width, height, description);
        else
            WriteLayoutRow(stream, "$asc_64179C\r\n", name, menu->GetMenuID(), label.c_str(),
                           i, x, y, width, height);
    }
}
"""

COMMON_UI = r"""
void MenuManager::AllocateMenuSwitchAudio()
{
    if (ui_sounds_)
        return;
    static char names[][16] = {"$asc_6419E8", "$asc_6419F4", "$asc_641A00", "$asc_641A0C",
                              "$asc_641A14", "$asc_641A1C", "$asc_641A2C"};
    constexpr f32 volume[] = {0.93f, 0.9f, 0.9f, 0.9f, 0.87f, 0.87f, 0.84f};
    ui_sounds_ = arnew AudSound(AudSound::GetSoft2DFlags(), 7, -1);
    for (i32 i = 0; i < 7; ++i)
    {
        ui_sounds_->Load(names[i], i);
        ui_sounds_->SetVolume(volume[i], -1);
    }
}

Vector4& MenuManager::GetFGColor(i32 state)
{
    static Vector4 color;
    if (is_3D_)
    {
        switch (state)
        {
            case 0: case 1: color = {1, 1, 1, 1}; break;
            case 5: color = {0.35f, 0.35f, 0.35f, 1}; break;
            default: color = {238.0f / 255, 1, 33.0f / 255, 1}; break;
        }
    }
    else
    {
        switch (state)
        {
            case 0: case 2: color = {1, 1, 1, 1}; break;
            case 1: color = {0.1f, 0.1f, 0.1f, 1}; break;
            case 4: color = {1, 1, 0, 1}; break;
            default: color = {1, 0, 0, 1}; break;
        }
    }
    return color;
}

uiWidget* UIMenu::MouseHitCheck(i32 button, f32 x, f32 y)
{
    if (!IsNodeActive())
        return nullptr;
    const auto hit = [=](uiWidget* widget) {
        if (!widget->Enabled || !(x > widget->MinX && x < widget->MaxX &&
                                  y > widget->MinY && y < widget->MaxY))
            return false;
        widget->MouseButton = button;
        widget->MouseX = x;
        widget->MouseY = y;
        widget->MouseHit = 1;
        return true;
    };
    if (MenuMgr()->HasFocusedWidget())
    {
        // Focus registers a separate capture rectangle. It consumes the
        // coordinates without returning a regular widget to the pointer.
        hit(MenuMgr()->GetActiveWidget());
        return nullptr;
    }
    for (i32 i = 0; i < widget_count_; ++i)
        if (hit(widgets_[i]))
            return widgets_[i];
    return nullptr;
}
"""

HOST_UI = r"""
// The original Win32 window and process operations remain native-only.
// Browser builds use the same live control bindings and SDL devices as the game.
#if defined(__EMSCRIPTEN__)
void mm1DrivingHelp();
void mm1CenterStick();
extern "C" int mm1BrowserReportsOffline();
#else
ARTS_IMPORT ulong ARTS_STDCALL HelpWatcher(void*);
ARTS_IMPORT ulong ARTS_STDCALL CalibrateWatcher(void*);
#endif
extern "C" {
extern void* volatile sym_705990;
extern void* volatile sym_7058B4;
i32 ARTS_STDCALL TerminateProcess(void*, u32);
void* ARTS_STDCALL CreateThread(void*, usize, ulong (ARTS_STDCALL*)(void*), void*, u32, ulong*);
i32 ARTS_STDCALL CloseHandle(void*);
i32 ARTS_STDCALL ShowWindow(HWND__*, i32);
HWND__* ARTS_STDCALL SetActiveWindow(HWND__*);
HWND__* ARTS_STDCALL SetFocus(HWND__*);
i16 ARTS_STDCALL GetAsyncKeyState(i32);
}

#if !defined(__EMSCRIPTEN__)
namespace {
void StartMenuWatcher(void* volatile& previous, ulong (ARTS_STDCALL* watcher)(void*))
{
    if (void* running = previous)
    {
        if (!TerminateProcess(running, 0) && previous == running)
        {
            Errorf("The active menu helper could not be stopped");
            return;
        }
        // Yield through the engine timer so focus events remain responsive.
        // Another action may replace the helper while this wait is suspended.
        while (previous == running)
            Timer::Sleep(100);
        if (previous)
            return;
    }
    ulong id;
    void* thread = CreateThread(nullptr, 0, watcher, nullptr, 0, &id);
    if (!thread)
    {
        Errorf("Unable to start the selected menu helper");
        return;
    }
    CloseHandle(thread);
    ShowWindow(hwndMain, 6);
}
}
#endif

// game.asm 203905–203963. The original calibration program still needs
// a Windows host that provides CalibrateWatcher and the process APIs.
void ControlSetup::LaunchJoyCpl()
{
#if defined(__EMSCRIPTEN__)
    mm1CenterStick();
    eqEventHandler::SuperQ->Update(0);
#else
    StartMenuWatcher(sym_7058B4, CalibrateWatcher);
    Displayf("$asc_640D6C");
    eqEventHandler::SuperQ->Update(0);
    SetActiveWindow(hwndMain);
    ::SetFocus(hwndMain);
    Displayf("$asc_640D84");
#endif
}

void MenuManager::Help()
{
#if defined(__EMSCRIPTEN__)
    mm1DrivingHelp();
#else
    StartMenuWatcher(sym_705990, HelpWatcher);
    Displayf("$asc_641A58");
    eqEventHandler::SuperQ->Update(0);
    SetActiveWindow(hwndMain);
    ::SetFocus(hwndMain);
    eqEventHandler::SuperQ->Update(0);
    Displayf("$asc_641A70");
    Displayf("$asc_641A88", static_cast<i32>(GetAsyncKeyState(EQ_VK_CONTROL)));
#endif
}

void uiNavBar::Minimize()
{
    Displayf("$asc_641B50", 60);
    ShowWindow(hwndMain, 6);
    Displayf("$asc_641B60");
    eqEventHandler::SuperQ->Update(0);
    Displayf("$asc_641B78");
}
"""

UPDATE = r"""
ARTS_IMPORT bool IsModemDialin();
ARTS_IMPORT ulong ARTS_STDCALL ZoneWatcher(void*);
extern "C" {
extern void* volatile sym_6A6EC0;
i32 ARTS_STDCALL MessageBoxA(HWND__*, const char*, const char*, u32);
}

void mmInterface::Update()
{
    if (NETMGR.InLobby())
    {
        UpdateLobby();
        return;
    }

    MenuManager* mgr = MenuMgr();
    mgr->CheckInput();
    // The original dispatches using the selected ID sampled before
    // navigation. MenuState is queried again after each possible change.
    const i32 id = mgr->CurrentMenuSelected();
    const auto back = [mgr] { return mgr->MenuState(-1) == 1; };
    const auto action = [mgr] { return mgr->MenuState(-1) == 4; };
    const auto previous = [this, mgr](i32 fallback) {
        const i32 target = mgr->GetPreviousMenu();
        if (target > 0)
            Switch(target, 0);
        else if (fallback)
            Switch(fallback, 1);
    };
    const auto options = [this](i32 which) -> OptionsBase* {
        switch (which)
        {
            case IDM_AUDIO: return MenuAudioOptions;
            case IDM_GRAPHICS: return MenuGraphicsOptions;
            case IDM_CONTROLS: return MenuControlSetup;
            default: return nullptr;
        }
    };
    const auto show_environment = [mgr, this](RaceMenuBase* menu, i32 multi) {
        if (menu->IsEnvEnabled())
        {
            DlgRaceEnvironment->SetMultiRaceOptions(multi);
            mgr->OpenDialog(IDD_RENV);
            menu->ClearAction();
        }
    };
    const auto dial_notice = [](u32 message) {
#if defined(__EMSCRIPTEN__)
        // This notice concerns the Windows autodial option only.
        // Browsers do not own the host's dial-up or modem configuration.
        (void) message;
        if (mm1BrowserReportsOffline())
            MessageBoxA(nullptr, "The browser reports that you are offline. Check your connection.", APPTITLE, 0);
#else
        if (IsModemDialin())
        {
            ShowWindow(hwndMain, 6);
            MessageBoxA(nullptr, AngelReadString(message)->Text, APPTITLE, 0);
        }
#endif
    };

    uiNavBar* nav = mgr->GetNavBar();
    if (nav && nav->GetState() == 4)
    {
        switch (nav->GetWidgetID())
        {
            case 100:
                if (id == IDM_VEHICLE)
                    MenuVehicle->SetShowcaseFlag();
                if (id != IDM_OPTIONS)
                {
                    if (mgr->GetCurrentMenu()->IsAnOptionMenu())
                    {
                        if (auto* current = options(id))
                            current->CancelAction();
                        Switch(IDM_OPTIONS, 0);
                    }
                    else
                        Switch(IDM_OPTIONS, 1);
                }
                nav->ClearToolTip();
                break;
            case 101: nav->Minimize(); break;
            case 102: nav->Help(); break;
            case 103: mgr->OpenDialog(IDD_QUIT); break;
            case 104:
            {
                const i32 target = mgr->GetPreviousMenu();
                nav->ClearAction();
                if (id == IDM_VEHICLE)
                    MenuVehicle->CurrentVehicleIsLocked();
                if (target > 0)
                    Switch(target, 0);
                break;
            }
        }
        nav->ClearAction();
    }

    UIMenu* dialog = mgr->GetDialogMenu();
    switch (id)
    {
        case IDM_MAIN:
            if (back())
                Switch(IDD_QUIT, 1);
            if (action())
            {
                switch (MenuMain->GetWidgetID())
                {
                    case 100:
                        MenuVehicle->SetSubMenu(0);
                        Switch(IDM_VEHICLE, 1);
                        break;
                    case 101: Switch(IDM_DRIVER, 1); break;
                    case 102: Switch(IDM_NET_SELECT, 1); break;
                    case 103: NETMGR.SetState(2); Switch(IDM_NET_SELECT, 1); break;
                    case 104: NETMGR.SetState(1); Switch(IDM_NET_SELECT, 1); break;
                    case 105:
                        mgr->PlayRecordsSound();
                        mgr->OpenDialog(IDD_HOFF);
                        MenuMain->ClearAction();
                        break;
                    case 106: Switch(IDD_QUIT, 1); break;
                    case 107: Switch(IDM_CNR, 1); break;
                }
            }
            break;

        case IDM_DRIVER:
            if (back())
                Switch(IDM_MAIN, 0);
            if (action())
            {
                switch (MenuDriver->GetWidgetID())
                {
                    case 50:
                        mgr->OpenDialog(PlayerDir.GetNumPlayers() < 18 ? IDD_NEWP : IDD_PLIM);
                        MenuDriver->ClearAction();
                        break;
                    case 51:
                        mgr->OpenDialog(MenuDriver->count_ > 1 ? IDD_DELP : IDD_LASTP);
                        break;
                    case 52:
                        mgr->OpenDialog(IDD_DREC);
                        MenuDriver->ClearAction();
                        break;
                    case 9999: Switch(IDM_RACE, 1); break;
                }
            }
            break;

        case IDM_RACE:
            if (back())
                Switch(IDM_DRIVER, 1);
            if (action())
            {
                switch (MenuRace->GetWidgetID())
                {
                    case 7: show_environment(MenuRace, 0); break;
                    case 8:
                        if (CityList()->NumCities > 1)
                            mgr->OpenDialog(IDD_CENV);
                        break;
                    case 9999:
                        MenuVehicle->SetSubMenu(0);
                        Switch(IDM_VEHICLE, 1);
                        break;
                }
            }
            break;

        case IDM_VEHICLE:
        {
            const bool multi = MMSTATE.NetworkStatus != 0;
            if (back())
            {
                const i32 target = mgr->GetPreviousMenu();
                if (target > 0)
                    Switch(target, 0);
                else if (multi)
                {
                    NETMGR.DestroyPlayer();
                    NETMGR.Disconnect();
                    Switch(IDM_NET_SELECT, 1);
                }
                else
                    Switch(IDM_RACE, 1);
            }
            if (!action())
                break;
            const i32 button = MenuVehicle->GetWidgetID();
            if (button == 50)
                Switch(IDM_SHOWCASE, 1);
            else if (button == 9999)
            {
                if (!multi)
                    MMSTATE.NetworkStatus = 0;
                if (MenuVehicle->CurrentVehicleIsLocked())
                    ShowLockedVehicleMessage();
                else if (!multi)
                    BeDone();
                else if (NETMGR.InSession())
                    MultiStartGame();
                else if (CreateSession())
                {
                    CreatePlayer(1);
                    MultiStartGame();
                }
                else
                {
                    Errorf("$asc_6355B8");
                    NETMGR.Disconnect();
                    Switch(IDM_NET_SELECT, 1);
                }
            }
            break;
        }

        case IDM_ABOUT:
        case IDM_SHOWCASE:
            if (back() || action())
                previous(id == IDM_ABOUT ? IDM_OPTIONS : IDM_VEHICLE);
            break;

        case IDM_OPTIONS:
            if (back())
                previous(0);
            else if (action())
            {
                switch (MenuOptions->GetWidgetID())
                {
                    case 100: Switch(IDM_AUDIO, 1); break;
                    case 101: Switch(IDM_CONTROLS, 1); break;
                    case 102: Switch(IDM_GRAPHICS, 1); break;
                    case 103: Switch(IDM_ABOUT, 1); break;
                }
            }
            break;

        case IDM_CONTROLS:
        case IDM_AUDIO:
            if (MenuControlSetup->warning_ == 1)
                mgr->OpenDialog(IDD_CTRL);
            else if (MenuControlSetup->warning_ == 2)
                mgr->OpenDialog(IDD_XASSIGN);
            [[fallthrough]];
        case IDM_GRAPHICS:
            if (back())
            {
                options(id)->CancelAction();
                Switch(IDM_OPTIONS, 0);
            }
            else if (action())
            {
                const i32 button = mgr->GetCurrentMenu()->GetWidgetID();
                if (button == 502)
                    mgr->OpenDialog(IDD_ODEF);
                else if (button == 500 || button == 501)
                {
                    if (MMCURRPLAYER.Loaded)
                    {
                        if (button == 501)
                        {
                            if (id == IDM_AUDIO) PlayerCfg.GetAudio();
                            if (id == IDM_GRAPHICS) PlayerCfg.GetGraphics();
                            if (id == IDM_CONTROLS) PlayerCfg.GetControls();
                            PlayerCfg.Save(MMCURRPLAYER.GetFileName(), true);
                        }
                        else
                        {
                            if (id == IDM_AUDIO) PlayerCfg.SetAudio();
                            if (id == IDM_GRAPHICS) PlayerCfg.SetGraphics();
                            if (id == IDM_CONTROLS) PlayerCfg.SetControls();
                        }
                    }
                    Switch(IDM_OPTIONS, 0);
                }
            }
            break;

        case IDD_ZONE:
            if (dialog->GetState() == 4 && dialog->GetWidgetID() == 100)
            {
                NETMGR.WaitForLobbyConnection(0);
                MenuNetSelect->ClearAction();
                mgr->CloseDialog();
                ActiveFlag &= ~2;
            }
            else
                NETMGR.PollLobby();
            break;

        case IDM_NET_SELECT:
            if (NeedsRefresh)
                RefreshSessions();
            if (action())
            {
                switch (mgr->GetCurrentMenu()->GetWidgetID())
                {
                    case 100: case 101: case 102: case 103: case 104:
                        MenuNetSelect->DisableSessions();
                        if (NeedsRefresh)
                        {
                            NETMGR.Disconnect();
                            NeedsRefresh = 0;
                        }
                        MenuNetSelect->SetDescription(LOC_TEXT(JoinOrHostGame));
                        break;
                    case 105:
                    {
                        const i32 protocol = MenuNetSelect->protocol_;
                        if (protocol == 103)
                        {
                            mgr->OpenDialog(IDD_SERIAL);
                            MenuNetSelect->ClearAction();
                            break;
                        }
                        if (protocol)
                        {
                            bool ready = true;
                            if (protocol == 104)
                            {
                                ready = SetProtocol2() != 0;
                                if (!ready)
                                {
                                    NETMGR.Disconnect();
                                    InitProtocols();
                                }
                            }
                            else
                            {
                                if (protocol == 101 || protocol == 102)
                                    dial_notice(MM_IDS_106);
                                SetProtocol();
                            }
                            if (ready)
                            {
                                NETMGR.StopSessionsAsynch();
                                Switch(IDM_HOST_RACE, 1);
                            }
                        }
                        MenuNetSelect->SetDescription(LOC_TEXT(""));
                        break;
                    }
                    case 106:
                        MenuNetSelect->SetDescription(LOC_TEXT(""));
                        switch (MenuNetSelect->protocol_)
                        {
                            case 102:
                                mgr->OpenDialog(IDD_TCP);
                                MenuNetSelect->ClearAction();
                                break;
                            case 103:
                                mgr->OpenDialog(IDD_SERIAL);
                                MenuNetSelect->ClearAction();
                                break;
                            case 104:
                                NETMGR.Disconnect();
                                JoinModem();
                                break;
                            default: MenuNetSelect->ProtocolBack(); break;
                        }
                        break;
                    case 108:
#if defined(__EMSCRIPTEN__)
                        MessageBoxA(nullptr, "The Zone launcher requires the Windows version of the game.",
                            "Multiplayer", 0);
                        MenuNetSelect->ClearAction();
#else
                        if (NeedsRefresh)
                        {
                            NETMGR.Disconnect();
                            NeedsRefresh = 0;
                        }
                        mgr->OpenDialog(IDD_ZONE);
                        NETMGR.WaitForLobbyConnection(1);
                        StartMenuWatcher(sym_6A6EC0, ZoneWatcher);
                        ActiveFlag |= 2;
                        eqEventHandler::SuperQ->Update(0);
                        MenuNetSelect->ClearAction();
#endif
                        break;
                }
            }
            else if (back())
            {
                NeedsRefresh = 0;
                NETMGR.Disconnect();
                Switch(IDM_MAIN, 0);
            }
            break;

        case IDD_LOCKED:
        case IDD_RENV:
            if (dialog->GetState() == 1 || (dialog->GetState() == 4 &&
                (dialog->GetWidgetID() == 100 || dialog->GetWidgetID() == 101)))
                mgr->CloseDialog();
            break;

        case IDD_PASSWORD:
        case IDD_TCP:
            // The original dialogs put their submit flag in the last word.
            // The controller forwards actions only. The dialog and session
            // implementations retain all input handling.
            if (dialog->GetState() == 4)
            {
                const bool tcp = id == IDD_TCP;
                u8* fields = tcp ? DlgTCPIP->gapC0 : DlgPassword->gapC0;
                i32 submitted;
                std::memcpy(&submitted, fields + 0x28, sizeof(submitted));
                if (submitted != 1 && dialog->GetWidgetID() != 101)
                {
                    if (dialog->GetWidgetID() == 102)
                    {
                        mgr->CloseDialog();
                        if (tcp)
                            MenuNetSelect->ClearProtocol();
                    }
                }
                else if (tcp)
                {
                    MenuNetSelect->SetIPAddress(reinterpret_cast<char*>(fields));
                    dial_notice(MM_IDS_107);
                    MenuNetSelect->IPAddressCallback();
                    mgr->CloseDialog();
                    MenuNetSelect->ShowTCPIPNetSessions();
                }
                else
                {
                    mgr->CloseDialog();
                    switch (JoinPasswordSession(MenuNetSelect->GetSessionID()))
                    {
                        case 2: mgr->OpenDialog(IDD_BADPASS); break;
                        case 1: JoinGame(); break;
                        case 0:
                            NETMGR.CloseSession();
                            NETMGR.Disconnect();
                            break;
                    }
                }
            }
            else if (dialog->GetState() == 1)
            {
                mgr->CloseDialog();
                MenuNetSelect->ClearProtocol();
            }
            break;

        case IDD_ODEF:
            if (dialog->GetState() == 4 && dialog->GetWidgetID() == 100)
            {
                if (auto* current = options(mgr->GetCurrentMenu()->GetMenuID()))
                    current->ResetDefaultAction();
                mgr->CloseDialog();
            }
            else if (dialog->GetState() == 1 || (dialog->GetState() == 4 && dialog->GetWidgetID() == 101))
                mgr->CloseDialog();
            break;

        case IDD_DUPP:
            if (dialog->GetState() == 4 || dialog->GetState() == 1)
            {
                mgr->CloseDialog();
                mgr->OpenDialog(IDD_NEWP);
            }
            break;
        case IDD_LASTP:
        case IDD_PLIM:
            if (dialog->GetState() == 4 || dialog->GetState() == 1)
                mgr->CloseDialog();
            break;
        case IDD_BADPASS:
            if (dialog->GetState() == 4)
            {
                mgr->CloseDialog();
                mgr->OpenDialog(IDD_PASSWORD);
            }
            else if (dialog->GetState() == 1)
                mgr->CloseDialog();
            break;
        case IDD_SERIAL:
            if (dialog->GetState() == 4 && dialog->GetWidgetID() == 101)
            {
                mgr->CloseDialog();
                MenuNetSelect->BuildComs();
                if (MenuNetSelect->GetHostJoin() == 201)
                    JoinSerial();
                else if (MenuNetSelect->GetHostJoin() == 200)
                {
                    if (SetProtocol2())
                        Switch(IDM_HOST_RACE, 1);
                    else
                    {
                        NETMGR.Disconnect();
                        InitProtocols();
                    }
                }
                MenuNetSelect->ClearAction();
                MenuNetSelect->SetDescription(LOC_TEXT(JoinOrHostGame));
            }
            else if (dialog->GetState() == 1 || (dialog->GetState() == 4 && dialog->GetWidgetID() == 102))
            {
                mgr->CloseDialog();
                MenuNetSelect->ClearProtocol();
            }
            break;
        case IDD_NEWP:
            if (dialog->GetState() == 4)
            {
                const i32 widget = dialog->GetWidgetID();
                if ((widget == 200 && !dialog->action_source_) || widget == 201 || widget == 202)
                    mgr->CloseDialog();
            }
            else if (dialog->GetState() == 1)
                mgr->CloseDialog();
            break;
        case IDD_RETRIEVE:
            if (dialog->GetState() == 4 && dialog->GetWidgetID() == 100)
            {
                NETMGR.DestroyPlayer();
                NETMGR.CloseSession();
            }
            else if (dialog->GetState() == 1)
            {
                NETMGR.DestroyPlayer();
                NETMGR.Disconnect();
            }
            else
                break;
            mgr->CloseDialog();
            mgr->Switch(IDM_NET_SELECT);
            break;
        case IDD_DREC:
        case IDD_HOFF:
            if (dialog->GetState() == 1 || (dialog->GetState() == 4 && dialog->GetWidgetID() == 100))
                mgr->CloseDialog();
            break;
        case IDD_CENV:
            if (dialog->GetState() == 4 && dialog->GetWidgetID() == 101)
            {
                if (mgr->underlay_menu_ == MenuHostRace)
                    MenuHostRace->CityChange();
                else
                    MenuRace->CityChange();
                mgr->CloseDialog();
            }
            else if (dialog->GetState() == 1 || (dialog->GetState() == 4 && dialog->GetWidgetID() == 100))
                mgr->CloseDialog();
            break;
        case IDD_DELP:
        case IDD_QUIT:
            if (dialog->GetState() == 4 && dialog->GetWidgetID() == 100)
            {
                if (id == IDD_DELP)
                {
                    MenuDriver->DeleteCB();
                    mgr->CloseDialog();
                }
                else
                {
                    MMSTATE.Shutdown = 1;
                    MMSTATE.GameState = mmGameState::Menus;
                }
            }
            else if (dialog->GetState() == 1 || (dialog->GetState() == 4 && dialog->GetWidgetID() == 101))
                mgr->CloseDialog();
            break;
        case IDD_XASSIGN:
        case IDD_CTRL:
            if (dialog->GetState() == 4 && id == IDD_CTRL && dialog->GetWidgetID() == 100)
            {
                MenuControlSetup->VerifyBadAssignment();
                mgr->CloseDialog();
            }
            else if (dialog->GetState() == 1 || (dialog->GetState() == 4 &&
                     (id == IDD_XASSIGN || dialog->GetWidgetID() == 101)))
            {
                MenuControlSetup->CancelBadAssignment();
                mgr->CloseDialog();
            }
            break;

        case IDM_HOST_RACE:
            if (action())
            {
                switch (mgr->GetCurrentMenu()->GetWidgetID())
                {
                    case 7: show_environment(MenuHostRace, 1); break;
                    case 8: mgr->OpenDialog(IDD_CENV); break;
                    case 1000:
                        if (MMSTATE.GameMode == mmGameMode::Checkpoint || MMSTATE.GameMode == mmGameMode::Circuit ||
                            MMSTATE.GameMode == mmGameMode::Blitz)
                        {
                            if (CreateSession())
                            {
                                CreatePlayer(1);
                                MenuNetArena->PostHostSettings();
                                MenuNetArena->SetHost(1);
                                Switch(IDM_NET_ARENA, 1);
                            }
                            else
                            {
                                Errorf("$asc_6355D0");
                                NETMGR.DestroyPlayer();
                                NETMGR.Disconnect();
                                Switch(IDM_NET_SELECT, 0);
                            }
                        }
                        if (MMSTATE.GameMode == mmGameMode::CnR)
                        {
                            MenuCRSettings->ResetPlayerRecord();
                            Switch(IDM_CNR, 1);
                            MenuCRSettings->SetHost(1);
                        }
                        else if (MMSTATE.GameMode == mmGameMode::Cruise)
                        {
                            MMSTATE.NetworkStatus = 1;
                            Switch(IDM_VEHICLE, 1);
                        }
                        break;
                }
            }
            if (back())
            {
                NETMGR.Disconnect();
                NeedsRefresh = 0;
                Switch(IDM_NET_SELECT, 1);
            }
            break;

        case IDM_NET_ARENA:
            if (action())
            {
                if (MenuNetArena->GetWidgetID() == 100)
                {
                    MenuVehicle->SetSubMenu(1);
                    Switch(IDM_VEHICLE, 1);
                }
                else if (MenuNetArena->GetWidgetID() == 9999)
                {
                    if (NETMGR.IsHost())
                    {
                        NETMGR.SealSession();
                        SendMsg(505);
                        NETMGR.GetPlayers(nullptr);
                        MultiStartGame();
                        BeDone();
                    }
                    else
                    {
                        LobbyStatus = !LobbyStatus;
                        SendReadyStatus();
                        MenuNetArena->SetReady(NETMGR.LocalPlayerID(), LobbyStatus);
                        MenuNetArena->ClearAction();
                    }
                }
            }
            else if (back())
                Switch(IDM_NET_SELECT, 0);
            break;

        case IDM_CNR:
            if (action())
            {
                if (MenuCRSettings->GetWidgetID() == 100)
                {
                    MenuVehicle->SetSubMenu(1);
                    Switch(IDM_VEHICLE, 1);
                }
                else if (MenuCRSettings->GetWidgetID() == 101)
                {
                    if (!MenuCRSettings->host_)
                        MultiStartGame();
                    else if (CreateSession())
                    {
                        CreatePlayer(1);
                        MultiStartGame();
                    }
                    else
                    {
                        Errorf("$asc_6355E8");
                        NETMGR.Disconnect();
                        Switch(IDM_NET_SELECT, 1);
                    }
                }
            }
            if (back())
            {
                PlayerResolveCars();
                if (VehList()->GetVehicleInfo(MMSTATE.CarName)->IsLocked)
                    GetUnlockedCar();
                const i32 target = mgr->GetPreviousMenu();
                Switch(target > 0 ? target : IDM_MAIN, 0);
            }
            else if (action() && mgr->GetCurrentMenu()->GetWidgetID() == 101)
                MultiStartGame();
            break;

        default:
            if (back())
                previous(0);
            break;
    }

    if (NETMGR.InSession())
        for (i32 i = 0; i < 20; ++i)
            NETMGR.Update();
}
"""
