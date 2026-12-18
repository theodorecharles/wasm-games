"""Standalone MM1 widgets reconstructed from the pinned Open1560 sources."""

import hashlib
import re


def _layout(marker, declarations):
    def patch(source):
        if source.count(marker) != 1 or source.count("#pragma once") != 1:
            raise ValueError(f"Unexpected Open1560 widget layout {marker}")
        return source.replace(marker, declarations).replace(
            "#pragma once", '#pragma once\n\n#include "agi/bitmap.h"\n#include "data7/str.h"\n#include "data7/callback.h"')
    return patch


PORTS = {
    "mmwidget/vscrollbar.h": ("7c88b78c6179b3db181d5716f0a7f0ece701ba732980449d4eabfe3d17ac26fe",
        _layout("u8 gap74[0x98];", """Rc<agiBitmap> inactive_, up_, down_, active_;
    f32 minimum_, maximum_, x_, y_, width_, height_;
    f32 top_, track_top_, track_bottom_, bottom_, left_, right_;
    f32 value_, step_;
    i32 segments_, highlighted_, writable_, first_, last_;
    i32* data_ {};
    u8 gapD4[0x10];
    i32 bar_width_, arrow_height_, segment_height_;
    i32 up_pressed_ {}, down_pressed_ {};
    Callback callback_;""")),
    "mmwidget/vswidget.h": ("99e208717ba07bb8c7a6241f437d128f5161eef78f8a65755ac0ed911c405200",
        _layout("u8 gap20[0xB0];", """Rc<agiBitmap> inactive_, up_, down_, active_;
    f32 x_, y_, width_, height_, trough_height_;
    f32 top_, track_top_, track_bottom_, bottom_, left_, right_;
    i32 trough_steps_, segments_, highlighted_, writable_, first_, last_;
    i32* data_ {};
    i32 previous_ {};
    u8 gap7C[0x10];
    i32 bar_width_, arrow_height_, segment_height_;
    i32 up_pressed_ {}, down_pressed_ {}, selected_ {}, changed_ {};
    i32 span_, arrow_offset_, arrow_width_, top_gap_, bottom_gap_;
    Callback callback_;""")),
    "mmwidget/pointer.h": ("94ef55fc3fe0528bd09671e620d21bd601270f65b607b1804a15ad46487fef59",
        _layout("Vector2 CurrentPos;", "friend class UIBMButton;\n    Vector2 CurrentPos;")),
    "mmwidget/bm_label.h": ("4b351013f4a754dbb09d9f9606b78f9d6669335205163d0fb2aaca99da5681c2",
        _layout("u8 gap74[0x2C];", """i32 field_74;
    Rc<agiBitmap> bitmap_;
    i32 image_width_, image_height_;
    i32* index_;
    i32 loaded_ {}, fallback_index_;
    string names_;
    i32 x_, y_;""")),
    "mmwidget/bm_button.h": ("d8f1e709e8975fe5542487ea69940d0f159fbf2d523fa1d71e58837ed742f4e1",
        _layout("u8 gap74[0x7C];", """friend class UIMenu;
    friend class uiNavBar;
    i32 kind_ {};
    Rc<agiBitmap> bitmap_;
    i32 width_, total_height_, height_, state_;
    class mmTextNode* tooltip_;
    Ptr<class mmToggle2> toggle_;
    i32 checked_;
    i32* value_;
    i32 choice_ {};
    i32 show_tip_ {}, exclusive_ {}, show_toggle_ {}, seven_state_ {};
    i32 x_, y_, sound_;
    f32 hover_time_ {};
    u8 gapC0[8];
    Callback action_, switched_;

public:
    bool IsKilled() const { return state_ == 4; }""")),
    "mmwidget/dropdown.h": ("235bbdc603d0905b4720597498abd01767e99137697c736abbf3f52ccdf500e5",
        _layout("class mmDropDown final : public asNode\n{",
                "class mmDropDown final : public asNode\n{\n    friend class TextDropWidget;\n    friend class UITextDropdown;")),
    "mmwidget/tdwidget.h": ("d511fed1b5426ddb0c2959c5b01b7afcf5ed9f2e198fa627d343a91309204819",
        _layout("u8 gap20[0x18];", """Ptr<class mmDropDown> dropdown_;
    i32 highlight_;
    Ptr<class mmTextNode> text_;
    i32 selected_;
    i32 wrap_;
    i32 line_;""")),
    "mmwidget/sliderbar.h": ("4e853019a1630bb301c498866dbc7409e1d71b65b4169fc37e80bc48c8aeb66c",
        _layout("u8 gap20[0x84];", """Rc<agiBitmap> bitmap20_, bitmap24_, inactive_, bitmap2c_, left_, right_, active_;
    f32 minimum_, maximum_;
    i32 style_ {};
    uiWidget* owner_;
    f32 x_, y_, value_, step_;
    i32 segments_, position_, highlighted_, writable_, steps_;
    u8 gap70[0x10];
    i32 block_width_, block_height_, arrow_width_, arrow_height_;
    i32 left_pressed_ {}, right_pressed_ {}, offset_y_, right_gap_, left_gap_;""")),
    "mmwidget/toggle.h": ("0f7b9ce808fb06dd8348e29b02a586f66497ead4d6d147a97bf07ccc92d94d43",
        _layout("u8 gap20[0x18];", """friend class UIToggleButton;
    Rc<agiBitmap> bitmap_;
    i32 value_;
    i32 width_;
    i32 height_;
    f32 x_;
    f32 y_;""")),
    "mmwidget/toggle2.h": ("8b8c9c446381ddd52afc2e2e127d1be28927330b4f185cdd0dbaa95b14c8a75a",
        _layout("u8 gap20[0x20];", """friend class UIBMButton;
    i32 field_20;
    Rc<agiBitmap> bitmap_;
    i32 width_;
    i32 total_height_;
    i32 height_;
    i32* value_;
    i32 x_;
    i32 y_;""")),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 widget assembly")
    source = HEADERS + POINTER + TOGGLES + DROPDOWN + SLIDER + BITMAPS + SCROLLBARS
    labels = set(re.findall(r"\$(asc_[A-F0-9]+)", source))
    matches = dict(re.findall(r"^(" + "|".join(sorted(labels)) + r") db '([^'\n]+)',0$", assembly, re.M))
    if matches.keys() != labels:
        raise ValueError(f"Unknown Open1560 widget strings {sorted(labels - matches.keys())}")
    for key, value in matches.items():
        source = source.replace("$" + key, value)
    return source


HEADERS = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "eventq7/event.h"
#include "eventq7/eventq.h"
#include "mmwidget/manager.h"
#include "mmwidget/pointer.h"
#include "mmwidget/toggle.h"
#include "mmwidget/toggle2.h"
#include "mmwidget/widget.h"
#include "arts7/sim.h"
#include "data7/callback.h"
#include "data7/str.h"
#include "mmaudio/sound.h"
#include "mmwidget/bm_label.h"
#include "mmwidget/bm_button.h"
#include "localize/localize.h"
#include <cstdint>
#include "mmeffects/mmtext.h"
#include "mmwidget/dropdown.h"
#include "mmwidget/tdwidget.h"
#include "mmwidget/sliderbar.h"
#include "mmwidget/vscrollbar.h"
#include "mmwidget/vswidget.h"
#include "vector7/vector4.h"
#include <algorithm>
#include <cstdio>
#include <utility>
#include <type_traits>
"""


POINTER = r"""
// The standalone ABI narrows b32 to bool. Only the signed original ABI
// can deliver the -1 toggle command. Preserve its bitwise complement.
template<class T>
static T WidgetActive(T previous, T value)
{
    if constexpr (std::is_same_v<T, bool>)
        return value;
    else
        return value == -1 ? ~previous : value != 0;
}

void uiWidget::Enable() { Enabled = 1; }
void uiWidget::Disable() { Enabled = 0; }

void uiWidget::TurnOn()
{
    Enabled = 1;
    ActivateNode();
}

void uiWidget::TurnOff()
{
    Enabled = 0;
    DeactivateNode();
}

void uiWidget::SetReadOnly(i32 value) { ReadOnly = value != 0; }

sfPointer::sfPointer()
    : PrevPos(-1.0f, -1.0f), State(1), CurrentWidget(nullptr)
{}

void sfPointer::Init()
{
    field_3C = 0;
    field_48 = 1.0f;
    field_4C = 100.0f;
}

void sfPointer::ResChange(i32 width, i32 height)
{
    CursorTexture = nullptr;
    CursorTexture = as_rc Pipe()->GetBitmap("$asc_641F2C", 0.05f, 1.0f / 15.0f, 1);
    if (!CursorTexture)
        Quitf("$asc_641F38");
    MaxX = width - 4;
    MaxY = height - 4;
}

f32 sfPointer::GetPointerHeight() { return 0.05f; }

void sfPointer::Update()
{
    CullMgr()->DeclareBitmap(this, CursorTexture.get());
    auto* events = eqEventHandler::SuperQ;
    auto normalize = [](i32 pixel, f32 center, f32 scale) {
        const double value = (static_cast<double>(pixel) - center) * scale;
        return static_cast<f32>((std::clamp(value, -1.0, 1.0) + 1.0) * 0.5);
    };
    CurrentPos.x = normalize(events->mouse_x_, events->center_x_, events->scale_x_);
    CurrentPos.y = normalize(events->mouse_y_, events->center_y_, events->scale_y_);

    // sym_641F1C is shared by pointer instances, initialized once at process start.
    static bool first = true;
    if (first)
    {
        PrevPos = CurrentPos;
        first = false;
    }
    const bool moved = CurrentPos.x != PrevPos.x || CurrentPos.y != PrevPos.y;
    auto action = [this](i32 button) {
        return MenuMgr()->MouseAction(button, CurrentPos.x, CurrentPos.y);
    };
    if (events->buttons_ & 1)
    {
        if (State == 3)
            return;
        if (State == 0 || State == 2)
        {
            if (moved)
                action(2);
            State = 2;
            return;
        }
        CurrentWidget = action(0);
        State = 0;
        if (MenuMgr()->HasFocusedWidget() && CurrentWidget != MenuMgr()->GetFocusedWidget() &&
            !MenuMgr()->GetActiveWidget()->MouseHit)
        {
            MenuMgr()->RegisterWidgetFocus(0, 0, 0, 0, 0, nullptr);
            MenuMgr()->ClearAllWidgets();
        }
        return;
    }
    if (State == 0 || State == 2)
    {
        if (uiWidget* hit = action(1); hit && hit != CurrentWidget)
            hit->MouseHit = 0;
    }
    else if (State != 3 && moved)
    {
        if (!action(2) && !MenuMgr()->HasFocusedWidget())
            MenuMgr()->ClearAllWidgets();
        PrevPos = CurrentPos;
    }
    State = 1;
}

void sfPointer::WaitForRelease() { State = 3; }

void sfPointer::Cull()
{
    auto clip = [](i32 limit, i32 extent, f32 pos) {
        const i32 pixel = static_cast<i32>(static_cast<double>(extent) * pos);
        return pixel <= 0 ? 0 : std::min(pixel, limit);
    };
    Pipe()->CopyClippedBitmap(clip(MaxX, Pipe()->GetWidth(), CurrentPos.x),
                              clip(MaxY, Pipe()->GetHeight(), CurrentPos.y),
                              CursorTexture.get(), 0, 0, CursorTexture->GetWidth(), CursorTexture->GetHeight());
}
"""


TOGGLES = r"""
mmToggle::mmToggle() : value_(0), x_(0), y_(0) {}
mmToggle::~mmToggle() = default;

void mmToggle::Init(char* name, f32 x, f32 y, f32 width, f32 height)
{
    x_ = std::clamp(x, 0.f, 1.f);
    y_ = std::clamp(y, 0.f, 1.f);
    SetSize(width, height);
    LoadBitmap(name);
}

void mmToggle::SetSize(f32 width, f32 height)
{
    if (static_cast<double>(width) + x_ > 1.0)
    {
        Errorf("$asc_642048");
        width = 1.f - x_;
    }
    if (static_cast<double>(height) + y_ > 1.0)
    {
        Errorf("$asc_642064");
        height = 1.f - y_;
    }
    width_ = static_cast<i32>(static_cast<double>(width) * Pipe()->GetWidth());
    if (width == 0)
        Displayf("$asc_642084");
    height_ = static_cast<i32>(static_cast<double>(height) * Pipe()->GetHeight());
}

void mmToggle::LoadBitmap(char* name)
{
    bitmap_ = as_rc Pipe()->GetBitmap(name, static_cast<f32>(width_ * 2), static_cast<f32>(height_), 1);
}

void mmToggle::Update()
{
    if (bitmap_)
        CullMgr()->DeclareBitmap(this, bitmap_.get());
}

void mmToggle::Cull()
{
    const auto x = static_cast<i32>(static_cast<double>(x_) * Pipe()->GetWidth());
    const auto y = static_cast<i32>(static_cast<double>(y_) * Pipe()->GetHeight());
    Pipe()->CopyBitmap(x, y, bitmap_.get(), value_ ? width_ : 0, 0, width_, height_);
}

mmToggle2::mmToggle2() : value_(nullptr), x_(0), y_(0) {}
mmToggle2::~mmToggle2() = default;

void mmToggle2::Init(char* name, f32 x, f32 y, i32* value)
{
    SetPosition(x, y);
    value_ = value;
    LoadBitmap(name);
}

void mmToggle2::LoadBitmap(char* name)
{
    bitmap_ = as_rc Pipe()->GetBitmap(name, 0, 0, 1);
    width_ = bitmap_->GetWidth();
    total_height_ = bitmap_->GetHeight();
    height_ = total_height_ / 5;
}

void mmToggle2::SetPosition(f32 x, f32 y)
{
    x_ = static_cast<i32>(std::clamp(static_cast<double>(x), 0.0, 1.0) * Pipe()->GetWidth());
    y_ = static_cast<i32>(std::clamp(static_cast<double>(y), 0.0, 1.0) * Pipe()->GetHeight());
}

void mmToggle2::Update()
{
    if (bitmap_)
        CullMgr()->DeclareBitmap(this, bitmap_.get());
}

void mmToggle2::Cull()
{
    const i32 index = *value_;
    if (index >= 0 && index < 5)
        Pipe()->CopyBitmap(x_, y_, bitmap_.get(), 0, height_ * index, width_, height_);
}
"""

DROPDOWN = r"""
void mmDropDown::Init(asCamera* camera, void* font, f32 x, f32 y, f32 width, f32 height, string values, i32)
{
    X = x;
    Y = y;
    Width = width < 0 ? 0.1f : width;
    Height = height < 0 ? 0.03f : height;
    Bottom = Y + Height;
    Camera = camera;
    Font = font;
    InitString(std::move(values));
}

void mmDropDown::SetString(string values)
{
    ValuesString = values.get();
    NumValues = ValuesString.NumSubStrings();
}

void mmDropDown::GetCurrentString(char* buffer, i32 index)
{
    // Both original callers provide a 0x50-byte local array.
    std::snprintf(buffer, 0x50, "%s", ValuesString.SubString(index + 1).get());
}

static bool DropDisabled(i32 mask, i32 index)
{
    return (static_cast<u32>(mask) & (1u << (index & 31))) != 0;
}

void mmDropDown::SetDisabledColors()
{
    for (i32 i = 0; i < NumValues; ++i)
    {
        const f32 shade = DropDisabled(DisabledMask, i) ? 0.5f : 1.f;
        Vector4 color(shade, shade, shade, 1.f);
        ValueNodes[i].SetFGColor(color);
    }
}

i32 mmDropDown::FindFirstEnabled()
{
    for (i32 i = 0; i < NumValues; ++i)
        if (!DropDisabled(DisabledMask, i))
            return i;
    return 0;
}

i32 mmDropDown::GetHit(f32 x, f32 y)
{
    if (x < X || x > double(X) + Width || y < Bottom || y > double(Bottom) + DropHeight || DropHeight == 0)
        return -1;
    return static_cast<i32>(((double(y) - Bottom) / DropHeight) * NumValues);
}

void mmDropDown::Update()
{
    if (Enabled)
        asNode::Update();
}

TextDropWidget::TextDropWidget() : selected_(0), wrap_(0)
{
    text_ = arnew mmTextNode();
    AddChild(text_.get());
    dropdown_ = arnew mmDropDown();
}
TextDropWidget::~TextDropWidget() = default;

void TextDropWidget::Init(asCamera* camera, void* font, f32 x, f32 y, f32 width, f32 height,
                          f32, string values, i32 wrap)
{
    if (width < 0)
        width = 0.1f;
    // The second test also writes the width slot in 4BE0EB.
    if (height < 0)
        width = 0.03f;
    wrap_ = wrap;
    dropdown_->Init(camera, font, x, y, width, height, std::move(values), wrap);
    text_->Init(x, y, width, height, 1, 1);
    line_ = text_->AddText(font, LOC_TEXT("$asc_641F68"), 0x15, 0, 0);
    selected_ = SetValue(selected_);
}

void TextDropWidget::SetString(string values)
{
    dropdown_->InitString(std::move(values));
    SetValue(selected_);
}

static i32 DropChoice(i32 index, i32 count, i32 wrap)
{
    if (wrap == 1)
        return index < 0 ? count - 1 : (index >= count ? 0 : index);
    return index <= 0 ? 0 : std::min(index, count - 1);
}

i32 TextDropWidget::SetValue(i32 index)
{
    if (DropDisabled(dropdown_->DisabledMask, index))
        index = dropdown_->FindFirstEnabled();
    selected_ = DropChoice(index, dropdown_->NumValues, wrap_);
    highlight_ = selected_;
    dropdown_->SetHighlight(highlight_);
    char label[0x50];
    dropdown_->GetCurrentString(label, highlight_);
    text_->SetString(0, LOC_TEXT(label));
    return selected_;
}

i32 TextDropWidget::SetHighlight(i32 index)
{
    highlight_ = DropChoice(index, dropdown_->NumValues, wrap_);
    dropdown_->SetHighlight(highlight_);
    char label[0x50];
    dropdown_->GetCurrentString(label, highlight_);
    return selected_;
}

i32 TextDropWidget::IncDrop()
{
    highlight_ = DropChoice(highlight_ + 1, dropdown_->NumValues, 0);
    return SetValue(highlight_);
}

i32 TextDropWidget::DecDrop()
{
    highlight_ = DropChoice(highlight_ - 1, dropdown_->NumValues, 0);
    return SetValue(highlight_);
}

i32 TextDropWidget::Capture(f32 x, f32 y)
{
    const i32 hit = dropdown_->GetHit(x, y);
    if (hit < 0 || hit >= dropdown_->NumValues)
        return 0;
    highlight_ = hit;
    dropdown_->SetHighlight(hit);
    return 1;
}

void TextDropWidget::Switch(i32, Vector4& color) { text_->SetFGColor(color); }
void TextDropWidget::Update() { asNode::Update(); }
i32 TextDropWidget::IsActive() { return dropdown_->Enabled; }
void TextDropWidget::SetActive(i32 active) { dropdown_->Enabled = active; }
ilong TextDropWidget::GetDisabledMask() { return dropdown_->DisabledMask; }

void TextDropWidget::SetDisabledMask(ilong mask)
{
    dropdown_->DisabledMask = mask;
    dropdown_->SetDisabledColors();
}
"""


SLIDER = r"""
mmSlider::mmSlider()
    : minimum_(0), maximum_(2), x_(0), y_(0), value_(0), step_(0.5f), segments_(5),
      position_(0), highlighted_(0), steps_(5)
{
    SetReadWrite(1);
}

mmSlider::~mmSlider()
{
    bitmap20_ = nullptr;
    bitmap24_ = nullptr;
    inactive_ = nullptr;
    active_ = nullptr;
    bitmap2c_ = nullptr;
    left_ = nullptr;
    right_ = nullptr;
}

void mmSlider::Init(char* name, uiWidget* widget, f32 x, f32 y, f32 width, f32, i32,
                    f32 minimum, f32 maximum, i32 style, i32 writable)
{
    SetReadWrite(writable);
    owner_ = widget;
    style_ = style;
    LoadBitmap(name);
    SetPosition(x, y);
    SetStep(width);
    SetRange(minimum, maximum);
}

void mmSlider::LoadBitmap(char*)
{
    const char* prefix = writable_ ? "$asc_641F7C" : "$asc_641F84";
    auto load = [prefix](const char* format) {
        char name[40];
        std::snprintf(name, sizeof(name), format, prefix);
        return as_rc Pipe()->GetBitmap(name, 0, 0, 1);
    };
    active_ = load("$asc_641F90");
    block_width_ = 2;
    block_height_ = active_->GetHeight() / (writable_ ? 3 : 1);
    inactive_ = load("$asc_641F98");
    if (writable_)
    {
        right_ = load(style_ == 1 ? "$asc_641FA4" : "$asc_641FAC");
        arrow_width_ = right_->GetWidth();
        arrow_height_ = right_->GetHeight() / 5;
        right_gap_ = 11;
        left_gap_ = 1;
        offset_y_ = (arrow_height_ - block_height_) / 2;
        left_ = load(style_ == 1 ? "$asc_641FB4" : "$asc_641FBC");
    }
}

void mmSlider::SetReadWrite(i32 value)
{
    writable_ = value != 0;
    char name[] = "$asc_641FC4";
    LoadBitmap(name);
}

i32 mmSlider::IsReadWrite() { return writable_; }

f32 mmSlider::SetValue(f32 value)
{
    value_ = std::clamp(value, minimum_, maximum_);
    UpdatePosition();
    return value_;
}

f32 mmSlider::GetScreenHeight()
{
    return MenuMgr()->Is3D() ? MenuMgr()->field_D4 : static_cast<f32>(arrow_height_) / Pipe()->GetHeight();
}

f32 mmSlider::FudgeWidth()
{
    return static_cast<f32>(right_gap_ + left_gap_) / Pipe()->GetWidth();
}

void mmSlider::SetPosition(f32 x, f32 y) { x_ = x; y_ = y; }

void mmSlider::GetSliderHotSpots(f32& left, f32& start, f32& end, f32& right, f32& top, f32& bottom)
{
    const double width = Pipe()->GetWidth();
    left = x_;
    start = static_cast<f32>(left + (left_gap_ + arrow_width_) / width);
    const double finish = start + (segments_ * block_width_) / width;
    end = static_cast<f32>(finish);
    right = static_cast<f32>(finish + (right_gap_ + arrow_width_) / width);
    top = y_;
    bottom = static_cast<f32>(top + double(arrow_height_) / Pipe()->GetHeight());
}

void mmSlider::UpdatePosition()
{
    const double range = double(maximum_) - minimum_;
    position_ = static_cast<i32>(((double(value_) - minimum_) / range) * (segments_ + 1));
}

f32 mmSlider::Inc() { right_pressed_ = 1; return SetValue(value_ + step_); }
f32 mmSlider::Dec() { left_pressed_ = 1; return SetValue(value_ - step_); }

void mmSlider::SetStep(f32 width)
{
    const i32 span = static_cast<i32>(double(Pipe()->GetWidth()) * width + 0.5) - 2 * arrow_width_;
    segments_ = std::clamp(static_cast<i32>(double(span) / block_width_ + 0.5) - 1, 2, 300);
    if (segments_ > 20)
        steps_ = 20;
    UpdatePosition();
}

void mmSlider::SetRange(f32 minimum, f32 maximum)
{
    if (minimum >= maximum)
    {
        Warningf("$asc_641FC8", minimum, maximum);
        return;
    }
    minimum_ = minimum;
    maximum_ = maximum;
    step_ = static_cast<f32>((double(maximum) - minimum) / (steps_ - 1));
    UpdatePosition();
}

void mmSlider::Update()
{
    if (active_)
        CullMgr()->DeclareBitmap(this, active_.get());
}

void mmSlider::Cull()
{
    i32 x = static_cast<i32>(double(Pipe()->GetWidth()) * x_ + 0.5);
    const i32 y = static_cast<i32>(double(Pipe()->GetHeight()) * y_ + 0.5);
    const i32 on = block_width_ * position_;
    const i32 off = block_width_ * (segments_ - position_);
    i32 left_y = 0, right_y = 0, strip_y = 0;
    if (!owner_->Enabled)
    {
        strip_y = block_height_ * 2;
        left_y = right_y = arrow_height_ * 4;
    }
    else if (highlighted_)
    {
        strip_y = block_height_;
        left_y = arrow_height_ * (left_pressed_ ? 2 : 1);
        right_y = arrow_height_ * (right_pressed_ ? 2 : 1);
    }
    if (writable_)
        Pipe()->CopyBitmap(x, y, left_.get(), 0, left_y, arrow_width_, arrow_height_);
    x += arrow_width_ + left_gap_;
    if (on)
    {
        Pipe()->CopyBitmap(x, y + offset_y_, active_.get(), 0, strip_y, on, block_height_);
        x += on;
    }
    if (off)
    {
        Pipe()->CopyBitmap(x, y + offset_y_, inactive_.get(), 0, strip_y, off, block_height_);
        x += off;
    }
    if (writable_)
        Pipe()->CopyBitmap(x + right_gap_, y, right_.get(), 0, right_y, arrow_width_, arrow_height_);
}
"""

BITMAPS = r"""
// Both supplied fallback routines use a per-instance resource name.
static agiBitmap* WidgetBitmap(const void* owner, const char* format, f32 width, f32 height)
{
    char name[32];
    std::snprintf(name, sizeof(name), format, static_cast<unsigned>(reinterpret_cast<std::uintptr_t>(owner)));
    Rc<agiBitmap> image = as_rc Pipe()->CreateBitmap();
    return image && image->Init(name, width, height, 0) == 0 ? image.release() : nullptr;
}

static i32 WidgetPixel(f32 coord, i32 size, double bias = 0)
{
    return static_cast<i32>(std::clamp(double(coord), 0.0, 1.0) * size + bias);
}

UIBMLabel::UIBMLabel() : index_(nullptr), fallback_index_(0), x_(0), y_(0)
{
    ReadOnly = 1;
}

UIBMLabel::~UIBMLabel() { bitmap_ = nullptr; }

void UIBMLabel::Init(string* names, f32 x, f32 y, i32* index)
{
    x_ = WidgetPixel(x, Pipe()->GetWidth());
    y_ = WidgetPixel(y, Pipe()->GetHeight());
    index_ = index ? index : &fallback_index_;
    SetBitmapName(names);
}

void UIBMLabel::SetBitmapName(string* names)
{
    names_ = names->get();
    if (*index_ < 0)
        loaded_ = *index_;
    else
        LoadBitmap();
}

void UIBMLabel::LoadBitmap()
{
    const i32 count = names_.NumSubStrings();
    if (count < 1)
        return;
    loaded_ = *index_;
    string name = names_.SubString(std::clamp(loaded_, 0, count - 1) + 1);
    Rc<agiBitmap> image = as_rc Pipe()->GetBitmap(name.get(), 0, 0, 1);
    if (!image)
        image = Rc<agiBitmap>(CreateDummyBitmap());
    bitmap_ = std::move(image);
    if (bitmap_)
    {
        image_width_ = bitmap_->GetWidth();
        image_height_ = bitmap_->GetHeight();
    }
}

agiBitmap* UIBMLabel::CreateDummyBitmap()
{
    return WidgetBitmap(this, "$asc_641BE0", 50.f, 50.f);
}

void UIBMLabel::Update()
{
    if (index_ && loaded_ != *index_)
        LoadBitmap();
    if (bitmap_)
        CullMgr()->DeclareBitmap(this, bitmap_.get());
}

void UIBMLabel::Cull()
{
    Pipe()->CopyBitmap(x_, y_, bitmap_.get(), 0, 0, image_width_, image_height_);
}

AudSound* UIBMButton::s_pSound = nullptr;

void UIBMButton::AllocateSounds()
{
    s_pSound = (arnew AudSound(AudSound::GetSoft2DFlags(), 11, -1)).release();
    struct Entry { char name[16]; i32 slot; };
    Entry entries[] = {
        {"$asc_641C98", 0}, {"$asc_641CA8", 1}, {"$asc_641CB0", 3}, {"$asc_641CB8", 4},
        {"$asc_641CC0", 2}, {"$asc_641CCC", 5}, {"$asc_641CD8", 6}, {"$asc_641CE0", 7},
        {"$asc_641CEC", 8}, {"$asc_641CF4", 9}, {"$asc_641D04", 10}
    };
    for (auto& entry : entries)
    {
        s_pSound->Load(entry.name, entry.slot);
        s_pSound->SetVolume(entry.slot ? 0.9f : 0.86f, -1);
    }
}

void UIBMButton::PlaySound()
{
    if (s_pSound && sound_ != -1)
    {
        s_pSound->ActiveSound = sound_;
        s_pSound->PlayOnce(-1.f, -1.f);
    }
}

UIBMButton::UIBMButton()
    : state_(0), tooltip_(nullptr), checked_(0), value_(nullptr), x_(0), y_(0), sound_(0)
{
    Active = 0;
    if (!s_pSound)
        AllocateSounds();
}

UIBMButton::~UIBMButton()
{
    bitmap_ = nullptr;
    delete s_pSound;
    s_pSound = nullptr;
}

i32 UIBMButton::GetDiv()
{
    switch (kind_)
    {
        case 0: return 3;
        case 1: return seven_state_ ? 7 : 4;
        case 2: return 5;
        default: return 1;
    }
}

agiBitmap* UIBMButton::CreateDummyBitmap()
{
    return WidgetBitmap(this, "$asc_641C68", 100.f, 20.f * GetDiv());
}

void UIBMButton::GetSize()
{
    width_ = bitmap_->GetWidth();
    total_height_ = bitmap_->GetHeight();
    height_ = total_height_ / GetDiv();
}

void UIBMButton::LoadBitmap(char* name)
{
    Rc<agiBitmap> image = as_rc Pipe()->GetBitmap(name, 0, 0, 1);
    if (!image)
    {
        image = Rc<agiBitmap>(CreateDummyBitmap());
        ArAssert(image, "$asc_641C40");
    }
    bitmap_ = std::move(image);
    if (bitmap_)
        GetSize();
}

void UIBMButton::Init(char* name, f32 x, f32 y, i32 layout, i32 group, i32* value, i32 choice,
                      i32 sound, LocString*, Callback action, Callback switched)
{
    choice_ = choice;
    action_ = action;
    switched_ = switched;
    seven_state_ = show_toggle_ = exclusive_ = 0;
    value_ = value;
    sound_ = sound;
    switch (layout)
    {
        case 3: kind_ = 0; break;
        case 4: kind_ = 1; break;
        case 5: kind_ = 2; exclusive_ = value_ != nullptr; break;
        case 6:
            kind_ = 2;
            if (value_ && group > 0)
                exclusive_ = 1;
            else if (value_ && *value_)
            {
                state_ = 2;
                checked_ = 1;
            }
            break;
        case 7: kind_ = 1; seven_state_ = 1; break;
    }
    LoadBitmap(name);
    show_tip_ = 0;
    i32 extra = 0;
    if (show_toggle_)
    {
        toggle_ = arnew mmToggle2();
        char radio[] = "$asc_641C24";
        char toggle[] = "$asc_641C30";
        toggle_->Init(exclusive_ ? radio : toggle, x, y, &state_);
        extra = toggle_->width_;
    }
    x_ = WidgetPixel(x, Pipe()->GetWidth(), extra + 0.5);
    y_ = WidgetPixel(y, Pipe()->GetHeight(), 0.5);
}

void UIBMButton::SetPosition(f32 x, f32 y)
{
    i32 extra = 0;
    if (show_toggle_)
    {
        toggle_->SetPosition(x, y);
        extra = toggle_->width_;
    }
    x_ = WidgetPixel(x, Pipe()->GetWidth(), extra);
    y_ = WidgetPixel(y, Pipe()->GetHeight());
    MinX = static_cast<f32>(x_) / Pipe()->GetWidth();
    MinY = static_cast<f32>(y_) / Pipe()->GetHeight();
    MaxX = static_cast<f32>(MinX + double(width_) / Pipe()->GetWidth());
    MaxY = static_cast<f32>(MinY + double(height_) / Pipe()->GetHeight());
}

void UIBMButton::GetHitArea(f32& width, f32& height)
{
    width = static_cast<f32>(width_ + (show_toggle_ ? toggle_->width_ : 0)) / Pipe()->GetWidth();
    height = GetScreenHeight();
}

void UIBMButton::MexOff() { state_ = checked_ = 0; }

void UIBMButton::MexOn()
{
    state_ = 2;
    checked_ = 1;
    if (value_)
        *value_ = choice_;
    action_.Call();
}

void UIBMButton::DoToggle()
{
    if (kind_ != 2)
        return;
    PlaySound();
    checked_ = !checked_;
    if (checked_)
    {
        if (exclusive_)
        {
            if (*value_ != choice_)
                MexOn();
        }
        else
        {
            if (value_)
                *value_ = 1;
            action_.Call();
        }
        state_ = 3;
    }
    else
    {
        state_ = 1;
        if (!exclusive_ && value_)
        {
            *value_ = 0;
            action_.Call();
        }
    }
}

void UIBMButton::Kill() { state_ = 4; SetReadOnly(1); }
void UIBMButton::Unkill() { state_ = value_ && *value_ == 1 ? 2 : 0; SetReadOnly(0); }
void UIBMButton::Enable() { state_ = 0; Enabled = 1; }
void UIBMButton::Disable() { state_ = 4; Enabled = 0; }

void UIBMButton::Switch(b32 active)
{
    uiWidget::Switch(active);
    Active = WidgetActive(Active, active);
    switched_.Call();
    if (show_tip_)
    {
        if (Active)
            hover_time_ = Sim()->GetElapsed();
        else
        {
            if (tooltip_->IsNodeActive())
                tooltip_->DeactivateNode();
            hover_time_ = 0;
        }
    }
    if (ReadOnly || state_ == 4)
        return;
    if (Active)
    {
        if (kind_ != 2 || !checked_)
            state_ = 1;
        else if (!exclusive_ || *value_ == choice_)
            state_ = 3;
    }
    else
        state_ = kind_ == 2 && checked_ ? 2 : 0;
}

void UIBMButton::Action(eqEvent event)
{
    if (ReadOnly || state_ == 4)
        return;
    if (event.Key.Modifiers)
    {
        if (event.Key.Key != 13 && event.Key.Key != 32)
            return;
        if (kind_ == 2 && (!exclusive_ || *value_ != choice_))
            DoToggle();
    }
    else
    {
        if (event.Mouse.Buttons != 1 || MouseButton)
            return;
        MenuMgr()->PlaySound(1);
        if (kind_ == 2)
        {
            DoToggle();
            return;
        }
        state_ = 2;
    }
    PlaySound();
    action_.Call();
}

void UIBMButton::Update()
{
    if (state_ != 4 && value_)
    {
        if (exclusive_)
        {
            if (*value_ == choice_)
            {
                if (!state_)
                    state_ = 2;
                checked_ = 1;
            }
            else if (state_ > 1)
                MexOff();
        }
        else
        {
            if (*value_ && !state_)
                state_ = 2;
            else if (!*value_ && state_ == 2)
                state_ = 0;
            checked_ = *value_ != 0;
        }
    }
    if (show_tip_ && hover_time_ > 0 && !tooltip_->IsNodeActive() &&
        double(Sim()->GetElapsed()) - hover_time_ > DELAYTTIME)
    {
        auto* cursor = MenuMgr()->pointer_.get();
        tooltip_->SetPosition(0, cursor->CurrentPos.x, cursor->CurrentPos.y + cursor->GetPointerHeight());
        tooltip_->ActivateNode();
    }
    if (tooltip_ && tooltip_->IsNodeActive())
        MenuMgr()->DeclareLastDrawn(tooltip_);
    if (bitmap_)
        CullMgr()->DeclareBitmap(this, bitmap_.get());
    asNode::Update();
}

char* UIBMButton::ReturnDescription()
{
    static char description[16];
    const char* name = nullptr;
    if (kind_ == 0)
        name = "$asc_641C78";
    else if (kind_ == 1)
        name = seven_state_ ? "$asc_641C80" : "$asc_641C88";
    else if (kind_ == 2)
        name = "$asc_641C90";
    if (name)
        std::snprintf(description, sizeof(description), "%s", name);
    return description;
}

f32 UIBMButton::GetScreenHeight() { return static_cast<f32>(height_) / Pipe()->GetHeight(); }

void UIBMButton::Cull()
{
    if (state_ < 0 || state_ > 4)
        return;
    i32 row = state_;
    if (kind_ == 0 || kind_ == 1)
    {
        if (state_ == 3)
            return;
        if (state_ == 4 && !seven_state_)
            row = 3;
    }
    else if (kind_ == 2)
    {
        if (!state_ && ReadOnly && !show_toggle_)
            row = 4;
    }
    else
        return;
    Pipe()->CopyBitmap(x_, y_, bitmap_.get(), 0, row * height_, width_, height_);
}
"""

SCROLLBARS = r"""
namespace {
template<class Bar>
void ScrollRelease(Bar& bar)
{
    bar.inactive_ = nullptr;
    bar.active_ = nullptr;
    bar.up_ = nullptr;
    bar.down_ = nullptr;
}

template<class Bar>
void ScrollLoad(Bar& bar, const char* active, const char* inactive, const char* down, const char* up)
{
    bar.active_ = as_rc Pipe()->GetBitmap(active, 0, 0, 1);
    bar.bar_width_ = bar.active_->GetWidth();
    bar.width_ = static_cast<f32>(bar.bar_width_) / Pipe()->GetWidth();
    bar.segment_height_ = bar.active_->GetHeight() / 2;
    bar.inactive_ = as_rc Pipe()->GetBitmap(inactive, 0, 0, 1);
    bar.down_ = as_rc Pipe()->GetBitmap(down, 0, 0, 1);
    bar.arrow_height_ = bar.down_->GetHeight() / 4;
    bar.up_ = as_rc Pipe()->GetBitmap(up, 0, 0, 1);
}

template<class Bar>
void ScrollBounds(Bar& bar, i32 width)
{
    const double height = Pipe()->GetHeight();
    const double arrow = bar.arrow_height_ / height;
    bar.top_ = bar.y_;
    bar.track_top_ = static_cast<f32>(bar.y_ + arrow);
    const double end = bar.track_top_ + bar.segment_height_ * bar.segments_ / height;
    bar.track_bottom_ = static_cast<f32>(end);
    bar.bottom_ = static_cast<f32>(end + arrow);
    bar.height_ = static_cast<f32>(end + arrow - bar.y_);
    bar.left_ = bar.x_;
    bar.right_ = static_cast<f32>(bar.x_ + double(width) / Pipe()->GetWidth());
}

template<class Bar>
void ScrollDraw(Bar& bar, i32 arrowWidth, i32 offset, i32 topGap, i32 bottomGap)
{
    const i32 x = static_cast<i32>(double(Pipe()->GetWidth()) * bar.x_);
    i32 y = static_cast<i32>(double(Pipe()->GetHeight()) * bar.y_);
    const i32 row = bar.highlighted_ ? bar.segment_height_ : 0;
    const i32 arrow = bar.highlighted_ ? bar.arrow_height_ : 0;
    if (bar.writable_)
        Pipe()->CopyBitmap(x - offset, y, bar.up_.get(), 0, arrow * (bar.up_pressed_ ? 2 : 1),
                           arrowWidth, bar.arrow_height_);
    y += bar.arrow_height_ + topGap;
    for (i32 i = 0; i < bar.segments_; ++i)
    {
        auto& bitmap = i >= bar.first_ && i <= bar.last_ ? bar.active_ : bar.inactive_;
        Pipe()->CopyBitmap(x, y, bitmap.get(), 0, row, bar.bar_width_, bar.segment_height_);
        y += bar.segment_height_;
    }
    if (bar.writable_)
        Pipe()->CopyBitmap(x - offset, y + bottomGap, bar.down_.get(), 0, arrow * (bar.down_pressed_ ? 2 : 1),
                           arrowWidth, bar.arrow_height_);
}

template<class Bar>
bool ScrollHit(Bar& bar, f32 x, f32 y)
{
    if (x >= bar.left_ && x <= bar.right_ && y >= bar.top_ && y <= bar.bottom_)
        return true;
    bar.up_pressed_ = bar.down_pressed_ = 0;
    return false;
}

template<class Bar>
i32 ScrollCount(const Bar& bar, f32 height, i32 limit)
{
    const i32 pixels = static_cast<i32>(double(Pipe()->GetHeight()) * height);
    return std::clamp((pixels - bar.arrow_height_ * 2) / bar.segment_height_, 2, limit);
}

template<class Bar>
double ScrollEdge(const Bar& bar, i32 index)
{
    return bar.track_top_ + double(index) * bar.segment_height_ / Pipe()->GetHeight();
}
} // namespace

UIVScrollBar::UIVScrollBar()
    : minimum_(0), maximum_(2), x_(0), y_(0), value_(0), step_(0.5f), segments_(5), highlighted_(0)
{}

UIVScrollBar::~UIVScrollBar() { ScrollRelease(*this); }

void UIVScrollBar::Init(f32 x, f32 y, f32, f32 height, i32 count, f32 minimum, f32 maximum,
                        i32* value, Callback callback, i32 writable)
{
    LoadBitmap();
    SetPosition(x, y);
    SetStep(count, height);
    SetRange(minimum, maximum);
    writable_ = writable;
    SetHotSpots();
    data_ = value;
    callback_ = callback;
}

void UIVScrollBar::LoadBitmap()
{
    ScrollLoad(*this, "$asc_641EC0", "$asc_641ED0", "$asc_641ED8", "$asc_641EE4");
}

void UIVScrollBar::SetHotSpots() { ScrollBounds(*this, bar_width_); }

f32 UIVScrollBar::Inc()
{
    const i32 span = last_ - first_;
    down_pressed_ = 1;
    last_ = std::clamp(last_ + 1, 0, segments_ - 1);
    first_ = last_ - span;
    callback_.Call();
    return static_cast<f32>(first_);
}

f32 UIVScrollBar::Dec()
{
    const i32 span = last_ - first_;
    up_pressed_ = 1;
    first_ = std::clamp(first_ - 1, 0, segments_ - span - 1);
    last_ = first_ + span;
    callback_.Call();
    return static_cast<f32>(first_);
}

void UIVScrollBar::SetStep(i32, f32 height)
{
    segments_ = ScrollCount(*this, height, 30);
    SetTrough(0, 0.25f);
}

void UIVScrollBar::SetRange(f32 minimum, f32 maximum)
{
    if (minimum >= maximum)
    {
        Warningf("$asc_641EF0", minimum, maximum);
        return;
    }
    minimum_ = minimum;
    maximum_ = maximum;
    step_ = static_cast<f32>((double(maximum) - minimum) / (segments_ - 1));
}

void UIVScrollBar::SetTrough(f32 start, f32 fraction)
{
    const double end = double(start) + fraction;
    if (end > 1)
        return;
    auto segment = [this](double t) {
        return static_cast<i32>(std::clamp(t * segments_, 0.0, double(segments_ - 1)));
    };
    first_ = segment(start);
    last_ = segment(end);
}

void UIVScrollBar::Update()
{
    if (active_)
        CullMgr()->DeclareBitmap(this, active_.get());
}

void UIVScrollBar::Switch(b32 active)
{
    Active = WidgetActive(Active, active);
    highlighted_ = Active != 0;
}

void UIVScrollBar::Action(eqEvent event)
{
    if (!writable_)
        return;
    if (event.Key.Modifiers)
    {
        if (event.Key.Key != 0x25 && event.Key.Key != 0x27)
            return;
        *data_ = static_cast<i32>(event.Key.Key == 0x25 ? Dec() : Inc());
        up_pressed_ = down_pressed_ = 0;
        MenuMgr()->PlaySound(2);
    }
    else if (event.Mouse.Buttons == 1 && !MouseButton)
        EvalMouseXY(MouseX, MouseY);
    else
        up_pressed_ = down_pressed_ = 0;
}

void UIVScrollBar::EvalMouseXY(f32 x, f32 y)
{
    if (!ScrollHit(*this, x, y))
        return;
    if (y <= track_top_)
        *data_ = static_cast<i32>(Dec());
    else if (y <= track_bottom_)
    {
        if (y < ScrollEdge(*this, first_))
            *data_ = static_cast<i32>(Dec());
        else if (y > ScrollEdge(*this, last_ + 1))
            *data_ = static_cast<i32>(Inc());
        up_pressed_ = down_pressed_ = 0;
    }
    else
        *data_ = static_cast<i32>(Inc());
    MenuMgr()->PlaySound(2);
}

void UIVScrollBar::Cull() { ScrollDraw(*this, bar_width_, 0, 0, 0); }
void UIVScrollBar::SetPosition(f32 x, f32 y) { x_ = x; y_ = y; }
void UIVScrollBar::Enable() { highlighted_ = 1; up_pressed_ = down_pressed_ = 0; }
void UIVScrollBar::Disable() { highlighted_ = up_pressed_ = down_pressed_ = 0; }

VSWidget::VSWidget() : x_(0), y_(0), segments_(5), highlighted_(0), top_gap_(2), bottom_gap_(2) {}
VSWidget::~VSWidget() { ScrollRelease(*this); }

void VSWidget::Init(f32 x, f32 y, f32, f32 height, i32* value, Callback callback, i32 writable)
{
    LoadBitmap();
    x_ = x;
    y_ = y;
    CalcTroughRatio(height);
    writable_ = writable;
    SetHotSpots();
    data_ = value;
    previous_ = *value;
    callback_ = callback;
    SyncData();
}

void VSWidget::LoadBitmap()
{
    ScrollLoad(*this, "$asc_641FFC", "$asc_642008", "$asc_642018", "$asc_642024");
    arrow_width_ = down_->GetWidth();
    arrow_offset_ = (arrow_width_ - bar_width_) / 2;
}

void VSWidget::CalcTroughRatio(f32 height)
{
    const double pixels = double(Pipe()->GetHeight()) * height;
    const i32 available = static_cast<i32>(pixels - (top_gap_ + bottom_gap_ + 2 * arrow_height_));
    trough_steps_ = available / segment_height_ - 1;
    trough_height_ = static_cast<f32>((trough_steps_ + 1) * segment_height_ + 2 * arrow_height_)
        / Pipe()->GetHeight();
    SetStep(trough_steps_, height);
}

void VSWidget::SetHotSpots() { ScrollBounds(*this, arrow_width_); }

void VSWidget::SyncData()
{
    if (data_)
    {
        last_ = static_cast<i32>(std::clamp(double(*data_) + span_, 0.0, double(segments_ - 1)));
        first_ = last_ - span_;
        previous_ = *data_ = first_;
    }
}

f32 VSWidget::Inc()
{
    down_pressed_ = 1;
    last_ = std::clamp(last_ + 1, 0, segments_ - 1);
    *data_ = first_ = last_ - span_;
    callback_.Call();
    changed_ = 1;
    return static_cast<f32>(first_);
}

f32 VSWidget::Dec()
{
    up_pressed_ = 1;
    first_ = std::clamp(first_ - 1, 0, segments_ - span_ - 1);
    last_ = first_ + span_;
    *data_ = first_;
    callback_.Call();
    changed_ = 1;
    return static_cast<f32>(first_);
}

void VSWidget::SetStep(i32, f32 height)
{
    segments_ = ScrollCount(*this, height, 200);
    SetTrough(0.25f);
}

void VSWidget::SetTrough(f32 fraction)
{
    const i32 length = static_cast<i32>(std::clamp(double(fraction), 0.0, 1.0) * segments_);
    span_ = std::clamp(length - 1, 1, segments_ - 1);
    SyncData();
}

void VSWidget::Update()
{
    if (data_ && *data_ != previous_)
        SyncData();
    if (active_)
        CullMgr()->DeclareBitmap(this, active_.get());
}

void VSWidget::Switch(i32 active, f32, f32)
{
    selected_ = active == -1 ? ~selected_ : active != 0;
    highlighted_ = selected_ != 0;
}

i32 VSWidget::Action(eqEvent event, f32 x, f32 y, i32 mode)
{
    if (!writable_)
        return 0;
    changed_ = 0;
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 0x25 || event.Key.Key == 0x27)
        {
            if (event.Key.Key == 0x25)
                Dec();
            else
                Inc();
            MenuMgr()->PlaySound(2);
        }
    }
    else if (event.Mouse.Buttons == 1 && (!mode || mode == 2))
        EvalMouseXY(x, y, !mode);
    else
        up_pressed_ = down_pressed_ = 0;
    return mode == 2 ? 0 : changed_;
}

void VSWidget::EvalMouseXY(f32 x, f32 y, i32 playSound)
{
    if (!ScrollHit(*this, x, y))
        return;
    if (y <= track_top_)
        Dec();
    else if (y <= track_bottom_)
    {
        // Keep stepping until the pointer falls inside the highlighted
        // interval or the selection no longer moves.
        i32 before = -1;
        while (y < ScrollEdge(*this, first_) && before != first_)
        {
            before = first_;
            Dec();
        }
        before = -1;
        while (y > ScrollEdge(*this, last_ + 1) && before != last_)
        {
            before = last_;
            Inc();
        }
        changed_ = 1;
        up_pressed_ = down_pressed_ = 0;
    }
    else
        Inc();
    if (playSound)
        MenuMgr()->PlaySound(2);
}

void VSWidget::Cull() { ScrollDraw(*this, arrow_width_, arrow_offset_, top_gap_, bottom_gap_); }
"""
