// Custom game faces have already been checked by FontDataHelper.
char *CLinuxFont::GetFontFileName(const char *family, int flags) {
    if (!family || !*family) return nullptr;
    const bool bold=Q_stristr(family,"bold") || !Q_stricmp(family,"Arial Black");
    const bool italic=flags & vgui::ISurface::FONTFLAG_ITALIC;
    if (Q_stristr(family,"mono") || Q_stristr(family,"courier") || !Q_stricmp(family,"Lucida Console"))
        return strdup("resource/linux_fonts/LiberationMono-Regular.ttf");
    if (!Q_stricmp(family,"Marlett")) return strdup("vgui/fonts/marlett.ttf");
    if (Q_stristr(family,"Times")) return strdup("vgui/fonts/times.ttf");
    if (italic) return strdup(bold ? "resource/linux_fonts/DejaVuSans-BoldOblique.ttf" : "resource/linux_fonts/DejaVuSans-Oblique.ttf");
    if (Q_stristr(family,"Arial") || Q_stristr(family,"Liberation"))
        return strdup(bold ? "resource/linux_fonts/LiberationSans-Bold.ttf" : "resource/linux_fonts/LiberationSans-Regular.ttf");
    return strdup(bold ? "resource/linux_fonts/DejaVuSans-Bold.ttf" : "resource/linux_fonts/DejaVuSans.ttf");
}
