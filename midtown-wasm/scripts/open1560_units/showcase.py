"""Open1560 Vehicle Showcase and About menu support from the pinned launcher."""
from hashlib import sha256


SOURCES = ("mmui/vshow.cpp", "mmui/about.cpp")


def _about(text):
    include = '#include "mmwidget/menu.h"'
    gap = "    u8 gap90[0x20];"
    if text.count(include) != 1 or text.count(gap) != 1:
        raise ValueError("Unexpected AboutMenu layout")
    text = text.replace(include, include + '\n#include "agi/bitmap.h"')
    return text.replace(gap, """    Rc<agiBitmap> credits_;
    i32 credits_x_ {}, credits_y_ {};
    i32 image_width_ {}, image_height_ {}, visible_height_ {};
    i32 offset_ {};
    f32 started_ {};""")


PORTS = {
    "mmui/about.h": ("a7c25026e1c16222dfb24d454277dc64c7f750247e8ff9e39793b7895ff72993", _about),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 showcase assembly")
    return _SOURCE


_SOURCE = r'''
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "arts7/sim.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcityinfo/vehlist.h"
#include "mmui/about.h"
#include "mmui/vshow.h"
#include "mmwidget/label.h"
#include "mmwidget/manager.h"
#include "mmwidget/wstore.h"

// The existing mmui/about.cpp provides the display string.
ARTS_EXPORT void GetProductIdString(char*, i32);

namespace {
// game.asm 205487–205601. The owner's string::Init reserves without
// initializing the new storage. Start with an empty string before appending.
template<class Vehicles>
void buildShowcaseNames(string& names, Vehicles& vehicles)
{
    names.Init(vehicles.NumVehicles * 20);
    names = "";
    for (i32 i = 0; i < vehicles.NumVehicles; ++i)
    {
        if (i) names += "|";
        names += vehicles.GetVehicleInfo(i)->BaseName;
        names += "_show";
    }
}

i32 creditsOffset(f32 elapsed, f32 start, i32 height)
{
    const double seconds = double(elapsed) - start - 1.5;
    if (seconds <= 0 || height <= 0) return 0;
    return i32(0.5 + seconds * 50.0) % height;
}

template<class Copy>
void copyCredits(i32 offset, i32 height, i32 visible, Copy copy)
{
    if (height <= 0 || visible <= 0) return;
    if (offset + visible <= height)
    {
        copy(0, offset, visible);
        return;
    }
    const i32 tail = height - offset;
    copy(0, offset, tail);
    copy(tail, 0, visible - tail);
}
}

VehShowcase::VehShowcase(i32 id) : UIMenu(id)
{
    AssignName(LOC_TEXT("Vehicle Showcase"));
    buildShowcaseNames(Showcases, *VehicleListPtr);
    AddBMButton(-1, "onav_done"_xconst, .05f, .9f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
}

// game.asm 206689–206933.
AboutMenu::AboutMenu(i32 id) : UIMenu(id)
{
    static_assert(sizeof(AboutMenu) == sizeof(UIMenu) + 0x20);
    AssignName(LOC_TEXT("AboutMenu Menu"));
    auto* window = AddHotSpot(-1, "Credits"_xconst, .1f, .1f, .5f, .5f);
    credits_ = as_rc Pipe()->GetBitmap("credits", 0, 0, 1);
    credits_x_ = i32(double(window->X) * Pipe()->GetWidth());
    credits_y_ = i32(double(window->Y) * Pipe()->GetHeight());
    visible_height_ = i32(double(window->Height) * Pipe()->GetHeight());
    if (credits_)
    {
        image_width_ = credits_->GetWidth();
        image_height_ = credits_->GetHeight();
    }
    AddBMButton(-1, "onav_done"_xconst, .05f, .9f, 4, nullptr, nullptr, -1, 0);
    char text[256];
    GetProductIdString(text, sizeof(text));
    auto* label = AddLabel(-1, LOC_TEXT("PID Label"), .203125f, .27083334f, .15625f, .0375f, 0, 20);
    label->SetText(LOC_TEXT(text));
    SetBstate(0);
}

void AboutMenu::PreSetup()
{
    offset_ = 0;
    started_ = Sim()->GetElapsed();
}

void AboutMenu::Update()
{
    offset_ = creditsOffset(Sim()->GetElapsed(), started_, image_height_);
    if (credits_) CullMgr()->DeclareBitmap(this, credits_.get());
    UIMenu::Update();
}

void AboutMenu::Cull()
{
    if (!credits_) return;
    copyCredits(offset_, image_height_, visible_height_, [&](i32 dst, i32 src, i32 height) {
        Pipe()->CopyBitmap(credits_x_, credits_y_ + dst, credits_.get(), 0, src, image_width_, height);
    });
}

// game.asm 214289–214383. A read-only widget reserves the rectangle
// used by the menu layout. UIMenu owns it through the widget table.
uiWidget* UIMenu::AddHotSpot(i32 id, aconst char* name, f32 x, f32 y, f32 width, f32 height, Callback)
{
    ScaleWidget(x, y, width, height);
    auto area = arnew uiWidget();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, width, height))
    {
        x += menu_x_;
        y += menu_y_;
    }
    AddWidget(area.get(), name, x, y, width, height, id, nullptr);
    area->SetReadOnly(1);
    return area.release();
}
'''
