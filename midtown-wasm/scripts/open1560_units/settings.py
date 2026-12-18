"""Stage the supplied Open1560 options menus and graphics settings callbacks."""

import hashlib
import re


# The original graphics.cpp is already in mm1_startup. It owns AutoDetect,
# GraphicsOptions::SetRenderer, the selection variables and resolution list.
SOURCES = ("mmui/options.cpp", "mmui/optionsbase.cpp")


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 settings assembly")
    body = HEADERS + BASE + GRAPHICS
    labels = set(re.findall(r"\$(asc_[A-F0-9]+)", body))
    values = dict(re.findall(r"^(" + "|".join(sorted(labels)) + r") db '([a-zA-Z_ |]+)',0$", assembly, re.M))
    if values.keys() != labels:
        raise ValueError(f"Unknown settings strings {sorted(labels - values.keys())}")
    for label, value in values.items():
        body = body.replace("$" + label, value)
    return body


HEADERS = r"""
#include "agiworld/quality.h"
#include "localize/localize.h"
#include "midtown.h"
#include "mmcityinfo/state.h"
#include "mmui/graphics.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/manager.h"
#include "mmwidget/textdrop.h"
#include "pcwindis/dxsetup.h"
#include "pcwindis/setupdata.h"
#include <cstring>

extern i32 MaxTextureQuality;
extern f32 LightQualityOption;
extern i32 ResolutionOption;
extern i32 RendererOption;
extern UITextDropdown* ResolutionDropdown;
extern f32 MaxFarClip;
"""


BASE = r"""
OptionsBase::OptionsBase(i32 id) : UIMenu(id)
{
    field_44 = new char[20] {};
    AddBMButton(500, "$asc_6415B0"_xconst, UI_LEFT_MARGIN, 0.9f, 4,
                [this] { CancelAction(); }, nullptr, -1, 0);
    AddBMButton(501, "$asc_6415BC"_xconst, 0.8f, 0.9f, 4,
                [this] { DoneAction(); }, nullptr, -1, 0);
    AddBMButton(502, "$asc_6415C8"_xconst, 0.35f, 0.9f, 4, nullptr, nullptr, -1, 0);
}

OptionsBase::~OptionsBase()
{
    // UIMenu owns the widgets but not this OptionsBase navigation name.
    delete[] field_44;
}
"""


GRAPHICS = r"""
namespace {
// Shared with the renderer and resolution selection callbacks.
UITextDropdown* textureOptions;
UIBMButton* environmentButton;
UIBMButton* filteringButton;
UIBMButton* reflectionsButton;
UIBMButton* interlaceButton;
} // namespace

void SetTexQualString()
{
    if (!textureOptions)
        return;
    string recommended(LOC_STR(MM_IDS_RECOMMENDED));
    string labels;
    const char* names[] = {LOC_STR(MM_IDS_372), LOC_STR(MM_IDS_373),
                           LOC_STR(MM_IDS_374), LOC_STR(MM_IDS_375)};
    for (i32 i = 0; i < 4; ++i)
    {
        if (i)
            labels += "$asc_64047C";
        labels += names[i];
        // The last entry has no recommendation suffix in the original.
        if (i < 3 && i == MaxTextureQuality)
            labels += recommended.get();
    }
    textureOptions->AssignString(labels);

    const auto& info = dxiInfo[RendererOption];
    // Retail used renderer type zero for software. The supplied SDL
    // renderer uses its own enum value, with the same interlace control.
    if (IsSoftwareRenderer(info.Type) || info.Type == dxiRendererType::Removed_DX6_Soft)
    {
        interlaceButton->Enable();
        filteringButton->Disable();
    }
    else
    {
        interlaceButton->Disable();
        filteringButton->Enable();
    }
    if (info.SmoothAlpha)
        environmentButton->Enable();
    else
        environmentButton->Disable();
    if (info.AdditiveBlending)
        reflectionsButton->Enable();
    else
        reflectionsButton->Disable();
}

GraphicsOptions::GraphicsOptions(i32 id) : OptionsBase(id)
{
    AssignName(LOC_TEXT("$asc_640398"));
    constexpr char navigation[] = "$asc_6403AC";
    static_assert(sizeof(navigation) <= 20);
    std::memcpy(field_44, navigation, sizeof(navigation));

    const f32 width = WIDGET_WIDTH;
    string renderers;
    for (i32 i = 0; i < dxiRendererCount; ++i)
    {
        if (i)
            renderers += "$asc_6403B8";
        renderers += dxiInfo[i].Name;
    }
    RendererOption = dxiRendererChoice;
    ResolutionOption = dxiInfo[RendererOption].ResChoice;
    textureOptions = AddTextDropdown(-1, LOC_TEXT("$asc_6403BC"), &agiRQ.TextureQuality,
        0.1f, 0.25f, width, 0.05f, MenuMgr()->string74, 15, 0, 24, nullptr, nullptr);
    AddTextDropdown(-1, LOC_TEXT("$asc_6403D0"), &agiRQ.TerrainQuality, 0.1f, 0.35f, width,
        0.05f, MenuMgr()->string6C, 15, 0, 24, nullptr, nullptr);
    ResOptions = "";
    ResolutionDropdown = AddTextDropdown(-1, LOC_TEXT("$asc_6403E0"), &ResolutionOption,
        0.1f, 0.45000002f, width, 0.05f, ResOptions, 15, 0, 24, [this] { SetResolution(); }, nullptr);
    SetFocusWidget(-1);
    AddTextDropdown(-1, LOC_TEXT("$asc_6403EC"), &RendererOption, 0.1f, 0.55f, width, 0.05f,
        renderers, 15, 0, 24, [this] { SetRenderer(); }, nullptr);
    AddTextDropdown(-1, LOC_TEXT("$asc_6403F8"), &agiRQ.Shadow, 0.1f, 0.65f, width, 0.05f,
        MenuMgr()->stringAC, 15, 0, 11, nullptr, nullptr);

    const f32 x = static_cast<f32>(double(width) + WIDGET_HEIGHT + 0.1f);
    environmentButton = AddBMButton(-1, "$asc_640400"_xconst, x, 0.15f, 6, nullptr, &agiRQ.EnvMap, -1, 0);
    const f32 step = environmentButton->GetScreenHeight();
    f32 y = step + 0.15f;
    filteringButton = AddBMButton(-1, "$asc_64040C"_xconst, x, y, 6, nullptr, &agiRQ.TexFilter, -1, 0);
    y += step;
    AddBMButton(-1, "$asc_640418"_xconst, x, y, 6, nullptr, &agiRQ.TexturedSky, -1, 0);
    y += step;
    reflectionsButton = AddBMButton(-1, "$asc_640424"_xconst, x, y, 6, nullptr, &agiRQ.SphMap, -1, 0);
    y += step;
    AddBMButton(-1, "$asc_640430"_xconst, x, y, 6, nullptr, &MMSTATE.DisablePeds, -1, 0);
    y += step;
    auto* paging = AddBMButton(-1, "$asc_64043C"_xconst, x, y, 6, nullptr, &MMSTATE.EnablePaging, -1, 0);
    if (page_override != -1)
        paging->Disable();
    y += step;
    interlaceButton = AddBMButton(-1, "$asc_640448"_xconst, x, y, 6, nullptr, &MMSTATE.Interlaced, -1, 0);

    y = static_cast<f32>(y + 0.1);
    AddSlider(-1, LOC_TEXT("$asc_640454"), &agiRQ.FarClip, 0.1f, y, width, 0.05f,
              100.f, MaxFarClip, 11, 0, 24, 0, nullptr);
    y = static_cast<f32>(y + 0.1);
    AddSlider(-1, LOC_TEXT("$asc_640468"), &LightQualityOption, 0.1f, y, width, 0.05f,
              0.f, 3.f, 11, 0, 24, 0, [this] { SetLightQuality(); });
    SetRenderer();
    SetTexQualString();
    SetBstate(0);
}

GraphicsOptions::~GraphicsOptions()
{
    ResolutionDropdown = textureOptions = nullptr;
    environmentButton = filteringButton = reflectionsButton = interlaceButton = nullptr;
}

void GraphicsOptions::SetResolution()
{
    AutoDetect(RendererOption, ResolutionOption);
    SetTexQualString();
}

void GraphicsOptions::SetLightQuality()
{
    agiRQ.LightQuality = static_cast<i32>(LightQualityOption);
}

void GraphicsOptions::PreSetup()
{
    Config.GetGraphics();
    LightQualityOption = static_cast<f32>(agiRQ.LightQuality);
}

void GraphicsOptions::ResetDefaultAction()
{
    RendererOption = dxiRendererChoice;
    for (i32 i = 0; i < dxiRendererCount; ++i)
        dxiInfo[i].ResChoice = dxiResGetRecommended(i, dxiCpuSpeed);
    SetRenderer();
}

void GraphicsOptions::CancelAction()
{
    Config.SetGraphics();
    RendererOption = dxiRendererChoice;
    ResolutionOption = dxiInfo[RendererOption].ResChoice;
}

void GraphicsOptions::DoneAction()
{
    if (RendererOption != dxiRendererChoice)
    {
        OnRendererChanged.Call();
        MMSTATE.GameState = mmGameState::Menus;
        GraphicsChange = 1;
    }
    dxiRendererChoice = RendererOption;
    dxiInfo[RendererOption].ResChoice = ResolutionOption;
    dxiWriteConfigFile();
}
"""
