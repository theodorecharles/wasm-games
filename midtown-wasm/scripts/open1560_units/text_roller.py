"""Open1560 menu text roller, arrow hit tests and bracket icons."""

from hashlib import sha256


def _roller(source: str) -> str:
    marker = "u8 gap74[0xD0];"
    if source.count(marker) != 1 or source.count('#include "widget.h"') != 1:
        raise ValueError("Unexpected text roller layout")
    source = source.replace('#include "widget.h"', '''#include "widget.h"
#include "agi/bitmap.h"
#include "data7/str.h"
#include "data7/callback.h"''')
    return source.replace(marker, """i32 fallback_ {}, ready_ {};
    Ptr<class mmTextNode> text_;
    Ptr<class mmTextNode> label_;
    f32 field_84 {};
    char format_[16] {};
    i32* value_ {};
    i32 previous_ {}, digits_ {}, count_ {}, wrap_ {}, mode_ {}, field_B0 {};
    Rc<agiBitmap> up_, down_, frame_, badge_;
    f32 x_ {}, y_ {}, width_ {}, height_ {};
    f32 arrow_x_ {}, arrow_width_ {}, arrow_height_ {}, field_E0 {};
    f32 up_y_ {}, down_y_ {}, frame_width_ {}, frame_height_ {}, label_height_ {};
    i32 button_width_ {}, button_height_ {}, pressed_ {};
    i32 button_x_ {}, top_ {}, bottom_ {}, text_x_ {}, text_y_ {}, badge_x_ {}, badge_y_ {};
    i32 half_width_ {}, frame_offset_ {};
    string choices_;
    Callback changed_;""")


PORTS = {
    "mmwidget/textroller2.h": ("886d699099ce45884a52a2a096b340e300e8424b5c3077a12b68fa032f0263ef", _roller),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 text roller assembly")
    return _HEAD + _ROLLER + _MENU


_HEAD = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "eventq7/event.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "mmeffects/mmtext.h"
#include "mmwidget/icon.h"
#include "mmwidget/manager.h"
#include "mmwidget/menu.h"
#include "mmwidget/textroller2.h"
#include "mmwidget/wstore.h"
#include <algorithm>
#include <cstdio>
#include <type_traits>
#include <utility>
static_assert(sizeof(UITextRoller2) == sizeof(uiWidget) + 0xd0);
"""

_ROLLER = r"""
UITextRoller2::UITextRoller2() : text_(arnew mmTextNode())
{
    AddChild(text_.get());
    value_ = &fallback_;
    MouseButton = 0;
    ReadOnly = 0;
}

UITextRoller2::~UITextRoller2() = default;

void UITextRoller2::Init(LocString* label, i32* value, f32 x, f32 y, f32 w, f32 h, string choices,
                         i32 digits, i32 wrap, i32 mode, i32 font, Callback callback, UIMenu* menu)
{
    wrap_ = wrap;
    mode_ = mode;
    value_ = value ? value : &fallback_;
    Menu = menu;
    changed_ = callback;
    pressed_ = 0;
    ready_ = 0;
    auto* pipe = Pipe();
    auto* manager = MenuMgr();
    if (!pipe || !manager || pipe->GetWidth() <= 0 || pipe->GetHeight() <= 0) return;
    const double columns = pipe->GetWidth(), rows = pipe->GetHeight();
    frame_ = as_rc pipe->GetBitmap("drop_frame", 0, 0, 1);
    down_ = as_rc pipe->GetBitmap("roller_down", 0, 0, 1);
    up_ = as_rc pipe->GetBitmap("roller_up", 0, 0, 1);
    frame_width_ = frame_ ? f32(frame_->GetWidth()) : 0.0f;
    frame_height_ = frame_ ? f32(frame_->GetHeight() / 2) : 0.0f;
    button_width_ = down_ ? down_->GetWidth() : 0;
    button_height_ = down_ ? down_->GetHeight() / 3 : 0;
    x_ = x;
    y_ = y;
    width_ = w;
    height_ = button_height_ ? f32(2.0 * button_height_ / rows) : h;
    field_84 = height_;
    label_height_ = 0;
    badge_ = nullptr;
    if (mode == 0 || mode == 1)
    {
        if (!label_)
        {
            label_ = arnew mmTextNode();
            AddChild(label_.get());
        }
        if (mode == 1)
        {
            width_ = w * 0.5f;
            x_ += width_;
            label_->Init(x, y, width_, height_, 1, 1);
        }
        else
        {
            label_height_ = manager->field_D4 * 1.5f;
            y_ += label_height_;
            field_84 += label_height_;
            label_->Init(x, y, w, h, 1, 1);
        }
        label_->AddText(manager->GetFont(manager->field_C8), label, 1, 0, 0);
        label_->SetFGColor(manager->GetFGColor(1));
    }
    else
    {
        label_.reset();
        if (mode == 2 && label)
        {
            badge_ = as_rc pipe->GetBitmap(label->Text, 0, 0, 1);
            if (badge_)
            {
                badge_x_ = i32(double(x) * columns);
                badge_y_ = i32(double(y) * rows);
                const double offset = badge_->GetWidth() / columns;
                x_ = f32(x + offset);
                width_ = f32(w - offset);
            }
        }
    }
    half_width_ = i32((columns * width_ - button_width_) * 0.5);
    frame_offset_ = i32(frame_width_) - half_width_;
    const double textWidth = std::max(0.0, width_ - button_width_ / columns);
    width_ = f32(textWidth);
    button_x_ = i32((double(x_) + textWidth) * columns);
    top_ = i32(y_ * rows);
    bottom_ = top_ + button_height_;
    arrow_x_ = f32(button_x_ / columns);
    arrow_width_ = f32(button_width_ / columns);
    arrow_height_ = f32(button_height_ / rows);
    up_y_ = f32(top_ / rows);
    down_y_ = f32(bottom_ / rows);
    text_x_ = i32(x_ * columns);
    text_y_ = i32(y_ * rows);
    text_->Init(x_, y_, width_, height_, 1, 1);
    text_->AddText(manager->GetFont(font), LOC_TEXT("  "), 3, 0, 0);
    text_->SetFGColor(manager->GetFGColor(0));
    ready_ = 1;
    digits_ = std::clamp(digits, 1, 20);
    // The original constructs a temporary padded string and discards it.
    // The visible text and all later selections use unmodified choices.
    std::snprintf(format_, sizeof(format_), "[%%%ds]", digits_);
    SetString(std::move(choices));
}

void UITextRoller2::SetString(string choices)
{
    choices_ = choices.get() ? choices.get() : "";
    count_ = choices_.NumSubStrings();
    SetValue(*value_);
}

void UITextRoller2::SetText()
{
    if (!ready_) return;
    string selected = choices_.SubString(*value_ + 1);
    // mmTextNode copies this synchronously into its fixed line buffer.
    char display[256];
    std::snprintf(display, sizeof(display), "%s", selected.get());
    text_->SetString(0, LOC_TEXT(display));
}

i32 UITextRoller2::SetValue(i32 value)
{
    previous_ = value;
    const i32 last = std::max(count_ - 1, 0);
    if (wrap_ == 1) *value_ = value < 0 ? last : value > last ? 0 : value;
    else *value_ = std::clamp(value, 0, last);
    SetText();
    return *value_;
}

i32 UITextRoller2::Inc()
{
    MenuMgr()->PlaySound(2);
    pressed_ = 1;
    return SetValue(*value_ >= count_ ? count_ : *value_ + 1);
}

i32 UITextRoller2::Dec()
{
    MenuMgr()->PlaySound(2);
    pressed_ = 2;
    return SetValue(*value_ <= 0 ? -1 : *value_ - 1);
}

void UITextRoller2::Update()
{
    if (*value_ != previous_)
    {
        SetValue(*value_);
        previous_ = *value_;
        changed_.Call();
    }
    if (down_) CullMgr()->DeclareBitmap(this, down_.get());
    asNode::Update();
}

template<typename T>
static T rollerActive(T current, T requested)
{
    if constexpr (std::is_same_v<T, bool>) return requested;
    else return requested == -1 ? ~current : requested != 0;
}

void UITextRoller2::Switch(b32 active)
{
    Active = rollerActive(Active, active);
    if (ready_)
    {
        auto& color = MenuMgr()->GetFGColor(Active ? 3 : 0);
        if (label_) label_->SetFGColor(color);
        text_->SetFGColor(color);
    }
    uiWidget::Switch(Active);
}

void UITextRoller2::Action(eqEvent event)
{
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 0x25)
        {
            if (*value_) MenuMgr()->PlaySound(1);
            Dec();
        }
        else if (event.Key.Key == 0x27)
        {
            if (*value_ != count_ - 1) MenuMgr()->PlaySound(1);
            Inc();
        }
        else return;
        pressed_ = 0;
        changed_.Call();
        previous_ = *value_;
    }
    else if (event.Mouse.Buttons == 1 && !MouseButton) EvalMouseXY(MouseX, MouseY);
    else pressed_ = 0;
}

void UITextRoller2::EvalMouseXY(f32 x, f32 y)
{
    const auto inside = [](f32 value, f32 start, f32 length) {
        const f32 end = start + length;
        return value >= std::min(start, end) && value <= std::max(start, end);
    };
    if (button_width_ <= 0 || button_height_ <= 0 || !inside(x, arrow_x_, arrow_width_))
    {
        pressed_ = 0;
        return;
    }
    if (inside(y, up_y_, arrow_height_)) Inc();
    else if (inside(y, down_y_, arrow_height_)) Dec();
    else return;
    previous_ = *value_;
    changed_.Call();
}

void UITextRoller2::Cull()
{
    auto* pipe = Pipe();
    if (!pipe) return;
    if (mode_ == 2 && badge_)
        pipe->CopyBitmap(badge_x_, badge_y_, badge_.get(), 0, 0, badge_->GetWidth(), badge_->GetHeight());
    const i32 row = Active ? button_height_ : 0;
    if (up_)
        pipe->CopyBitmap(button_x_, top_, up_.get(), 0, (pressed_ & 1) ? 2 * row : row,
                         button_width_, button_height_);
    if (down_)
        pipe->CopyBitmap(button_x_, bottom_ + 1, down_.get(), 0, (pressed_ & 2) ? 2 * row : row,
                         button_width_, button_height_);
}
"""

_MENU = r"""
UITextRoller2* UIMenu::AddTextRoller2(i32 id, LocString* label, i32* value, f32 x, f32 y,
                                    f32 w, f32 h, string choices, i32 wrap, i32 digits,
                                    i32 mode, i32 font, Callback callback)
{
    ScaleWidget(x, y, w, h);
    auto roller = arnew UITextRoller2();
    if (MenuMgr()->widget_array_ && MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    roller->Init(label, value, x, y, w, h, std::move(choices), digits, wrap, mode, font, callback, this);
    AddWidget(roller.get(), label ? label->Text : nullptr, x, y, w, h, id, nullptr);
    roller->MinX = x;
    roller->MinY = y;
    roller->MaxX = x + w;
    roller->MaxY = y + roller->field_84;
    AddChild(roller.get());
    return roller.release();
}

void MenuManager::AddBrackets(UIIcon*, UIIcon*, uiWidget* widget, f32 before, f32 after)
{
    // The icon arguments are passed by value. Both new children belong to
    // the target widget and are destroyed when its node tree is released.
    if (!widget) return;
    auto left = arnew UIIcon();
    auto right = arnew UIIcon();
    static char leftName[] = "roller_lside", rightName[] = "roller_rside";
    left->Init(leftName, widget->X - before, widget->Y);
    right->Init(rightName, widget->X + widget->Width + after, widget->Y);
    widget->AdoptChild(std::move(left));
    widget->AdoptChild(std::move(right));
}
"""
