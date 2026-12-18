"""Stage Open1560's own FreeType renderer with the standalone string and surface APIs."""

SOURCES = ("mmeffects/mmtext_freetype.cpp",)


def _renderer(source: str) -> str:
    def edit(before: str, after: str):
        nonlocal source
        if source.count(before) != 1:
            raise ValueError(f"Unexpected Open1560 FreeType source near {before!r}")
        source = source.replace(before, after)

    # FT_Load_Glyph leaves no usable bitmap on failure, and a space can
    # have a perfectly valid advance but no pixels. Do not read stale pixels.
    load_flags = "FT_LOAD_RENDER | FT_LOAD_MONOCHROME | FT_LOAD_TARGET_MONO"
    edit(f"    FT_Load_Glyph(face_, glyph_index, {load_flags});",
         f"""    if (FT_Load_Glyph(face_, glyph_index, {load_flags}))
        return nullptr;""")
    edit("""    usize buffer_size = result.Rows * result.Pitch;
    result.Buffer = arnewa u8[buffer_size];
    std::memcpy(result.Buffer.get(), face_->glyph->bitmap.buffer, buffer_size);""",
         """    if (result.Rows && result.Width)
    {
        const auto& bitmap = face_->glyph->bitmap;
        const i64 pitch = result.Pitch < 0 ? -i64(result.Pitch) : result.Pitch;
        if (!bitmap.buffer || bitmap.pixel_mode != FT_PIXEL_MODE_MONO ||
            pitch * 8 < result.Width || pitch * result.Rows > 0x7fffffff)
            return nullptr;

        result.Pitch = i32(pitch);
        result.Buffer = arnewa u8[result.Rows * result.Pitch];
        for (u32 row = 0; row < result.Rows; ++row)
        {
            const u32 src = bitmap.pitch < 0 ? result.Rows - 1 - row : row;
            std::memcpy(result.Buffer.get() + row * result.Pitch,
                bitmap.buffer + src * result.Pitch, result.Pitch);
        }
    }""")
    edit("""            mmGlyph* glyph = LoadChar(codepoint);

            line_x""", """            mmGlyph* glyph = LoadChar(codepoint);
            if (!glyph)
                continue;

            line_x""")
    edit("""        mmGlyph* glyph = LoadChar(codepoint);

        if (!prev_glyph""", """        mmGlyph* glyph = LoadChar(codepoint);
        if (!glyph)
        {
            curr_word.End = here;
            continue;
        }

        if (!prev_glyph""")
    edit("    if (mmFont_Library == nullptr)", """    if (!font_name || height <= 0 || height > 0x1ffffff)
        return nullptr;

    if (mmFont_Library == nullptr)""")
    edit("    FT_Set_Char_Size(face, 0, height << 6, 0, 54);", """    if (FT_Set_Char_Size(face, 0, height << 6, 0, 54))
    {
        FT_Done_Face(face);
        delete stream;
        return nullptr;
    }""")

    # FontHash owns each shared face until OnGameReset; DeleteFont is
    # deliberately a no-op in the supplied FreeType backend.
    edit("    mmLocFontInfo loc_font(params);", """    if (!params)
        return nullptr;
    mmLocFontInfo loc_font(params);""")
    edit("    bool temp_font = false;", """    width = height = 0.0f;
    if (!text || !Pipe() || Pipe()->GetWidth() <= 0 || Pipe()->GetHeight() <= 0)
        return;
    bool temp_font = false;""")
    edit("    mmSize size = font->GetExtents(text->Text);", """    if (!font)
        return;
    mmSize size = font->GetExtents(text->Text);""")
    edit("    font->Draw(surface, text, rc, color, 0);", """    if (font && text)
        font->Draw(surface, text, rc, color, 0);""")

    # Guard the u32 enabled-line mask. An off-surface origin must be
    # skipped before Fill receives a negative width or height.
    edit("    for (i32 i = 0; i < num_lines; ++i)", """    for (i32 i = 0; lines && i < num_lines && i < 32; ++i)""")
    edit("        if (!((1 << i) & enabled_lines))", "        if (!((1u << i) & enabled_lines))")
    edit("        mmTextData& line = lines[i];", """        mmTextData& line = lines[i];
        if (line.X >= surface->Width || line.Y >= surface->Height)
            continue;""")
    edit("        font->Draw(surface, line.Text, rc, (line.Effects & MM_TEXT_HIGHLIGHT) ? hl_color : fg_color_, line.Effects);",
         """        if (font)
            font->Draw(surface, line.Text, rc, (line.Effects & MM_TEXT_HIGHLIGHT) ? hl_color : fg_color_, line.Effects);""")
    return source


PORTS = {
    SOURCES[0]: ("a015f3e5a831fd77766202729a4f0597af936899746254cdf806459c2765369a", _renderer),
}
