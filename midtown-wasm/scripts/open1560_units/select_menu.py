"""Local Open1560 selection menu and callbacks, from the supplied revision.

launcher.py supplies the NetSelectMenu layout. The original service, endpoint
and communication methods remain external references.
"""

import hashlib
import re


# Includes the supplied DisableSessions and WidgetSwitch methods. There are
# no additional assembly bodies for those two calls in this revision.
SOURCES = ("mmui/netselect.cpp", "mmwidget/tscroll.cpp")


def _text_scroll(source):
    marker = "u8 gap74[0x70];"
    if source.count(marker) != 1 or source.count('#include "widget.h"') != 1:
        raise ValueError("unexpected UITextScroll layout")
    source = source.replace('#include "widget.h"', '#include "widget.h"\n#include "data7/str.h"\n#include "data7/callback.h"')
    return source.replace(marker, """friend class UIMenu;
    string values_;
    Ptr<class mmTextNode[]> rows_;
    Ptr<class Card2D> card_;
    u8 gap84[8] {};
    i32 count_ {}, visible_ {}, capacity_ {}, first_ {}, hit_ {-1};
    i32 field_a0_ {1};
    u8 gapa4[4];
    Callback on_select_;
    f32 row_height_ {};
    i32* selection_ {};
    Ptr<class VSWidget> bar_;
    Ptr<string[]> lines_;
    f32 x_ {}, y_ {}, width_ {}, height_ {}, total_width_ {};
    i32 position_ {};""")


PORTS = {"mmwidget/tscroll.h": ("b4e1b4365aaae68655b721c77c54450386bdf91cb694c8c464419eda326a9781", _text_scroll)}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("unexpected Open1560 assembly revision for NetSelectMenu")
    labels = dict(re.findall(r"^(asc_635960|asc_640[E-F][0-9A-F]+|asc_641000|asc_641860|asc_641D7C|asc_641D84) db '([^'\n]*)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[A-F0-9]+)", lambda match: labels[match[1]], MENU + SCROLL)


MENU = r"""
#include "data7/str.h"
#include "localize/localize.h"
#include "mmcityinfo/state.h"
#include "mmgame/interface.h"
#include "mmeffects/mmtext.h"
#include "mmnetwork/network.h"
#include "mmui/netselect.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/manager.h"
#include "mmwidget/navbar.h"
#include "mmwidget/textfield.h"
#include "mmwidget/tscroll.h"
#include <cstdio>

// game.asm 204111–204724. Bind the displayed protocol and host/join groups
// to their original local integer slots. Preserve the two callback channels
// used by bitmap buttons for action and focus respectively.
NetSelectMenu::NetSelectMenu(i32 id) : UIMenu(id)
{
    AssignName(LOC_TEXT("$asc_640ECC"));
    protocol_ = 0;
    const char* initial = MMSTATE.NetName[0] ? MMSTATE.NetName : AngelReadString(401)->Text;
    std::snprintf(net_name_, sizeof(net_name_), "$asc_640EDC", initial);
    std::snprintf(initial_text_, sizeof(initial_text_), "%s", "$asc_640EE0");
    std::snprintf(other_text_, sizeof(other_text_), "%s", "$asc_640EE8");

    const f32 x = UI_LEFT_MARGIN;
    const f32 secondary = static_cast<f32>(double(x) + 0.4f + 0.05);
    f32 y = UI_TOP_MARGIN;
    name_field_ = AddTextField(-1, LOC_TEXT("$asc_640EF0"), net_name_, x, y, 0.24000001f, 0.05f,
                               12, 1, 0x37, static_cast<i32>(MenuMgr()->field_D4), 0,
                               [this] { NetNameCB(); });
    SetFocusWidget(-1);
    y = static_cast<f32>(double(y) + 0.1f + 0.005);
    local_ = AddBMButton(108, "$asc_640EFC"_xconst, x, y, 6, nullptr, &protocol_, 108, 0,
                         [this] { FocusDescription(108); });
    const f32 step = local_->GetScreenHeight();
    y += step;
    ipx_ = AddBMButton(100, "$asc_640F08"_xconst, x, y, 6, nullptr, &protocol_, 100, 0,
                       [this] { FocusDescription(100); });
    y += step;
    tcp_ = AddBMButton(102, "$asc_640F14"_xconst, x, y, 6, nullptr, &protocol_, 102, 0,
                       [this] { FocusDescription(102); });
    y += step;
    serial_ = AddBMButton(103, "$asc_640F20"_xconst, x, y, 6, nullptr, &protocol_, 103, 0,
                          [this] { FocusDescription(103); });
    y += step;
    modem_ = AddBMButton(104, "$asc_640F2C"_xconst, x, y, 6, nullptr, &protocol_, 104, 0,
                         [this] { FocusDescription(104); });
    description_index_ = -1;
    string images;
    images.Init(150);
    images = "$asc_640F38";
    char label[] = "$asc_640F70";
    AddBMLabel(-1, label, &images, 0.6531f, 0.223f, &description_index_);
    description_ = arnew mmTextNode();
    description_->Init(x, y + 2 * step, 0.4f, 0.15f, 1, 0);
    description_->AddText(MenuMgr()->GetFont(16), LOC_TEXT(""), 0x34, 0, 0);

    char options[100] = "$asc_640F88";
    BuildAllTheModemWidgets(secondary, UI_TOP_MARGIN, 0.4f, 0.05f, options);
    BuildAllTheIPXWidgets(secondary, UI_TOP_MARGIN, 0.4f, 0.05f);
    BuildAllTheTCPWidgets(secondary, UI_TOP_MARGIN, 0.4f, 0.05f);
    group_ = 0;
    on_protocol_ = nullptr;
    SetBstate(0);
    std::snprintf(session_label_, sizeof(session_label_), "%s", AngelReadString(402)->Text);
    sessions_ = AddTextScroll(-1, MenuMgr()->GetFont(16), 0.1f, 0.7f, 0.3f, 0.3f,
                              string("$asc_640FA4"), 8, &session_id_, [this] { JoinCallback(); });
    sessions_->InitVScroll(0, 0, 0);
    join_ = AddBMButton(106, "$asc_640FD4"_xconst, 0.6f, 0.6f, 4, [this] { JoinCB(); },
                        &host_join_, 201, 0);
    host_ = AddBMButton(105, "$asc_640FE0"_xconst, 0.75f, 0.6f, 4, [this] { HostCB(); },
                        &host_join_, 200, 0);
    previous_ = AddHotSpot(107, "$asc_640FEC"_xconst, 0.9f, 0.9f, 0, 0);
    previous_x_ = previous_->X;
    previous_y_ = previous_->Y;
    previous_->TurnOff();
    host_join_ = 201;
}

NetSelectMenu::~NetSelectMenu() = default;

// game.asm 204725–204889. byte_640EC8 is shared by all instances and
// initialized to one. The capability query is the original external call.
void NetSelectMenu::PreSetup()
{
    static bool first = true;
    if (first)
    {
        const i32 caps = NETMGR.GetNetworkCaps();
        SetIPXButton(caps & 1);
        SetTCPNetButton(caps & 2);
        SetTCPLocalButton(caps & 2);
        SetModemButton(caps & 4);
        first = false;
    }
    MenuMgr()->GetNavBar()->SetPrevPos(previous_x_, previous_y_);
}

void NetSelectMenu::PostSetup()
{
    MenuMgr()->GetNavBar()->SetPrevPos(0, 0);
}

void NetSelectMenu::HostCB() { host_join_ = 200; }
void NetSelectMenu::JoinCB() { host_join_ = 201; }
i32 NetSelectMenu::GetHostJoin() { return host_join_; }

void NetSelectMenu::FocusDescription(i32 id)
{
    switch (id)
    {
        case 100: description_index_ = 0; break;
        case 108: description_index_ = 1; break;
        case 102: description_index_ = 2; break;
        case 103: description_index_ = 3; break;
        case 104: description_index_ = 4; break;
    }
}

void NetSelectMenu::JoinCallback() { on_join_.Call(); }

void NetSelectMenu::ProtocolBack()
{
    WidgetSwitch(group_, 1);
    on_protocol_.Call();
}

void NetSelectMenu::SetNetname(char* value)
{
    // The supplied field binds DataBuffer to net_name_. Its bounded UTF-8
    // setter updates both the bytes and the rendered text, even on alias.
    name_field_->SetField(value);
}

// game.asm 205024–205056, 205225–205302 and 205322–205336.
UITextScroll* NetSelectMenu::GetSessions() { return sessions_; }
i32 NetSelectMenu::GetSessionID() { return session_id_; }
void NetSelectMenu::SetSession(char* value, i32 index)
{
    if (index <= 4)
        GetSessions()->SetText(index, LOC_TEXT(value));
}

// game.asm 11959–11976. The original clears five display rows only.
void mmInterface::ClearSessions()
{
    char placeholder[] = "$asc_635960";
    for (i32 row = 0; row < 5; ++row)
        MenuNetSelect->SetSession(placeholder, row);
}

void NetSelectMenu::ClearProtocol()
{
    protocol_ = 0;
    ProtocolBack();
}

void NetSelectMenu::SetIPXButton(i32 flag)
{
    if (flag) ipx_->Unkill();
    else ipx_->Kill();
}

void NetSelectMenu::SetTCPNetButton(i32 flag)
{
    if (flag) tcp_->Unkill();
    else tcp_->Kill();
}

void NetSelectMenu::SetModemButton(i32 flag)
{
    if (flag) modem_->Unkill();
    else modem_->Kill();
}

void NetSelectMenu::SetSerialButton(i32 flag)
{
    if (flag) serial_->Unkill();
    else serial_->Kill();
}

void NetSelectMenu::NetNameCB()
{
    Displayf("$asc_641000", net_name_);
    on_name_.Call();
}
"""


SCROLL = r"""
#include "eventq7/event.h"
#include "eventq7/eventq.h"
#include "mmeffects/card2d.h"
#include "mmwidget/vswidget.h"
#include "mmwidget/wstore.h"
#include "vector7/vector4.h"
#include <algorithm>
#include <type_traits>
#include <utility>

// game.asm 214824–214969. The visual rectangle excludes the scrollbar,
// but the input bounds must cover both the rows and the scrollbar.
UITextScroll* UIMenu::AddTextScroll(i32 id, void* font, f32 x, f32 y, f32 w, f32 h, string values,
                                    i32 capacity, i32* selection, Callback select)
{
    ScaleWidget(x, y, w, h);
    auto scroll = arnew UITextScroll();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    scroll->Init(font, x, y, w, h, std::move(values), capacity, selection, select);
    AddWidget(scroll.get(), "$asc_641860"_xconst, x, y, w, h, id, nullptr);
    scroll->MinX = scroll->X = scroll->x_;
    scroll->MinY = scroll->Y = scroll->y_;
    scroll->Width = scroll->width_;
    scroll->Height = scroll->height_;
    scroll->MaxX = scroll->x_ + scroll->total_width_;
    scroll->MaxY = scroll->y_ + scroll->height_;
    scroll->field_6C = 1;
    AddChild(scroll.get());
    return scroll.release();
}

// game.asm 230201–230682. InitVScroll comes from mmwidget/tscroll.cpp.
UITextScroll::UITextScroll() : card_(arnew Card2D()), bar_(arnew VSWidget())
{
    AddChild(bar_.get());
}

UITextScroll::~UITextScroll() = default;

void UITextScroll::Init(void* font, f32 x, f32 y, f32 w, f32 h, string values,
                        i32 capacity, i32* selection, Callback select)
{
    if (w < 0)
        w = 0.1f;
    if (h < 0)
        h = 0.03f;
    capacity_ = std::max(0, capacity);
    selection_ = selection;
    *selection_ = -1;
    rows_.reset();
    first_ = 0;
    hit_ = -1;
    Recalc(std::move(values));
    {
        auto measure = arnew mmTextNode();
        measure->Init(x, y, w, h, 1, 1);
        measure->AddText(MenuMgr()->GetFont(16), LOC_TEXT("$asc_641D7C"), MM_TEXT_VCENTER, 0, 0);
        if (row_height_ == 0)
        {
            f32 unused = 0;
            measure->GetTextDimensions(font, LOC_TEXT("$asc_641D84"), unused, row_height_);
        }
    }
    x_ = x;
    y_ = y;
    width_ = w;
    height_ = capacity_ * row_height_;
    card_->Init(MenuMgr()->GetCamera(), x_, y_, width_, height_, 0.1f);
    card_->SetColor(Vector4 {0, 0, 0, 0.5f});
    for (i32 i = 0; i < visible_; ++i)
    {
        auto& row = rows_[i];
        row.Init(x_, y, width_, row_height_, 1, 1);
        AddChild(&row);
        row.AddText(font, i < count_ ? lines_[i].get_loc() : LOC_TEXT(""),
                    MM_TEXT_CENTER | MM_TEXT_VCENTER, 0, 0);
        y += row_height_;
    }
    on_select_ = select;
    position_ = 0;
    bar_->Init(x_ + width_, y_, 0.05f, height_, &position_, [this] { VScrollCB(); }, 1);
    total_width_ = width_ + bar_->width_;
    SetVScrollVals();
    FillScroll();
    Switch(false);
}

void UITextScroll::VScrollCB()
{
    const i32 segments = bar_->segments_;
    const i32 offset = segments > 0 ? static_cast<i32>((double(position_) / segments) * count_ + 0.5) : 0;
    first_ = std::clamp(offset, 0, std::max(0, count_ - visible_));
    FillScroll();
}

void UITextScroll::SetVScrollVals()
{
    bar_->SetTrough(count_ > 0 ? static_cast<f32>(double(visible_) / count_) : 1.0f);
}

void UITextScroll::SetVScrollPos()
{
    position_ = count_ > 0 ? static_cast<i32>((double(first_) / count_) * bar_->segments_ + 0.5) : 0;
}

// game.asm 230683–231365. Replace the line table at its new length.
// Retain the initialized visible text nodes across content-only changes.
void UITextScroll::Recalc(string values)
{
    values_ = values.get();
    count_ = values.NumSubStrings();
    ResetTextScroll();
    const bool refresh = rows_ && visible_ == capacity_;
    visible_ = capacity_;
    if (!refresh)
        rows_ = arnewa mmTextNode[visible_] {};
    InitTextScroll(values_);
    if (refresh)
    {
        first_ = std::clamp(first_, 0, std::max(0, count_ - visible_));
        if (*selection_ >= count_)
            *selection_ = -1;
        SetVScrollPos();
        SetVScrollVals();
        FillScroll();
    }
}

void UITextScroll::FillScroll()
{
    for (i32 i = 0; i < visible_; ++i)
    {
        const i32 index = first_ + i;
        rows_[i].SetString(0, index < count_ ? lines_[index].get_loc() : LOC_TEXT(""));
        rows_[i].SetFGColor(MenuMgr()->GetFGColor(*selection_ >= 0 && index == *selection_ ? 4 : 0));
    }
}

i32 UITextScroll::GetHit(f32 x, f32 y)
{
    if (height_ <= 0 || x < x_ || x > double(x_) + width_ || y < y_ || y >= double(y_) + height_)
        return -1;
    return static_cast<i32>(((double(y) - y_) / height_) * capacity_);
}

void UITextScroll::Action(eqEvent event)
{
    bar_->Action(event, MouseX, MouseY, MouseButton);
    if (event.Mouse.Buttons != 1 || MouseButton)
        return;
    MenuMgr()->PlaySound(1);
    const i32 hit = GetHit(MouseX, MouseY);
    // Blank rows below the list do not select the previous item again.
    if (hit < 0 || hit >= visible_ || hit + first_ >= count_)
        return;
    hit_ = hit;
    *selection_ = first_ + hit_;
    SetTextColor();
    MenuMgr()->PlaySound(2);
    on_select_.Call();
    FillScroll();
}

template<class T>
static T TextScrollActive(T previous, T command)
{
    if constexpr (std::is_same_v<T, bool>)
        return command;
    else
        return command == -1 ? ~previous : command != 0;
}

void UITextScroll::Switch(b32 enabled)
{
    Active = TextScrollActive(Active, enabled);
    bar_->Switch(Active, 0, 0);
}

void UITextScroll::SetTextColor()
{
    for (i32 i = 0; i < visible_; ++i)
        rows_[i].SetFGColor(MenuMgr()->GetFGColor(*selection_ >= 0 && first_ + i == *selection_ ? 4 : 0));
}

void UITextScroll::SetText(i32 index, LocString* value)
{
    if (index < 0 || index >= count_ || !value)
        return;
    AddTextScrollLine(value->Text, index);
    // Only visible rows have text nodes, and the first row can be scrolled.
    if (index >= first_ && index - first_ < visible_)
        rows_[index - first_].SetString(0, value);
}

void UITextScroll::ResetTextScroll()
{
    lines_ = arnewa string[count_] {};
}

void UITextScroll::InitTextScroll(string values)
{
    for (i32 i = 0; i < count_; ++i)
        lines_[i] = values.SubString(i + 1).get();
}

void UITextScroll::AddTextScrollLine(char* value, i32 index)
{
    if (lines_ && value && *value && index >= 0 && index < count_)
        lines_[index] = value;
}
"""
