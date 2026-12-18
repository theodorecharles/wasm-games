"""Host-only 32-bit checks of text roller values, input and drawing."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import controls, interface, menus, test_controls, text_roller
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import controls, interface, menus, test_controls, text_roller
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "text_roller"


class RollerTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "text roller assembly"):
            text_roller.generate("")
        for _, patch in text_roller.PORTS.values():
            with self.assertRaisesRegex(ValueError, "text roller layout"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_roller(self):
        source = text_roller.generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            for unit, name in ((interface, "mmwidget/manager.h"), (interface, "mmwidget/wstore.h"),
                               (menus, "mmwidget/menu.h"), (controls, "mmwidget/icon.h"),
                               (text_roller, "mmwidget/textroller2.h")):
                raw = (CODE / name).read_bytes()
                digest, transform = unit.PORTS[name]
                self.assertEqual(sha256(raw).hexdigest(), digest)
                private = (stage / name).with_suffix(".private")
                with private.open("x") as output:
                    output.write(transform(raw.decode()))
                private.replace(stage / name)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-DARTS_STANDALONE",
                        "-D__wasm__", "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", "cfloat",
                        "-include", str(CODE / "arts_pch.h"), "-I" + str(stage), "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-x", "c++", "-"]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run([*compiler, "-c", "-o", "roller.o"], input=source, **opts)
            fixture = test_controls.FIXTURE.replace("struct Manager {", TABLE)
            fixture = fixture.replace("pad[4]{};\n    virtual ~asNode()", """pad[2]{};
    Ptr<asNode> adopted[2];
    void AdoptChild(Ptr<asNode> child)
    {
        assert(child);
        auto& slot = adopted[0] ? adopted[1] : adopted[0];
        assert(!slot);
        slot = std::move(child);
        ++children;
    }
    virtual ~asNode()""")
            widget = test_controls.MenuControls().declarations("widget")
            header = (stage / "mmwidget/textroller2.h").read_text()
            header = re.sub(r"^#(?:include|pragma).*$", "", header, flags=re.M)
            host = test_controls.HOST[test_controls.HOST.index("uiWidget::uiWidget()"):]
            base = (CODE / "mmwidget/widget.cpp").read_text()
            host += base[base.index("void uiWidget::Action"):base.index("void uiWidget::SetEnabled")]
            probe = (fixture + widget + header + host + MENU +
                     source[len(text_roller._HEAD):] + CASES)
            subprocess.run(["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", "check"], input=probe, **opts)
            subprocess.run([str(stage / "check")], cwd=tmp, check=True, timeout=4)


TABLE = r"""
struct WidgetTable
{
    int RetrieveWidgetData(int menu, int id, f32& x, f32& y, f32& width, f32& height)
    {
        assert(menu == 7 && id == 0);
        x = .125f; y = .25f; width = .5f; height = .125f;
        return 1;
    }
};
struct Manager {
    WidgetTable* widget_array_ {};
"""


MENU = r"""
struct UIMenu : asNode
{
    int menu_id_ = 7, widget_count_ {};
    f32 menu_x_ = .125f, menu_y_ = .25f;
    void ScaleWidget(f32& x, f32& y, f32& w, f32& h) { x *= 2; y *= 2; w *= 2; h *= 2; }
    void AddWidget(uiWidget* widget, const char* text, f32 x, f32 y, f32 w, f32 h, int id, const char* icon)
    {
        widget->Label = text;
        widget->Icon = icon;
        widget->X = x; widget->Y = y; widget->Width = w; widget->Height = h;
        widget->WidgetID = id;
        ++widget_count_;
    }
    UITextRoller2* AddTextRoller2(i32, LocString*, i32*, f32, f32, f32, f32, string, i32, i32, i32, i32, Callback);
};
struct UIIcon : uiWidget
{
    static inline i32 live {};
    std::string name;
    UIIcon() { ++live; }
    ~UIIcon() override { --live; }
    void Init(char* text, f32 x, f32 y) { name = text; X = x; Y = y; }
};
struct MenuManager
{
    void AddBrackets(UIIcon*, UIIcon*, uiWidget*, f32, f32);
};
"""


CASES = r"""
int main()
{
    UIMenu menu;
    int calls = 0, value = 1;
    WidgetTable table;
    manager.widget_array_ = &table;
    {
        Ptr<UITextRoller2> roller(menu.AddTextRoller2(10, LOC_TEXT("Music"), &value, 0, 0, 0, 0,
                                           "Quiet|Low|High", 1, 30, 0, 16, Callback{&calls}));
        auto& r = *roller;
        assert(r.Menu == &menu && menu.children == 1 && r.children == 2 && r.WidgetID == 10);
        assert(r.digits_ == 20 && r.wrap_ == 1 && r.text_->value == "Low" && r.label_->value == "Music");
        assert(r.MinX == .25f && r.MinY == .5f && r.MaxX == .75f);
        assert(std::abs(r.MaxY - r.MinY - r.field_84) < 1e-6f);
        assert(std::abs(r.field_84 - (40.f / 600 + .1875f)) < 1e-6f);
        r.Switch(true);
        assert(r.Active && r.text_->fg == 3 && r.label_->fg == 3);
        eqEvent key {};
        key.Key.Modifiers = 1;
        key.Key.Key = 0x27;
        r.Action(key);
        assert(calls == 1 && manager.sounds == 2 && r.text_->value == "High" && value == 2);
        r.Action(key);
        assert(calls == 2 && manager.sounds == 3 && r.text_->value == "Quiet" && value == 0);
        key.Key.Key = 0x25;
        r.Action(key);
        assert(calls == 3 && r.text_->value == "High");
        r.Update();
        assert(calls == 3);
        value = 1;
        r.Update();
        assert(calls == 4 && r.text_->value == "Low");
        eqEvent click {};
        click.Mouse.Buttons = 1;
        r.MouseX = r.arrow_x_ + r.arrow_width_ / 2;
        r.MouseY = r.up_y_ + r.arrow_height_ / 2;
        r.Action(click);
        assert(calls == 5 && r.pressed_ == 1 && value == 2);
        r.Action(click);
        r.Update();
        assert(calls == 6 && value == 0);
        r.MouseY = r.down_y_ + r.arrow_height_ / 2;
        r.Action(click);
        assert(calls == 7 && r.pressed_ == 2 && value == 2);
        r.Cull();
        assert(pipeline.dst_x == r.button_x_ && pipeline.dst_y == r.bottom_ + 1 && pipeline.src_y == 40);
        r.MouseButton = 1;
        r.Action(click);
        assert(calls == 7 && !r.pressed_);
        r.EvalMouseXY(-1, r.MouseY);
        assert(calls == 7);
        MenuManager decorations;
        decorations.AddBrackets(nullptr, nullptr, &r, .125f, .0625f);
        auto* left = static_cast<UIIcon*>(r.adopted[0].get());
        auto* right = static_cast<UIIcon*>(r.adopted[1].get());
        assert(UIIcon::live == 2 && left->name == "roller_lside" && right->name == "roller_rside");
        assert(left->X == .125f && right->X == .8125f && right->Y == r.MinY);
    }
    assert(!mmTextNode::live && !UIIcon::live);
    manager.widget_array_ = nullptr;
    for (i32 mode : {1, 2, 3})
    {
        UITextRoller2 r;
        r.Init(LOC_TEXT("Music"), nullptr, .25f, .125f, .5f, .125f, "A|B", 0, 0, mode, 16, {}, &menu);
        assert(r.digits_ == 1 && bool(r.label_) == (mode == 1));
        assert(r.field_84 > 0 && r.SetValue(-99) == 0 && r.SetValue(99) == 1);
        if (mode == 1) assert(r.label_ && r.x_ == .5f && r.label_->w == .25f);
        if (mode == 2) assert(r.badge_ && r.badge_x_ == 200 && r.badge_y_ == 75);
        r.SetString("");
        assert(*r.value_ == 0 && r.text_->value.empty());
        r.SetString(std::string(512, 'x').c_str());
        assert(r.text_->value.size() == 255);
        r.Cull();
    }
    assert(!mmTextNode::live);
}
"""
