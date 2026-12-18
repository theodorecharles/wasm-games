// CRI's native player library isn't linked on WebAssembly. Keep the original
// IVideoPlayer API for the menu and CVideoTextureSource. The DX9 adapter
// renders monitor tiles during the engine's dynamic-texture pass.
#include <emscripten.h>
#include <IConsole.h>
namespace {
EM_JS(int,ce_video_supported,(),{ return Module['cinema']?1:0; });
EM_JS(int,ce_video_open,(int id,const char *path,int options,int sound),{
    return Module['cinema'].open(id,UTF8ToString(path),options,sound);
});
EM_JS(int,ce_video_op,(int id,int action,int arg,float gain),{
    return Module['cinema'].operate(id,action,arg,gain);
});
EM_JS(void,ce_video_view,(int id,int x,int y,int w,int h),{
    Module['cinema'].view(id,x,y,w,h);
});

class BrowserVideo final:public IVideoPlayer {
    int width=0,height=0;
    bool automatic=true;
    int id()const{return static_cast<int>(reinterpret_cast<uintptr_t>(this));}
public:
    void Release() override { if(width)ce_video_op(id(),0,0,0);delete this; }
    bool Load(const char *path,unsigned flags,int channel,int,bool) override {
        if(width)ce_video_op(id(),0,0,0);
        const int size=path?ce_video_open(id(),path,flags,channel>=0):0;
        width=size&65535;height=size>>16;
        return width>0 && height>0;
    }
    EPlaybackStatus GetStatus() const override {
        return width?static_cast<EPlaybackStatus>(ce_video_op(id(),1,0,0)):PBS_ERROR;
    }
    bool Start() override { return width && ce_video_op(id(),2,0,0); }
    bool Stop() override { return width && ce_video_op(id(),3,0,0); }
    bool Pause(bool value) override { return width && ce_video_op(id(),4,value,0); }
    bool SetViewport(int x,int y,int w,int h) override {
        if(!width || w<=0 || h<=0)return false;
        ce_video_view(id(),x,y,w,h);
        return true;
    }
    bool Render() override {
        auto gain=gEnv->pConsole->GetCVar("s_SFXVolume");
        return width && ce_video_op(id(),5,0,gain?gain->GetFVal():1.0f);
    }
    void GetSubtitle(int,char *buffer,size_t length) override { if(buffer && length)*buffer=0; }
    void EnablePerFrameUpdate(bool enabled) override { automatic=enabled; }
    bool IsPerFrameUpdateEnabled() const override { return automatic; }
    int GetWidth() const override { return width; }
    int GetHeight() const override { return height; }
};
}
