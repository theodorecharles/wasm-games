"""Restore local text controls from the supplied Open1560 assembly revision."""

import hashlib


def _layout(marker, fields):
    def patch(source):
        if source.count(marker) != 1 or source.count("#pragma once") != 1:
            raise ValueError(f"unexpected control layout for {marker}")
        return source.replace(marker, fields).replace(
            "#pragma once", '#pragma once\n\n#include "agi/bitmap.h"\n#include "data7/callback.h"\n#include "mmeffects/mmtext.h"\nclass Card2D;')
    return patch


SOURCES = ("mmwidget/ttip.cpp",)

PORTS = {
    "mmwidget/ttip.h": ("c2f8f02ecb5fb6d027a39ca1941e85b9e5e987f1dce36f1a03e3cca94e1bbe79",
        _layout("u8 gap20[0x14];", """u8 gap20[4];
    Ptr<mmTextNode> text_;
    u8 gap28[0xC];""")),
    "mmwidget/icon.h": ("a9482d14042c10df6161b02ff8b328550d4ce82b5ff71cd655004116cdcde8e2",
        _layout("u8 gap74[0x20];", """i32 x_ {}, y_ {};
    Rc<agiBitmap> bitmap_;
    Callback action_;""")),
    "mmwidget/slider.h": ("b02f1261274bf448e1ba22ef34b0b538102583a9c13a7bf4b9e049684ae68b1e",
        _layout("u8 gap74[0x58];", """u8 gap74[8];
    f32 label_width_ {};
    Ptr<class mmSlider> slider_;
    f32 left_ {}, start_ {}, end_ {}, right_ {}, top_ {}, bottom_ {};
    f32 screen_height_ {};
    i32 layout_ {};
    f32* value_ {};
    f32 previous_ {};
    u8 gapac[8];
    Callback on_change_;
    Ptr<mmTextNode> text_;""")),
    "mmwidget/button.h": ("6d3f0a0c897d432cf5896e9035655fca3b57593b475e46ea01e2dfa398d32f6e",
        _layout("u8 gap74[0x40];", """u8 gap74[0x10];
    Ptr<mmTextNode> text_;
    Ptr<Card2D> card_;
    Ptr<i32> field_8c_;
    u8 gap90[4];
    i32 type_ {};
    i32 line_ {};
    i32 effects_ {};
    Callback action_;""")),
    "mmwidget/togglebutton2.h": ("d9d443b4b9252bde648ccd4c66dc0f99e935c3571b2e999c22d3dc9d3b4a37b1",
        _layout("u8 gapB4[0xC];", """Ptr<mmTextNode> status_;
    i32* value_ {};
    i32 state_ {};""")),
    "mmwidget/label.h": ("e9f516f34a231a9b2422b892617565fcfbedb9be3b0577ce92dca120bfe8fb44",
        _layout("u8 gap74[0x14];", """Ptr<mmTextNode> text_;
    void* font_ {};
    i32 flags_ {};
    i32 state_ {};
    f32 elapsed_ {};""")),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("unexpected Open1560 assembly revision for menu controls")
    return HEADERS + LABEL + BUTTON + TOGGLE + SLIDER + ICON + DROPDOWN + TEXTFIELD + TOOLTIP


HEADERS = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "data7/str.h"
#include "core/utf8.h"
#include "mmwidget/textfield.h"
#include <cstdlib>
#include <cstring>
#include <cwctype>
#include "mmwidget/icon.h"
#include "mmwidget/ttip.h"
#include "mmwidget/dropdown.h"
#include "mmwidget/tdwidget.h"
#include "mmwidget/textdrop.h"
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <utility>
#include "data7/callback.h"
#include "eventq7/event.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "mmeffects/card2d.h"
#include "mmeffects/mmtext.h"
#include "mmwidget/manager.h"
#include "mmwidget/slider.h"
#include "mmwidget/sliderbar.h"
#include "mmwidget/button.h"
#include "mmwidget/label.h"
#include "mmwidget/togglebutton2.h"
#include <type_traits>

// The original signed b32 permits -1 as a bitwise toggle. The standalone
// build with bool can only send explicit on/off commands.
template<class T>
static T ControlActive(T prior, T command)
{
    if constexpr (std::is_same_v<T, bool>)
        return command;
    else
        return command == -1 ? ~prior : command != 0;
}
"""


# game.asm 231386–231622. label.cpp owns Action and Switch.
LABEL = r"""
f32 UILabel::TextHeight {};

UILabel::UILabel() : text_(arnew mmTextNode())
{
    AddChild(text_.get());
    ReadOnly = 1;
}

UILabel::~UILabel() = default;

void UILabel::Init(LocString* value, i32 size, f32 x, f32 y, f32 w, f32 h, i32 flags)
{
    flags_ = flags;
    font_ = MenuMgr()->GetFont(size);
    text_->Init(x, y, w, h, 1, 1);
    text_->SetFGColor(MenuMgr()->GetFGColor(0));
    const i32 effects = ((flags & UI_LABEL_CENTER) ? MM_TEXT_CENTER : 0) |
                        ((flags & UI_LABEL_VTOP) ? 0 : MM_TEXT_VCENTER);
    text_->AddText(font_, value, effects, 0, 0);
    if (TextHeight == 0)
    {
        f32 width = 0;
        text_->GetTextDimensions(font_, LOC_TEXT("Just the Height"), width, TextHeight);
    }
}

void UILabel::SetText(LocString* value)
{
    text_->SetString(0, value);
}

void UILabel::Update()
{
    if ((flags_ & 1) && static_cast<double>(Sim()->GetElapsed()) - elapsed_ > 1.0)
    {
        SwitchState(-1);
        elapsed_ = Sim()->GetElapsed();
    }
    asNode::Update();
}

void UILabel::SwitchState(i32 command)
{
    state_ = ControlActive(state_, command);
    text_->SetFGColor(MenuMgr()->GetFGColor(state_ ? 3 : 1));
}
"""


# game.asm 231888–232280. Scope the original 4-byte Init allocation to the
# widget as well, so re-initialization or deletion cannot leak it.
BUTTON = r"""
UIButton::UIButton()
{
    Active = false;
    text_ = arnew mmTextNode();
    AddChild(text_.get());
}

UIButton::~UIButton()
{
    text_.reset();
    card_.reset();
}

void UIButton::Init(LocString* value, i32 size, f32 x, f32 y, f32 w, f32 h, i32 type, Callback callback)
{
    text_->Init(x, y, w, h, 1, 1);
    line_ = text_->AddText(MenuMgr()->GetFont(size), value, 0, 0, 0);
    SetType(type);
    if (card_)
        card_->Init(MenuMgr()->GetCamera(), x, y, w, h, 0);
    Switch(false);
    field_8c_ = arnew i32(0);
    if (value)
        SetString(value);
    action_ = callback;
}

void UIButton::SetString(LocString* value) { text_->SetString(line_, value); }
void UIButton::Update() { asNode::Update(); }

void UIButton::Action(eqEvent event)
{
    if (ReadOnly)
        return;
    if (event.Key.Modifiers ? event.Key.Key == 13 : event.Mouse.Buttons == 1 && !MouseButton)
    {
        MenuMgr()->PlaySound(1);
        action_.Call();
    }
}

void UIButton::SetReadOnly(i32 flag)
{
    ReadOnly = flag != 0;
    if (ReadOnly)
        text_->SetFGColor(MenuMgr()->GetFGColor(5));
    else
        Switch(false);
}

void UIButton::Switch(b32 enabled)
{
    if (ReadOnly)
        return;
    Active = ControlActive(Active, enabled);
    if (card_)
        card_->SetAlpha(Active ? 0.25f : 0);
    text_->SetFGColor(MenuMgr()->GetFGColor(Active ? 3 : 0));
}

void UIButton::SetType(i32 type)
{
    type_ = type;
    effects_ = MM_TEXT_VCENTER;
    if (type == 1 || type == 2)
        effects_ |= MM_TEXT_CENTER;
    if (type == 1)
        effects_ |= MM_TEXT_BORDER;
    text_->SetEffects(0, effects_);
}

void UIButton::Enable() { Enabled = 1; ActivateNode(); }
void UIButton::Disable() { Enabled = 0; DeactivateNode(); }
"""


# game.asm 235965–236288. Retain both the toggle's mouse sound and
# UIButton::Action's selection sound and callback.
TOGGLE = r"""
i32 UIToggleButton2::ToggleBMLoaded {};

UIToggleButton2::UIToggleButton2() : status_(arnew mmTextNode())
{
    AddChild(status_.get());
}

void UIToggleButton2::Init(LocString* label, i32* value, f32 x, f32 y, f32 w, f32 h,
                           i32 font, i32 type, Callback callback)
{
    value_ = value;
    const double labelWidth = static_cast<double>(w) - 0.075;
    UIButton::Init(label, font, x, y, static_cast<f32>(labelWidth), h, type, callback);
    status_->Init(static_cast<f32>(x + labelWidth), y, 0.075f, h, 1, 1);
    status_->AddText(MenuMgr()->GetFont(font), LOC_TEXT(""), MM_TEXT_CENTER | MM_TEXT_VCENTER, 0, 0);
    if (*value_)
        DrawOn();
    else
        DrawOff();
}

void UIToggleButton2::DrawOff()
{
    Disable();
    status_->SetString(0, AngelReadString(514));
    *value_ = 0;
}

void UIToggleButton2::DrawOn()
{
    Enable();
    status_->SetString(0, AngelReadString(515));
    *value_ = 1;
}

void UIToggleButton2::DoToggle()
{
    if (*value_)
        DrawOff();
    else
        DrawOn();
}

void UIToggleButton2::Action(eqEvent event)
{
    if (state_ == 4)
        return;
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 13)
            DoToggle();
    }
    else if (event.Mouse.Buttons == 1 && !MouseButton)
    {
        MenuMgr()->PlaySound(1);
        DoToggle();
    }
    else if (*value_ == 1)
        state_ = 3;
    UIButton::Action(event);
}

void UIToggleButton2::Switch(b32 enabled)
{
    if (state_ == 4)
        return;
    Active = ControlActive(Active, enabled);
    state_ = (*value_ == 1 ? 2 : 0) + (Active ? 1 : 0);
    UIButton::Switch(enabled);
}

void UIToggleButton2::Update() { asNode::Update(); }
void UIToggleButton2::Enable() { state_ = 3; }
void UIToggleButton2::Disable() { state_ = 1; }
"""


# game.asm 222933–223728. Positive layout places the label at left,
# negative above, zero omits it. MenuManager determines the label height.
SLIDER = r"""
UISlider::UISlider() : slider_(arnew mmSlider())
{
    AddChild(slider_.get());
}

UISlider::~UISlider()
{
    slider_.reset();
    text_.reset();
}

void UISlider::Init(LocString* label, f32* value, f32 x, f32 y, f32 w, f32,
                    f32 minimum, f32 maximum, i32 steps, i32 layout, i32, i32 style,
                    Callback callback, UIMenu* menu)
{
    layout_ = layout;
    const f32 height = MenuMgr()->field_D4;
    label_width_ = layout > 0 ? w * (1.0f / 3.0f) : w;
    if (layout)
    {
        text_ = arnew mmTextNode();
        AddChild(text_.get());
        text_->Init(x, y, label_width_, height, 1, 1);
        text_->SetFGColor(MenuMgr()->GetFGColor(0));
        text_->AddText(MenuMgr()->GetFont(MenuMgr()->field_C8), label, MM_TEXT_VCENTER, 0, 0);
    }
    value_ = value;
    previous_ = *value;
    char name[] = "slider";
    slider_->Init(name, this, layout > 0 ? x + label_width_ : x, layout < 0 ? y + height : y,
                  layout > 0 ? w * (2.0f / 3.0f) : w, height, steps, minimum, maximum, style, 1);
    screen_height_ = slider_->GetScreenHeight();
    if (layout < 0)
        screen_height_ += MenuMgr()->field_D4;
    slider_->SetValue(*value_);
    SetMouseParams(0);
    on_change_ = callback;
    Menu = menu;
}

void UISlider::SetPosition(f32 x, f32 y)
{
    if (layout_)
    {
        text_->SetPosition(0, x, y);
        slider_->SetPosition(layout_ > 0 ? x + label_width_ : x, layout_ < 0 ? y + MenuMgr()->field_D4 : y);
        const f32 height = slider_->GetScreenHeight();
        const f32 extra = slider_->FudgeWidth();
        MinX = x;
        MinY = layout_ < 0 ? y + MenuMgr()->field_D4 : y;
        MaxX = static_cast<f32>(double(Width) + extra + x);
        MaxY = MinY + height;
    }
    else
        slider_->SetPosition(x, y);
    SetMouseParams(0);
}

void UISlider::Update()
{
    if (*value_ != previous_)
    {
        SetValue(*value_);
        previous_ = *value_;
        on_change_.Call();
    }
    asNode::Update();
}

void UISlider::Action(eqEvent event)
{
    if (!slider_->IsReadWrite())
        return;
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 0x25)
            *value_ = slider_->Dec();
        else if (event.Key.Key == 0x27)
            *value_ = slider_->Inc();
        else
            return;
        slider_->right_pressed_ = slider_->left_pressed_ = 0;
        on_change_.Call();
        MenuMgr()->PlaySound(2);
    }
    else
    {
        if (event.Mouse.Buttons == 1 && !MouseButton)
            EvalMouseXY(MouseX, MouseY);
        else
            slider_->right_pressed_ = slider_->left_pressed_ = 0;
    }
}

void UISlider::Switch(b32 enabled)
{
    Active = ControlActive(Active, enabled);
    if (slider_->IsReadWrite())
    {
        slider_->highlighted_ = Active ? 1 : 0;
        slider_->right_pressed_ = slider_->left_pressed_ = 0;
    }
    uiWidget::Switch(enabled);
}

void UISlider::SetReadWrite(i32 flag)
{
    slider_->SetReadWrite(flag);
    slider_->SetStep(label_width_);
    ReadOnly = !flag;
    if (!flag)
        Switch(false);
}

f32 UISlider::SetValue(f32 value)
{
    SetData(value);
    return slider_->SetValue(*value_);
}

void UISlider::SetMouseParams(f32 offset)
{
    top_ += offset;
    bottom_ += offset;
    slider_->GetSliderHotSpots(left_, start_, end_, right_, top_, bottom_);
}

void UISlider::EvalMouseXY(f32 x, f32 y)
{
    if (y >= top_ && y <= bottom_ && x >= left_ && x <= right_)
    {
        if (x <= start_)
            SetData(slider_->Dec());
        else if (x <= end_)
        {
            const double fraction = (double(x) - start_) / (double(end_) - start_);
            const double span = double(slider_->maximum_) - slider_->minimum_;
            SetData(slider_->SetValue(static_cast<f32>(fraction * span + slider_->minimum_)));
            slider_->right_pressed_ = slider_->left_pressed_ = 0;
        }
        else
            SetData(slider_->Inc());
        on_change_.Call();
        MenuMgr()->PlaySound(2);
    }
    slider_->right_pressed_ = slider_->left_pressed_ = 0;
}

void UISlider::SetData(f32 value)
{
    *value_ = value;
    previous_ = value;
}

f32 UISlider::GetFudgeWidth() { return slider_->FudgeWidth(); }
f32 UISlider::GetScreenHeight() { return screen_height_; }
"""


# game.asm 231643–231887. CreateDummyBitmap is the original fallback for
# an absent icon. The per-instance name and dimensions come from 4B99F5.
ICON = r"""
UIIcon::UIIcon() = default;

void UIIcon::Init(char* name, f32 x, f32 y)
{
    x_ = static_cast<i32>(double(Pipe()->GetWidth()) * x);
    y_ = static_cast<i32>(double(Pipe()->GetHeight()) * y);
    LoadBitmap(name);
}

void UIIcon::LoadBitmap(char* name)
{
    Rc<agiBitmap> image = as_rc Pipe()->GetBitmap(name, 0, 0, 1);
    if (!image)
    {
        image = Rc<agiBitmap>(CreateDummyBitmap());
        ArAssert(image, "newBits");
    }
    bitmap_ = std::move(image);
    SetToolTipText(LOC_TEXT(name));
}

agiBitmap* UIIcon::CreateDummyBitmap()
{
    char name[32];
    std::snprintf(name, sizeof(name), "*DummyBM:%08x", static_cast<unsigned>(reinterpret_cast<std::uintptr_t>(this)));
    Rc<agiBitmap> image = as_rc Pipe()->CreateBitmap();
    return image && image->Init(name, 50, 50, 0) == 0 ? image.release() : nullptr;
}

void UIIcon::GetHitArea(f32& w, f32& h)
{
    w = static_cast<f32>(double(bitmap_->GetWidth()) / Pipe()->GetWidth());
    h = static_cast<f32>(double(bitmap_->GetHeight()) / Pipe()->GetHeight());
}

void UIIcon::Switch(b32 enabled)
{
    Active = ControlActive(Active, enabled);
    uiWidget::Switch(enabled);
}

void UIIcon::Update()
{
    if (bitmap_)
        CullMgr()->DeclareBitmap(this, bitmap_.get());
    asNode::Update();
}

void UIIcon::Cull()
{
    Pipe()->CopyBitmap(x_, y_, bitmap_.get(), 0, 0, bitmap_->GetWidth(), bitmap_->GetHeight());
}
"""


# game.asm 222095–222912. interface.py owns the constructor, destructor
# and data setters. textdrop.cpp owns AssignString.
DROPDOWN = r"""
void UITextDropdown::Init(LocString* label, i32* value, f32 x, f32 y, f32 w, f32,
                          string values, i32, i32 layout, i32, Callback callback, char* icon)
{
    ValuePtr = value;
    previous_value_ = *value;
    on_change_ = callback;
    Active = false;
    text_.reset();
    f32 scale = 0;
    if (MenuMgr()->Is3D())
    {
        const double minimum = 16.0 / Pipe()->GetHeight();
        scale = MenuMgr()->field_D4;
        scale = scale <= minimum ? static_cast<f32>(minimum) : std::min(scale, 1.f);
    }
    bitmap_ = as_rc Pipe()->GetBitmap("drop_arrow", scale, scale * 3, 1);
    width_ = bitmap_->GetWidth();
    height_ = bitmap_->GetHeight() / 3;
    label_height_ = 0;
    if (layout > 0)
    {
        text_ = arnew mmTextNode();
        AddChild(text_.get());
        text_->Init(x, y, w, MenuMgr()->field_D4, 1, 1);
        text_->AddText(MenuMgr()->GetFont(MenuMgr()->field_C8), label, MM_TEXT_VCENTER, 0, 0);
        label_height_ = MenuMgr()->field_D4;
        text_->SetFGColor(MenuMgr()->GetFGColor(0));
    }
    else if (layout < 0 && icon)
    {
        icon_ = arnew UIIcon();
        AddChild(icon_.get());
        icon_->Init(icon, static_cast<f32>(x + 1.0 / 640), static_cast<f32>(y + 1.0 / 480));
    }
    AddChild(DropWidget.get());
    const double columns = Pipe()->GetWidth();
    const double rows = Pipe()->GetHeight();
    x_ = static_cast<i32>(columns * x);
    y_ = static_cast<i32>(rows * (double(y) + label_height_));
    right_ = static_cast<i32>(columns * w - (width_ + 1) + x_);
    bottom_ = y_ + 1;
    const f32 height = static_cast<f32>(std::clamp(height_ + 2, 16, 100) / rows);
    DropWidget->Init(MenuMgr()->GetCamera(), MenuMgr()->GetFont(MenuMgr()->field_C8),
                     x, y + label_height_, w, height, static_cast<f32>(width_ / columns), values, 0);
    screen_height_ = height + label_height_;
    drop_x_ = x;
    drop_y_ = y + label_height_;
    drop_width_ = w;
    drop_height_ = height;
    SetValue(*ValuePtr);
    Switch(false);
}

void UITextDropdown::Update()
{
    asNode::Update();
    if (bitmap_)
        CullMgr()->DeclareBitmap(this, bitmap_.get());
    if (*ValuePtr != previous_value_)
    {
        SetValue(*ValuePtr);
        previous_value_ = *ValuePtr;
    }
    if (DropWidget->dropdown_->Enabled)
        MenuMgr()->DeclareLastDrawn(DropWidget->dropdown_.get());
}

void UITextDropdown::CaptureAction(eqEvent event)
{
    if (event.Key.Modifiers)
    {
        switch (event.Key.Key)
        {
            case 13:
                SetSliderFocus(0);
                DropWidget->SetValue(DropWidget->highlight_);
                *ValuePtr = DropWidget->selected_;
                on_change_.Call();
                break;
            case 27:
                Switch(false);
                break;
            case 0x25:
            case 0x26:
                MenuMgr()->PlaySound(1);
                DropWidget->DecDrop();
                break;
            case 0x27:
            case 0x28:
                MenuMgr()->PlaySound(1);
                DropWidget->IncDrop();
                break;
        }
    }
    else if (event.Mouse.Buttons == 1)
    {
        auto* active = MenuMgr()->GetActiveWidget();
        if (DropWidget->Capture(active->MouseX, active->MouseY) && MenuMgr()->GetActiveWidget()->MouseButton == 1)
        {
            SetSliderFocus(0);
            DropWidget->SetValue(DropWidget->highlight_);
            *ValuePtr = DropWidget->selected_;
            MenuMgr()->PlaySound(1);
            on_change_.Call();
        }
    }
}

void UITextDropdown::Action(eqEvent event)
{
    if (ReadOnly)
        return;
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 13)
        {
            SetSliderFocus(1);
            MenuMgr()->PlaySound(1);
        }
    }
    else if (event.Mouse.Buttons == 1 && !MouseButton)
    {
        const f32 right = drop_x_ + drop_width_;
        const f32 bottom = drop_y_ + drop_height_;
        if (MouseX >= std::min(drop_x_, right) && MouseX <= std::max(drop_x_, right) &&
            MouseY >= std::min(drop_y_, bottom) && MouseY <= std::max(drop_y_, bottom))
            SetSliderFocus(1);
    }
}

void UITextDropdown::Switch(b32 enabled)
{
    if (ReadOnly)
        return;
    Active = static_cast<i32>(enabled) >= 1;
    if (!enabled)
        SetSliderFocus(0);
    DropWidget->Switch(Active, MenuMgr()->GetFGColor(Active ? 3 : 0));
    if (!DropWidget->IsActive())
        uiWidget::Switch(enabled);
}

void UITextDropdown::SetSliderFocus(i32 focus)
{
    if (MenuMgr()->has_focused_widget_ != focus)
    {
        auto* list = DropWidget->dropdown_.get();
        MenuMgr()->RegisterWidgetFocus(focus, list->X, list->Bottom, list->Width, list->DropHeight, this);
    }
    DropWidget->SetActive(focus == 1);
    focused_ = focus == 1;
    if (focused_)
        ResetToolTip();
}

void UITextDropdown::Cull()
{
    const i32 src_y = focused_ ? 2 * height_ : Active ? height_ : 0;
    Pipe()->CopyBitmap(right_, bottom_, bitmap_.get(), 0, src_y, width_, height_);
}
"""


# game.asm 221009–221998. The supplied SDL port (eventq7/sdlevent.cpp)
# delivers one UTF-8 byte per Key.Char, and mmwidget/textfield.cpp owns
# composition and text-input lifetime in place of a Win32 IME context.
TEXTFIELD = r"""
UITextField::UITextField()
    : Flags(1), LocString513(0), Text(nullptr), TextNode(nullptr), field_84(0), Card(nullptr),
      DataBuffer(nullptr), ActualData{}, DataFormat{}, DataEnd(nullptr), TrailByte(0), LastKey(0),
      field_F6(0), field_F7(0), FontSize(0), DataSize(0), field_100(0), field_104(0), field_108(0),
      Enabled(false), EnteringText(1), NeedsTrailByte(0), ImmContext(nullptr), WantsText(0),
      X(0), Y(0), Width(0), Height(0)
{
    auto text = arnew mmTextNode();
    auto card = arnew Card2D();
    LocString513 = static_cast<u32>(std::atoi(reinterpret_cast<const char*>(AngelReadString(513))));
    Text = text.release();
    Card = card.release();
    AddChild(Text);
    AddChild(Card);
}

UITextField::~UITextField()
{
    delete Text;
    delete Card;
    delete TextNode;
}

void UITextField::Init(LocString* label, char* buffer, f32 x, f32 y, f32 w, f32 h, i32 limit,
                       i32 lines, i32 flags, i32 font, i32, Callback enter, UIMenu* menu)
{
    FontSize = font;
    Flags = flags;
    DataBuffer = DataEnd = buffer;
    DataSize = static_cast<u32>(std::strlen(buffer));
    X = x;
    Y = y;
    Width = w;
    Height = h;
    field_100 = std::clamp(limit, 1, 40);
    field_104 = std::clamp(lines, 1, 20);
    if (Flags & 2)
    {
        Text->Init(x, y, w, h, 1, 1);
        Card->Init(MenuMgr()->GetCamera(), X, Y, w, h, 0.1f);
        std::snprintf(DataFormat, sizeof(DataFormat), " %%s");
    }
    else
    {
        TextNode = (arnew mmTextNode()).release();
        AddChild(TextNode);
        TextNode->Init(X, Y, (Flags & 0x10) ? w : 0.2f, h, 1, 1);
        TextNode->SetFGColor(MenuMgr()->GetFGColor(0));
        TextNode->AddText(MenuMgr()->GetFont(MenuMgr()->field_C8), label, 0, 0, 0);
        if (Flags & 0x10)
            y += MenuMgr()->field_D4;
        else
        {
            w -= 0.2f;
            x += 0.2f;
        }
        Text->Init(x, y, w, h, 1, 1);
        Card->Init(MenuMgr()->GetCamera(), x, y, w, h, 0.1f);
        std::snprintf(DataFormat, sizeof(DataFormat), "%%%ds", field_100);
    }
    field_108 = Text->AddText(MenuMgr()->GetFont(FontSize), LOC_TEXT(DataBuffer),
                              MM_TEXT_REQUIRED | MM_TEXT_BORDER | MM_TEXT_VCENTER, 0, 0);
    SetTextField();
    OnEnter = enter;
    Menu = menu;
    ToggleField(0);
}

void UITextField::CaptureAction(eqEvent event)
{
    KeyAction(&event);
}

void UITextField::Action(eqEvent event)
{
    if (!(Flags & 1) || !event.Key.Modifiers)
        return;
    if (Flags & 8)
    {
        if (event.Key.Key == 13)
        {
            OnEnter.Call();
            ToggleField(-1);
        }
    }
    else if (!LocString513)
        KeyAction(&event);
}

void UITextField::Switch(b32 enabled)
{
    if (MenuMgr()->has_focused_widget_ != enabled && LocString513 == 1)
        MenuMgr()->RegisterWidgetFocus(enabled, X, Y, Width, Height, this);
    Active = ControlActive(Active, enabled);
    ToggleField(Active);
    if (!Active)
        NeedsTrailByte = 0;
    if (TextNode)
        TextNode->SetFGColor(MenuMgr()->GetFGColor(Active ? 3 : 0));
    uiWidget::Switch(enabled);
}

// The original CT_CTYPE1 tests use C1_ALPHA | C1_DIGIT or !C1_CNTRL.
// Test decoded scalar values. Flag 0x80 disallows multibyte input.
static i32 ControlCharacterValid(u32 flags, u32 cp)
{
    if ((flags & 0x80) && cp >= 0x80)
        return 0;
    if (flags & 0x40)
        return std::iswalnum(cp) != 0;
    return cp >= 0x20 && (cp < 0x7f || cp >= 0xa0);
}

i32 UITextField::IsValidChar(u16 code)
{
    return ControlCharacterValid(Flags, code);
}

void UITextField::WmCharHandler(u8 byte)
{
    if (EnteringText == 1 && !WantsText)
    {
        EnteringText = 0;
        DataEnd = DataBuffer;
        *DataEnd = 0;
    }
    else
        WantsText = 0;

    // Only materialize complete characters. TrailByte and the two spare
    // bytes next to LastKey retain at most three pending UTF-8 bytes.
    if ((byte & 0xc0) != 0x80)
        NeedsTrailByte = 0;
    if ((Flags & 0x80) && byte >= 0x80)
        return;
    char bytes[4] {TrailByte, field_F6, field_F7, 0};
    const i32 count = NeedsTrailByte + 1;
    NeedsTrailByte = 0;
    bytes[count - 1] = static_cast<char>(byte);
    u32 state = UTF8_ACCEPT, cp = 0;
    for (i32 i = 0; i < count; ++i)
        if (DecodeUTF8(&state, &cp, static_cast<u8>(bytes[i])) == UTF8_REJECT)
            return;
    if (state != UTF8_ACCEPT)
    {
        if (count < 4)
        {
            TrailByte = bytes[0];
            field_F6 = bytes[1];
            field_F7 = bytes[2];
            NeedsTrailByte = count;
        }
        return;
    }
    if ((DataEnd - DataBuffer) + count > field_100)
        return;
    if (!(cp <= 0xffff ? IsValidChar(static_cast<u16>(cp)) : ControlCharacterValid(Flags, cp)))
        return;
    std::memcpy(DataEnd, bytes, count);
    DataEnd += count;
    *DataEnd = 0;
    if (!(Flags & 4))
        OnEnter.Call();
    MenuMgr()->PlaySound(0);
}

void UITextField::KeyAction(eqEvent* event)
{
    const auto key = event->Key.Key;
    if (key)
        LastKey = static_cast<char>(key);
    switch (key)
    {
        case 8:
            NeedsTrailByte = 0;
            if (DataEnd > DataBuffer)
            {
                // SDL uses UTF-8 in place of CharPrevA's local code page.
                do
                {
                    --DataEnd;
                } while (DataEnd > DataBuffer && (static_cast<u8>(*DataEnd) & 0xc0) == 0x80);
                std::memset(DataEnd, 0, std::strlen(DataEnd));
            }
            SetTextField();
            break;
        case 13:
            NeedsTrailByte = 0;
            OnEnter.Call();
            ToggleField(0);
            if (Flags & 0x20)
                EnteringText = WantsText = 1;
            MenuMgr()->PlaySound(0);
            break;
        case 27:
            NeedsTrailByte = 0;
            if (!(Flags & 4) && (Flags & 0x400))
                OnEnter.Call();
            break;
        case 9:
            NeedsTrailByte = 0;
            ToggleField(0);
            break;
        case 0:
            if (event->Key.Char)
            {
                WmCharHandler(static_cast<u8>(event->Key.Char));
                SetTextField();
            }
            break;
    }
}

void UITextField::Update() { asNode::Update(); }
"""


# game.asm 224335–224348 and 240032–240076.
TOOLTIP = r"""
void uiWidget::SetToolTipText(LocString* value)
{
    if (ToolTip)
        ToolTip->SetText(value);
}

mmToolTip::~mmToolTip() = default;

void mmToolTip::SetText(LocString* value)
{
    text_->SetString(0, value);
}
"""
