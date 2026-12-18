"""Local Open1560 control setup and assignment, from the supplied source revision.

The Windows calibration launcher stays an external call. The existing input
manager owns device initialization, polling, and the actual input configuration.
"""

import hashlib
import re


SOURCES = ("mmui/control.cpp", "mmui/dlg_ctrl.cpp", "mmwidget/cwarray.cpp")


def _layout(marker, fields, includes):
    def patch(source):
        if source.count(marker) != 1 or source.count("#pragma once") != 1:
            raise ValueError(f"Unsupported controls declaration {marker}")
        return source.replace(marker, fields).replace("#pragma once", "#pragma once\n\n" + includes)
    return patch


PORTS = {
    "mmui/control.h": ("255ab386a158f226ac516e7bd29cf137c8309e7086d529b5a19907956a2745cc",
        _layout("u8 gap6EC8[0x40];", """ControlBase controls_;
    Ptr<class mmMouseSteerBar> mouse_bar_;
    UITextDropdown* devices_;
    UICWArray* assignments_;
    UIBMButton* feedback_;
    i32 input_type_;
    UIBMButton* pov_;
    UIBMButton* calibrate_;
    UIBMButton* reverse_;
    f32 top_, steering_ {};
    i32 warning_ {};""", '#include "controlbase.h"')),
    "mmeffects/mousesteerbar.h": ("2057322b250fbd4e5acc38812eb2cc992b12e0ad7c7b3026773378117122583d",
        _layout("u8 gap20[0x24];", """Rc<agiBitmap> bar_, cursor_;
    i32 x_, y_, cursor_x_, cursor_y_, travel_, inset_;
    f32* steering_;""", '#include "agi/bitmap.h"')),
    "mmwidget/cwarray.h": ("752231a7d54745e22aac5f8f3c651723923f244f155e3cc792918b38e777be75",
        _layout("u8 gap74[0x68];", """Ptr<Card2D> background_;
    i32 rows_;
    Ptr<i32[]> row_indices_;
    f32 height_, x_, y_, width_, row_height_, edge_;
    Ptr<UIControlWidget[]> controls_;
    UIControlWidget* active_ {};
    i32 count_, capturing_ {}, input_type_, first_ {}, enabled_count_ {};
    i32 wait_release_ {}, capture_result_ {};
    Ptr<VSWidget> scroll_;
    i32 position_ {};
    f32 hit_width_;
    Callback conflict_;""",
                '#include "controlwidget.h"\n#include "vswidget.h"\n#include "mmeffects/card2d.h"')),
    "mmwidget/controlwidget.h": ("ecff147947402400bc3577168627855837712e0b32650c63e7ab62abe4682923",
        _layout("u8 gap74[0x44];", """i32 capturing_ {};
    mmIO* binding_;
    u8 gap7C[4];
    Ptr<class mmTextNode> label_, description_;
    Ptr<class Card2D> label_card_, description_card_;
    i32 label_index_, description_index_;
    Ptr<char[]> buffer_;
    u8 gap9C[4];
    Callback action_;
    f32 offset_;""", '#include "data7/callback.h"')),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 control assembly")
    body = HEADERS + SETUP + STEERING + WIDGET + ARRAY + ASSIGNMENT
    labels = set(re.findall(r"\$(asc_[A-F0-9]+)", body))
    values = dict(re.findall(r"^(" + "|".join(sorted(labels)) + r") db '([a-zA-Z_ -]+)',0$", assembly, re.M))
    if values.keys() != labels:
        raise ValueError(f"Missing Open1560 control labels {sorted(labels - values.keys())}")
    for label, value in values.items():
        body = body.replace("$" + label, value)
    return body


HEADERS = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "eventq7/event.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "mmcityinfo/state.h"
#include "mmeffects/mmtext.h"
#include "mmeffects/mousesteerbar.h"
#include "mminput/io.h"
#include "mmui/control.h"
#include "mmui/dlg_ctrl.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/cwarray.h"
#include "mmwidget/manager.h"
#include "mmwidget/pointer.h"
#include "mmwidget/slider.h"
#include "mmwidget/textdrop.h"
#include "mmwidget/wstore.h"
#include "vector7/vector4.h"
#include <algorithm>
#include <cstring>
"""


SETUP = r"""
Dialog_ControlAssign::Dialog_ControlAssign(i32 id, f32 x, f32 y, f32 w, f32 h, char* background)
    : PUMenuBase(id, x, y, w, h, background)
{
    AssignName(LOC_TEXT("$asc_6409CC"));
    AddBMButton(100, "$asc_6409DC"_xconst, 0.15f, 0.5f, 4, nullptr, nullptr, -1, 0);
    AddBMButton(101, "$asc_6409E4"_xconst, 0.65f, 0.5f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
}

ControlSetup::ControlSetup(i32 id) : OptionsBase(id), input_type_(static_cast<i32>(MMSTATE.InputType))
{
    AssignName(LOC_TEXT("$asc_640CA8"));
    constexpr char navigation[] = "$asc_640CB8";
    static_assert(sizeof(navigation) <= 20);
    std::memcpy(field_44, navigation, sizeof(navigation));

    // As in PUControl, use an i32 for the widget and explicitly synchronize
    // with the enum. Accessing an enum through an i32* is not portable.
    devices_ = AddTextDropdown(-1, LOC_STRING(MM_IDS_307), &input_type_, UI_LEFT_MARGIN,
        UI_TOP_MARGIN, WIDGET_WIDTH, WIDGET_HEIGHT, MenuMgr()->controller_names_,
        15, 0, 24, [this] { ControlSelect(); }, nullptr);
    top_ = static_cast<f32>(UI_TOP_MARGIN + 0.05);
    devices_->SetDisabledMask(GameInput()->DeviceConnected() ? 0 : -4);
    assignments_ = AddCWArray(-1, 0.4687f, UI_TOP_MARGIN, 0.65f, MenuMgr()->field_D8, 17,
                              [this] { BadAssignCB(); });
    CreateDeviceOptions();
    controls_.InitSensitivity();
    InitCustomControls();
    mouse_bar_ = arnew mmMouseSteerBar();
    mouse_bar_->Init(0.1f, 0.85f, &steering_);
    SetBstate(0);
}

ControlSetup::~ControlSetup() = default;

void ControlSetup::CreateDeviceOptions()
{
    feedback_ = AddBMButton(-1, "$asc_640CC4"_xconst, 0.1f, 0.1f, 6,
        [this] { SetFFPermissions(); }, &MMSTATE.EnableFF, -1, 0);
    const auto slider = [this](LocString* title, f32* value, f32 min, f32 max, Callback callback) {
        return AddSlider(-1, title, value, 0.1f, 0.1f, WIDGET_WIDTH, 0.03f,
                         min, max, 11, 0, 16, 0, callback);
    };
    controls_.feedback_ = slider(LOC_TEXT("$asc_640CD0"), &GameInput()->ForceFeedbackScale, 0, 2, nullptr);
    controls_.road_ = slider(LOC_TEXT("$asc_640CF4"), &GameInput()->RoadForceScale, 0, 2, nullptr);
    calibrate_ = AddBMButton(-1, "$asc_640D18"_xconst, 0.1f, 0.1f, 4,
        [this] { LaunchJoyCpl(); }, nullptr, -1, 0);
    reverse_ = AddBMButton(-1, "$asc_640D24"_xconst, 0.1f, 0.1f, 6, nullptr, &GameInput()->AutoReverse, -1, 0);
    controls_.steering_ = slider(LOC_TEXT("$asc_640D30"), &controls_.sensitivity_, 0.5f, 2,
                                 [this] { SetSensitivityCB(); });
    controls_.dead_zone_ = slider(LOC_TEXT("$asc_640D48"), &GameInput()->JoyDeadZone, 0, 0.33f, nullptr);
    pov_ = AddBMButton(-1, "$asc_640D60"_xconst, 0.1f, 0.1f, 6, nullptr, &GameInput()->HasCoolie, -1, 0);
}

void ControlSetup::DeactivateAllDeviceOptions()
{
    feedback_->Disable();
    controls_.feedback_->Disable();
    controls_.road_->Disable();
    calibrate_->Disable();
    reverse_->Disable();
    controls_.steering_->Disable();
    controls_.dead_zone_->Disable();
    pov_->Disable();
}

f32 ControlSetup::SetControlPosition(uiWidget* widget, f32, f32)
{
    // As supplied, layout comes from the menu's widget data. This
    // routine enables the widget and returns the spacing only.
    widget->Enable();
    return static_cast<f32>(widget->GetScreenHeight() + 0.005);
}

void ControlSetup::ActivateDeviceOptions()
{
    DeactivateAllDeviceOptions();
    f32 y = top_;
    const auto show = [this, &y](uiWidget* widget) { y += SetControlPosition(widget, UI_LEFT_MARGIN, y); };
    switch (MMSTATE.InputType)
    {
        case mmInputType::Mouse:
        case mmInputType::Gamepad:
            show(reverse_);
            show(controls_.steering_);
            break;
        case mmInputType::Keyboard:
            show(reverse_);
            break;
        case mmInputType::Joystick:
        case mmInputType::Wheel2Axis:
            show(reverse_);
            if (MMSTATE.InputType == mmInputType::Joystick)
                show(pov_);
            show(calibrate_);
            show(controls_.steering_);
            show(controls_.dead_zone_);
            show(feedback_);
            if (GameInput()->HasForceFeedback)
            {
                y = static_cast<f32>(y + 0.02);
                show(controls_.feedback_);
                show(controls_.road_);
            }
            break;
    }
}

void ControlSetup::SetSensitivityCB() { controls_.SetSensitivity(); }

void ControlSetup::ControlSelect()
{
    MMSTATE.InputType = static_cast<mmInputType>(input_type_);
    GameInput()->Init(input_type_);
    // A device may have gone away since the menu was opened. Init selects
    // the actual available input configuration in that case.
    input_type_ = InputConfiguration;
    MMSTATE.InputType = static_cast<mmInputType>(input_type_);
    assignments_->Reset();
    assignments_->Redraw();
    ActivateDeviceOptions();
    controls_.InitSensitivity();
    InitCustomControls();
    SetFFPermissions();
}

void ControlSetup::PreSetup()
{
    StoreCurrentSetup();
    input_type_ = static_cast<i32>(MMSTATE.InputType);
    devices_->SetDisabledMask(GameInput()->DeviceConnected() ? 0 : -4);
    ActivateDeviceOptions();
    controls_.InitSensitivity();
    InitCustomControls();
    SetFFPermissions();
}

void ControlSetup::SetFFPermissions()
{
    const bool allowed = GameInput()->HasForceFeedback && MMSTATE.EnableFF;
    controls_.feedback_->SetEnabled(allowed);
    controls_.road_->SetEnabled(allowed);
}

void ControlSetup::InitCustomControls()
{
    pov_->SetEnabled(InputConfiguration == 2 && GameInput()->JoystickHasCoolie());
    const bool supported = GameInput()->HasForceFeedback != 0;
    feedback_->SetEnabled(supported);
    controls_.feedback_->SetEnabled(supported);
    controls_.road_->SetEnabled(supported);
}

void ControlSetup::Update()
{
    steering_ = GameInput()->GetSteering();
    UIMenu::Update();
}

void ControlSetup::StoreCurrentSetup() { Config.GetControls(); }

void ControlSetup::ResetDefaultAction()
{
    Config.DefaultControls();
    Config.SetControls();
    GameInput()->AutoSetup();
    assignments_->DefaultCFG();
    input_type_ = static_cast<i32>(MMSTATE.InputType);
    ControlSelect();
}

void ControlSetup::CancelAction()
{
    Config.SetControls();
    input_type_ = static_cast<i32>(MMSTATE.InputType);
}

void ControlSetup::BadAssignCB()
{
    if (assignments_->capture_result_ == 2)
        warning_ = 1;
    else if (assignments_->capture_result_ == 0)
        warning_ = 2;
}

void ControlSetup::ClearBadAssignment() { warning_ = 0; }

void ControlSetup::CancelBadAssignment()
{
    ClearBadAssignment();
    assignments_->ResetCapture();
}

void ControlSetup::VerifyBadAssignment()
{
    if (warning_ != 1)
    {
        CancelBadAssignment();
        return;
    }
    ClearBadAssignment();
    assignments_->ForceCapture();
}
"""


STEERING = r"""
mmMouseSteerBar::mmMouseSteerBar() = default;

void mmMouseSteerBar::Init(f32 x, f32 y, f32* steering)
{
    steering_ = steering;
    bar_ = as_rc Pipe()->CreateBitmap();
    cursor_ = as_rc Pipe()->CreateBitmap();
    bar_->Init("$asc_64A374", 0, 0, 1);
    cursor_->Init("$asc_64A380", 0, 0, 1);
    x_ = static_cast<i32>(double(Pipe()->GetWidth()) * x);
    y_ = static_cast<i32>(double(Pipe()->GetHeight()) * y);
    cursor_y_ = y_ - 16;
    travel_ = bar_->GetWidth() / 2 - 15;
    inset_ = cursor_->GetWidth() / 4;
}

void mmMouseSteerBar::Update()
{
    CullMgr()->DeclareBitmap(this, bar_.get());
    CullMgr()->DeclareBitmap(this, cursor_.get());
}

void mmMouseSteerBar::Cull()
{
    cursor_x_ = x_ + inset_ + travel_ + static_cast<i32>(double(travel_) * *steering_);
    Pipe()->CopyBitmap(x_, y_, bar_.get(), 0, 0, bar_->GetWidth(), bar_->GetHeight());
    Pipe()->CopyBitmap(cursor_x_, cursor_y_, cursor_.get(), 0, 0, cursor_->GetWidth(), cursor_->GetHeight());
}
"""


WIDGET = r"""
UIControlWidget::UIControlWidget()
{
    buffer_ = arnewa char[40];
    label_ = arnew mmTextNode();
    AddChild(label_.get());
    label_card_ = arnew Card2D();
    description_ = arnew mmTextNode();
    AddChild(description_.get());
    description_card_ = arnew Card2D();
}

UIControlWidget::~UIControlWidget() = default;

void UIControlWidget::Init(f32 x, f32 y, f32 w, f32 h, f32 offset, mmIO* io, Callback action)
{
    binding_ = io;
    MouseButton = 0;
    action_ = action;
    offset_ = offset;
    Width = w;
    Height = h;
    const f32 half = w * 0.5f;
    label_->Init(x, y, half, h, 1, 1);
    label_index_ = label_->AddText(MenuMgr()->GetFont(MenuMgr()->field_CC), LOC_TEXT(binding_->Name.get()), 1, 0, 0);
    label_->SetFGColor(MenuMgr()->GetFGColor(1));
    label_card_->Init(MenuMgr()->GetCamera(), x, y, half, h, 0);
    const f32 right = static_cast<f32>(double(x) + offset + half);
    description_->Init(right, y, half, h, 1, 1);
    description_->SetFGColor(MenuMgr()->GetFGColor(1));
    char initial[80] {};
    binding_->GetDescription(initial, sizeof(initial));
    description_index_ = description_->AddText(MenuMgr()->GetFont(MenuMgr()->field_CC),
                                               LOC_TEXT(initial), 3, 0, 0);
    description_card_->Init(MenuMgr()->GetCamera(), right, y, half, h, 0);
    description_card_->SetColor(Vector4(0.5f, 0.5f, 0, 1));
    label_card_->SetColor(Vector4(0, 0.5f, 0.5f, 1));
    Active = 0;
}

void UIControlWidget::SetPosition(f32 x, f32 y, f32 w, f32)
{
    MinX = X = x;
    MinY = Y = y;
    MaxX = x + Width;
    MaxY = y + Height;
    field_6C = 0;
    label_->SetPosition(0, x, y);
    label_card_->SetPosition(x, y);
    const f32 right = static_cast<f32>(double(x) + offset_ + w * 0.5);
    description_->SetPosition(0, right, y);
    description_card_->SetPosition(right, y);
}

void UIControlWidget::Update()
{
    if (binding_->Changed)
        UpdateField();
    asNode::Update();
}

void UIControlWidget::UpdateField()
{
    binding_->GetDescription(buffer_.get(), 40);
    description_->SetString(0, LOC_TEXT(buffer_.get()));
}

void UIControlWidget::Action(eqEvent event)
{
    if (!capturing_ && (event.Key.Modifiers ? event.Key.Key == 13 : event.Mouse.Buttons == 1 && !MouseButton))
        action_.Call();
}

void UIControlWidget::Switch(b32 active)
{
    Active = active;
    label_->SetFGColor(MenuMgr()->GetFGColor(Active ? 2 : 1));
    description_->SetFGColor(MenuMgr()->GetFGColor(Active ? 3 : 1));
}

void UIControlWidget::EnableField()
{
    capturing_ = 1;
    description_->SetFGColor(MenuMgr()->GetFGColor(3));
    MenuMgr()->RegisterWidgetFocus(true, X + Width * 0.5f, Y, Width * 0.5f, Height, this);
}

void UIControlWidget::DisableField()
{
    capturing_ = 0;
    description_->SetFGColor(MenuMgr()->GetFGColor(1));
    MenuMgr()->RegisterWidgetFocus(false, 0, 0, 0, 0, nullptr);
    MenuMgr()->Flush();
}

void UIControlWidget::TurnOn() { ActivateNode(); Enable(); }
void UIControlWidget::TurnOff() { DeactivateNode(); Disable(); }
"""


ARRAY = r"""
UICWArray* UIMenu::AddCWArray(i32 id, f32 x, f32 y, f32 w, f32 h, i32 rows, Callback conflict)
{
    ScaleWidget(x, y, w, h);
    auto controls = arnew UICWArray();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, w, h))
    {
        x += menu_x_;
        y += menu_y_;
    }
    controls->Init(x, y, w, h, rows, conflict);
    AddWidget(controls.get(), "$asc_641878"_xconst, x, y, w, h, id, nullptr);
    controls->MinX = controls->x_;
    controls->MinY = controls->y_;
    controls->MaxX = controls->x_ + controls->hit_width_;
    controls->MaxY = controls->y_ + controls->height_;
    AddChild(controls.get());
    return controls.release();
}

UICWArray::UICWArray()
{
    background_ = arnew Card2D();
    scroll_ = arnew VSWidget();
    AddChild(scroll_.get());
    ReadOnly = 1;
}

void UICWArray::Init(f32 x, f32 y, f32 w, f32 h, i32 rows, Callback conflict)
{
    rows_ = rows;
    x_ = x;
    y_ = y;
    width_ = w;
    row_height_ = h;
    height_ = static_cast<f32>(double(rows) * h + 0.01);
    conflict_ = conflict;
    background_->Init(MenuMgr()->GetCamera(), x, y, w, height_, 0.5f);
    scroll_->Init(static_cast<f32>(double(x) + w + 0.040625f), y, 0.1f, height_, &position_,
                  [this] { VScrollCB(); }, 1);
    hit_width_ = static_cast<f32>(double(scroll_->width_) + w + 0.040625f);
    edge_ = x + w;
    count_ = IOID_COUNT;
    controls_ = arnewa UIControlWidget[count_];
    active_ = nullptr;
    row_indices_ = arnewa i32[rows_];
    f32 top = static_cast<f32>(y + 0.005);
    for (i32 i = 0; i < count_; ++i)
    {
        AddChild(&controls_[i]);
        controls_[i].Init(x, top, w, static_cast<f32>(h - 0.002), 0, &GameInput()->IO[i], nullptr);
        top += h;
    }
    Redraw();
}

void UICWArray::Reset()
{
    first_ = 0;
    SetVScrollPos();
}

void UICWArray::VScrollCB()
{
    const i32 maxFirst = std::max(0, enabled_count_ - rows_);
    const i32 steps = scroll_->trough_steps_;
    const i32 next = steps > 0 ? static_cast<i32>(double(position_) * enabled_count_ / steps + 0.5) : 0;
    first_ = std::clamp(next, 0, maxFirst);
    Redraw();
}

void UICWArray::SetVScrollVals()
{
    const f32 fraction = enabled_count_ ? static_cast<f32>(rows_) / enabled_count_ : 1.f;
    if (fraction < 1)
        scroll_->ActivateNode();
    else
        scroll_->DeactivateNode();
    scroll_->SetTrough(fraction);
}

void UICWArray::SetVScrollPos()
{
    position_ = enabled_count_ ? static_cast<i32>(double(first_) * scroll_->trough_steps_ / enabled_count_ + 0.5) : 0;
}

void UICWArray::Redraw()
{
    // Hidden rows must never retain the prior device's input identifiers.
    std::fill_n(row_indices_.get(), rows_, -1);
    enabled_count_ = 0;
    f32 top = static_cast<f32>(y_ + 0.005);
    for (i32 i = 0; i < count_; ++i)
    {
        const auto& io = GameInput()->IO[i];
        auto& row = controls_[i];
        if (io.Enabled && !io.MultiAssign)
        {
            const i32 index = enabled_count_++ - first_;
            if (index >= 0 && index < rows_)
            {
                row.SetPosition(x_, top, width_, static_cast<f32>(row_height_ - 0.002));
                row.TurnOn();
                row_indices_[index] = i;
                top += row_height_;
                continue;
            }
        }
        row.TurnOff();
    }
    input_type_ = static_cast<i32>(MMSTATE.InputType);
    SetVScrollVals();
}

void UICWArray::Switch(b32 active)
{
    Active = active;
    scroll_->Switch(Active, 0, 0);
}

void UICWArray::Action(eqEvent event)
{
    if (!scroll_)
        return;
    const bool scrolled = scroll_->Action(event, MouseX, MouseY, MouseButton) != 0;
    if (scrolled)
    {
        if (!MenuMgr()->HasFocusedWidget())
            MenuMgr()->RegisterWidgetFocus(true, scroll_->left_, scroll_->top_,
                scroll_->right_ - scroll_->left_, scroll_->bottom_ - scroll_->top_, this);
    }
    else
        MenuMgr()->RegisterWidgetFocus(false, 0, 0, 0, 0, nullptr);
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 13)
            conflict_.Call();
        // VSWidget::Action already handles the arrow keys on writable bars.
        else if (!scrolled && event.Key.Key == 0x25)
            scroll_->Dec();
        else if (!scrolled && event.Key.Key == 0x27)
            scroll_->Inc();
    }
    else if (event.Mouse.Buttons == 1 && !MouseButton && !capturing_ &&
             MouseX >= x_ && MouseX < edge_ && MouseY >= y_ && row_height_ > 0)
    {
        const double row = (double(MouseY) - y_) / row_height_;
        if (row < rows_)
        {
            const i32 index = row_indices_[static_cast<i32>(row)];
            if (index >= 0)
            {
                EnterCapture(index);
                wait_release_ = 1;
            }
        }
    }
}

void UICWArray::CaptureAction(eqEvent event)
{
    auto* current = MenuMgr()->GetActiveWidget();
    if (event.Mouse.Buttons == 1 && current->MouseButton == 1)
        MenuMgr()->RegisterWidgetFocus(false, 0, 0, 0, 0, nullptr);
    else
        scroll_->Action(event, current->MouseX, current->MouseY, current->MouseButton);
}

void UICWArray::Update()
{
    if (!MenuMgr()->GetDialogMenu())
    {
        if (capturing_)
        {
            if (wait_release_)
                wait_release_ = eqEventHandler::SuperQ->buttons_ & 1;
            else
                CheckCapture();
        }
        if (active_ && active_->binding_->Changed)
            active_->UpdateField();
        if (input_type_ != static_cast<i32>(MMSTATE.InputType))
            Redraw();
    }
    asNode::Update();
}

void UICWArray::EnterCapture(i32 index)
{
    if (index < 0 || index >= count_)
        return;
    if (active_)
        active_->DisableField();
    active_ = &controls_[index];
    capturing_ = 1;
    GameInput()->CaptureState(1);
    active_->EnableField();
}

void UICWArray::ForceCapture()
{
    if (active_ && capturing_ && capture_result_ == 2)
    {
        GameInput()->ForceAssignment(active_->binding_);
        AcceptCapture();
    }
}

void UICWArray::AcceptCapture()
{
    active_->UpdateField();
    active_->DisableField();
    capturing_ = 0;
    GameInput()->CaptureState(0);
    MenuMgr()->pointer_->WaitForRelease();
}

void UICWArray::ResetCapture()
{
    if (active_)
        active_->DisableField();
    capturing_ = wait_release_ = 0;
    GameInput()->CaptureState(0);
}

void UICWArray::CheckCapture()
{
    const i32 key = GameInput()->ReturnStateCaptured();
    if (!key)
        return;
    if (key == (MM_POLL_KEYBOARD | 1))
    {
        ResetCapture();
        return;
    }
    const u8 scan = static_cast<u8>(key);
    if ((key & MM_POLL_KEYBOARD) && scan >= 0x3b && scan <= 0x44)
    {
        capture_result_ = 0;
        conflict_.Call();
        return;
    }
    capture_result_ = GameInput()->BuildCaptureIO(key, active_->binding_, GameInput()->CaptureEvent);
    if (capture_result_ == 1)
        AcceptCapture();
    else if (capture_result_ == 2 || !capture_result_)
        conflict_.Call();
}
"""


ASSIGNMENT = r"""
namespace {
bool variableControl(const mmIO* io)
{
    return io->IoIndex == IOID_THROT || io->IoIndex == IOID_BRAKE || io->IoIndex == IOID_HAND;
}
} // namespace

i32 mmInput::SanityCheck(mmIO* io, i32 device, i32 component)
{
    // SanityCheckioType can convert a pedal between analog and digital.
    // Preview only. A duplicate may yet be canceled by the player.
    auto& binding = io->GetIODev();
    const i32 savedType = binding.IoType;
    const i32 result = binding.SanityCheckioType(variableControl(io), device, component);
    binding.IoType = savedType;
    return result >= 0;
}

i32 mmInput::IsAlreadyAssigned(mmIO* io, i32 device, i32 component, i32 remove)
{
    for (i32 i = 0; i < IOID_COUNT; ++i)
    {
        if (static_cast<u32>(i) == io->IoIndex)
            continue;
        const i32 slot = InputConfiguration * IOID_COUNT + i;
        auto& candidate = IODev[slot];
        if (candidate.Device != device || !IO[i].CompareComponent(component))
            continue;
        LastUnassigned = slot;
        if (remove)
        {
            candidate.Device = candidate.Component = 0;
            IO[i].Changed = true;
        }
        else if (IO[i].MultiAssign)
            return -1;
        else if (IO[i].Enabled)
            // Slot zero is a real binding (mouse map). Keep its index in
            // LastUnassigned but never misreport it as "no conflict".
            return slot == 0 ? 1 : slot;
    }
    return 0;
}

void mmInput::AssignIO(mmIO* io, i32 device, i32 component)
{
    io->Assign(device, component);
    io->Changed = true;
    IsAlreadyAssigned(io, device, component, 1);
    if (variableControl(io))
        io->GetIODev().SanityCheckioType(1, 0, 0);
}

void mmInput::ForceAssignment(mmIO* io)
{
    AssignIO(io, CaptureDevice, CaptureComponent);
}

i32 mmInput::BuildCaptureIO(i32 button, mmIO* io, eqEvent)
{
    StateCaptured = 0;
    if (!io || io->IoIndex >= IOID_COUNT || InputConfiguration < 0 || InputConfiguration >= IODEV_NUM_CONFIGS)
        return 0;
    if (button & MM_POLL_JOYSTICK)
    {
        const i32 value = button ^ MM_POLL_JOYSTICK;
        if (value > (1 << MM_POLL_JOY_BUTTON_INDEX_SHIFT) && value < MM_POLL_JOY_AXES_INDEX)
        {
            CaptureDevice = value & (1 << MM_POLL_JOY_BUTTON_INDEX_SHIFT) ? mmIODevice::Joystick1 : mmIODevice::Joystick2;
            const i32 number = value & 0xff;
            if (number < 1 || number > 32)
                return 0;
            // The port reserves 33..40 for axes. Its second button range
            // starts at JButton13, not JButton12 + 1.
            CaptureComponent = number <= 12 ? mmJoyInput::JButton1 + number - 1 : mmJoyInput::JButton13 + number - 13;
        }
        else if (value > MM_POLL_JOY_AXES_INDEX)
        {
            CaptureDevice = value & MM_POLL_JOY_AXES_INDEX ? mmIODevice::Joystick1 : mmIODevice::Joystick2;
            CaptureComponent = value & 0x7f;
            if (io->IoIndex == IOID_STR)
            {
                if (CaptureComponent == mmJoyInput::XaxisLeft || CaptureComponent == mmJoyInput::XaxisRight)
                    CaptureComponent = mmJoyInput::Xaxis;
                else if (CaptureComponent == mmJoyInput::YaxisUp || CaptureComponent == mmJoyInput::YaxisDown)
                    CaptureComponent = mmJoyInput::Yaxis;
            }
        }
        else
            return 0;
    }
    else if (button & MM_POLL_MOUSE)
    {
        Errorf("$asc_644A94");
        const i32 value = button ^ MM_POLL_MOUSE;
        if (value != mmJoyInput::MButtonLeft && value != mmJoyInput::MButtonRight)
            return 0;
        CaptureDevice = mmIODevice::Mouse;
        CaptureComponent = value;
    }
    else if (button & MM_POLL_KEYBOARD)
    {
        const i32 scan = button ^ MM_POLL_KEYBOARD;
        if (scan <= 0 || scan >= 256)
            return 0;
        CaptureDevice = mmIODevice::Keyboard;
        CaptureComponent = scan;
    }
    else
        return 0;

    if (!SanityCheck(io, CaptureDevice, CaptureComponent))
        return 0;
    const i32 existing = IsAlreadyAssigned(io, CaptureDevice, CaptureComponent, 0);
    if (existing > 0)
        return 2;
    if (existing < 0)
    {
        Errorf("$asc_644AB0");
        return 0;
    }
    AssignIO(io, CaptureDevice, CaptureComponent);
    return 1;
}
"""
