#pragma once
#include "tier1/interface.h"

// One host in the dedicated worker, driven by the browser's frame clock.
class IBrowserHost : public IBaseInterface {
public:
    virtual bool CheckServices()=0;
    virtual bool Load()=0;
    virtual int Frame()=0;
    virtual bool Begin(int mode)=0;
    virtual int Save()=0;
    virtual int IntroTick()=0;
    virtual int ReadAudio(unsigned char *output,int frames)=0;
    virtual bool Controls(int buttons,int dx,int dy)=0;
    virtual bool View(float *pose)=0;
    virtual void Unload()=0;
};
#define BROWSER_HOST_VERSION "BrowserHost005"
