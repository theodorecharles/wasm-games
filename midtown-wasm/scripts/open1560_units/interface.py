"""Standalone Open1560 UI code from the supplied 1560 disassembly and sources.

The controller constructor is staged separately by launcher.py.
Popup audio uses the original cached flag and external calls.
"""

import hashlib
import re


SOURCES = ("mmui/pu_menu.cpp", "mmui/pu_key.cpp", "mmui/pu_main.cpp", "mmui/pu_results.cpp",
           "mmwidget/mstore.cpp", "mmwidget/wstore.cpp", "mmwidget/label.cpp",
           "mmwidget/navbar.cpp", "mmwidget/textfield.cpp", "mmwidget/textdrop.cpp")


def _pu_control(source):
    # Constructor and destructor both address the ControlBase subobject at
    # retail offset C0, immediately following PUMenuBase.
    marker = 'u8 gapC0[0x18];'
    if source.count(marker) != 1 or source.count('#include "pu_menu.h"') != 1:
        raise ValueError("Unsupported PUControl layout")
    return source.replace('#include "pu_menu.h"', '#include "pu_menu.h"\n#include "controlbase.h"').replace(
        marker, 'ControlBase controls_;\n    i32 input_type_;')


def _race_menu(source):
    # B8..C4 are the four mask setters on the common 0x90-byte retail menu base.
    marker = 'u8 gap90[0xF00];'
    if source.count(marker) != 1:
        raise ValueError("Unsupported RaceMenuBase layout")
    source = source.replace('#include "mmwidget/menu.h"', '#include "mmwidget/menu.h"\n#include "mmcityinfo/state.h"\n#include "mmcityinfo/racedata.h"')
    return source.replace(marker, """i32 host_;
    i32 race_type_;
    i32 mode_index_;
    u8 gap9C[4];
    i32 opponent_index_;
    i32 max_players_;
    i32 time_index_;
    i32 weather_index_;
    i32 lap_index_;
    i32 field_B4;
    i32 progress_mask_;
    i32 blitz_mask_;
    i32 checkpoint_mask_;
    i32 circuit_mask_;
    char session_name_[40] {};
    Callback on_city_setup_;
    UITextDropdown* race_list_;
    uiWidget* lap_widget_;
    uiWidget* blitz_widget_;
    uiWidget* opponent_widget_;
    Ptr<UIBMButton*[]> mode_buttons_;
    u8 gap118[4];
    UIBMButton* environment_;
    UIBMButton* city_button_;
    u8 gap124[8];
    UIIcon* race_icon_;
    UISlider* traffic_slider_;
    UISlider* cop_slider_;
    UISlider* ped_slider_;
    uiWidget* team_widget_;
    uiWidget* limit_widget_;
    mmRaceData checkpoint_;
    mmRaceData blitz_;
    mmRaceData circuit_;
    Ptr<class mmTextNode> race_text_;
    UIIcon* bracket_icons_[8] {};
    UIIcon* opponent_icon_;
    UIIcon* lap_icon_;
    UIIcon* blitz_icon_;""")


def _manager(source):
    marker = 'class MenuManager final : public asNode\n{'
    if source.count(marker) != 1:
        raise ValueError("Unsupported MenuManager layout")
    camera = 'return menu_camera_.get();'
    if source.count(camera) != 1:
        raise ValueError("Unsupported MenuManager camera")
    source = source.replace(camera, 'return popup_camera_ ? popup_camera_ : menu_camera_.get();')
    # SetDefaultBackgroundImage(nullptr) clears the borrowed raw pointer.
    # Keep the original allocation owned even when that happens.
    storage = '    bool widget_snap_;'
    if source.count(storage) != 1:
        raise ValueError("Unsupported MenuManager standalone fields")
    source = source.replace(storage, storage + '\n    Ptr<char[]> background_storage_;\n    asCamera* popup_camera_ {};\n    bool borrows_popup_menus_ {};')
    friends = ("mmInterface", "DriverMenu", "RaceMenuBase", "GraphicsOptions", "mmPopup",
               "PUChat", "PUControl", "PUGraphics", "mmSlider", "UIBMButton", "UIMenu",
               "Dialog_NewPlayer", "Dialog_HallOfFame", "Dialog_DriverRec", "Dialog_TCPIP", "UICompositeScroll",
               "mmCompDRecord", "mmCompRaceRecord", "WArray", "MArray",
               "UISlider", "UITextDropdown", "UITextField", "CRSettings", "mmCompCRPlayer", "ControlSetup", "AudioOptions",
               "UICWArray", "UIControlWidget", "UITextRoller2", "NetArena", "NetSelectMenu", "VehicleSelectBase")
    return source.replace(marker, marker + "".join(f"\n    friend class {name};" for name in friends))


def _popup_fields(source, fields):
    marker = 'u8 gapC0[0x68];'
    if source.count(marker) != 1:
        raise ValueError("Unsupported popup layout")
    return source.replace(marker, fields)


def _debug(source):
    return _popup_fields(source, """Callback on_record_;
    char comment_[80];
    UITextField* field_;""")


def _chat(source):
    return _popup_fields(source, """char message_[80] {};
    UITextField* field_;
    Callback on_chat_;""")


def _manager_source(source):
    marker = '    menu_camera_ = nullptr;'
    if source.count(marker) != 1 or 'popup_camera_' in source:
        raise ValueError("Unsupported MenuManager::Kill")
    return source.replace(marker, marker + '\n    popup_camera_ = nullptr;')


def _popup_source(source):
    marker = 'mmPopup::~mmPopup() = default;'
    if source.count(marker) != 1:
        raise ValueError("Unsupported mmPopup destructor")
    return source.replace(marker, '// The standalone destructor clears the current popup reference.')


def _layout_table(source, keys):
    marker = 'u8 gap0[0xC];'
    if source.count(marker) != 1 or source.count('#pragma once') != 1:
        raise ValueError("Unsupported layout table")
    source = source.replace('#pragma once', '#pragma once\n\n#include "vector7/vector4.h"')
    return source.replace(marker, 'struct Entry { ' + keys + """ Vector4 pos; };
    Ptr<Entry[]> entries_;
    i32 max_ {};
    i32 count_ {};""")


def _menu_table(source):
    return _layout_table(source, 'i32 menu;')


def _widget_table(source):
    return _layout_table(source, 'i32 menu; i32 widget;')


def _roster(source):
    marker = 'u8 gapC0[0x180];'
    if source.count(marker) != 1:
        raise ValueError("Unsupported popup roster")
    return source.replace(marker, """Ptr<UIButton*[]> buttons_;
    char names_[8][40] {};
    u32 players_[8] {};
    i32 count_ {};
    i32 field_228 {};
    Callback on_boot_;""")


def _control_base(source):
    marker = "u8 gap0[0x14];"
    if source.count(marker) != 1:
        raise ValueError("Unsupported ControlBase layout")
    source = source.replace("struct ControlBase", "class UISlider;\n\nstruct ControlBase")
    return source.replace(marker, """f32 sensitivity_;
    UISlider* feedback_;
    UISlider* road_;
    UISlider* steering_;
    UISlider* dead_zone_;""")


def _audio_menu(source):
    dtor = '~PUAudioOptions() override = default;'
    end = '    ARTS_IMPORT void SetWaveVolume();'
    if source.count(dtor) != 1 or source.count(end) != 1:
        raise ValueError("Unsupported audio options menu")
    source = source.replace(dtor, '~PUAudioOptions() override;')
    return source.replace(end, end + """

private:
    Ptr<mmPlayerConfig> saved_config_;
    u32 stereo_mask_;""")


def _text_drop(source):
    marker = """    offset_field(0x9C, TextDropWidget*, DropWidget);
    offset_field(0xB4, i32*, ValuePtr);

    u8 gap74[0x90];"""
    if source.count(marker) != 1:
        raise ValueError("Unsupported text dropdown layout")
    source = source.replace('#include "widget.h"', '#include "widget.h"\n#include "data7/callback.h"\n#include "agi/bitmap.h"\nclass mmTextNode;\nclass UIIcon;')
    return source.replace(marker, """    u8 gap74[8];
    f32 label_height_ {};
    f32 screen_height_;
    f32 drop_x_;
    f32 drop_y_;
    f32 drop_width_;
    f32 drop_height_;
    u8 gap94[4];
    Ptr<mmTextNode> text_;
    Ptr<TextDropWidget> DropWidget;
    Ptr<UIIcon> icon_;
    u8 gapA4[0x10];
    i32* ValuePtr;
    i32 previous_value_;
    Callback on_change_;
    Rc<agiBitmap> bitmap_;
    u8 gapD4[4] {};
    i32 x_, y_, right_, bottom_, width_, height_;
    u8 gapF0[8] {};
    i32 focused_ {};
    u8 gapFC[8] {};""")


PORTS = {
    "mmwidget/textdrop.h": ("573f77383282b4cc30635411a4aec448c615ed127840be1fa2a333f71e20c962", _text_drop),
    "mmui/pu_audio.h": ("a52613caf8400d7814f582c46a85b914bb695f00c14c9e0d7cc76058b4d458fa", _audio_menu),
    "mmui/controlbase.h": ("2ffe52f0c78abeb0402fcbe2dc042e8f565f578a48f94efc0f470e74d73b1378", _control_base),
    "mmui/pu_roster.h": ("9b0d0af9f0d6f30d6bec78268f5703d1e6b7e2094b4688badf9956a5183d8f2f", _roster),
    "mmwidget/mstore.h": ("7e2445cf9a6dda8f0fd628a53354602097fb0aebe97a26bec2f2bc6de75fc5aa", _menu_table),
    "mmwidget/wstore.h": ("31180b3bcd03663d14972a5d8b87314aea6b4cb13cc9e219ae7c48d5b55b38ce", _widget_table),
    "mmwidget/manager.cpp": ("402de95a11cf51a3f821a32f614d2bbbaabf59d5ed5c112e2208e8c93483fe54", _manager_source),
    "mmgame/popup.cpp": ("ab274cba3ee62460586aa49683454b51889aefc2d201a4eff808552209c100be", _popup_source),
    "mmwidget/manager.h": ("20e0b4253cb36e6dd842323c86e540eb753b4eb069a9d23afc688d18f5e0de9a", _manager),
    "mmui/pu_debug.h": ("864ae7b319a81882599094b0cd047c50f57f9a74ef35fc55ea195f1d1af279fa", _debug),
    "mmui/pu_chat.h": ("8b11d013683a3edbc3dd5383fee2eec5922eb56515b446be982592f1dff36b83", _chat),
    "mmui/racebase.h": ("e8e55a959f9ab8a8518c07dfb7b257b8dc3c1ce7b18828c3ca6046599256eff4", _race_menu),
    "mmui/pu_control.h": ("a4fd36c3ec7e68971976256d03d90acaa447f4ef4df695e23df158dc1276dba9", _pu_control),
}


def generate(assembly: str) -> str:
    digest = hashlib.sha256(assembly.encode("utf-8")).hexdigest()
    if digest != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 interface assembly")
    body = (HEADERS + MENU + POPUP + CONTROLLER + CONSTRUCTION + GLOBAL_KEYS + RESULTS
            + MENU_LIFECYCLE + POPUP_MANAGER + POPUP_INPUT + COMMON_MENU + POPUP_DIALOGS
            + WIDGETS + LAYOUT + ROSTER + MENU_MOUSE + TEXT_POSITION + CONTROL_OPTIONS + AUDIO_MENU
            + GRAPHICS_MENU + TEXT_DROPDOWN + SCORES)
    message = re.search(r"^asc_64143C db '([A-Za-z!]+)',0Ah\n    db '([A-Za-z ]+)',0$", assembly, re.M)
    if not message:
        raise ValueError("Missing Open1560 results message")
    body = body.replace("$asc_64143C", message[1] + r"\n" + message[2])
    labels = set(re.findall(r"\$(asc_[0-9A-F]+)", body))
    names = "|".join(sorted(labels))
    strings = dict(re.findall(rf"^({names}) db '([a-zA-Z0-9_ .,%:=()*<&|-]+)',0$", assembly, re.M))
    if strings.keys() != labels:
        raise ValueError(f"Missing Open1560 menu strings {sorted(labels - strings.keys())}")
    for label, value in strings.items():
        body = body.replace("$" + label, value)
    return body


HEADERS = r"""
#include "agi/bitmap.h"
#include "arts7/cullmgr.h"
#include "core/utf8.h"
#include "mmcity/renderweb.h"
#include "mmeffects/mmtext.h"
#include "mmgame/game.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mminput/input.h"
#include "mmui/pu_control.h"
#include "mmui/pu_main.h"
#include "mmui/pu_results.h"
#include "mmwidget/button.h"
#include "mmwidget/icon.h"
#include "mmwidget/manager.h"
"""


MENU = r"""
void UIMenu::Update()
{
    asNode::Update();
}

void UIMenu::SetBstate(i32 index)
{
    // The zero branch is taken before limiting positive input to count-1.
    *p_b_state_ = index <= 0 ? 0 : (index < widget_count_ ? index : widget_count_ - 1);
}

// The standalone classes already own the bitmap (Rc) and ControlBase.
PUMenuBase::~PUMenuBase() = default;
PUControl::~PUControl() = default;

void PUMenuBase::Update()
{
    if (bg_bitmap_)
        CullMgr()->DeclareBitmap(this, bg_bitmap_.get());
    UIMenu::Update();
}

void PUMenuBase::DisableExit()
{
    exit_button_->Disable();
}

void PUMenuBase::EnableExit()
{
    exit_button_->Enable();
}

void PUResults::AddTitle(LocString* race_type, LocString* race_name)
{
    RaceType->SetString(0, race_type);
    RaceName->SetString(0, race_name);
}
"""


POPUP = r"""
namespace {
mmPopup* current_popup; // sym_6A731C
}

void mmPopup::Unlock()
{
    Locked = false;
    Main->EnableExit();
}

void mmPopup::Reset()
{
    current_popup = this;
    Unlock();
    WantsFlush = false;
    Results->Reset();
}

void mmPopup::ShowRoster()
{
    if (MenuMgr()->CurrentMenuSelected() != IDD_PU_MAIN || MenuMgr()->IsPopupOpen())
        return;

    if (WantsFlush)
        WantsFlush = false;
    else
    {
        MenuMgr()->EnablePU();
        GameInput()->StopAllFF();
        MenuMgr()->Switch(IDD_PU_ROSTER);
        Game->Player->Hud.Disable(0);
        Game->Player->HudMap.Deactivate();
        PopupEnabled = true;
    }
    MenuMgr()->Flush();
}
"""


CONTROLLER = r"""
#include "data7/printer.h"
#include "mmcityinfo/cityinfo.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/cr_settings.h"
#include "mmui/netarena.h"
#include "mmui/netselect.h"
#include "mmui/race.h"
#include "mmui/racehost.h"
#include "mmui/vehicle.h"
#include "mmwidget/navbar.h"

namespace {
// Each 0xE4 record ends with the word shifted by the original mask loops.
// Read all four bytes to preserve the supplied save format without aliasing.
i32 completion_mask(const mmPlayerRecord (&records)[12])
{
    static_assert(sizeof(records[0].gap88) == 0x5C);
    u32 mask = 0;
    for (i32 i = 0; i < 12; ++i)
    {
        u32 value;
        std::memcpy(&value, records[i].gap88 + 0x58, sizeof(value));
        mask |= value << i;
    }
    return static_cast<i32>(mask);
}
}

i32 mmPlayerData::GetBlitzMask()
{
    return completion_mask(BlitzRecords);
}

i32 mmPlayerData::GetCheckpointMask()
{
    return completion_mask(CheckpointRecords);
}

i32 mmPlayerData::GetCircuitMask()
{
    return completion_mask(CircuitRecords);
}

void RaceMenu::SetProgressMask(i32 value)
{
    progress_mask_ = value;
    SetStateRace();
}

void RaceMenu::SetBlitzMask(i32 value)
{
    blitz_mask_ = value;
    SetRW();
}

void RaceMenu::SetCheckpointMask(i32 value)
{
    checkpoint_mask_ = value;
    SetRW();
}

void RaceMenu::SetCircuitMask(i32 value)
{
    circuit_mask_ = value;
    SetRW();
}

void mmInterface::PlayerSetState()
{
    PlayerCfg.SetControls();
    PlayerCfg.SetAudio();
    PlayerCfg.SetGraphics();
    PlayerCfg.SetViewSettings();

    MMSTATE.EventId = MMCURRPLAYER.LastRacePicked;
    MMSTATE.GameMode = static_cast<mmGameMode>(MMCURRPLAYER.LastGamePicked);
    MMSTATE.Difficulty = static_cast<mmSkillLevel>(MMCURRPLAYER.Difficulty);
    PlayerResolveScore();
    PlayerFillStats();
    PlayerResolveCars();

    if (MMCURRPLAYER.LastCarPicked[0])
    {
        arts_strcpy(MMSTATE.CarName, MMCURRPLAYER.LastCarPicked);
        MenuVehicle->AllSetCar(MMSTATE.CarName, MMCURRPLAYER.LastCarColor);
        MMSTATE.CurrentColor = MMCURRPLAYER.LastCarColor;
    }
    else
    {
        arts_strcpy(MMSTATE.CarName, "$asc_635884");
        MenuVehicle->AllSetCar(MMSTATE.CarName, 0);
        MMSTATE.CurrentColor = 0;
    }

    arts_strcpy(MMSTATE.NetName, MMCURRPLAYER.NetName);
    MenuNetSelect->SetNetname(MMCURRPLAYER.NetName);
    MMSTATE.Difficulty = static_cast<mmSkillLevel>(MMCURRPLAYER.Difficulty);
    const i32 progress = MMCURRPLAYER.Progress;
    constexpr char city[] = "$asc_63588C";
    if (std::memcmp(CityList()->GetCurrentCity()->RaceDir, city, sizeof(city)) == 0)
    {
        MenuRace->SetProgressMask(progress);
        MenuHostRace->progress_mask_ = progress;
        MenuRace->SetBlitzMask(MMCURRPLAYER.GetBlitzMask());
        MenuRace->SetCircuitMask(MMCURRPLAYER.GetCircuitMask());
        MenuRace->SetCheckpointMask(MMCURRPLAYER.GetCheckpointMask());
    }
    else
    {
        MenuRace->SetProgressMask(-1);
        MenuHostRace->progress_mask_ = -1;
        MenuRace->SetBlitzMask(-1);
        MenuRace->SetCircuitMask(-1);
        MenuRace->SetCheckpointMask(-1);
    }
    MenuRace->SyncRaceState();
}

void mmInterface::LobbySwitch(i32 menu_id, i32 remember)
{
    switch (menu_id)
    {
        case IDM_HOST_RACE:
            MenuHostRace->SyncRaceState();
            break;

        case IDM_NET_ARENA:
            if (MenuMgr()->CurrentMenuSelected() == IDM_VEHICLE)
            {
                if (MenuVehicle->CurrentVehicleIsLocked())
                {
                    ShowLockedVehicleMessage();
                    MenuVehicle->ClearAction();
                    return;
                }
                ChangePlayerData();
                MenuNetArena->SetReady(NETMGR.LocalPlayerID(), LobbyStatus);
                RefreshPlayers();
            }
            SendReadyReq();
            MenuNetArena->PostHostSettings();
            break;

        case IDM_CNR:
            if (MenuMgr()->CurrentMenuSelected() == IDM_VEHICLE)
            {
                if (MenuVehicle->CurrentVehicleIsLocked())
                {
                    ShowLockedVehicleMessage();
                    MenuVehicle->ClearAction();
                    return;
                }
                if (NETMGR.InSession())
                    ChangePlayerData();
            }
            MenuCRSettings->SetTeamWidget();
            MenuCRSettings->SetTeamWidgets();
            RequestProverb();
            break;
    }

    if (remember)
        MenuMgr()->SetPreviousMenu(menu_id);
    MenuMgr()->Switch(menu_id);
}

void mmInterface::Switch(i32 menu_id, i32 remember)
{
    MenuMgr()->EnableNavBar();
    MenuMgr()->GetNavBar()->OptionInActive();
    switch (menu_id)
    {
        case IDM_MAIN:
            if (MMCURRPLAYER.Loaded)
                MMSTATE.Difficulty = static_cast<mmSkillLevel>(MMCURRPLAYER.Difficulty);
            break;

        case IDM_OPTIONS:
            MenuMgr()->GetNavBar()->OptionActive();
            break;

        case IDM_AUDIO:
        case IDM_GRAPHICS:
        case IDM_CONTROLS:
            MenuMgr()->GetNavBar()->TurnOffPrev();
            break;

        case IDM_DRIVER:
            MMSTATE.NetworkStatus = 0;
            break;

        case IDM_RACE:
            MMSTATE.NetworkStatus = 0;
            [[fallthrough]];
        case IDM_VEHICLE:
            if (MMSTATE.GameMode == mmGameMode::CnR && !MMSTATE.NetworkStatus)
            {
                MMSTATE.GameMode = mmGameMode::Cruise;
                MenuRace->SyncRaceState();
            }
            break;

        case IDM_SHOWCASE:
        case IDM_ABOUT:
            MenuMgr()->DisableNavBar();
            break;

        case IDD_QUIT:
            MenuMgr()->OpenDialog(IDD_QUIT);
            MenuMgr()->GetCurrentMenu()->ClearAction();
            return;

        case IDM_NET_ARENA:
            if (MenuMgr()->CurrentMenuSelected() == IDM_VEHICLE)
            {
                if (MenuVehicle->CurrentVehicleIsLocked())
                {
                    ShowLockedVehicleMessage();
                    MenuVehicle->ClearAction();
                    return;
                }
                ChangePlayerData();
                MenuNetArena->SetReady(NETMGR.LocalPlayerID(), LobbyStatus);
                RefreshPlayers();
            }
            if (MenuMgr()->CurrentMenuSelected() != IDM_VEHICLE &&
                MenuMgr()->CurrentMenuSelected() != IDM_OPTIONS)
                MenuNetArena->ResetGameChat();
            SendReadyReq();
            MenuNetArena->PostHostSettings();
            break;

        case IDM_NET_SELECT:
            MMSTATE.NetworkStatus = 0;
            InitNetwork();
            PlayerResolveCars();
            if (VehList()->GetVehicleInfo(MMSTATE.CarName)->IsLocked)
                GetUnlockedCar();
            if (NETMGR.LocalPlayerID())
            {
                Errorf("$asc_6357A4");
                NETMGR.DestroyPlayer();
                NETMGR.Disconnect();
            }
            MenuNetSelect->DisableSessions();
            ClearSessions();
            InitProtocols();
            MenuNetSelect->prev_menu_id_ = IDM_MAIN;
            break;

        case IDM_HOST_RACE:
            if (MenuMgr()->CurrentMenuSelected() == IDM_CNR)
            {
                PlayerResolveCars();
                if (VehList()->GetVehicleInfo(MMSTATE.CarName)->IsLocked)
                    GetUnlockedCar();
            }
            if (!MMSTATE.NetworkStatus)
                MMSTATE.NetworkStatus = 1;
            if (NETMGR.LocalPlayerID() && !NETMGR.InLobby())
            {
                NETMGR.DestroyPlayer();
                NETMGR.Disconnect();
                MenuNetSelect->ClearProtocol();
                ClearSessions();
                InitProtocols();
                MenuMgr()->Switch(IDM_NET_SELECT);
                return;
            }
            MenuHostRace->SyncRaceState();
            break;

        case IDM_CNR:
            // Both original jump tables select the same team-setup sequence.
            LobbySwitch(menu_id, remember);
            return;
    }

    if (remember)
        MenuMgr()->SetPreviousMenu(menu_id);
    MenuMgr()->Switch(menu_id);
}
"""


CONSTRUCTION = r"""
#include "agi/pipeline.h"
#include "mmcamcs/viewcs.h"
#include "mmui/pu_audio.h"
#include "mmui/pu_chat.h"
#include "mmui/pu_debug.h"
#include "mmui/pu_exit.h"
#include "mmui/pu_graphics.h"
#include "mmui/pu_key.h"
#include "mmui/pu_options.h"
#include "mmui/pu_quit.h"
#include "mmui/pu_roster.h"
#include "mmwidget/textfield.h"

mmPopup::mmPopup(mmGame* game, f32 x, f32 y, f32 width, f32 height)
{
    // mmPopup owns each menu through a Ptr. The manager indexes them, and
    // the node tree owns only the manager. Deleting it first unlinks it.
    Ptr<MenuManager> manager = arnew MenuManager();
    manager->borrows_popup_menus_ = true;
    MenuManager::Instance = manager.get();
    Game = game;
    AdoptChild(std::move(manager));
    MenuMgr()->Init(Game->Player->ViewCS->Camera, 30, 0, x, y, width, height);

    Main = arnew PUMain(IDD_PU_MAIN, 0, 0, 0, 0, nullptr);
    Quit = arnew PUQuit(IDD_PU_QUIT, 0, 0, 0, 0, nullptr);
    Exit = arnew PUExit(IDD_PU_EXIT, 0, 0, 0, 0, nullptr);
    Audio = arnew PUAudioOptions(IDD_PU_AUDIO, 0, 0, 0, 0);
    Options = arnew PUOptions(IDD_PU_OPTIONS, 0, 0, 0, 0);
    Debug = arnew PUDebug(IDD_PU_DEBUG, 0, 0, 0, 0);
    Controls = arnew PUControl(IDD_PU_CONTROL, 0, 0, 0, 0);
    Graphics = arnew PUGraphics(IDD_PU_GRAPHICS, 0.05f, 0.1f, 0.9f, 0.8f);
    Roster = arnew PURoster(IDD_PU_ROSTER, 0, 0, 0, 0);

    const f32 chat_height = MenuMgr()->field_D4;
    Chat = arnew PUChat(IDD_PU_CHAT, 0, static_cast<f32>(0.99 - chat_height), 0.33f, chat_height, nullptr);
    Chat->on_chat_ = [this] { ChatCB(); };

    if (Pipe()->GetWidth() < 512)
        Keys = arnew PUKey(IDD_PU_KEY, 0, 0, 1, 1);
    else
        Keys = arnew PUKey(IDD_PU_KEY, 0.05f, 0.05f, 0.9f, 0.9f);

    static char small[] = "$asc_636BF0";
    static char large[] = "$asc_636BFC";
    Results = arnew PUResults(IDD_PU_RESULTS, 0.1078f, 0.15833f, 0.78125f, 0.6666f,
                              Pipe()->GetWidth() < 640 ? small : large);
    Debug->on_record_ = [this] { RecordPosition(); };

    current_popup = nullptr;
    MenuMgr()->Enable(IDD_PU_MAIN);
    MenuMgr()->SetFocus(Main.get());
    MenuMgr()->AddPointer();
    WantsFlush = false;
    WasPaused = false;
    Locked = false;
    SetNodeFlag(NODE_FLAG_UPDATE_PAUSED);
}

void PUDebug::RecordCB()
{
    on_record_.Call();
}

char* mmPopup::GetComment()
{
    return Debug->comment_;
}

void mmPopup::SetComment(char* comment)
{
    Debug->field_->SetField(comment);
}

void mmPopup::RecordPosition()
{
    static char empty[4] {}; // dword_6A7320
    Game->Player->Hud.RecordPosition(GetComment());
    SetComment(empty);
}

void PUChat::ClearChat()
{
    static char empty[4] {}; // dword_705944
    arts_strcpy(message_, empty);
    field_->SetField(message_);
}

void mmPopup::ChatCB()
{
    if (Chat->message_[0])
        Game->SendChatMessage(Chat->message_);
    else
    {
        Displayf("$asc_636C08");
        WantsFlush = true;
    }
    DisablePU(false);
}
"""


GLOBAL_KEYS = r"""
#include "arts7/sim.h"
#include "eventq7/keys.h"

void UIMenu::SetAction(UIMenu::eSource source)
{
    state_ = 4;
    action_source_ = static_cast<i32>(source);
}

void MenuManager::SwitchFocus(UIMenu* menu)
{
    if (menu == active_menu_)
    {
        Errorf("$asc_64198C");
        return;
    }
    if (active_menu_)
        active_menu_->ClearSelected();
    active_menu_ = menu;
    menu->SetSelected();
}

b32 MenuManager::ScanGlobalKeys(i32 key)
{
    if (has_focused_widget_)
        return false;

    switch (key)
    {
        case EQ_VK_UP:
            if (dialog_menu_)
                dialog_menu_->Decrement();
            else
            {
                if (active_menu_->Decrement())
                    ToggleFocus(-1);
                active_menu_->ClearAction();
            }
            PlaySound(0);
            break;

        case EQ_VK_DOWN:
        case EQ_VK_TAB:
            if (dialog_menu_)
                dialog_menu_->Increment();
            else
            {
                if (active_menu_->Increment())
                    ToggleFocus(0);
                MenuMgr()->RegisterWidgetFocus(false, 0, 0, 0, 0, nullptr);
                active_menu_->ClearAction();
            }
            PlaySound(0);
            break;

        case EQ_VK_ESCAPE:
            PlaySound(1);
            if (active_menu_ == nav_bar_.get())
                SwitchFocus(GetCurrentMenu());
            active_menu_->SetAction(UIMenu::eSource::Keyboard);
            active_menu_->BackUp();
            break;

        case EQ_VK_RETURN:
            PlaySound(1);
            active_menu_->SetAction(UIMenu::eSource::Keyboard);
            break;

        case EQ_VK_F4:
            if (is_3D_)
                active_menu_->state_ = 6;
            break;

        case EQ_VK_F12:
        {
            if (is_3D_ || !Sim()->IsDebug())
                break;

            if (!debug_text_)
            {
                debug_text_ = arnew mmTextNode();
                AddChild(debug_text_.get());
                debug_text_->Init(0.33f, 0.95f, 0.33f, 0.05f, 1, 0);
                debug_text_->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_641974"), 7, 0, 0);
            }
            if (dialog_menu_ && dialog_menu_->enabled_)
                CloseDialog();

            // The retail loop assumes a nonempty table. Stop after one pass
            // if a partially initialized table contains no selectable IDs.
            i32 next = active_menu_id_;
            UIMenu* candidate = nullptr;
            for (i32 count = 0; count <= num_menus_; ++count)
            {
                next = (next + 1) % (num_menus_ + 1);
                if ((candidate = GetMenu(next)) != nullptr)
                    break;
            }
            if (!candidate)
                break;

            if (candidate->field_68)
            {
                OpenDialog(next);
                GetCurrentMenu()->ClearAction();
                Disable(active_menu_id_);
                active_menu_id_ = next;
            }
            else
                Switch(next);

            ForceCurrentFocus();
            debug_text_->SetString(0, LOC_TEXT(active_menu_->menu_name_.get()));
            Displayf("$asc_641978", active_menu_->menu_name_.get(), active_menu_id_);
            break;
        }

        default:
            return false;
    }
    return true;
}
"""


RESULTS = r"""
#include "mmgame/gameman.h"

void PUResults::Reset()
{
    ClearNames();
}

void PUResults::ClearNames()
{
    for (i32 line = 0; line < 30; ++line)
        Names->SetString(line, LOC_TEXT("$asc_641504"));
}

void PUResults::SetMessage(LocString* message)
{
    Message->SetString(0, message);
}

void PUResults::RosterRO(i32 read_only)
{
    RosterButton->SetReadOnly(read_only);
}

void PUResults::RestartRO(i32 read_only)
{
    RestartButton->SetReadOnly(read_only);
}

void PUResults::DisableNextRace()
{
    NextButton->SetReadOnly(1);
}

void PUResults::EnableNextRace()
{
    NextButton->SetReadOnly(0);
}

void mmPopup::ShowResults()
{
    if (MenuMgr()->CurrentMenuSelected() != IDD_PU_MAIN || MenuMgr()->IsPopupOpen())
        return;
    MenuMgr()->EnablePU();
    GameInput()->StopAllFF();
    MenuMgr()->Flush();
    MenuMgr()->Switch(IDD_PU_RESULTS);
    Results->RosterRO(!MMSTATE.NetworkStatus);
    Game->Player->Hud.Disable(0);
    Game->Player->HudMap.Deactivate();
    PopupEnabled = true;
}

void mmPopup::ForceRoster()
{
    if (MenuMgr()->CurrentMenuSelected() != IDD_PU_RESULTS)
        return;
    if (WantsFlush)
        WantsFlush = false;
    else
    {
        MenuMgr()->EnablePU();
        GameInput()->StopAllFF();
        MenuMgr()->Switch(IDD_PU_ROSTER);
        Game->Player->Hud.Disable(0);
    }
    MenuMgr()->Flush();
}

void mmPopup::Update()
{
    if (!MenuMgr()->IsPopupOpen())
        return;

    ScreenClearCount = 3;
    MenuMgr()->CheckInput();
    const i32 id = MenuMgr()->CurrentMenuSelected();
    const auto back = [] { return MenuMgr()->MenuState(-1) == 1; };
    const auto action = [] { return MenuMgr()->MenuState(-1) == 4; };
    const auto exit_game = [this] {
        MMSTATE.Shutdown = 1;
        MMSTATE.GameState = mmGameState::Menus;
        DisablePU(false);
    };

    // Some transitions below change the active menu synchronously. Re-read
    // MenuState(-1) at each decision, as in the retail event dispatch.
    switch (id)
    {
        case IDD_PU_MAIN:
            if (back() && !Locked)
            {
                DisablePU(true);
                WantsFlush = true;
            }
            if (back() && Locked && Game->ShowResults)
                MenuMgr()->Switch(IDD_PU_RESULTS);
            if (MenuMgr()->MenuState(-1) == 6)
            {
                DisablePU(true);
                WantsFlush = true;
                GameMgr()->Reset();
            }
            if (action())
            {
                switch (Main->GetWidgetID())
                {
                    case IDC_PU_MAIN_RESTART:
                        GameMgr()->Reset();
                        DisablePU(false);
                        Unlock();
                        MenuMgr()->Flush();
                        break;
                    case IDC_PU_MAIN_OPTIONS: MenuMgr()->Switch(IDD_PU_OPTIONS); break;
                    case IDC_PU_MAIN_HELP:
                        Main->ClearAction();
                        MenuMgr()->Help();
                        break;
                    case IDC_PU_MAIN_QUIT: MMSTATE.GameState = mmGameState::Menus; break;
                    case IDC_PU_MAIN_EXIT: exit_game(); break;
                    case IDC_PU_MAIN_DEBUG: MenuMgr()->Switch(IDD_PU_DEBUG); break;
                    case 101: DisablePU(true); break;
                }
            }
            break;

        case IDD_PU_QUIT:
        case IDD_PU_EXIT:
            if (back())
                MenuMgr()->Switch(IDD_PU_MAIN);
            if (action())
            {
                const i32 widget = id == IDD_PU_QUIT ? Quit->GetWidgetID() : Exit->GetWidgetID();
                if (widget == 10)
                {
                    if (id == IDD_PU_QUIT)
                        MMSTATE.GameState = mmGameState::Menus;
                    else
                        exit_game();
                }
                else if (widget == 11)
                    MenuMgr()->Switch(IDD_PU_MAIN);
            }
            break;

        case IDD_PU_OPTIONS:
            if (back())
                MenuMgr()->Switch(IDD_PU_MAIN);
            if (action())
            {
                switch (Options->GetWidgetID())
                {
                    case 100: MenuMgr()->Switch(IDD_PU_MAIN); break;
                    case 101: MenuMgr()->Switch(IDD_PU_AUDIO); break;
                    case 102: MenuMgr()->Switch(IDD_PU_CONTROL); break;
                    case 103: MenuMgr()->Switch(IDD_PU_GRAPHICS); break;
                }
            }
            break;

        case IDD_PU_AUDIO:
        case IDD_PU_CONTROL:
        case IDD_PU_GRAPHICS:
            if (action())
            {
                const i32 widget = MenuMgr()->GetCurrentMenu()->GetWidgetID();
                if (widget == 102 || widget == 103)
                    MenuMgr()->Switch(IDD_PU_OPTIONS);
            }
            break;

        case IDD_PU_RESULTS:
            if (back())
                MenuMgr()->Switch(IDD_PU_MAIN);
            if (action())
            {
                switch (Results->GetWidgetID())
                {
                    case IDC_PU_RESULTS_RESTART:
                        Game->Reset();
                        DisablePU(false);
                        MenuMgr()->Flush();
                        break;
                    case IDC_PU_RESULTS_NEXT: Game->NextRace(); break;
                    case IDC_PU_RESULTS_ROSTER:
                        if (MMSTATE.NetworkStatus)
                            ForceRoster();
                        break;
                    case IDC_PU_RESULTS_QUIT: MMSTATE.GameState = mmGameState::Menus; break;
                    case IDC_PU_RESULTS_EXIT: exit_game(); break;
                }
            }
            break;

        case IDD_PU_ROSTER:
            if (back())
            {
                DisablePU(true);
                WantsFlush = true;
                MenuMgr()->Flush();
            }
            if (action() && Roster->GetWidgetID() == 101)
            {
                DisablePU(true);
                WantsFlush = true;
            }
            break;

        case IDD_PU_CHAT:
        case IDD_PU_KEY:
            if (back())
            {
                DisablePU(true);
                WantsFlush = true;
            }
            if (action())
                DisablePU(true);
            break;

        default:
            if (back())
                MenuMgr()->Switch(IDD_PU_MAIN);
            if (action() && MenuMgr()->GetCurrentMenu()->GetWidgetID() == (id == IDD_PU_DEBUG ? 100 : 1))
                MenuMgr()->Switch(IDD_PU_MAIN);
            break;
    }
    MenuMgr()->Update();
}
"""


MENU_LIFECYCLE = r"""
#include "arts7/camera.h"
#include "arts7/lamp.h"
#include "arts7/linear.h"
#include "arts7/view.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "mmaudio/sound.h"
#include "mmeffects/card2d.h"
#include "mmwidget/mstore.h"
#include "mmwidget/pointer.h"
#include "mmwidget/wstore.h"
#include <cstdlib>

uiWidget::uiWidget()
    : Menu(nullptr), MinX(0), MinY(0), MaxX(0), MaxY(0), MouseX(0), MouseY(0),
      MouseHit(0), MouseButton(0), Active(false), WidgetID(0), ReadOnly(0), Label(nullptr), Icon(nullptr),
      X(0), Y(0), Width(0), Height(0), Enabled(1), field_6C(0), ToolTip(nullptr)
{}

f32 uiWidget::GetScreenHeight()
{
    return 0.0f;
}

UIMenu::UIMenu(i32 id)
    : state_(MENU_STATE_3), enabled_(0), menu_id_(id), widget_count_(0),
      menu_x_(0), menu_y_(0), menu_width_(1), menu_height_(1),
      p_b_state_(&b_state_), b_state_(0), field_74(0), prev_menu_id_(-1), field_84(1)
{
    const i32 width = Pipe()->GetWidth();
    const i32 height = Pipe()->GetHeight();
    field_60 = static_cast<f32>(width - 120) / width;
    field_64 = static_cast<f32>(height - 80) / height;
    if (id > 0)
        MenuMgr()->AddMenu2(this);
    MenuMgr()->GetScale(menu_x_, menu_y_, menu_width_, menu_height_);
    focus_widget_index_ = 0;
    field_68 = 0;
}

MenuManager::MenuManager()
    : has_focused_widget_(0), is_3D_(false), is_popup_open_(false), focused_widget_(nullptr),
      active_widget_((arnew uiWidget()).release()), active_ime_field_(nullptr),
      start_x_(0.33f), start_y_(0.33f), scale_x_(0.33f), scale_y_(0.33f),
      dialog_menu_(nullptr), underlay_menu_(nullptr), last_drawn_(nullptr), active_menu_(nullptr),
      max_menus_(0), num_menus_(0), next_active_menu_id_(-1), font_size_12_(nullptr),
      font_size_24_(nullptr), font_size_16_(nullptr), font_size_20_(nullptr),
      font_size_32_(nullptr), font_size_48_(nullptr), font_size_64_(nullptr),
      font_size_14_(nullptr), active_menu_id_(-1), widget_snap_(false)
{
    background_storage_ = arnewa char[80];
    default_background_ = background_storage_.get();
    default_background_[0] = 0;
    SetNodeFlag(NODE_FLAG_UPDATE_PAUSED);
    field_D0 = std::atoi(LOC_STR(MM_IDS_465));
}

i32 MenuManager::AddMenu2(UIMenu* menu)
{
    if (num_menus_ == max_menus_)
    {
        Errorf("$asc_6419C4", max_menus_);
        return 0;
    }
    menus_[num_menus_] = menu;
    AddChild(menu);
    menu->Disable();
    return num_menus_++;
}

void MenuManager::SetPreviousMenu(i32 id)
{
    UIMenu* menu = GetMenu(id);
    if (menu && menu->GetMenuID() != active_menu_id_)
        menu->prev_menu_id_ = active_menu_id_;
}

void* MenuManager::GetFont(i32 size)
{
    switch (size)
    {
        case 12: return font_size_12_;
        case 14: return font_size_14_;
        case 20: return font_size_20_;
        case 24: return font_size_24_;
        case 32: return font_size_32_;
        case 48: return font_size_48_;
        case 64: return font_size_64_;
        default: return font_size_16_;
    }
}

void MenuManager::EnablePU()
{
    UIMenu* menu = GetCurrentMenu();
    if (!menu)
        return;
    menu->Enable();
    menu->ClearWidgets();
    AdjustPopupCard(menu);
    CheckBG(menu);
    popup_->ActivateNode();
    is_popup_open_ = true;
}

void MenuManager::DisablePU()
{
    popup_->DeactivateNode();
    is_popup_open_ = false;
    if (UIMenu* menu = GetCurrentMenu())
        menu->Disable();
}

void MenuManager::Flush()
{
    eqEvent event;
    while (event_q_->Pop(&event)) {}
}

void MenuManager::CheckInput()
{
    if (is_3D_ && !is_popup_open_)
        return;
    if (dialog_menu_)
    {
        dialog_menu_->CheckInput();
        if (dialog_menu_)
            dialog_menu_->CheckMouseHits();
        return;
    }
    const i32 index = FindMenu(active_menu_id_);
    if (active_menu_)
        active_menu_->CheckInput();
    if (index >= 0)
        menus_[index]->CheckMouseHits();
    if (nav_bar_)
        nav_bar_->CheckMouseHits();
}

f32 PUMenuBase::CreateTitle()
{
    return 0.11f;
}

f32 PUMenuBase::AddExit(f32, f32 y, f32, f32 height)
{
    exit_button_ = AddButton(101, LOC_STRING(MM_IDS_444), field_B0, field_B4, field_B8, field_BC,
                             widget_font_size_, 1);
    return static_cast<f32>(static_cast<double>(height) + y + 0.01);
}

f32 PUMenuBase::AddPrevious(f32, f32 y, f32, f32 height)
{
    AddButton(100, LOC_STRING(MM_IDS_441), field_B0, field_B4, field_B8, field_BC, widget_font_size_, 1);
    return static_cast<f32>(static_cast<double>(height) + y + 0.01);
}

void PUMenuBase::AddOKCancel(Callback ok, Callback cancel)
{
    AddButton(102, LOC_STRING(MM_IDS_442), 0.0f, 0.9f, 0.4f, 0.1f, widget_font_size_, 1, ok);
    AddButton(103, LOC_STRING(MM_IDS_443), 0.6f, 0.9f, 0.4f, 0.1f, widget_font_size_, 1, cancel);
}
"""


POPUP_MANAGER = r"""
#include "agi/rsys.h"

void MenuManager::Init(asCamera* camera, i32 count, i32 flags, f32 x, f32 y, f32 w, f32 h)
{
    // The game destroys its player before its popup. The 3D menu camera
    // belongs to that player and must never enter the owning menu_camera_.
    popup_camera_ = camera;
    is_3D_ = true;
    start_x_ = x;
    start_y_ = y;
    scale_x_ = w;
    scale_y_ = h;
    popup_ = arnew Card2D();
    popup_->Init(camera, x, y, w, h, 0.5f);
    const f32 alpha = agiCurState.GetSoftwareRendering() ? 128.0f / 255 : 0.75f;
    popup_->SetColor(Vector4(16.0f / 255, 31.0f / 255, 93.0f / 255, alpha));
    AddChild(popup_.get());
    popup_->DeactivateNode();
    is_popup_open_ = false;
    SetDefaultBackgroundImage(nullptr);
    InitCommonStuff(count, flags);

    font_size_12_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_474), Pipe()->GetWidth());
    font_size_14_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_475), Pipe()->GetWidth());
    font_size_16_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_476), Pipe()->GetWidth());
    font_size_20_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_477), Pipe()->GetWidth());
    font_size_24_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_478), Pipe()->GetWidth());
    font_size_32_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_479), Pipe()->GetWidth());
    font_size_48_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_480), Pipe()->GetWidth());
    font_size_64_ = mmText::CreateLocFont(LOC_STRING(MM_IDS_481), Pipe()->GetWidth());
}

mmPopup::~mmPopup()
{
    if (current_popup == this)
        current_popup = nullptr;
}
"""


POPUP_INPUT = r"""
#include "mmaudio/manager.h"

// These are the original cached playback coordinates shared with DisablePU.
u8 PopupCDTrack {};
u8 PopupCDMinute {};
u8 PopupCDSecond {};
u8 PopupCDFrame {};

namespace {
void pause_for_popup(mmPopup& popup, i32 pause)
{
    popup.WasPaused = Sim()->IsPaused();
    if (popup.WasPaused)
        return;

    if (MMSTATE.HasMidtownCD)
    {
        AudMgr()->StopCD();
        AudMgr()->GetCDPosition(&PopupCDTrack, &PopupCDMinute, &PopupCDSecond, &PopupCDFrame);
        AudMgr()->PlayCDTrack(3, true);
    }
    if (pause)
        Sim()->TogglePause();
    GameInput()->Flush();
    GameInput()->Update();
}
}

void mmPopup::ProcessEscape(i32 pause)
{
    if (MenuMgr()->CurrentMenuSelected() != IDD_PU_MAIN || MenuMgr()->IsPopupOpen())
        return;
    // Open1560 disables the old WantsFlush branch for Escape and keymap.
    MenuMgr()->EnablePU();
    GameInput()->StopAllFF();
    pause_for_popup(*this, pause);
    PopupEnabled = true;
    Game->Player->Hud.Disable(pause);
    Game->Player->HudMap.Deactivate();
    MenuMgr()->Flush();
}

void mmPopup::ProcessChat()
{
    if (MenuMgr()->IsPopupOpen())
    {
        if (MenuMgr()->CurrentMenuSelected() == IDD_PU_CHAT)
            DisablePU(true);
        return;
    }
    MenuMgr()->EnablePU();
    GameInput()->StopAllFF();
    MenuMgr()->Flush();
    MenuMgr()->Switch(IDD_PU_CHAT);
    Chat->ClearChat();
    Chat->GetWidget(0)->Switch(true);
    pause_for_popup(*this, 0);
    MenuMgr()->Flush();
}

void mmPopup::ProcessKeymap(i32 pause)
{
    if (MenuMgr()->CurrentMenuSelected() == IDD_PU_MAIN && !MenuMgr()->IsPopupOpen())
    {
        MenuMgr()->EnablePU();
        GameInput()->StopAllFF();
        MenuMgr()->Flush();
        MenuMgr()->Switch(IDD_PU_KEY);
        pause_for_popup(*this, pause);
        Game->Player->Hud.Disable(pause);
        Game->Player->HudMap.Deactivate();
        PopupEnabled = true;
        MenuMgr()->Flush();
    }
    else if (MenuMgr()->IsPopupOpen() && MenuMgr()->CurrentMenuSelected() == IDD_PU_KEY)
        DisablePU(true);
    else
        MenuMgr()->Switch(IDD_PU_KEY);
}
"""


COMMON_MENU = r"""
void MenuManager::InitCommonStuff(i32 count, i32 read_layout)
{
    event_q_ = arnew eqEventQ(1, -1, 32);
    max_menus_ = count;
    menus_ = arnewa UIMenu*[count] {};
    widget_array_ = arnew WArray();
    menu_array_ = arnew MArray();
    if (read_layout)
    {
        char menu[] = "$asc_6418B8";
        char widget[] = "$asc_6418C0";
        menu_array_->Init(100);
        menu_array_->Read(menu);
        widget_array_->Init(300);
        widget_array_->Read(widget);
    }

    field_C8 = 16;
    {
        auto text = arnew mmTextNode();
        f32 w = 0.1f;
        f32 h = 0.1f;
        text->GetTextDimensions(MenuMgr()->GetFont(field_C8), LOC_TEXT("$asc_6418C8"), w, h);
        field_CC = 16;
        field_D4 = static_cast<f32>(static_cast<double>(Pipe()->GetHeight()) * h * (1.0f / 480));
        text->GetTextDimensions(MenuMgr()->GetFont(field_CC), LOC_TEXT("$asc_6418D0"), w, h);
        field_D8 = h;
    }

    char move[] = "$asc_6418D8";
    char selection[] = "$asc_6418E8";
    char change[] = "$asc_6418F8";
    move_selector_sound_ = arnew AudSound(AudSound::GetSoft2DFlags(), 1, -1);
    move_selector_sound_->Load(move, 0);
    selection_made_sound_ = arnew AudSound(AudSound::GetSoft2DFlags(), 1, -1);
    selection_made_sound_->Load(selection, 0);
    switch_sound_ = arnew AudSound(AudSound::GetSoft2DFlags(), 1, -1);
    switch_sound_->Load(change, 0);

    active_menu_ = nullptr;
    pointer_ = arnew sfPointer();
    pointer_->Init();
    InitGlobalStrings();
}
"""


POPUP_DIALOGS = r"""
PUOptions::PUOptions(i32 id, f32 x, f32 y, f32 w, f32 h)
    : PUMenuBase(id, x, y, w, h, nullptr)
{
    AssignName(LOC_STRING(MM_IDS_445));
    CreateTitle();
    AddPrevious(0.65f, 0, 0.35f, 0.075f);
    AddButton(101, LOC_STRING(MM_IDS_446), 0, 0.2f, 1, widget_height_, widget_font_size_, 2);
    AddButton(102, LOC_STRING(MM_IDS_447), 0, 0.4f, 1, widget_height_, widget_font_size_, 2);
    AddButton(103, LOC_STRING(MM_IDS_448), 0, 0.6f, 1, widget_height_, widget_font_size_, 2);
    SetBstate(0);
}

PUQuit::PUQuit(i32 id, f32 x, f32 y, f32 w, f32 h, char* background)
    : PUMenuBase(id, x, y, w, h, background)
{
    AssignName(LOC_STRING(MM_IDS_449));
    AddLabel(-1, LOC_STRING(MM_IDS_450), 0, 0.2f, 1, 0.2f, 8, 20);
    AddButton(10, LOC_STRING(MM_IDS_451), 0.2f, 0.7f, 0.2f, 0.2f, widget_font_size_, 0);
    AddButton(11, LOC_STRING(MM_IDS_452), 0.6f, 0.7f, 0.2f, 0.2f, widget_font_size_, 0);
    SetBstate(0);
}

PUExit::PUExit(i32 id, f32 x, f32 y, f32 w, f32 h, char* background)
    : PUMenuBase(id, x, y, w, h, background)
{
    AssignName(LOC_STRING(MM_IDS_420));
    AddLabel(-1, LOC_STRING(MM_IDS_421), 0, 0.2f, 1, 0.2f, 8, 20);
    AddButton(10, LOC_STRING(MM_IDS_422), 0.2f, 0.7f, 0.2f, 0.2f, widget_font_size_, 0);
    AddButton(11, LOC_STRING(MM_IDS_423), 0.6f, 0.7f, 0.2f, 0.2f, widget_font_size_, 0);
    SetBstate(0);
}

PUDebug::PUDebug(i32 id, f32 x, f32 y, f32 w, f32 h)
    : PUMenuBase(id, x, y, w, h, nullptr)
{
    AssignName(LOC_STRING(MM_IDS_418));
    arts_strcpy(comment_, "$asc_641578");
    const f32 top = CreateTitle();
    AddPrevious(0.65f, 0, 0.35f, 0.075f);
    field_ = AddTextField(-1, LOC_TEXT("$asc_64157C"), comment_, 0.05f, top, 0.9f,
                          widget_height_, 30, 1, 3, widget_font_size_, 0, nullptr);
    const f32 next = static_cast<f32>(static_cast<double>(top) + widget_height_ + 0.01);
    AddButton(-1, LOC_STRING(MM_IDS_419), 0.05f, next, 0.9f, widget_height_, widget_font_size_,
              1, [this] { RecordCB(); });
    SetBstate(0);
}

PUChat::PUChat(i32 id, f32 x, f32 y, f32 w, f32 h, char* background)
    : PUMenuBase(id, x, y, w, h, background)
{
    AssignName(LOC_STRING(MM_IDS_410));
    // Resource 411 has no symbolic entry in the standalone string_ids.h.
    field_ = AddTextField(-1, AngelReadString(411), message_, 0, 0, 1, 1, 40, 1, 0x503,
                          MenuMgr()->field_C8, 0, [this] { ChatEntry(); });
    SetBstate(0);
}

UIButton* UIMenu::AddButton(i32 id, LocString* text, f32 x, f32 y, f32 w, f32 h,
                            i32 font_size, i32 type, Callback callback)
{
    ScaleWidget(x, y, w, h);
    auto button = arnew UIButton();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    button->Init(text, font_size, x, y, w, h, type, callback);
    AddWidget(button.get(), text ? text->Text : nullptr, x, y, w, h, id, nullptr);
    AddChild(button.get());
    return button.release();
}
"""


WIDGETS = r"""
#include "mmwidget/label.h"
#include <cmath>
#include <cstdint>

RcOwner<agiBitmap> PUMenuBase::CreateDummyBitmap()
{
    char name[32];
    arts_sprintf(name, "$asc_6415A4", static_cast<unsigned>(reinterpret_cast<std::uintptr_t>(this)));
    auto bitmap = Pipe()->CreateBitmap();
    if (bitmap->Init(name, Pipe()->GetWidth() * menu_width_, Pipe()->GetHeight() * menu_height_, 0))
        return nullptr;
    return bitmap;
}

UILabel* UIMenu::AddLabel(i32 id, LocString* text, f32 x, f32 y, f32 w, f32 h, i32 flags, i32 font_size)
{
    ScaleWidget(x, y, w, h);
    auto label = arnew UILabel();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    label->Init(text, font_size, x, y, w, h, flags);
    AddWidget(label.get(), text ? text->Text : nullptr, x, y, w, h, id, nullptr);
    label->Disable();
    AddChild(label.get());
    return label.release();
}

UITextField* UIMenu::AddTextField(i32 id, LocString* label, char* buffer, f32 x, f32 y, f32 w, f32 h,
                                  i32 limit, i32 lines, i32 flags, i32 font_size, i32 mode, Callback enter)
{
    ScaleWidget(x, y, w, h);
    auto field = arnew UITextField();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    field->Init(label, buffer, x, y, w, h, limit, lines, flags, font_size, mode, enter, this);
    AddWidget(field.get(), label ? label->Text : nullptr, x, y, w, h, id, nullptr);
    if (flags & 0x10)
    {
        field->MinX = x;
        field->MinY = y;
        field->MaxX = x + w;
        field->MaxY = y + 2 * h;
    }
    AddChild(field.get());
    return field.release();
}
"""


LAYOUT = r"""
MArray::MArray() = default;
WArray::WArray() = default;

void MArray::Init(i32 count)
{
    if (count < 0 || static_cast<usize>(count) >= SIZE_MAX / sizeof(Entry))
        Abortf("MArray::Init: %d", count);
    entries_ = arnewa Entry[static_cast<usize>(count) + 1];
    max_ = count;
    count_ = 0;
}

void WArray::Init(i32 count)
{
    if (count < 0 || static_cast<usize>(count) >= SIZE_MAX / sizeof(Entry))
        Abortf("WArray::Init: %d", count);
    entries_ = arnewa Entry[static_cast<usize>(count) + 1];
    max_ = count;
    count_ = 0;
}

void MArray::AddMenuData(i32 menu, Vector4& pos, char*)
{
    if (count_ >= max_)
        Abortf("MArray: $asc_6416C4");
    entries_[count_++] = {menu, pos};
}

void WArray::AddWidgetData(i32 menu, i32 widget, Vector4& pos, char*)
{
    if (count_ >= max_)
        Abortf("WArray: $asc_641820");
    entries_[count_++] = {menu, widget, pos};
}

i32 WArray::RetrieveWidgetData(i32 menu, i32 widget, f32& x, f32& y, f32& width, f32& height)
{
    for (i32 i = 0; i < count_; ++i)
    {
        const auto& entry = entries_[i];
        if (entry.menu != menu || entry.widget != widget)
            continue;
        // The CSV reader packs x,y,w,h in Vector4::w,x,y,z. Zero means
        // preserve the old coordinate. Only X uses the delta threshold.
        const auto& pos = entry.pos;
        const auto differ = [](f32 a, f32 b) {
            return a && b && std::fabs(static_cast<double>(a) - b) > 0.0021;
        };
        if (differ(x, pos.w) || differ(y, pos.x) || differ(width, pos.y) || differ(height, pos.z))
            if (x && pos.w)
                x = pos.w;
        if (y && pos.x)
            y = pos.x;
        if (width && pos.y)
            width = pos.y;
        if (height && pos.z)
            height = pos.z;
        return 1;
    }
    return 0;
}
"""


SCORES = r"""
void mmInterface::ShowLockedVehicleMessage()
{
    MenuMgr()->OpenDialog(IDD_LOCKED);
    MenuVehicle->ClearAction();
}

void mmInterface::GetUnlockedCar()
{
    arts_strcpy(MMSTATE.CarName, "$asc_6357BC");
    MenuVehicle->AllSetCar(MMSTATE.CarName, 0);
    MMSTATE.CurrentColor = 0;
}

void mmInterface::PlayerResolveScore()
{
    mmPlayerRecord record;
    auto sum = [&](mmPlayerRecord* entries, i32 count, i32& score, i32& wins) {
        u32 total = 0;
        wins = 0;
        for (i32 i = 0; i < count; ++i)
        {
            record = entries[i];
            u32 points, won;
            std::memcpy(&points, record.gap88 + 0x54, sizeof(points));
            std::memcpy(&won, record.gap88 + 0x58, sizeof(won));
            total += points;
            if (won)
                ++wins;
        }
        score = static_cast<i32>(total);
    };
    // The arrays all hold 12 records. The original score loops stop at
    // 0xBB8, 0x14A0 and 0x1F50, omitting two unused circuit/blitz slots.
    sum(MMCURRPLAYER.CheckpointRecords, 12, CheckpointScore, CheckpointsWon);
    sum(MMCURRPLAYER.CircuitRecords, 10, CircuitScore, CircuitsWon);
    sum(MMCURRPLAYER.BlitzRecords, 10, BlitzScore, BlitzWon);
}

void MenuManager::PlaySound(i32 action)
{
    if (action == 2)
    {
        if (switch_sound_)
        {
            switch_sound_->Stop();
            switch_sound_->SetPlayPosition(0);
            switch_sound_->PlayOnce(0.85f, -1.0f);
        }
    }
    else if (is_popup_open_)
    {
        auto* sound = action == 0 ? move_selector_sound_.get() : selection_made_sound_.get();
        sound->Stop();
        sound->PlayOnce(0.75f, -1.0f);
    }
}

void PUResults::Init320()
{
    RaceType = arnew mmTextNode();
    RaceType->Init(0.053125f, 0.275f, 0.296875f, 0.12f, 1, 1);
    RaceType->AddText(MenuMgr()->GetFont(24), LOC_TEXT("$asc_641418"), 2, 0, 0);
    RaceName = arnew mmTextNode();
    RaceName->Init(0.053125f, 0.275f, 0.296875f, 0.12f, 1, 1);
    RaceName->AddText(MenuMgr()->GetFont(24), LOC_TEXT("$asc_641424"), 2, 0, 0);
    Message = arnew mmTextNode();
    Message->Init(0.053125f, 0.275f, 0.296875f, 0.36f, 1, 1);
    Message->AddText(MenuMgr()->GetFont(24), LOC_TEXT("$asc_64143C"), 32, 0, 0);
    AddChild(Message.get());
    Names = arnew mmTextNode();
    AddChild(Names.get());
    Names->Init(0.36875f, 0.05f, 0.6f, 0.6f, 30, 1);
    f32 y = 0;
    for (i32 line = 0; line < 10; ++line)
    {
        Names->AddText(MenuMgr()->GetFont(24), LOC_TEXT("$asc_64147C"), 0, 0, y);
        Names->AddText(MenuMgr()->GetFont(24), LOC_TEXT("$asc_64147C"), 0, 0.042000003f, y);
        Names->AddText(MenuMgr()->GetFont(24), LOC_TEXT("$asc_64147C"), 0, 0.45000002f, y);
        y += 0.06f;
    }

    RestartButton = AddButton(IDC_PU_RESULTS_RESTART, LOC_TEXT(RestartRace.get()), 0.1875f, 0.69f,
                              0.3125f, widget_height_, widget_font_size_, 0);
    NextButton = AddButton(IDC_PU_RESULTS_NEXT, LOC_TEXT(NextRace.get()), 0.65f, 0.69f,
                           0.3125f, widget_height_, widget_font_size_, 0);
    RosterButton = AddButton(IDC_PU_RESULTS_ROSTER, LOC_TEXT(ShowRoster.get()), 0.1875f, 0.77f,
                             0.3125f, widget_height_, widget_font_size_, 0);
    AddButton(IDC_PU_RESULTS_QUIT, LOC_TEXT(RaceMenu.get()), 0.65f, 0.77f,
              0.3125f, widget_height_, widget_font_size_, 0);
    AddButton(IDC_PU_RESULTS_EXIT, LOC_TEXT(ExitToWindows.get()), 0.39375f, 0.85f,
              0.46875f, widget_height_, widget_font_size_, 0);
}

void PUResults::AddName(i32 rank, char* name, f32 time)
{
    if (rank < 1 || rank > 10)
        return;
    const i32 row = (rank - 1) * 3;
    char number[12] {};
    if (*name)
        arts_sprintf(number, "$asc_6414F8", rank);
    Names->SetString(row, LOC_TEXT(number));
    Names->SetString(row + 1, LOC_TEXT(name));
    Names->SetString(row + 2, LOC_TEXT(*name ? GetLocTime(time) : ""));
}

void PUResults::AddName(i32 rank, char* name, i32 score)
{
    if (rank < 1 || rank > 10)
        return;
    const i32 row = (rank - 1) * 3;
    const bool show = score >= 0 && *name;
    char number[12] {};
    char value[12] {};
    if (show)
    {
        arts_sprintf(number, "$asc_6414FC", rank);
        arts_sprintf(value, "$asc_641500", score);
    }
    Names->SetString(row, LOC_TEXT(number));
    Names->SetString(row + 1, LOC_TEXT(show ? name : ""));
    Names->SetString(row + 2, LOC_TEXT(value));
}
"""


ROSTER = r"""
PURoster::PURoster(i32 id, f32 x, f32 y, f32 w, f32 h)
    : PUMenuBase(id, x, y, w, h, nullptr)
{
    AssignName(LOC_STRING(MM_IDS_459));
    const f32 top = CreateTitle();
    buttons_ = arnewa UIButton*[8];
    for (i32 i = 0; i < 8; ++i)
    {
        buttons_[i] = AddButton(-1, LOC_TEXT("$asc_641508"), 0, top + i * 0.1f, 1,
                                widget_height_, widget_font_size_, 0, [this, i] {
            // Standalone UIMenu assigns its auto IDs starting at 1000, and
            // keyboard dispatch may set widget_id_ after calling the button.
            widget_id_ = i;
            BootButtonCB();
        });
    }
    SetBstate(0);
    AddExit(0.65f, 0, 0.35f, 0.075f);
}

void PURoster::SetBootCB(Callback callback)
{
    on_boot_ = callback;
}

void PURoster::BootButtonCB()
{
    const i32 index = GetWidgetID();
    if (index >= 0 && index < 8)
    {
        const u32 id = players_[index];
        Displayf("$asc_64150C", index, static_cast<i32>(id));
        if (id)
            on_boot_.Call(reinterpret_cast<void*>(static_cast<std::uintptr_t>(id)));
    }
    ClearAction();
}

void PURoster::AddName(char* name, ulong id, i32 host)
{
    if (!*name || count_ >= 8)
        return;

    // The retail copy uses a 64-byte temporary but only 40 bytes per
    // persistent row. Bound the second copy to avoid overwriting the IDs.
    char title[64];
    if (host)
        arts_sprintf(title, "$asc_64153C", name, LOC_STR(MM_IDS_460));
    else
        arts_strcpy(title, name);
    players_[count_] = static_cast<u32>(id);
    buttons_[count_]->SetString(LOC_TEXT(title));
    arts_strncpy(names_[count_], title, sizeof(names_[count_]) - 1);
    ++count_;
}

i32 PURoster::FindRosterName(ulong id)
{
    for (i32 i = 0; i < count_; ++i)
        if (players_[i] == id)
            return i;
    return -1;
}

void PURoster::RemoveName(char* name, ulong id)
{
    if (*name && count_ > 0)
        RemoveName(id);
}

void PURoster::RemoveName(ulong id)
{
    const i32 index = FindRosterName(id);
    if (index < 0)
        return;

    for (i32 i = index; i + 1 < count_; ++i)
    {
        arts_strcpy(names_[i], names_[i + 1]);
        players_[i] = players_[i + 1];
    }
    --count_;
    names_[count_][0] = 0;
    buttons_[count_]->SetString(LOC_TEXT(""));
    players_[count_] = 0;
    PostNames();
}

void PURoster::Reset()
{
    ClearNames();
}

void PURoster::ClearNames()
{
    count_ = 0;
    for (i32 i = 0; i < 8; ++i)
    {
        buttons_[i]->SetString(LOC_TEXT("$asc_641548"));
        players_[i] = 0;
        names_[i][0] = 0;
    }
}

void PURoster::PostNames()
{
    for (i32 i = 0; i < 8; ++i)
        buttons_[i]->SetString(LOC_TEXT(names_[i]));
}
"""


MENU_MOUSE = r"""
#include "mmwidget/bm_button.h"

void MenuManager::ResChange(i32 width, i32 height)
{
    pointer_->ResChange(width, height);
    asNode::ResChange(width, height);
}

void uiNavBar::OptionActive()
{
    option_->MexOn();
    option_active_ = 1;
}

void uiNavBar::OptionInActive()
{
    option_->MexOff();
    option_active_ = 0;
}

void MenuManager::NotifyMouseSelect(UIMenu* menu)
{
    if (dialog_menu_)
    {
        dialog_menu_->SetSelected();
        return;
    }
    if (active_menu_ != menu)
        SwitchFocus(menu);
    active_menu_->SetSelected();
}

void UIMenu::CheckMouseHits()
{
    eqEvent event {};
    event.Mouse.Type = eqEventType::Mouse;
    event.Mouse.Buttons = 1;
    if (MenuMgr()->HasFocusedWidget() && MenuMgr()->GetActiveWidget()->MouseHit)
    {
        MenuMgr()->GetFocusedWidget()->CaptureAction(event);
        MenuMgr()->GetActiveWidget()->MouseHit = 0;
        return;
    }
    for (i32 i = 0; i < widget_count_; ++i)
    {
        if (!widgets_[i]->MouseHit)
            continue;
        if (GetActiveWidget()->Active && *p_b_state_ != i)
            GetActiveWidget()->Switch(false);
        *p_b_state_ = i;
        widget_id_ = GetActiveWidget()->WidgetID;
        if (widgets_[i]->MouseButton == 1)
        {
            GetActiveWidget()->Switch(true);
            MouseAction(event);
            SetAction(eSource::Mouse);
        }
        else
        {
            ClearAction();
            MenuMgr()->NotifyMouseSelect(this);
            if (!widgets_[i]->MouseButton)
                MouseAction(event);
        }
        widgets_[i]->MouseHit = 0;
    }
}

void UITextField::SetField(char* value)
{
    // The input limit is in bytes. Copy only complete UTF-8 sequences,
    // including when ClearChat passes the field's own DataBuffer.
    u32 state = UTF8_ACCEPT, code = 0;
    i32 bytes = 0;
    for (i32 i = 0; i < field_100 && value && value[i]; ++i)
    {
        const u32 result = DecodeUTF8(&state, &code, static_cast<u8>(value[i]));
        if (result == UTF8_REJECT)
            break;
        if (result == UTF8_ACCEPT)
            bytes = i + 1;
    }
    if (bytes && value != DataBuffer)
        std::memmove(DataBuffer, value, bytes);
    DataBuffer[bytes] = 0;
    NeedsTrailByte = 0;
    SetTextField();
    DataEnd = DataBuffer + bytes;
    WantsText = 0;
}

void UITextField::SetTextField()
{
    arts_sprintf(ActualData, DataFormat, DataBuffer);
    Text->SetString(field_108, LOC_TEXT(ActualData));
    Text->SetTextPosition(field_108, 0, 0);
    SetCompositionWindow();
}
"""


TEXT_POSITION = r"""
void MenuManager::ClearAllWidgets()
{
    if (dialog_menu_)
    {
        dialog_menu_->ClearWidgets();
        return;
    }
    if (UIMenu* menu = GetCurrentMenu())
        menu->ClearWidgets();
    if (nav_bar_)
        nav_bar_->ClearWidgets();
}

void mmTextNode::SetTextPosition(i32 line, f32 x, f32 y)
{
    ArAssert(line >= 0 && line < max_lines_, "Invalid line index");
    lines_[line].X = static_cast<u32>(static_cast<i32>(static_cast<double>(Pipe()->GetWidth()) * x));
    lines_[line].Y = static_cast<u32>(static_cast<i32>(static_cast<double>(Pipe()->GetHeight()) * y));
    touched_ = 1;
}
"""


CONTROL_OPTIONS = r"""
#include "mmwidget/slider.h"

ControlBase::ControlBase() : sensitivity_(1.0f)
{}

void ControlBase::InitSensitivity()
{
    steering_->Enable();
    dead_zone_->Enable();
    switch (MMSTATE.InputType)
    {
        case mmInputType::Keyboard:
        case mmInputType::Gamepad:
            steering_->Disable();
            dead_zone_->Disable();
            break;
        case mmInputType::Joystick:
        case mmInputType::Wheel2Axis:
        case mmInputType::Mouse:
            sensitivity_ = 1.0f / GameInput()->UserSteeringSensitivity;
            break;
    }
}

void ControlBase::SetSensitivity()
{
    if (MMSTATE.InputType == mmInputType::Mouse || MMSTATE.InputType == mmInputType::Joystick ||
        MMSTATE.InputType == mmInputType::Wheel2Axis)
        GameInput()->UserSteeringSensitivity = 1.0f / sensitivity_;
}

PUControl::PUControl(i32 id, f32 x, f32 y, f32 w, f32 h)
    : PUMenuBase(id, x, y, w, h, nullptr), input_type_(static_cast<i32>(MMSTATE.InputType))
{
    AssignName(LOC_STRING(MM_IDS_412));
    const f32 top = CreateTitle();
    AddOKCancel([this] { CancelAction(); }, nullptr);
    f32 row = static_cast<f32>(top + 0.20);
    controls_.steering_ = AddSlider(-1, LOC_STRING(MM_IDS_413), &controls_.sensitivity_, 0.05f,
                                   row, 0.6f, 0.1f, 0.5f, 2, 11, -1, 16, 0, [this] { SetSensitivityCB(); });
    row = static_cast<f32>(row + 0.15);
    controls_.dead_zone_ = AddSlider(-1, LOC_STRING(MM_IDS_414), &GameInput()->JoyDeadZone, 0.05f,
                                    row, 0.6f, 0.1f, 0, 0.33f, 11, -1, 16, 0, nullptr);
    row = static_cast<f32>(row + 0.15);
    controls_.feedback_ = AddSlider(-1, LOC_STRING(MM_IDS_415), &GameInput()->ForceFeedbackScale, 0.05f,
                                   row, 0.6f, 0.1f, 0, 2, 11, -1, 16, 0, nullptr);
    row = static_cast<f32>(row + 0.15);
    controls_.road_ = AddSlider(-1, LOC_STRING(MM_IDS_416), &GameInput()->RoadForceScale, 0.05f,
                               row, 0.6f, 0.1f, 0, 2, 11, -1, 16, 0, nullptr);
    controls_.InitSensitivity();

    // Bind the dropdown to its own i32, never to an aliased enum pointer.
    AddTextDropdown(-1, LOC_STRING(MM_IDS_417), &input_type_, 0.05f, top, 0.6f, 0.1f,
                    MenuMgr()->controller_names_, 15, 1, 16, [this] { ControlSelect(); }, nullptr);
    SetBstate(0);
}

void PUControl::SetRWStates()
{
    controls_.feedback_->Disable();
    controls_.road_->Disable();
    controls_.steering_->Disable();
    controls_.dead_zone_->Disable();
    if (MMSTATE.InputType == mmInputType::Mouse)
        controls_.steering_->Enable();
    if (MMSTATE.InputType == mmInputType::Wheel2Axis || MMSTATE.InputType == mmInputType::Joystick)
    {
        if (GameInput()->DoingFF())
        {
            controls_.feedback_->Enable();
            controls_.road_->Enable();
        }
        controls_.steering_->Enable();
        controls_.dead_zone_->Enable();
    }
}

void PUControl::PreSetup()
{
    input_type_ = static_cast<i32>(MMSTATE.InputType);
    SetRWStates();
    PUOptionsConfig->GetControls();
    controls_.InitSensitivity();
}

void PUControl::CancelAction()
{
    PUOptionsConfig->SetControls();
    input_type_ = static_cast<i32>(MMSTATE.InputType);
    controls_.InitSensitivity();
}

void PUControl::SetSensitivityCB()
{
    controls_.SetSensitivity();
}

void PUControl::ControlSelect()
{
    MMSTATE.InputType = static_cast<mmInputType>(input_type_);
    GameInput()->Init(input_type_);
    controls_.InitSensitivity();
    SetRWStates();
}
"""


AUDIO_MENU = r"""
mmPlayerConfig* PUOptionsConfig = nullptr;

PUAudioOptions::PUAudioOptions(i32 id, f32 x, f32 y, f32 w, f32 h)
    : PUMenuBase(id, x, y, w, h, nullptr)
{
    stereo_mask_ = AudManager::GetStereoOnMask() & MMSTATE.AudFlags;
    AssignName(LOC_STRING(MM_IDS_406));
    f32 row = CreateTitle();
    AddOKCancel([this] { CancelAction(); }, nullptr);
    AddSlider(-1, LOC_STRING(MM_IDS_407), &MMSTATE.WaveVolume, 0.05f, row, 0.6f, 0.1f,
              0, 1, 11, -1, widget_font_size_, 0, [this] { SetWaveVolume(); });
    row = static_cast<f32>(static_cast<double>(row) + WIDGET_HEIGHT + 0.11);
    AddSlider(-1, LOC_STRING(MM_IDS_408), &MMSTATE.CDVolume, 0.05f, row, 0.6f, 0.1f,
              0, 1, 11, -1, widget_font_size_, 0, [this] { SetCDVolume(); });
    row = static_cast<f32>(static_cast<double>(row) + WIDGET_HEIGHT + 0.11);
    AddSlider(-1, LOC_STRING(MM_IDS_409), &MMSTATE.AudBalance, 0.05f, row, 0.6f, 0.1f,
              -1, 1, 11, -1, widget_font_size_, 1, [this] { SetBalance(); });
    SetBstate(0);

    // The three options pages share this snapshot for the popup lifetime.
    saved_config_ = arnew mmPlayerConfig();
    PUOptionsConfig = saved_config_.get();
}

PUAudioOptions::~PUAudioOptions()
{
    if (PUOptionsConfig == saved_config_.get())
        PUOptionsConfig = nullptr;
}

void PUAudioOptions::CancelAction()
{
    PUOptionsConfig->SetAudio();
}

void PUAudioOptions::PreSetup()
{
    PUOptionsConfig->GetAudio();
}
"""


GRAPHICS_MENU = r"""
#include "agisw/swrend.h"
#include "agiworld/quality.h"
#include "mmcity/cullcity.h"
#include "mmwidget/togglebutton2.h"
#include "pcwindis/setupdata.h"

extern f32 MaxFarClip;

namespace {
f32 popup_light_quality; // flt_705948
i32 popup_resolution;    // dword_70594C
}

void fix_lighting_lame()
{
    agiRQ.LightQuality = static_cast<i32>(popup_light_quality + 0.5);
    fix_lighting();
}

void toggle_filter()
{
    const auto next = agiRQ.TexFilter ? agiTexFilter::Trilinear : agiTexFilter::Bilinear;
    if (agiCurState.GetTexFilter() != next)
        agiCurState.SetTexFilter(next);
}

void toggle_interlace()
{
    MMSTATE.Interlaced = swIsInterlaced;
    swSetInterlace(swIsInterlaced);
}

PUGraphics::PUGraphics(i32 id, f32 x, f32 y, f32 w, f32 h)
    : PUMenuBase(id, x, y, w, h, nullptr)
{
    AssignName(LOC_STRING(MM_IDS_424));
    const f32 top = CreateTitle();
    AddOKCancel([this] { CancelAction(); }, nullptr);
    AddTextDropdown(-1, LOC_STRING(MM_IDS_425), &agiRQ.Shadow, 0.05f, top, 0.4f, field_AC,
                    MenuMgr()->stringAC, 15, 1, 11, nullptr, nullptr);
    f32 row = static_cast<f32>(static_cast<double>(top) + 2 * field_AC + 0.05);
    auto* city = mmCullCity::GetInstance();
    AddTextDropdown(-1, LOC_STRING(MM_IDS_426), &agiRQ.TerrainQuality, 0.05f, row, 0.4f, field_AC,
                    MenuMgr()->string6C, 15, 1, 11, [city] { city->InitObjectDetail(); }, nullptr);
    row = static_cast<f32>(static_cast<double>(row) + 2 * field_AC + 0.1);
    AddSlider(-1, LOC_STRING(MM_IDS_427), &agiRQ.FarClip, 0.05f, row, 0.4f, 0.1f, 100.0f,
              MaxFarClip, 11, -1, widget_font_size_, 0, [] { fix_clip(); });
    popup_light_quality = static_cast<f32>(agiRQ.LightQuality);
    row = static_cast<f32>(static_cast<double>(row) + field_AC + 0.1);
    AddSlider(-1, LOC_STRING(MM_IDS_428), &popup_light_quality, 0.05f, row, 0.4f, field_AC, 0, 3,
              11, -1, widget_font_size_, 0, [] { fix_lighting_lame(); });

    auto& renderer = GetRendererInfo();
    string resolutions;
    for (i32 i = 0; i < renderer.ResCount; ++i)
    {
        const auto& res = renderer.Resolutions[i];
        char name[32];
        arts_sprintf(name, "$asc_64156C", res.uWidth, res.uHeight);
        resolutions += name;
        if (i + 1 != renderer.ResCount)
            resolutions += "$asc_641574";
    }
    popup_resolution = renderer.ResChoice;

    if (!agiCurState.GetSoftwareRendering())
        AddToggle2(-1, LOC_STRING(MM_IDS_429), &agiRQ.EnvMap, 0.55f, top, 0.4f, field_AC, 24, 1, nullptr);
    row = static_cast<f32>(static_cast<double>(top) + field_AC + 0.05);
    AddToggle2(-1, LOC_STRING(MM_IDS_430), &agiRQ.SphMap, 0.55f, row, 0.4f, field_AC, 24, 1, nullptr);
    row = static_cast<f32>(static_cast<double>(row) + field_AC + 0.05);
    AddToggle2(-1, LOC_STRING(MM_IDS_431), &agiRQ.TexturedSky, 0.55f, row, 0.4f, field_AC, 24, 1, nullptr);
    row = static_cast<f32>(static_cast<double>(row) + field_AC + 0.05);
    if (agiCurState.GetSoftwareRendering())
        AddToggle2(-1, LOC_STRING(MM_IDS_432), &swIsInterlaced, 0.55f, row, 0.4f, field_AC, 24, 1,
                   [] { toggle_interlace(); });
    else
        AddToggle2(-1, LOC_STRING(MM_IDS_433), &agiRQ.TexFilter, 0.55f, row, 0.4f, field_AC, 24, 1,
                   [] { toggle_filter(); });
    SetBstate(0);
}

void PUGraphics::PreSetup()
{
    PUOptionsConfig->GetGraphics();
}

void PUGraphics::CancelAction()
{
    PUOptionsConfig->SetGraphics();
}

UISlider* UIMenu::AddSlider(i32 id, LocString* label, f32* value, f32 x, f32 y, f32 w, f32 h,
                            f32 low, f32 high, i32 steps, i32 initial, i32 font_size, i32 type,
                            Callback callback)
{
    ScaleWidget(x, y, w, h);
    auto slider = arnew UISlider();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    slider->Init(label, value, x, y, w, h, low, high, steps, initial, font_size, type, callback, this);
    AddWidget(slider.get(), label ? label->Text : nullptr, x, y, w + slider->GetFudgeWidth(), h, id, nullptr);
    AddChild(slider.get());
    return slider.release();
}

UIToggleButton2* UIMenu::AddToggle2(i32 id, LocString* label, i32* value, f32 x, f32 y, f32 w, f32 h,
                                    i32 font_size, i32 type, Callback callback)
{
    ScaleWidget(x, y, w, h);
    auto toggle = arnew UIToggleButton2();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    toggle->Init(label, value, x, y, w, h, font_size, type, callback);
    AddWidget(toggle.get(), label ? label->Text : nullptr, x, y, w, h, id, nullptr);
    AddChild(toggle.get());
    return toggle.release();
}
"""


TEXT_DROPDOWN = r"""
#include "mmwidget/tdwidget.h"
#include "mmwidget/textdrop.h"

f32 DELAYTTIME = 0.5f;

void MenuManager::DeclareLastDrawn(asNode* node)
{
    last_drawn_ = node;
}

void mmTextNode::SetPosition(i32, f32 x, f32 y)
{
    touched_ = 1;
    const double width = Pipe()->GetWidth();
    const double bitmap_width = text_bitmap_->GetWidth();
    if (width * x + bitmap_width > width)
        x = static_cast<f32>(1.0 - bitmap_width / width);
    x_ = x;
    y_ = y < 0.0f ? 0.0f : y;
}

UITextDropdown* UIMenu::AddTextDropdown(i32 id, LocString* label, i32* value, f32 x, f32 y, f32 w,
                                       f32 h, string options, i32 lines, i32 type, i32 font_size,
                                       Callback callback, char* icon)
{
    ScaleWidget(x, y, w, h);
    auto field = arnew UITextDropdown();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    field->Init(label, value, x, y, w, h, options, lines, type, font_size, callback, icon);
    AddWidget(field.get(), label ? label->Text : nullptr, x, y, w, h, id, nullptr);
    field->MinX = field->drop_x_;
    field->MinY = field->drop_y_;
    field->MaxX = field->drop_x_ + field->drop_width_;
    field->MaxY = field->drop_y_ + field->drop_height_;
    AddChild(field.get());
    return field.release();
}

UITextDropdown::UITextDropdown()
    : DropWidget(arnew TextDropWidget())
{}

UITextDropdown::~UITextDropdown() = default;

f32 UITextDropdown::GetScreenHeight()
{
    return screen_height_;
}

void UITextDropdown::SetData(i32* value)
{
    ValuePtr = value;
    SetValue(*value);
    previous_value_ = *ValuePtr;
}

i32 UITextDropdown::SetValue(i32 value)
{
    *ValuePtr = value;
    previous_value_ = value;
    return DropWidget->SetValue(*ValuePtr);
}

void UITextDropdown::SetDisabledMask(ilong mask)
{
    DropWidget->SetDisabledMask(mask);
}
"""
