// Inspect pre-texture glyphs before the material system has a GPU device.
extern "C" EMSCRIPTEN_KEEPALIVE int portal2_font_line(unsigned char *alpha, int wide, int tall) {
    if(!alpha || wide!=384 || tall!=64) return -1;
    auto &surface=g_MatSystemSurface;
    auto font=surface.CreateFont();
    if(!font || !surface.SetFontGlyphSet(font,"Tahoma",28,400,0,0,vgui::ISurface::FONTFLAG_ANTIALIAS)) return -2;
    int height=surface.GetFontTall(font);
    if(height<5 || height>tall) return -3;
    memset(alpha,0,wide*tall);
    int x=4;
    for(wchar_t ch: L"New Game") {
        if(!ch) break;
        auto *face=FontManager().GetFontForChar(font,ch);
        if(!face) return -4;
        int a=0,b=0,c=0;
        face->GetCharABCWidths(ch,a,b,c);
        x+=a;
        if(x<0 || b<0 || b>64 || x+b>wide) return -5;
        if(b && ch!=L' ') {
            unsigned char pixels[64*64*4]={};
            face->GetCharRGBA(ch,b,height,pixels);
            for(int v=0;v<height;v++)
                for(int u=0;u<b;u++) alpha[v*wide+x+u]=pixels[(v*b+u)*4+3];
        }
        x+=b+c;
    }
    return x;
}
