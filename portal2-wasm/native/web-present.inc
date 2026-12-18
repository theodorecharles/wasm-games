// WebGL presents the default framebuffer when the worker yields to Chrome.
// Preserve bindings and flip the engine's texture into canvas coordinates.
void CSDLMgr::ShowPixels(CShowPixelsParams *params) {
    int w=0,h=0;
    if(!params || params->m_onlySyncView || params->m_noBlit || !params->m_srcTexName ||
        !canvasSize(w,h)) return;
    GLint readTarget,drawTarget;
    gGL->glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING,&readTarget);
    gGL->glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING,&drawTarget);
    bool clipped=gGL->glIsEnabled(GL_SCISSOR_TEST);
    if(clipped) gGL->glDisable(GL_SCISSOR_TEST);
    gGL->glBindFramebuffer(GL_READ_FRAMEBUFFER,m_readFBO);
    gGL->glFramebufferTexture2D(GL_READ_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,params->m_srcTexName,0);
    gGL->glBindFramebuffer(GL_DRAW_FRAMEBUFFER,0);
    gGL->glBlitFramebuffer(0,0,params->m_width,params->m_height,0,h,w,0,GL_COLOR_BUFFER_BIT,GL_NEAREST);
    gGL->glFramebufferTexture2D(GL_READ_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,0,0);
    gGL->glBindFramebuffer(GL_READ_FRAMEBUFFER,readTarget);
    gGL->glBindFramebuffer(GL_DRAW_FRAMEBUFFER,drawTarget);
    if(clipped) gGL->glEnable(GL_SCISSOR_TEST);
}
