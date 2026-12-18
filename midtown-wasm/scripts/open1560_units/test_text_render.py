"""Compile Open1560's FreeType backend and exercise its layout with synthetic glyphs."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

if __package__:
    from . import text_render
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import text_render
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"


def method(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2] + "\n"


def synthetic_probe(source):
    # Exercise the real UTF-8 decoder, glyph bitmap copy, word wrapping,
    # positioning and row masks. Only the FreeType inputs, pixel writes and
    # pipeline dimensions are supplied by this small in-memory fixture.
    trial = source[:source.index("static HashTable FontHash")]
    trial += FIXTURES
    trial += source[source.index("    mmSize GetExtents("):source.index("    std::vector<mmLineInfo> GetLines(")]
    trial += "};\n"
    trial += source[source.index("static inline bool StopDecoding"):source.index("mmGlyph* mmFont::LoadChar")]
    glyph = method(source, "mmGlyph* mmFont::LoadChar(").replace("mmFont::", "Face::")
    glyph = glyph.replace("FT_Get_Char_Index(face_, char_code)", "char_code")
    glyph = glyph.replace("FT_Load_Glyph(face_, glyph_index,", "load(glyph_index,")
    trial += glyph
    trial += method(source, "std::vector<mmLineInfo> mmFont::GetLines(").replace("mmFont::", "Face::")
    draw = method(source, "void mmFont::Draw(").replace("mmFont::", "Face::").replace("agiSurfaceDesc*", "Canvas*")
    draw = draw[:draw.index("    Rc<agiColorModel>")] + draw[draw.index("    i32 x = rect.left;"):]
    trial += draw.replace("cmodel->SetPixel(surface, ", "surface->pixel(")
    info = (CODE / "mmeffects/mmtext.cpp").read_text()
    trial += method(info, "mmLocFontInfo::mmLocFontInfo(").replace("arts_strdup(", "::strdup(")
    trial += method(info, "mmLocFontInfo::~mmLocFontInfo(").replace("arts_free(", "std::free(")
    trial += method(source, "void* mmText::CreateLocFont(").replace("mmText::", "Labels::").replace(
        "mmFont::", "Face::")
    trial += method(source, "void mmText::DeleteFont(").replace("mmText::", "Labels::")
    for name in ("GetTextDimensions", "RenderText"):
        body = method(source, "void mmTextNode::" + name + "(")
        trial += body.replace("mmTextNode::", "Labels::").replace("mmText::", "Labels::").replace(
            "mmFont", "Face").replace("Pipe()", "display()").replace("agiSurfaceDesc*", "Canvas*")
    return trial + CHECKS


class TextRendererTests(unittest.TestCase):
    def test_pin(self):
        self.assertEqual(text_render.SOURCES, ("mmeffects/mmtext_freetype.cpp",))
        with self.assertRaisesRegex(ValueError, "FreeType source"):
            text_render.PORTS[text_render.SOURCES[0]][1]("")

    @unittest.skipUnless((CODE / text_render.SOURCES[0]).is_file(), "requires the supplied Open1560 sources")
    def test_glyphs_and_lines(self):
        name = text_render.SOURCES[0]
        digest, transform = text_render.PORTS[name]
        data = (CODE / name).read_bytes()
        self.assertEqual(sha256(data).hexdigest(), digest)
        source = transform(data.decode())
        self.assertIn("OnGameReset.Append(mmFont_Shutdown);", source)
        self.assertIn("FT_Done_Library(mmFont_Library);", source)
        scratch = TEST_ROOT / "text_render"
        scratch.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=scratch) as work:
            tmp = Path(work)
            (tmp / "arts_pch.h").write_bytes((CODE / "arts_pch.h").read_bytes())
            for path, old, new in (
                ("core/string.h", "#define arts_strtok strtok_s", '#include "wasm_strings.h"'),
                ("data7/callback.h", "#else\n#    error This optimisation might not be valid",
                 "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"),
            ):
                original = (CODE / path).read_text()
                self.assertEqual(original.count(old), 1)
                (tmp / path).parent.mkdir()
                (tmp / path).write_text(original.replace(old, new))
            compiler = ["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-D__wasm__", "-include", "cstring", "-include", "arts_pch.h", "-I.", "-I" + str(CODE),
                        "-I" + str(CODE / "data7"), "-I" + str(CODE / "mmeffects"), "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-ffunction-sections", "-Wl,--gc-sections", "-x", "c++", "-"]
            includes = [ENGINE_ROOT / "vendor/freetype-2.10.4/include"]
            if os.environ.get("MM1_FREETYPE_SYSROOT"):
                includes.append(Path(os.environ["MM1_FREETYPE_SYSROOT"]) / "include/freetype2")
            for include in includes:
                self.assertTrue((include / "ft2build.h").is_file())
                for unit, options in ((source, ["-fsyntax-only"]), (synthetic_probe(source), ["-o", "test"])):
                    subprocess.run(compiler + ["-I" + str(include)] + options, cwd=tmp, text=True, input=unit,
                                   env=dict(os.environ, TMPDIR=work), check=True, timeout=25)
                subprocess.run([str(tmp / "test")], cwd=tmp, check=True, timeout=5)


FIXTURES = r'''
#include <cassert>
#include <string>
struct Canvas {
    u32 Width = 16, Height = 12, pixels[12][16] {};
    void Clear() { std::memset(pixels, 0, sizeof(pixels)); }
    void pixel(u32 x, u32 y, u32 color) {
        assert(x < Width && y < Height);
        pixels[y][x] = color;
    }
    void Fill(i32 x, i32 y, i32 width, i32 height, u32 color) {
        assert(x >= 0 && y >= 0 && width > 0 && height > 0);
        for (i32 i = 0; i < height; ++i)
            for (i32 j = 0; j < width; ++j) pixel(x+j, y+i, color);
    }
};
struct Screen {
    i32 w = 640, h = 480;
    i32 GetWidth() const { return w; }
    i32 GetHeight() const { return h; }
} screen;
Screen* display() { return &screen; }
struct Face;
struct Labels {
    bool empty_ = true;
    u32 fg_color_ = 123;
    static void* CreateLocFont(LocString*, i32);
    static void DeleteFont(void*);
    static void* CreateFont(const char*, i32);
    void GetTextDimensions(void*, LocString*, f32&, f32&);
    void RenderText(Canvas*, mmTextData*, i32, u32);
};
struct Face {
    FT_GlyphSlotRec slot {};
    FT_FaceRec record {};
    FT_Face face_ = &record;
    u8 data[2] {0x80,0x40};
    std::unordered_map<u32, mmGlyph> glyphs_;
    i32 ascender_ = 2;
    static inline i32 selectedHeight, selectedWeight;
    static inline std::string selectedName;
    static Face* Create(const char*, i32, i32);
    i32 load(u32 ch, i32 mode) {
        assert(mode & FT_LOAD_MONOCHROME);
        record.glyph = &slot;
        slot.bitmap_top = 2;
        slot.bitmap_left = 0;
        slot.advance.x = (ch == ' ' ? 2 : 4) * 64;
        slot.bitmap.pixel_mode = FT_PIXEL_MODE_MONO;
        slot.bitmap.pitch = ch == 'B' ? -1 : 1;
        slot.bitmap.width = ch == '!' ? 10 : 2;
        slot.bitmap.rows = ch == ' ' ? 0 : 2;
        slot.bitmap.buffer = ch == ' ' ? nullptr : data;
        return ch == '#';
    }
    mmGlyph* LoadChar(u32);
    std::vector<mmLineInfo> GetLines(const char*, i32);
    i32 GetLineHeight() const { return 4; }
    i32 GetKerning(mmGlyph* glyph, mmGlyph* prev) const {
        return prev && prev->GlyphIndex == 'A' && glyph->GlyphIndex == 'V' ? -1 : 0;
    }
    void Draw(Canvas*, const char*, mmRect, u32, u32);
'''


CHECKS = r'''
Face available;
bool missing;
Face* Face::Create(const char* name, i32 size, i32 weight)
{
    selectedHeight = size;
    selectedWeight = weight;
    selectedName = name;
    return missing ? nullptr : &available;
}
void* Labels::CreateFont(const char* name, i32 size) { return Face::Create(name,size,400); }

int main()
{
    Labels labels;
    auto* font = LOC_TEXT("Gill Sans MT, 12, 24, 0, 700");
    assert(labels.CreateLocFont(font,639) == &available);
    assert(Face::selectedName == "Gill Sans MT" && Face::selectedHeight == 12 && Face::selectedWeight == 700);
    assert(labels.CreateLocFont(font,640) == &available && Face::selectedHeight == 24);
    assert(!labels.CreateLocFont(nullptr,640));
    auto& face = available;
    assert(face.LoadChar(' ') && !face.LoadChar(' ')->Buffer);
    assert(!face.LoadChar('#') && !face.LoadChar('!'));
    assert(face.LoadChar('A')->Buffer[0] == 0x80 && face.LoadChar('B')->Buffer[0] == 0x40);
    assert(face.GetExtents("AV").cx == 7);
    assert(face.GetExtents("A#!B").cx == 8);
    assert(face.GetExtents("A\nBC").cy == 8);
    assert(face.GetExtents("\xc3\xa9").cx == 4 && face.glyphs_.count(0xe9));
    assert(face.GetExtents("\xff").cx == 4 && face.glyphs_.count('?'));
    auto lines = face.GetLines("AA BB", 10);
    assert(lines.size() == 2 && lines[0].Right == 8 && lines[1].Right == 8);
    f32 width, height;
    labels.GetTextDimensions(nullptr, LOC_TEXT("A\nBC"), width, height);
    assert(width * 640.f > 7.99f && width * 640.f < 8.01f && height * 480.f > 7.99f);
    assert(Face::selectedHeight == 16 && Face::selectedName == "Gill Sans MT");
    missing = true;
    labels.GetTextDimensions(nullptr, LOC_TEXT("ABC"), width, height);
    assert(width == 0 && height == 0);
    screen.w = 0;
    labels.GetTextDimensions(&face, LOC_TEXT("ABC"), width, height);
    assert(width == 0 && height == 0);
    Canvas canvas;
    mmTextData rows[33] {};
    rows[0].Text[0] = 'A';
    rows[0].Font = &face;
    rows[0].Effects = MM_TEXT_CENTER | MM_TEXT_VCENTER;
    rows[31].Text[0] = 'B';
    rows[31].Font = &face;
    rows[31].Effects = MM_TEXT_HIGHLIGHT | MM_TEXT_RIGHT | MM_TEXT_BOTTOM;
    rows[32].Text[0] = 'A';
    rows[32].Font = &face;
    labels.RenderText(&canvas,rows,33,0x80000001);
    assert(!labels.empty_ && !canvas.pixels[0][0]);
    assert(canvas.pixels[4][6] == 123 && canvas.pixels[5][7] == 123);
    assert(canvas.pixels[8][13] == 0x00ffff && canvas.pixels[9][12] == 0x00ffff);
    rows[0].Effects = MM_TEXT_BORDER | MM_TEXT_PADDING;
    labels.RenderText(&canvas,rows,1,1);
    assert(canvas.pixels[0][0] == 0xffffff && canvas.pixels[11][15] == 0xffffff);
    assert(canvas.pixels[0][3] == 123);
    rows[0].Y = 200;
    labels.RenderText(&canvas,rows,1,1);
    assert(labels.empty_ && !canvas.pixels[0][0]);
    rows[0].X = 15; rows[0].Y = 11;
    rows[0].Effects = 0;
    labels.RenderText(&canvas,rows,1,1);
    assert(!labels.empty_ && canvas.pixels[11][15] == 123);
    labels.RenderText(&canvas,rows,32,0);
    assert(labels.empty_ && !canvas.pixels[11][15]);
}
'''


if __name__ == "__main__":
    unittest.main()
