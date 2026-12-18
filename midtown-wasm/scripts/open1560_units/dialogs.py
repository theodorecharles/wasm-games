"""Open1560 driver, message and record dialogs and their scrollable result rows."""

from hashlib import sha256


SOURCES = ("mmui/dlg_msg.cpp", "mmwidget/compbase.cpp", "mmwidget/compdrec.cpp", "mmwidget/compscroll.cpp")


def _layout(old, fields):
    def patch(source):
        if source.count(old) != 1:
            raise ValueError("Unexpected Open1560 dialog layout " + old)
        return source.replace(old, fields)
    return patch


def _records(dialog, row):
    def patch(source):
        source = _layout("~" + dialog + "() override = default;", "~" + dialog + "() override;")(source)
        return _layout("u8 gapC0[0x24];", """UICompositeScroll* scroll_ {};
    class ROW** rows_ {};
    ROW* title_ {};
    mmTextNode* headings_ {};
    i32 count_ {};
    i32 category_ {};
    i32 ranking_ {};
    f32 top_ {}, width_ {};""".replace("ROW", row))(source)
    return patch


PORTS = {
    "mmui/dlg_msg.h": ("404dada3b82b30dfde90e3c76e054f317c6b7dd26f98ad0d0a19cecd611b478b",
        _layout("u8 gapC0[0x10];", """u8 gapC0[4];
    UIBMButton* cancel_ {};
    UIBMButton* done_ {};
    u8 gapCC[4];""")),
    "mmui/dlg_hoff.h": ("028ee6573ac3c86df08471c91533db5b2c129a3307cfda0cc4d83082da618bd6",
        _records("Dialog_HallOfFame", "mmCompRaceRecord")),
    "mmui/dlg_drec.h": ("2c0fd6ae1ec5882367495ed49bc1486d316b9cb5b379b4a875f6910643c1d4c7",
        _records("Dialog_DriverRec", "mmCompDRecord")),
    "mmwidget/compscroll.h": ("11ccbbdb8cfcfc7c4699cb8e72c59a718a17e2a9683762fc4631fa7b83dc2b4f",
        _layout("u8 gap74[0x70];", """class Card2D* background_ {};
    i32 field_78 {}, field_7C {};
    i32 offset_ {}, highlighted_ {-1}, selected_ {};
    u8 gap8C[8];
    Callback callback_;
    f32 row_height_ {};
    i32* selection_ {};
    class VSWidget* scrollbar_ {};
    mmCompBase** rows_ {};
    i32 field_B8 {};
    i32 count_ {}, visible_ {10}, matching_ {};
    class mmTextNode* text_ {};
    f32 left_ {}, top_ {}, width_ {}, height_ {}, full_width_ {};
    i32 thumb_ {};""")),
    "mmwidget/compbase.h": ("09749edc2e9f495951d46f4225948dc8268757e6a75ba6021deaf2cfb3267e5a",
        _layout("u8 gap20[0x28];", """f32 left_ {}, top_ {}, width_ {}, height_ {};
    i32 field_30 {}, field_34 {}, selected_ {1};
    i32 blt_x_ {}, blt_y_ {}, disabled_ {};""")),
    "mmwidget/compdrec.h": ("fbef5a9cbe7a6f0d153523515d1b37d9ec1bf50acc3a41d09df9416f331dbec8",
        _layout("u8 gap48[0x5C];", """ConstString labels_[4];
    f32 inset_ {}, columns_[4] {}, widths_[5] {};
    i32 category_ {}, status_ {-1};
    i32 image_width_ {}, image_height_ {}, frame_height_ {}, image_x_ {}, image_y_ {};
    i32 ranked_ {};
    class agiBitmap* icon_ {};""")),
    "mmwidget/comprrec.h": ("fa0b9439e13704504fc7755cb8588c5c929bf70b5b07c556f9aff83f72b00a07",
        _layout("u8 gap48[0x60];", """ConstString labels_[5];
    f32 inset_ {}, columns_[4] {}, field_70 {}, widths_[5] {}, field_88 {};
    i32 category_ {}, status_ {};
    i32 image_width_ {}, image_height_ {}, image_x_ {}, image_y_ {};
    class agiBitmap* icon_ {};""")),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 driver dialog assembly")
    return _HEADERS + _DIALOGS + _RECORDS + _ROWS + _SCROLL + _RESULTS + _STORAGE + _PROFILE + _LOAD + _ARCHIVE


_HEADERS = r"""
#include "agi/bitmap.h"
#include "agi/pipeline.h"
#include "arts7/cullmgr.h"
#include "core/string.h"
#include "data7/str.h"
#include "eventq7/eventq.h"
#include "localize/localize.h"
#include "mmcityinfo/cityinfo.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/racerecord.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehinfo.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/interface.h"
#include "mminput/input.h"
#include "mmui/netselect.h"
#include "mmui/race.h"
#include "mmui/racehost.h"
#include "stream/hfsystem.h"
#include "wasm_files.h"
#include "mmui/driver.h"
#include "mmui/vehicle.h"
#include "mmeffects/card2d.h"
#include "mmeffects/mmtext.h"
#include "mmui/dlg_drec.h"
#include "mmui/dlg_hoff.h"
#include "mmui/dlg_msg.h"
#include "mmui/dlg_newp.h"
#include "mmwidget/bm_button.h"
#include "mmwidget/compdrec.h"
#include "mmwidget/comprrec.h"
#include "mmwidget/compscroll.h"
#include "mmwidget/manager.h"
#include "mmwidget/textfield.h"
#include "mmwidget/vswidget.h"
#include "mmwidget/wstore.h"
#include <algorithm>
#include <memory>
#include <cstdio>
#include <cstring>
"""


_DIALOGS = r"""
// game.asm 198001-198431
Dialog_Message::Dialog_Message(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    SetBstate(0);
    AssignName(LOC_TEXT(background));
    done_ = AddBMButton(100, "dlg_done"_xconst, .32f, .04f, 4, nullptr, nullptr, -1, 0);
    cancel_ = AddBMButton(101, "dlg_cancel"_xconst, .49f, .04f, 4, nullptr, nullptr, -1, 0);
}

void Dialog_Message::Init(i32 buttons, char* done, char* cancel)
{
    if (done)
        done_->LoadBitmap(done);
    if (cancel)
        cancel_->LoadBitmap(cancel);
    if (buttons == 100)
    {
        cancel_->DeactivateNode();
        cancel_->Kill();
    }
    else
    {
        cancel_->ActivateNode();
        cancel_->Unkill();
    }
}

Dialog_NewPlayer::Dialog_NewPlayer(i32 id, f32 x, f32 y, f32 width, f32 height, char* background)
    : PUMenuBase(id, x, y, width, height, background)
{
    AssignName(LOC_TEXT("Create a New Driver"));
    const f32 top = CreateTitle();
    std::strcpy(name_, " ");
    input_ = AddTextField(200, LOC_TEXT("Enter New Driver Name"), name_, .05f, top, .8f, widget_height_,
                          18, 1, 23, i32(MenuMgr()->field_D4), 0, [this] { EnterNewPlayer(); });
    // The portable state has an enum, while the controls require an i32*.
    auto select = [this] { MMSTATE.Difficulty = mmSkillLevel(field_F8); };
    const f32 row = f32(top + .2);
    amateur_ = AddBMButton(-1, "newp_amat"_xconst, .05f, row, 6, select, &field_F8, 0, 0);
    professional_ = AddBMButton(-1, "newp_prof"_xconst, .05f, row + amateur_->GetScreenHeight() / menu_height_,
                                6, select, &field_F8, 1, 0);
    string images;
    images.Init(100);
    images = "ama_rank_desc|pro_rank_desc";
    char label[] = "rank desc icons";
    AddBMLabel(-1, label, &images, .4844f, .25f, &field_F8);
    AddBMButton(201, "dlg_done"_xconst, .15f, .75f, 4, [this] { EnterNewPlayer(); }, nullptr, -1, 0);
    AddBMButton(202, "dlg_cancel"_xconst, .65f, .75f, 4, nullptr, nullptr, -1, 0);
    SetBstate(0);
}

void Dialog_NewPlayer::EnterNewPlayer()
{
    MMSTATE.Difficulty = mmSkillLevel(field_F8);
    on_create_.Call();
}

void Dialog_NewPlayer::PreSetup()
{
    MMSTATE.Difficulty = mmSkillLevel::Amateur;
    field_F8 = 0;
    char empty[] = "";
    input_->SetField(empty);
    field_E8 = 0;
}
"""


_RECORDS = r"""
// game.asm 196748-197978
static mmTextNode* makeHeadings(f32 x, f32 y, f32 width, f32 height, i32 font)
{
    auto* node = new mmTextNode;
    node->Init(x, y, width, height, 5, 1);
    node->SetFGColor(MenuMgr()->GetFGColor(2));
    for (i32 i = 0; i < 5; ++i)
        node->AddText(MenuMgr()->GetFont(font), LOC_TEXT(" "), 0, height, 0);
    return node;
}

template <typename Row>
static Row** appendRow(Row** rows, i32 count, Row* row)
{
    auto** updated = new Row*[count + 1];
    if (count)
        std::copy_n(rows, count, updated);
    updated[count] = row;
    delete[] rows;
    return updated;
}

template <typename Row>
static void freeRows(Row**& rows, i32& count)
{
    while (count > 0)
        delete rows[--count];
    delete[] rows;
    rows = nullptr;
}

static f32 categoryButtons(UIMenu& menu, i32& category, f32 y, f32 width, Callback filter)
{
    auto* button = menu.AddBMButton(-1, "drec_bltz"_xconst, .1f, y, 5, filter, &category, 4, 0);
    f32 step, height;
    button->GetHitArea(step, height);
    step /= width;
    menu.AddBMButton(-1, "drec_circ"_xconst, .1f + step, y, 5, filter, &category, 3, 0);
    menu.AddBMButton(-1, "drec_chck"_xconst, .1f + step + step, y, 5, filter, &category, 1, 0);
    return height;
}

Dialog_DriverRec::Dialog_DriverRec(i32 id, f32 x, f32 y, f32 w, f32 h, char* background)
    : PUMenuBase(id, x, y, w, h, background)
{
    AssignName(LOC_TEXT("Driver Record"));
    scroll_ = AddCompScroll(-1, .0578f, .2041f, .8f, .5f, .0374583f, 12, nullptr, 0, 14, nullptr);
    title_ = new mmCompDRecord;
    x = scroll_->left_;
    top_ = .15f;
    width_ = .8f;
    h = 0;
    ScaleWidget(x, top_, width_, h);
    headings_ = makeHeadings(scroll_->left_, top_, width_, MenuMgr()->field_D4, MenuMgr()->field_C8);
    AddChild(headings_);
    categoryButtons(*this, category_, .75f, menu_width_, [this] { SetSortState(); });
    AddBMButton(100, "dlg_done"_xconst, .65f, .85f, 4, nullptr, nullptr, -1, 0);
    category_ = 4;
}

Dialog_DriverRec::~Dialog_DriverRec()
{
    freeRows(rows_, count_);
    delete title_;
    delete headings_;
}

void Dialog_DriverRec::InitDriverRecord(i32 ranked)
{
    ranking_ = ranked;
    auto* score = ranked ? AngelReadString(320) : nullptr;
    title_->InitTitle(scroll_->left_, top_, width_, MenuMgr()->field_D4, nullptr, AngelReadString(321),
                      AngelReadString(322), AngelReadString(323), score, MenuMgr()->field_C8);
    for (i32 i = 0; i < 5; ++i)
        headings_->SetString(i, LOC_TEXT(""));
    title_->SetPosition(headings_, 0, 0);
}

i32 Dialog_DriverRec::AddDriverRecord(i32 mode, char* race, i32 status, f32 time, char* vehicle, i32 score)
{
    auto* row = new mmCompDRecord;
    row->SetGeometry(.1f, .1f, .05f, MenuMgr()->field_D4);
    const i32 index = count_;
    rows_ = appendRow(rows_, count_, row);
    ++count_;
    scroll_->AddComponent(row);
    row->Init(mode, race, time, vehicle, status, ranking_ ? score : -1, MenuMgr()->field_C8);
    return index;
}

void Dialog_DriverRec::ResetDriverRecord()
{
    CullMgr()->Reset();
    scroll_->RemoveAllComponentChildren();
    freeRows(rows_, count_);
    scroll_->Clear();
}

void Dialog_DriverRec::PreSetup() { SetSortState(); }
void Dialog_DriverRec::SetRecordPosition(i32 offset) { scroll_->SetPosition(offset); }

void Dialog_DriverRec::SetSortState()
{
    for (i32 i = 0; i < count_; ++i)
        rows_[i]->selected_ = rows_[i]->category_ == category_;
    scroll_->SetPosition(0);
    scroll_->Redraw();
}

Dialog_HallOfFame::Dialog_HallOfFame(i32 id, f32 x, f32 y, f32 w, f32 h, char* background)
    : PUMenuBase(id, x, y, w, h, background)
{
    AssignName(AngelReadString(324));
    SetBstate(0);
    scroll_ = AddCompScroll(-1, .0578f, .1958f, .9f, .5f, .0375f, 11, nullptr, 1, 14, nullptr);
    scroll_->InitVScroll(-.01093f, 0, 0);
    title_ = new mmCompRaceRecord;
    x = scroll_->left_;
    top_ = .135f;
    width_ = .9f;
    h = 0;
    ScaleWidget(x, top_, width_, h);
    auto filter = [this] { SetSortState(); };
    auto* amateur = AddBMButton(-1, "hoff_amap"_xconst, .1f, .75f, 5, filter, &ranking_, 1, 0);
    f32 step, height;
    amateur->GetHitArea(step, height);
    step /= menu_width_;
    AddBMButton(-1, "hoff_prop"_xconst, .1f + step, .75f, 5, filter, &ranking_, 2, 0);
    AddBMButton(-1, "hoff_pros"_xconst, .1f + step + step, .75f, 5, filter, &ranking_, 3, 0);
    const f32 row = .75f + height / menu_height_;
    categoryButtons(*this, category_, row, menu_width_, filter);
    AddBMButton(100, "dlg_done"_xconst, .8f, row, 4, nullptr, nullptr, -1, 0);
    category_ = 4;
    ranking_ = 1;
}

Dialog_HallOfFame::~Dialog_HallOfFame()
{
    freeRows(rows_, count_);
    delete title_;
    delete headings_;
}

void Dialog_HallOfFame::InitRaceRecord()
{
    title_->InitTitle(scroll_->left_, top_, width_, MenuMgr()->field_D4, nullptr, AngelReadString(327),
                      AngelReadString(328), AngelReadString(329), AngelReadString(330), AngelReadString(331),
                      MenuMgr()->field_C8);
    delete headings_;
    headings_ = makeHeadings(scroll_->left_, top_, width_, MenuMgr()->field_D4, MenuMgr()->field_C8);
    title_->SetPosition(headings_, 0, 0);
    AddChild(headings_);
}

void Dialog_HallOfFame::AddRaceRecord(i32 key, char* mode, char* event, char* driver, i32 status, char* result, char* vehicle)
{
    auto* row = new mmCompRaceRecord;
    row->SetGeometry(.1f, .1f, scroll_->width_, MenuMgr()->field_D4);
    rows_ = appendRow(rows_, count_, row);
    ++count_;
    scroll_->AddComponent(row);
    row->Init(key, mode, event, driver, result, vehicle, status, MenuMgr()->field_C8);
}

void Dialog_HallOfFame::ResetRaceRecord()
{
    CullMgr()->Reset();
    scroll_->RemoveAllComponentChildren();
    freeRows(rows_, count_);
    scroll_->Clear();
}

void Dialog_HallOfFame::PreSetup() { SetSortState(); }

void Dialog_HallOfFame::SetSortState()
{
    for (i32 i = 0; i < count_; ++i)
        rows_[i]->SelectIfRaceType(category_, ranking_);
    scroll_->SetPosition(0);
    scroll_->Redraw();
    if (headings_)
        headings_->SetString(2, AngelReadString(ranking_ == 3 ? 325 : 326));
}
"""


_ROWS = r"""
// game.asm 224351-224892, 225990-226563 and 240099
void mmCompBase::DisableBlt() { disabled_ = 1; }
void mmCompBase::Switch(i32) { field_34 = 0; }
void mmCompBase::Update() { asNode::Update(); }

void mmCompBase::SetBltXY(f32 x, f32 y)
{
    blt_x_ = i32(x);
    blt_y_ = i32(y);
}

void mmCompBase::SetGeometry(f32 x, f32 y, f32 width, f32 height)
{
    left_ = x;
    top_ = y;
    width_ = width;
    height_ = height;
}

static void loadRecordIcon(char* name, agiBitmap*& icon, i32& width, i32& height)
{
    auto next = Pipe()->GetBitmap(name, 0, 0, 1);
    if (icon)
        icon->Release();
    icon = next.release();
    width = icon ? icon->GetWidth() : 0;
    height = icon ? icon->GetHeight() : 0;
}

mmCompDRecord::mmCompDRecord() = default;
mmCompDRecord::~mmCompDRecord()
{
    if (icon_)
        icon_->Release();
}

void mmCompDRecord::Reset() { asNode::Reset(); }

void mmCompDRecord::Init(i32 mode, char* race, f32 time, char* vehicle, i32 status, i32 score, i32)
{
    category_ = mode;
    status_ = status;
    ranked_ = score >= 0;
    SetSubwidgetGeometry();
    labels_[0] = race;
    labels_[1] = GetLocTime(time);
    labels_[2] = vehicle ? vehicle : "----";
    char points[20] {};
    if (ranked_)
        std::snprintf(points, sizeof(points), "%4d", score);
    labels_[3] = points;
    char lock[] = "lock";
    LoadBitmap(lock);
}

void mmCompDRecord::InitTitle(f32 x, f32 y, f32 width, f32 height, LocString*, LocString* race, LocString* time,
                             LocString* vehicle, LocString* score, i32)
{
    ranked_ = score != nullptr;
    SetGeometry(x, y, width, height);
    labels_[0] = race->Text;
    labels_[1] = time->Text;
    labels_[2] = vehicle->Text;
    labels_[3] = score ? score->Text : "";
}

void mmCompDRecord::LoadBitmap(char* name)
{
    loadRecordIcon(name, icon_, image_width_, image_height_);
    frame_height_ = image_height_ / 3;
}

void mmCompDRecord::SetSubwidgetGeometry()
{
    inset_ = 2.f / Pipe()->GetWidth();
    widths_[0] = 16.f / Pipe()->GetWidth();
    widths_[1] = width_ * (1.f / 3.f);
    widths_[2] = ranked_ ? width_ * .25f : widths_[1];
    columns_[0] = inset_ + widths_[0];
    columns_[1] = columns_[0] + widths_[1];
    columns_[2] = columns_[1] + widths_[2];
    columns_[3] = ranked_ ? columns_[2] + widths_[2] : 0;
    widths_[3] = ranked_ ? widths_[2] : width_ - columns_[2];
    widths_[4] = ranked_ ? width_ - columns_[2] : 0;
}

void mmCompDRecord::SetGeometry(f32 x, f32 y, f32 width, f32 height)
{
    mmCompBase::SetGeometry(x, y, width, height);
    SetSubwidgetGeometry();
}

void mmCompDRecord::SetBltXY(f32 x, f32 y)
{
    image_x_ = i32((double(inset_) + x) * Pipe()->GetWidth());
    image_y_ = i32(double(Pipe()->GetHeight()) * y) - 3;
    disabled_ = 0;
}

void mmCompDRecord::SetPosition(mmTextNode* text, i32 line, f32 y)
{
    text->SetFGColor(MenuMgr()->GetFGColor(1));
    for (i32 i = 0; i < 4; ++i)
    {
        text->SetString(line + i, LOC_TEXT(labels_[i].get()));
        text->SetTextPosition(line + i, columns_[i], y);
    }
}

void mmCompDRecord::Update()
{
    if (!disabled_ && icon_)
        CullMgr()->DeclareBitmap(this, icon_);
    asNode::Update();
}

void mmCompDRecord::Cull()
{
    if (!icon_ || status_ < 0 || status_ > 2)
        return;
    const i32 frame = status_ == 2 ? 2 : 1 - status_;
    Pipe()->CopyBitmap(image_x_, image_y_, icon_, 0, frame * frame_height_, image_width_, frame_height_);
}

mmCompRaceRecord::mmCompRaceRecord() = default;
mmCompRaceRecord::~mmCompRaceRecord()
{
    if (icon_)
        icon_->Release();
}

void mmCompRaceRecord::Reset() { asNode::Reset(); }
void mmCompRaceRecord::Update() { asNode::Update(); }

void mmCompRaceRecord::Init(i32 key, char* mode, char* event, char* driver, char* result, char* vehicle, i32 status, i32)
{
    category_ = key;
    status_ = status;
    SetSubwidgetGeometry();
    labels_[0] = mode;
    labels_[1] = event;
    labels_[4] = driver;
    labels_[2] = result;
    labels_[3] = vehicle ? vehicle : " --- ";
    char passed[] = "passed";
    LoadBitmap(passed);
}

void mmCompRaceRecord::InitTitle(f32 x, f32 y, f32 width, f32 height, LocString*, LocString* mode,
                                LocString* event, LocString* driver, LocString* result, LocString* vehicle, i32)
{
    SetGeometry(x, y, width, height);
    labels_[0] = mode->Text;
    labels_[1] = event->Text;
    labels_[4] = driver->Text;
    labels_[2] = result->Text;
    labels_[3] = vehicle->Text;
}

void mmCompRaceRecord::LoadBitmap(char* name)
{
    loadRecordIcon(name, icon_, image_width_, image_height_);
}

void mmCompRaceRecord::SelectIfRaceType(i32 category, i32 ranking)
{
    selected_ = ((u32(category_) >> 8) & 255) == u32(category) && ((u32(category_) >> 16) & 255) == u32(ranking);
}

void mmCompRaceRecord::SetSubwidgetGeometry()
{
    inset_ = 4.f / Pipe()->GetWidth();
    widths_[0] = 0;
    widths_[1] = width_ * .25f;
    widths_[2] = f32(width_ / 3.5);
    widths_[3] = f32(width_ / 5.2);
    columns_[0] = inset_;
    for (i32 i = 1; i < 4; ++i)
        columns_[i] = columns_[i - 1] + widths_[i];
    widths_[4] = width_ - columns_[3];
    image_x_ = 4;
    const double height = Pipe()->GetHeight();
    image_y_ = i32(top_ * height + .5 * (height_ * height - image_height_));
}

void mmCompRaceRecord::SetGeometry(f32 x, f32 y, f32 width, f32 height)
{
    mmCompBase::SetGeometry(x, y, width, height);
    SetSubwidgetGeometry();
}

void mmCompRaceRecord::SetPosition(mmTextNode* text, i32 line, f32 y)
{
    constexpr i32 order[] {1, 4, 2, 3};
    text->SetFGColor(MenuMgr()->GetFGColor(1));
    for (i32 i = 0; i < 4; ++i)
    {
        text->SetString(line + i, LOC_TEXT(labels_[order[i]].get()));
        text->SetTextPosition(line + i, columns_[i], y);
    }
}

void mmCompRaceRecord::Cull()
{
    if (icon_)
        Pipe()->CopyBitmap(image_x_, image_y_, icon_, 0, 0, image_width_, image_height_);
}
"""


_SCROLL = r"""
// game.asm 214975-215085 and 224911-225949
UICompositeScroll* UIMenu::AddCompScroll(i32 id, f32 x, f32 y, f32 width, f32 height, f32 step,
                                        i32 rows, i32* selection, i32 scrolling, i32 font, Callback callback)
{
    ScaleWidget(x, y, width, height);
    auto list = arnew UICompositeScroll();
    if (MenuMgr()->widget_array_->RetrieveWidgetData(menu_id_, widget_count_, x, y, width, height))
    {
        x += menu_x_;
        y += menu_y_;
    }
    list->Init(x, y, width, height, step, rows, selection, scrolling, font, callback);
    AddWidget(list.get(), "compscroll", x, y, width, height, id, nullptr);
    list->X = list->MinX = list->left_;
    list->Y = list->MinY = list->top_;
    list->Width = list->width_;
    list->Height = list->height_;
    list->MaxX = list->left_ + list->full_width_;
    list->MaxY = list->top_ + list->height_;
    list->field_6C = 1;
    AddChild(list.get());
    return list.release();
}

UICompositeScroll::UICompositeScroll() : background_(new Card2D), text_(new mmTextNode)
{
    AddChild(text_);
}

UICompositeScroll::~UICompositeScroll()
{
    // The containing dialog owns the rows. asNode detaches, but does not own, its children.
    delete[] rows_;
    delete background_;
    delete scrollbar_;
    delete text_;
}

void UICompositeScroll::Init(f32 x, f32 y, f32 width, f32, f32 rowHeight, i32 lines, i32* selection,
                             i32 scrolling, i32, Callback callback)
{
    visible_ = lines;
    selection_ = selection;
    if (selection_)
        *selection_ = -1;
    left_ = x;
    top_ = y;
    full_width_ = width_ = width < 0 ? .1f : width;
    row_height_ = rowHeight;
    height_ = rowHeight * visible_;
    text_->Init(left_, top_, width_, height_, visible_ * 5, 1);
    text_->SetFGColor(MenuMgr()->GetFGColor(2));
    for (i32 i = 0; i < visible_; ++i)
        for (i32 col = 0; col < 5; ++col)
            text_->AddText(MenuMgr()->GetFont(16), LOC_TEXT(" "), 0, row_height_ * i, 0);
    if (scrolling)
    {
        scrollbar_ = new VSWidget;
        AddChild(scrollbar_);
    }
    background_->Init(MenuMgr()->GetCamera(), x, y, width_, height_, .1f);
    background_->SetColor({0, 1, 0, 1});
    callback_ = callback;
    thumb_ = 0;
    Switch(0);
}

void UICompositeScroll::InitVScroll(f32 dx, f32 dy, f32 dh)
{
    if (!scrollbar_)
        return;
    scrollbar_->Init(left_ + width_ + dx, top_ + dy, .05f, height_ + dh, &thumb_, [this] { VScrollCB(); }, 1);
    // The arrow width is known only after VSWidget loads its bitmap and sets the hit bounds.
    MaxX = std::max(left_ + width_, scrollbar_->right_);
    full_width_ = MaxX - left_;
}

void UICompositeScroll::RemoveAllComponentChildren()
{
    for (i32 i = 0; i < count_; ++i)
        RemoveChild(rows_[i]);
    delete[] rows_;
    rows_ = nullptr;
    count_ = matching_ = offset_ = thumb_ = 0;
    highlighted_ = -1;
    if (selection_)
        *selection_ = -1;
}

void UICompositeScroll::AddComponent(mmCompBase* row)
{
    row->SetGeometry(.1f, .1f, width_, row_height_);
    rows_ = appendRow(rows_, count_, row);
    AddChild(row);
    ++count_;
    if (row->selected_)
        ++matching_;
    SetVScrollVals();
}

i32 UICompositeScroll::GetSelectedCount()
{
    // offset_ counts matching rows only, even when other categories are interleaved.
    matching_ = 0;
    i32 first = count_;
    for (i32 i = 0; i < count_; ++i)
    {
        if (!rows_[i]->selected_)
            continue;
        if (matching_ == offset_)
            first = i;
        ++matching_;
    }
    return first;
}

void UICompositeScroll::Redraw()
{
    const i32 first = GetSelectedCount();
    i32 shown = 0;
    f32 dy = 0;
    for (i32 i = 0; i < count_; ++i)
    {
        auto* row = rows_[i];
        if (i >= first && shown < visible_ && row->selected_)
        {
            row->SetPosition(text_, shown * 5, dy);
            row->SetBltXY(left_, top_ + dy);
            row->ActivateNode();
            ++shown;
            dy += row_height_;
        }
        else
        {
            row->DisableBlt();
            row->DeactivateNode();
        }
    }
    for (i32 line = shown * 5; line < visible_ * 5; ++line)
        text_->SetString(line, LOC_TEXT(""));
    if (highlighted_ >= 0)
    {
        highlighted_ = selected_ - offset_;
        SetHightlight();
    }
}

void UICompositeScroll::SetVScrollVals()
{
    if (scrollbar_)
        scrollbar_->SetTrough(matching_ > 0 ? f32(visible_) / matching_ : 1.f);
}

// VSWidget clamps the thumb to segments_ - span_ - 1. Use the same travel in
// both directions so even the last filtered record can be reached.
static i32 thumbTravel(const VSWidget& bar)
{
    return std::max(0, bar.segments_ - bar.span_ - 1);
}

void UICompositeScroll::VScrollCB()
{
    const i32 travel = scrollbar_ ? thumbTravel(*scrollbar_) : 0;
    const i32 range = std::max(0, matching_ - visible_);
    offset_ = travel ? std::clamp(i32(double(thumb_) * range / travel + .5), 0, range) : 0;
    Redraw();
}

void UICompositeScroll::SetVScrollPos()
{
    const i32 range = matching_ - visible_;
    thumb_ = scrollbar_ && range > 0 ? i32(double(offset_) * thumbTravel(*scrollbar_) / range + .5) : 0;
}

void UICompositeScroll::Reset()
{
    Redraw();
    SetVScrollVals();
    asNode::Reset();
}

void UICompositeScroll::Update() { asNode::Update(); }

void UICompositeScroll::Clear()
{
    RemoveAllComponentChildren();
    Reset();
}

void UICompositeScroll::SetPosition(i32 n)
{
    GetSelectedCount();
    offset_ = std::clamp(n, 0, std::max(0, matching_ - visible_));
    SetVScrollVals();
    SetVScrollPos();
    Reset();
}

void UICompositeScroll::Switch(b32 state)
{
    // b32 is bool in the standalone widget interface.
    Active = state;
    if (scrollbar_)
        scrollbar_->Switch(Active, MouseX, MouseY);
}

i32 UICompositeScroll::GetHit(f32 x, f32 y)
{
    if (x < left_ || x > left_ + width_ || y < top_ || y >= top_ + height_ || height_ <= 0)
        return -1;
    return i32((double(y) - top_) * visible_ / height_);
}

void UICompositeScroll::Action(eqEvent event)
{
    if (!scrollbar_)
        return;
    if (scrollbar_->Action(event, MouseX, MouseY, MouseButton))
    {
        if (!MenuMgr()->HasFocusedWidget())
        {
            MenuMgr()->PlaySound(1);
            MenuMgr()->RegisterWidgetFocus(1, scrollbar_->left_, scrollbar_->top_, scrollbar_->right_,
                                           scrollbar_->bottom_, this);
        }
        return;
    }
    MenuMgr()->RegisterWidgetFocus(0, 0, 0, 0, 0, nullptr);
    if (event.Key.Modifiers)
    {
        if (event.Key.Key == 13)
        {
            MenuMgr()->PlaySound(1);
            callback_.Call();
        }
        else if (event.Key.Key == 37)
            scrollbar_->Dec();
        else if (event.Key.Key == 39)
            scrollbar_->Inc();
    }
    else if (event.Mouse.Buttons == 1 && !MouseButton)
    {
        const i32 hit = GetHit(MouseX, MouseY);
        if (hit < 0 || offset_ + hit >= matching_)
            return;
        highlighted_ = hit;
        selected_ = offset_ + hit;
        SetHightlight();
        if (selection_)
            *selection_ = selected_;
        MenuMgr()->PlaySound(2);
        callback_.Call();
        Redraw();
    }
}

void UICompositeScroll::CaptureAction(eqEvent event)
{
    auto* widget = MenuMgr()->GetActiveWidget();
    if (!widget || !scrollbar_)
        return;
    if (event.Mouse.Buttons == 1 && widget->MouseButton == 1)
        MenuMgr()->RegisterWidgetFocus(0, 0, 0, 0, 0, nullptr);
    else
        scrollbar_->Action(event, widget->MouseX, widget->MouseY, widget->MouseButton);
}
"""


_RESULTS = r"""
// game.asm 9960-11494. Original scratch fields for race labels and time/score are 32 bytes.
void mmInterface::GetTimeString(f32 time, char* text)
{
    std::snprintf(text, 32, "%s", time > 0 ? GetLocTime(time) : "  ---  ");
}

void mmInterface::GetScoreString(i32 points, char* text)
{
    if (points > 0)
        std::snprintf(text, 32, "%d", points);
    else
        std::strcpy(text, "  ---  ");
}

void mmInterface::GetRaceString(i32 index, char* text)
{
    std::snprintf(text, 32, "%s", MenuMgr()->string84.SubString(index).get());
}

char* mmInterface::GetRaceName(mmGameMode mode, i32 event)
{
    // SAFEHEAP.Restart invalidates engine strings between the race and
    // the next menu. A whole city event list fits in 512 bytes.
    static char result[512];
    auto* city = CityList()->GetCityInfo("chicago"_xconst);
    const char* names = nullptr;
    if (city)
    {
        if (mode == mmGameMode::Blitz)
            names = city->BlitzNames.get();
        else if (mode == mmGameMode::Checkpoint)
            names = city->CheckpointNames.get();
        else if (mode == mmGameMode::Circuit)
            names = city->CircuitNames.get();
    }
    string list;
    list = names ? names : "";
    std::snprintf(result, sizeof(result), "%s", list.SubString(event + 1).get());
    return result;
}

static char* recordVehicle(const char* name)
{
    if (name && *name)
        if (auto* vehicle = VehList()->GetVehicleInfo(name))
            return vehicle->Description;
    return defcarname;
}

void mmInterface::RaceFillRecords()
{
    mmRecord record;
    DlgHallOfFame->ResetRaceRecord();
    auto* city = CityList()->GetCityInfo("chicago"_xconst);
    if (!city)
        return;
    auto fill = [&](mmGameMode mode, i32 type, i32 count, auto bestTime, auto bestScore) {
        char label[32], result[32];
        GetRaceString(type, label);
        for (i32 i = 0; i < std::min(count, 12); ++i)
        {
            auto* event = GetRaceName(mode, i);
            auto add = [&](i32 ranking, mmRecord source) {
                record = source;
                char* vehicle = recordVehicle(record.GetCarName());
                if (ranking == 3)
                    GetScoreString(record.GetScore(), result);
                else
                    GetTimeString(record.GetTime(), result);
                const i32 key = (ranking << 16) | (i32(mode) << 8) | i;
                DlgHallOfFame->AddRaceRecord(key, label, event, record.GetName(), record.Passed ? 2 : 1, result, vehicle);
            };
            for (i32 place = 0; place < 5; ++place)
            {
                add(1, (AmateurData.*bestTime)(i, place));
                add(2, (ProData.*bestTime)(i, place));
                add(3, (ProData.*bestScore)(i, place));
            }
        }
    };
    fill(mmGameMode::Checkpoint, 3, city->CheckpointCount, &mmMiscData::GetBestRaceTime, &mmMiscData::GetBestRaceScore);
    fill(mmGameMode::Circuit, 2, city->CircuitCount, &mmMiscData::GetBestCircuitTime, &mmMiscData::GetBestCircuitScore);
    fill(mmGameMode::Blitz, 1, city->BlitzCount, &mmMiscData::GetBestBlitzTime, &mmMiscData::GetBestBlitzScore);
}

void mmInterface::PlayerFillStats()
{
    mmPlayerRecord record;
    const bool pro = MMCURRPLAYER.Difficulty != 0;
    DlgDriverRec->InitDriverRecord(MMCURRPLAYER.Difficulty);
    DlgDriverRec->ResetDriverRecord();
    char* vehicle = recordVehicle(MMCURRPLAYER.LastCarPicked);
    char* event = defcarname;
    if (MMCURRPLAYER.LastCarPicked[0])
    {
        const auto mode = mmGameMode(MMCURRPLAYER.LastGamePicked);
        if (mode == mmGameMode::CnR || mode == mmGameMode::Cruise)
            event = AngelReadString(mode == mmGameMode::CnR ? 109 : 110)->Text;
        else
            event = GetRaceName(mode, MMCURRPLAYER.LastRacePicked);
    }
    char* skill = AngelReadString(pro ? 111 : 112)->Text;
    char* controller = MenuMgr()->GetControllerName(i32(PlayerCfg.Controls.InputType));
    const i32 score = pro ? i32(u32(CheckpointScore) + u32(CircuitScore) + u32(BlitzScore)) : -1;
    MenuDriver->DisplayDriverInfo(skill, event, vehicle, controller, MMCURRPLAYER.GetNetName(), score);

    i32 position = 0;
    auto fill = [&](mmGameMode mode, i32 count, mmPlayerRecord (&records)[12]) {
        for (i32 i = 0; i < std::min(count, 12); ++i)
        {
            record = records[i];
            auto* name = GetRaceName(mode, i);
            // Open1560 retains the 0x5c-byte record payload as bytes. Do not assume alignment.
            f32 time;
            i32 points, passed;
            char car[81] {};
            std::memcpy(&time, record.gap88, sizeof(time));
            std::memcpy(car, record.gap88 + 4, 80);
            std::memcpy(&points, record.gap88 + 0x54, sizeof(points));
            std::memcpy(&passed, record.gap88 + 0x58, sizeof(passed));
            i32 status = 1;
            if (time != 0)
                status = passed ? 2 : 1;
            else if (mode == mmGameMode::Checkpoint && !MMCURRPLAYER.GetCheckpointProgress(i))
                status = 0;
            const i32 index = DlgDriverRec->AddDriverRecord(i32(mode), name, status, time,
                time != 0 ? recordVehicle(car) : nullptr, time != 0 ? points : -1);
            if (MMSTATE.GameMode == mode && MMSTATE.EventId == i)
                position = index;
        }
    };
    if (auto* city = CityList()->GetCityInfo("chicago"_xconst))
    {
        fill(mmGameMode::Checkpoint, city->CheckpointCount, MMCURRPLAYER.CheckpointRecords);
        fill(mmGameMode::Circuit, city->CircuitCount, MMCURRPLAYER.CircuitRecords);
        fill(mmGameMode::Blitz, city->BlitzCount, MMCURRPLAYER.BlitzRecords);
    }
    DlgDriverRec->SetRecordPosition(position);
}
"""


_PROFILE = r"""
// Create the two new records before publishing a driver in the index.
// This only uses the empty slot verified by canCreateDriver. A failed save
// must never make the active driver point at a half-created replacement.
template<class Settings>
static bool saveNewDriver(mmPlayerDirectory& directory, mmPlayerData& candidate, Settings& settings)
{
    char players[] = "players";
    const char* last = directory.GetLastPlayer();
    std::string previous = last ? last : "";
    char* name = candidate.GetName();
    if (!directory.AddPlayer(name))
        return false;
    char* file = directory.GetFileName(name);
    const bool unused = profileFileMissing(players, file, "cfg") && profileFileMissing(players, file, "sav");
    if (unused)
        candidate.SetFileName(file);
    const bool wroteSettings = unused && settings.Save(file, 1);
    const bool wroteRecord = wroteSettings && candidate.Save(candidate.GetFileName(), 1);
    if (wroteRecord)
    {
        directory.SetLastPlayer(name);
        if (directory.Save(players, 1))
            return true;
    }

    auto discard = [file](const char* extension) {
        char path[96];
        const int n = std::snprintf(path, sizeof(path), "players\\%s.%s", file, extension);
        return n > 0 && n < int(sizeof(path)) && !::unlink(mm1::mountedPath(FQN(path)).c_str());
    };
    // Only newly committed files from this attempt can reach discard.
    const bool recordRestored = !wroteRecord || discard("sav");
    const bool settingsRestored = !wroteSettings || discard("cfg");
    if (!directory.RemovePlayer(name) || !recordRestored || !settingsRestored)
    {
        directoryReady = canSaveGraphics = false;
        Warningf("Could not restore the previous driver list. Further writes disabled.");
    }
    if (!previous.empty())
        directory.SetLastPlayer(previous.data());
    return false;
}

// game.asm 9452-9632 and 11578-11675
void mmInterface::PlayerCreateCB()
{
    MenuMgr()->CloseDialog();
    const i32 status = PlayerCreate(DlgNewPlayer->name_);
    if (status == 0)
        MenuMgr()->OpenDialog(IDD_DUPP);
    else if (status == -1)
        MenuMgr()->OpenDialog(IDD_PLIM);
}

i32 mmInterface::PlayerCreate(char* name)
{
    if (PlayerDir.GetNumPlayers() >= 18)
        return -1;
    if (!name || !*name)
        return -2;
    if (!directoryReady || !canCreateDriver(PlayerDir))
    {
        Warningf("Driver directory or save slot unavailable. Existing profiles left intact.");
        RefreshDriverList();
        return -2;
    }
    if (PlayerDir.GetFileName(name))
        return 0;
    mmPlayerData candidate;
    candidate.SetIOPath("players");
    candidate.Reset();
    candidate.SetName(name);
    candidate.Difficulty = i8(MMSTATE.Difficulty);
    candidate.SetNetName(AngelReadString(108)->Text);
    auto settings = std::make_unique<decltype(PlayerCfg)>(PlayerCfg);
    settings->GetControls();
    settings->GetAudio();
    settings->GetGraphics();
    settings->Reset();
    if (!candidate.Difficulty)
        settings->ViewSettings.HudmapMode = 1;
    if (!saveNewDriver(PlayerDir, candidate, *settings))
    {
        Warningf("Could not save the new driver.");
        RefreshDriverList();
        return -2;
    }
    PlayerCfg = *settings;
    MMCURRPLAYER = candidate;
    canSaveGraphics = true;
    if (auto* first = VehList()->GetVehicleInfo(0))
    {
        arts_strcpy(MMSTATE.CarName, first->BaseName);
        MenuVehicle->AllSetCar(MMSTATE.CarName, 0);
    }
    MMSTATE.CurrentColor = 0;
    MenuDriver->AddPlayer(name);
    PlayerSetState();
    return 1;
}

void mmInterface::PlayerLoadCB()
{
    if (auto* name = PlayerDir.GetPlayer(MenuDriver->selected_))
        PlayerLoad(name);
}

void mmInterface::PlayerReadState()
{
    PlayerCfg.GetControls();
    PlayerCfg.GetAudio();
    PlayerCfg.GetGraphics();
}

void mmInterface::RefreshDriverList()
{
    MenuDriver->RemoveAllPlayers();
    i32 selected = 0;
    for (i32 i = 0; i < PlayerDir.GetNumPlayers(); ++i)
    {
        auto* name = PlayerDir.GetPlayer(i);
        MenuDriver->AddPlayer(name);
        if (std::strcmp(MMCURRPLAYER.GetName(), name) == 0)
            selected = i;
    }
    MenuDriver->SetPlayerPick(selected);
}
"""


_STORAGE = r"""
namespace {
// These flags follow the engine's one global current profile (MMCURRPLAYER).
// A failed read is not a signal to replace a user's existing file.
bool canSaveGraphics = false;
bool directoryReady = false;

bool profileComponent(const char* name)
{
    return name && *name && std::strcmp(name, ".") && std::strcmp(name, "..") &&
           !std::strpbrk(name, "/\\:");
}

bool profileFileMissing(const char* folder, const char* name, const char* ext)
{
    if (!profileComponent(name))
        return false;
    char path[256];
    const int n = std::snprintf(path, sizeof(path), "%s\\%s.%s", folder, name, ext);
    if (n <= 0 || n >= int(sizeof(path)))
        return false;
    auto mounted = mm1::mountedPath(FQN(path));
    struct stat info {};
    return !mounted.empty() && ::lstat(mounted.c_str(), &info) != 0 && errno == ENOENT;
}

bool makeProfileFolder(const char* folder)
{
    auto mounted = mm1::mountedPath(FQN(folder));
    if (!::mkdir(mounted.c_str(), 0700))
        return true;
    struct stat info {};
    return errno == EEXIST && !::stat(mounted.c_str(), &info) && S_ISDIR(info.st_mode);
}

bool validDriverIndex(mmPlayerDirectory& directory)
{
    const i32 count = directory.GetNumPlayers();
    for (i32 i = 0; i < count; ++i)
    {
        const char* name = directory.GetPlayer(i);
        const char* file = directory.GetFileName(i);
        if (!name || !*name || !profileComponent(file))
            return false;
        for (i32 j = 0; j < i; ++j)
            if (!std::strcmp(name, directory.GetPlayer(j)) || !::strcasecmp(file, directory.GetFileName(j)))
                return false;
    }
    return true;
}

bool canCreateDriver(mmPlayerDirectory& directory)
{
    // Mirror mmPlayerDirectory::MakeFileName without reserving a slot. An
    // unindexed .sav or .cfg may still contain a driver's only copy.
    const i32 count = directory.GetNumPlayers();
    for (i32 n = 0; n <= count; ++n)
    {
        char file[40];
        std::snprintf(file, sizeof(file), "player%d", n);
        i32 i = 0;
        while (i < count && std::strcmp(file, directory.GetFileName(i)))
            ++i;
        if (i == count)
            return profileFileMissing("players", file, "sav") && profileFileMissing("players", file, "cfg");
    }
    return false;
}
} // namespace
"""


_LOAD = r"""
// game.asm 9636-9736, 9895-9957
void mmInterface::PlayerLoad(char* name)
{
    char* file = name ? PlayerDir.GetFileName(name) : nullptr;
    if (file && MMCURRPLAYER.Loaded && !std::strcmp(file, MMCURRPLAYER.GetFileName()))
        canSaveGraphics = false;
    mmPlayerData candidate;
    candidate.SetIOPath("players");
    if (!directoryReady || !profileComponent(file) || !candidate.Load(file) ||
        std::strcmp(candidate.GetName(), name))
    {
        // In the original, failed Load immediately removed this driver and
        // unlinked both files. Keep the previous active driver and the index.
        Warningf("Could not load driver %s. No profile files were changed.", name ? name : "");
        RefreshDriverList();
        return;
    }
    // A stale embedded filename must never redirect later writes to a different slot.
    candidate.SetFileName(file);
    if (!PlayerCfg.Load(file))
    {
        if (!profileFileMissing("players", file, "cfg"))
        {
            Warningf("Could not read settings for %s. Existing files were preserved.", name);
            RefreshDriverList();
            return;
        }
        PlayerReadState();
        if (!PlayerCfg.Save(file, 1))
        {
            Warningf("Could not initialize settings for %s.", name);
            RefreshDriverList();
            return;
        }
    }
    MMCURRPLAYER = candidate;
    MMCURRPLAYER.Loaded = true;
    canSaveGraphics = true;
    PlayerDir.SetLastPlayer(name);
    char players[] = "players";
    if (!PlayerDir.Save(players, 1))
        Warningf("Could not remember the active driver.");
    PlayerSetState();
    Warningf("%s profile loaded...", name);
}

void mmInterface::PlayerGraphicsCB()
{
    PlayerCfg.GetGraphics();
    if (!MMCURRPLAYER.Loaded || !canSaveGraphics)
        return;
    char* file = MMCURRPLAYER.GetFileName();
    char* indexed = PlayerDir.GetFileName(MMCURRPLAYER.GetName());
    if (!profileComponent(file) || !indexed || std::strcmp(file, indexed))
        return;
    arts_strcpy(MMCURRPLAYER.LastCarPicked, MMSTATE.CarName);
    MMCURRPLAYER.LastCarColor = MMSTATE.CurrentColor;
    MMCURRPLAYER.LastGamePicked = i32(MMSTATE.GameMode);
    MMCURRPLAYER.LastRacePicked = MMSTATE.EventId;
    if (!PlayerCfg.Save(file, 1))
        Warningf("Could not save driver graphics settings.");
    if (!MMCURRPLAYER.Save(file, 1))
        Warningf("Could not save the active driver's last selections.");
}

void mmInterface::CitySetupCB()
{
    auto* city = CityList()->GetCurrentCity();
    const bool apply = city && !std::strcmp(city->RaceDir, "chicago") && MMCURRPLAYER.Loaded;
    const i32 progress = apply ? MMCURRPLAYER.Progress : -1;
    MenuRace->SetProgressMask(progress);
    MenuHostRace->progress_mask_ = progress;
    MenuRace->SetBlitzMask(apply ? MMCURRPLAYER.GetBlitzMask() : -1);
    MenuRace->SetCircuitMask(apply ? MMCURRPLAYER.GetCircuitMask() : -1);
    MenuRace->SetCheckpointMask(apply ? MMCURRPLAYER.GetCheckpointMask() : -1);
}

// game.asm 4667-4931
void mmInterface::InitPlayerInfo()
{
    char players[] = "players";
    canSaveGraphics = false;
    directoryReady = false;
    MMCURRPLAYER.SetIOPath(players);
    PlayerDir.SetIOPath(players);
    PlayerCfg.SetIOPath(players);
    auto* city = CityList()->GetCityInfo("chicago"_xconst);
    if (!city || !profileComponent(city->RaceDir))
    {
        Warningf("Driver profiles require the Chicago city entry.");
        return;
    }
    char folder[128];
    std::snprintf(folder, sizeof(folder), "players\\%.40s", city->RaceDir);
    AmateurData.SetIOPath(folder);
    ProData.SetIOPath(folder);

    auto createFirstDriver = [&]() {
        if (PlayerDir.GetNumPlayers() || !profileFileMissing(players, players, "dir") ||
            !makeProfileFolder(players) || !canCreateDriver(PlayerDir))
            return false;
        GameInput()->AutoSetup();
        if (auto* car = VehList()->GetVehicleInfo(0))
        {
            arts_strcpy(MMSTATE.CarName, car->BaseName);
            MenuVehicle->AllSetCar(MMSTATE.CarName, 0);
        }
        PlayerReadState();
        mmPlayerData first;
        first.SetIOPath(players);
        first.Reset();
        first.SetName(AngelReadString(99)->Text);
        first.SetNetName(AngelReadString(100)->Text);
        PlayerCfg.DefaultViewSettings();
        PlayerCfg.ViewSettings.HudmapMode = 1;
        if (!saveNewDriver(PlayerDir, first, PlayerCfg))
            return false;
        MMCURRPLAYER = first;
        MMCURRPLAYER.Loaded = true;
        return true;
    };
    directoryReady = PlayerDir.Load(players) ? validDriverIndex(PlayerDir) : createFirstDriver();
    if (!directoryReady)
        Warningf("Driver directory unavailable. No existing save slots were replaced.");
    else if (PlayerDir.GetNumPlayers())
    {
        if (!MMCURRPLAYER.Loaded)
            PlayerLoad(PlayerDir.GetLastPlayer());
        else
        {
            char* file = MMCURRPLAYER.GetFileName();
            char* indexed = PlayerDir.GetFileName(MMCURRPLAYER.GetName());
            canSaveGraphics = indexed && profileComponent(file) && !std::strcmp(file, indexed) && PlayerCfg.Load(file);
            PlayerSetState();
        }
        RefreshDriverList();
    }
    if (!PlayerDir.GetNumPlayers() && !MMCURRPLAYER.Loaded)
    {
        if (auto* car = VehList()->GetVehicleInfo(0))
        {
            arts_strcpy(MMSTATE.CarName, car->BaseName);
            arts_strcpy(MMCURRPLAYER.LastCarPicked, MMSTATE.CarName);
        }
    }

    const bool writable = makeProfileFolder(folder);
    auto load = [&](mmMiscData& data, char* name) {
        if (!data.Load(name) && writable && profileFileMissing(folder, name, "dat") && !data.Save(name, 1))
            Warningf("Could not save the %s leaderboard.", name);
    };
    char amateur[] = "amateur", pro[] = "pro";
    load(AmateurData, amateur);
    load(ProData, pro);
    ReportTimeAlloc(2.51f);
    RaceFillRecords();
    ReportTimeAlloc(2.52f);
    MenuNetSelect->SetComs();
    arts_strcpy(JoinOrHostGame, AngelReadString(101)->Text);
}
"""


_ARCHIVE = r"""
// game.asm 9285-9449. Only the confirmed launcher action can archive a
// driver. The standalone port retains both files and the original index.
namespace {
bool browserDriverFolder()
{
#ifdef __EMSCRIPTEN__
    // The project defaults to ".". Do not follow a remapped project path
    // or a symlink in place of the browser's local players directory.
    auto root = std::string(FQN("players"));
    std::replace(root.begin(), root.end(), '\\', '/');
    struct stat info {};
    return (root == "players" || root == "./players") && !::lstat("players", &info) && S_ISDIR(info.st_mode);
#else
    return false;
#endif
}

bool canonicalDriverSlot(const char* stem)
{
    if (!stem)
        return false;
    for (i32 n = 0; n < 18; ++n)
        if (std::string("player") + std::to_string(n) == stem)
            return true;
    return false;
}

bool regularDriverFile(const std::string& path)
{
    struct stat info {};
    return !::lstat(path.c_str(), &info) && S_ISREG(info.st_mode) && info.st_nlink == 1;
}

bool sameDriverIndex(mmPlayerDirectory& left, mmPlayerDirectory& right)
{
    const i32 count = left.GetNumPlayers();
    if (count <= 0 || count != right.GetNumPlayers() || !validDriverIndex(left) || !validDriverIndex(right))
        return false;
    for (i32 i = 0; i < count; ++i)
        if (!canonicalDriverSlot(left.GetFileName(i)) || std::strchr(left.GetPlayer(i), '|') ||
            std::strcmp(left.GetFileName(i), right.GetFileName(i)) ||
            std::strcmp(left.GetPlayer(i), right.GetPlayer(i)))
            return false;
    return !std::strcmp(left.GetLastPlayer(), right.GetLastPlayer());
}

bool readIndexedDriver(mmPlayerDirectory& index, char* name, mmPlayerData& driver)
{
    auto* slot = index.GetFileName(name);
    if (!canonicalDriverSlot(slot))
        return false;
    const std::string path = std::string("players/") + slot;
    driver.SetIOPath("players");
    return regularDriverFile(path + ".sav") && regularDriverFile(path + ".cfg") &&
           driver.Load(slot) && !std::strcmp(driver.GetName(), name) && !std::strcmp(driver.GetFileName(), slot);
}

struct DriverFileMove
{
    std::string from, to;

    static bool move(const std::string& source, const std::string& destination)
    {
        struct stat info {};
        return regularDriverFile(source) && ::lstat(destination.c_str(), &info) != 0 &&
               errno == ENOENT && !::rename(source.c_str(), destination.c_str());
    }
};

bool archiveDriverFiles(mmPlayerDirectory& live, mmPlayerDirectory& next, const std::string& slot)
{
    // Reserve a new directory atomically. Neither a previous archive nor an
    // interrupted transaction is ever reused.
    std::string archive;
    for (i32 n = 1; n <= 10000; ++n)
    {
        archive = "players/removed-" + slot + "-" + std::to_string(n);
        if (!::mkdir(archive.c_str(), 0700))
            break;
        if (errno != EEXIST || n == 10000)
            return false;
    }

    char staged[] = "next", players[] = "players";
    next.SetIOPath(archive.c_str());
    mmPlayerDirectory verified;
    verified.SetIOPath(archive.c_str());
    if (!next.Save(staged, 1) || !verified.Load(staged) || !sameDriverIndex(next, verified))
        return false;

    const std::string source = "players/" + slot;
    const std::string destination = archive + "/" + slot;
    const DriverFileMove moves[] {
        {source + ".sav", destination + ".sav"},
        {source + ".cfg", destination + ".cfg"},
        {"players/players.dir", archive + "/players.dir"},
        {archive + "/next.dir", "players/players.dir"},
    };
    i32 moved = 0;
    for (const auto& step : moves)
    {
        if (!DriverFileMove::move(step.from, step.to))
            break;
        ++moved;
    }
    // The directory codec installs a new in-memory table only on complete reads.
    if (moved == i32(sizeof(moves) / sizeof(moves[0])) && live.Load(players))
    {
        Warningf("Driver and previous index archived in %s.", archive.c_str());
        return true;
    }

    bool restored = true;
    while (moved)
    {
        const auto& step = moves[--moved];
        if (!DriverFileMove::move(step.to, step.from))
            restored = false;
    }
    if (!restored)
    {
        directoryReady = canSaveGraphics = false;
        Errorf("Driver archive rollback incomplete. Recover the retained files from %s.", archive.c_str());
    }
    return false;
}
} // namespace

void mmInterface::PlayerRemoveCB()
{
    if (auto* name = PlayerDir.GetPlayer(MenuDriver->selected_))
        PlayerRemove(name);
}

void mmInterface::PlayerRemove(char* name)
{
    auto* dialog = MenuMgr()->GetDialogMenu();
    if (!dialog || dialog != DlgDelete || dialog->GetMenuID() != IDD_DELP ||
        dialog->GetState() != 4 || dialog->GetWidgetID() != 100)
        return;
    const i32 count = PlayerDir.GetNumPlayers();
    if (count < 2)
    {
        Errorf("Can't delete last Driver.");
        return;
    }

    const i32 selected = MenuDriver->selected_;
    if (!directoryReady || !canSaveGraphics || !MMCURRPLAYER.Loaded || !name ||
        selected < 0 || selected >= count || MenuDriver->count_ != count ||
        std::strcmp(PlayerDir.FilePath, "players") || std::strcmp(PlayerDir.GetPlayer(selected), name) ||
        std::strcmp(MenuDriver->names_.SubString(selected + 1).get(), name) ||
        !browserDriverFolder() || !regularDriverFile("players/players.dir"))
    {
        Warningf("Cannot verify the selected driver.");
        return;
    }

    // Copy the selected name before either index is replaced. Re-read the
    // live index and validate both slots before moving any of its files.
    std::string removed(name);
    char players[] = "players";
    mmPlayerDirectory next;
    next.SetIOPath(players);
    mmPlayerData replacement;
    char* current = PlayerDir.GetFileName(MMCURRPLAYER.GetName());
    if (!current || std::strcmp(current, MMCURRPLAYER.GetFileName()) ||
        !next.Load(players) || !sameDriverIndex(PlayerDir, next) ||
        !readIndexedDriver(next, removed.data(), replacement) || !next.RemovePlayer(removed.data()))
    {
        Warningf("Driver records changed or could not be verified.");
        return;
    }

    const bool switching = removed == MMCURRPLAYER.GetName();
    auto* active = switching ? next.GetPlayer(0) : MMCURRPLAYER.GetName();
    mmPlayerConfig settings(PlayerCfg);
    settings.SetIOPath(players);
    if (switching && (!readIndexedDriver(next, active, replacement) ||
                      !settings.Load(replacement.GetFileName())))
    {
        Warningf("Cannot load the remaining driver.");
        return;
    }
    next.SetLastPlayer(active);
    if (!archiveDriverFiles(PlayerDir, next, PlayerDir.GetFileName(selected)))
    {
        Warningf("Could not finish archiving the selected driver.");
        return;
    }

    if (switching)
    {
        MMCURRPLAYER = replacement;
        PlayerCfg = settings;
    }
    MenuDriver->RemovePlayer(removed.data());
    MenuDriver->SetPlayerPick(PlayerDir.FindPlayer(MMCURRPLAYER.GetName()));
    PlayerSetState();
}
"""
