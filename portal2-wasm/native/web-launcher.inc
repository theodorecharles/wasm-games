// The launcher hands out the same SDL manager to all engine modules.
extern "C" EMSCRIPTEN_KEEPALIVE IAppSystem *portal2_window() {
    if(!emscripten_webgl_get_current_context()) return nullptr;
    return static_cast<ILauncherMgr *>(CreateSDLMgr());
}

extern "C" EMSCRIPTEN_KEEPALIVE int portal2_present_check() {
    if(!g_pLauncherMgr || !gGL) return -1;
    int w=0,h=0;
    if(!canvasSize(w,h) || w<4 || h<4) return -2;
    auto *mgr=g_pLauncherMgr;
    auto *db=mgr->GetDisplayDB();
    GLMDisplayInfoFields info={};
    if(!db || db->GetFakeAdapterCount()!=1 || db->GetDisplayInfo(0,0,&info)) return -3;
    if(info.m_displayPixelWidth!=w || info.m_displayPixelHeight!=h) return -4;
    uint sw=0,sh=0;
    mgr->DisplayedSize(sw,sh);
    if(sw!=w || sh!=h || !mgr->GetWindowRef()) return -5;
    if(!mgr->MakeContextCurrent(mgr->GetMainContext())) return -6;
    // Present a small test image through CSDLMgr. Test both the Y flip
    // and the scaling to the actual drawing buffer, using all four corners.
    unsigned char src[]={255,0,0,255, 0,255,0,255, 0,0,255,255, 255,255,0,255};
    GLuint tex=0;
    gGL->glGenTextures(1,&tex);
    gGL->glBindTexture(GL_TEXTURE_2D,tex);
    gGL->glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
    gGL->glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
    gGL->glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,2,2,0,GL_RGBA,GL_UNSIGNED_BYTE,src);
    gGL->glBindTexture(GL_TEXTURE_2D,0);
    CShowPixelsParams p={};
    p.m_srcTexName=tex;
    p.m_width=p.m_height=2;
    p.m_useBlit=true;
    mgr->ShowPixels(&p);
    gGL->glDeleteTextures(1,&tex);
    unsigned char dst[16]={};
    for (int i=0;i<4;i++)
        gGL->glReadPixels(i&1?w-1:0,i&2?0:h-1,1,1,GL_RGBA,GL_UNSIGNED_BYTE,dst+4*i);
    if(gGL->glGetError()!=GL_NO_ERROR) return -7;
    if(memcmp(dst,src,sizeof(src))) return -8;
    printf("SDL presented %dx%d through ShaderAPI with four correct corners\n",w,h);
    return 1;
}
