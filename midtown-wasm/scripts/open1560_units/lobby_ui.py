"""Original lobby menu dispatch and local state updates.

The source keeps its external network and host callbacks. This module
only translates the menu paths and the race settings used in the UI.
"""
from hashlib import sha256
import re


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected menu controller source")
    for name, lines in (("UpdateLobby", 509), ("GetSessionData", 64), ("SetCRStateData", 42)):
        match = re.search(rf"^(\?{name}@mmInterface@@\S+) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly, re.M | re.S)
        if not match or len(match[2].splitlines()) != lines:
            raise ValueError("Unexpected menu procedure " + name)
    if "dbl_61A2B0 dq 03FFFD70A3D70A3D7r" not in assembly or "flt_61A2BC dd 03B808081r" not in assembly:
        raise ValueError("Unexpected menu scalars")
    return HEADERS + STATE + DISPATCH


HEADERS = r"""
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmcityinfo/state.h"
#include "mmwidget/manager.h"
#include "mmwidget/navbar.h"
#include "mmui/cr_settings.h"
#include "mmui/dlg_renv.h"
#include "mmui/netarena.h"
#include "mmui/race.h"
#include "mmui/racehost.h"
#include "mmui/vehicle.h"
#include "vector7/randmath.h"
"""

STATE = r"""
// The supplied menu stores pedestrian density in a single byte.
static_assert(sizeof(NETSESSION_DESC) == 16);
static_assert(offsetof(mmStatePack, PedDensity) == 0x4c);
static_assert(offsetof(mmStatePack, CRIsRobber) == 0x228);

void mmInterface::SetCRStateData()
{
    if (MMSTATE.GameMode != mmGameMode::CnR)
        return;
    i32 limit = static_cast<i32>(MMSTATE.CRLimitMode);
    const bool timed = MMSTATE.CRLimitMode == mmCRLimitMode::Time;
    const i32 value = MenuCRSettings->GetLimitVal(limit);
    if (timed)
        MMSTATE.CRTimeLimit = static_cast<f32>(value);
    else
        MMSTATE.CRScoreLimit = value;
    MMSTATE.CRGoldMass = MenuCRSettings->GetGoldMassVal();
}

void mmInterface::GetSessionData(NETSESSION_DESC data)
{
    const u32 race = data.dword4;
    const u32 settings = data.dword8;
    MMSTATE.TimeOfDay = static_cast<mmTimeOfDay>(race & 15);
    MMSTATE.Weather = static_cast<mmWeather>((race >> 4) & 15);
    MMSTATE.EventId = (race >> 8) & 15;
    MMSTATE.GameMode = static_cast<mmGameMode>((race >> 12) & 15);
    MMSTATE.PedDensity = (data.dwordC & 255) * (1.f / 255.f);
    if (MMSTATE.GameMode == mmGameMode::CnR)
    {
        MenuCRSettings->DecodeCRData((settings >> 8) & 255);
        SetCRStateData();
    }
    else
    {
        MMSTATE.TimeLimit = static_cast<f32>((settings >> 8) & 255);
        MMSTATE.NumLaps = (settings >> 4) & 15;
    }
    MMSTATE.Difficulty = static_cast<mmSkillLevel>((settings >> 2) & 3);
    MMSTATE.DisableDamage = settings & 1;
}
"""

DISPATCH = r"""
void mmInterface::UpdateLobby()
{
    auto* manager = MenuMgr();
    manager->CheckInput();
    // Preserve the selected menu across navigation within this tick.
    const i32 selected = manager->CurrentMenuSelected();
    if (auto* nav = manager->GetNavBar(); nav && nav->GetState() == 4)
    {
        switch (nav->GetWidgetID())
        {
            case 101: nav->Minimize(); break;
            case 102: nav->Help(); break;
            case 103: Switch(IDD_QUIT, 1); break;
            case 104:
            {
                const i32 back = manager->GetPreviousMenu();
                nav->ClearAction();
                if (selected == IDM_VEHICLE &&
                    (back == IDM_NET_ARENA || (back == IDM_CNR && MMSTATE.GameMode != mmGameMode::Cruise)))
                    LobbySwitch(back, 0);
                break;
            }
        }
        nav->ClearAction();
    }

    const auto vehicleMenu = [this](i32 submenu) {
        MenuVehicle->SetSubMenu(submenu);
        LobbySwitch(IDM_VEHICLE, 1);
    };
    const auto launch = [this](bool host) {
        if (host)
            LobbyCreate();
        MultiStartGame();
    };
    const auto quitOnBack = [manager]() {
        if (manager->MenuState(-1) == 1)
            manager->OpenDialog(IDD_QUIT);
    };
    const auto competitive = [] {
        return MMSTATE.GameMode == mmGameMode::Checkpoint ||
               MMSTATE.GameMode == mmGameMode::Circuit || MMSTATE.GameMode == mmGameMode::Blitz;
    };
    auto* dialog = manager->GetDialogMenu();
    switch (selected)
    {
        case IDM_DRIVER:
            quitOnBack();
            break;
        case IDM_HOST_RACE:
            if (manager->MenuState(-1) == 4)
            {
                switch (manager->GetCurrentMenu()->GetWidgetID())
                {
                    case 7:
                        if (MenuHostRace->IsEnvEnabled())
                        {
                            DlgRaceEnvironment->SetMultiRaceOptions(1);
                            manager->OpenDialog(IDD_RENV);
                            MenuHostRace->ClearAction();
                        }
                        break;
                    case 8: manager->OpenDialog(IDD_CENV); break;
                    case 1000:
                        if (competitive())
                        {
                            LobbyCreate();
                            LobbySwitch(IDM_NET_ARENA, 1);
                            MenuNetArena->SetHost(1);
                        }
                        else if (MMSTATE.GameMode == mmGameMode::CnR)
                        {
                            MenuCRSettings->ResetPlayerRecord();
                            LobbySwitch(IDM_CNR, 1);
                            MMSTATE.CRIsRobber = static_cast<i32>(frand() * 1.99);
                            MenuCRSettings->SetHost(1);
                        }
                        else if (MMSTATE.GameMode == mmGameMode::Cruise)
                            vehicleMenu(0);
                        break;
                }
            }
            quitOnBack();
            break;
        case IDM_CNR:
            if (manager->MenuState(-1) == 4)
            {
                if (MenuCRSettings->GetWidgetID() == 100)
                    vehicleMenu(1);
                else if (MenuCRSettings->GetWidgetID() == 101)
                    launch(MenuCRSettings->host_ != 0);
            }
            break;
        case IDD_RETRIEVE:
            if (NETMGR.GetNumPlayers())
            {
                manager->CloseDialog();
                LobbyCreate();
                NETSESSION_DESC state {};
                NETMGR.GetSessionData(&state);
                GetSessionData(state);
                if (competitive())
                    LobbySwitch(IDM_NET_ARENA, 1);
                if (MMSTATE.GameMode == mmGameMode::Cruise)
                    vehicleMenu(0);
                if (MMSTATE.GameMode == mmGameMode::CnR)
                {
                    LobbySwitch(IDM_CNR, 1);
                    FillCRRoster();
                }
            }
            else if (dialog && dialog->GetState() == 4 && dialog->GetWidgetID() == 100)
            {
                manager->CloseDialog();
                manager->OpenDialog(IDD_QUIT);
            }
            break;
        case IDM_VEHICLE:
            if (manager->MenuState(-1) == 4)
            {
                if (MenuVehicle->GetWidgetID() == 50)
                    Switch(IDM_SHOWCASE, 1);
                else if (MenuVehicle->GetWidgetID() == 9999)
                {
                    if (MenuVehicle->CurrentVehicleIsLocked())
                        ShowLockedVehicleMessage();
                    else
                        launch(NETMGR.IsHost());
                }
            }
            break;
        case IDD_LOCKED:
        case IDD_CENV:
        case IDD_QUIT:
            if (!dialog)
                break;
            if (dialog->GetState() == 1)
                manager->CloseDialog();
            else if (dialog->GetState() == 4)
            {
                const i32 button = dialog->GetWidgetID();
                if (selected == IDD_QUIT && button == 100)
                {
                    MMSTATE.Shutdown = 1;
                    MMSTATE.GameState = mmGameState::Menus;
                }
                else if (button == 100 || button == 101)
                {
                    if (selected == IDD_CENV && button == 101)
                    {
                        if (manager->underlay_menu_ == MenuHostRace)
                            MenuHostRace->CityChange();
                        else
                            MenuRace->CityChange();
                    }
                    manager->CloseDialog();
                }
            }
            break;
        case IDM_NET_ARENA:
            if (manager->CurrentMenuSelected() != IDM_VEHICLE && manager->CurrentMenuSelected() != IDM_OPTIONS)
                MenuNetArena->ResetGameChat();
            if (manager->MenuState(-1) != 4)
                quitOnBack();
            else if (MenuNetArena->GetWidgetID() == 100)
                vehicleMenu(1);
            else if (MenuNetArena->GetWidgetID() == 9999)
            {
                if (NETMGR.IsHost())
                {
                    NETMGR.SealSession();
                    SendMsg(0x1f9);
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
            break;
    }
    // The original bounds work to twenty polls, independent of result.
    for (int i = 0; i < 20; ++i)
        NETMGR.Update();
}
"""
