// Browser implementation of the supplied movie-material interface.
// Source retains control of timing and rendering. Chrome decodes WebM and
// outputs audio, so this target needs neither a native decoder nor SDL_mixer.
#include "web-video.h"
#include "avi/ibik.h"
#include "interfaces/interfaces.h"
#include "tier1/convar.h"
#include "tier1/keyvalues.h"
#include "materialsystem/imaterial.h"
#include "materialsystem/imaterialsystem.h"
#include "materialsystem/itexture.h"
#include "vtf/vtf.h"
#include <cstdio>
#include <cstring>

namespace {
struct Screen final : public ITextureRegenerator {
    WebMovie movie;
    ITexture *texture = nullptr;
    IMaterial *material = nullptr;
    BIKMaterial_t handle = BIKMATERIAL_INVALID;

    ~Screen() {
        if (texture) texture->SetTextureRegenerator(nullptr);
        if (material) {
            material->DecrementReferenceCount();
            material->DeleteIfUnreferenced();
        }
        if (texture) {
            texture->DecrementReferenceCount();
            texture->DeleteIfUnreferenced();
        }
    }
    void Release() override {} // The screen owns its regenerator.
    void RegenerateTextureBits(ITexture *, IVTFTexture *target, Rect_t *) override {
        const int pitch = target->RowSizeInBytes(0);
        const int bytes = movie.width * 4;
        if (!movie.rgba || pitch < bytes || target->Height() < movie.height ||
            target->Format() != IMAGE_FORMAT_RGBA8888) return;
        uint8_t *dest = target->ImageData(0,0,0);
        for (int y = 0; y < movie.height; ++y)
            memcpy(dest + pitch*y, movie.rgba + bytes*y, bytes);
    }
    bool create(IMaterialSystem *system, const char *name, const char *path, int flags, int serial) {
        if (!system || !name || !movie.open(path,flags)) return false;
        char key[64];
        snprintf(key,sizeof(key),"__webmovie_%u",static_cast<unsigned>(serial));
        const int usage = TEXTUREFLAGS_PROCEDURAL | TEXTUREFLAGS_NOMIP | TEXTUREFLAGS_NOLOD |
                          TEXTUREFLAGS_CLAMPS | TEXTUREFLAGS_CLAMPT | TEXTUREFLAGS_SINGLECOPY;
        texture = system->CreateProceduralTexture(key,"bik",movie.width,movie.height,IMAGE_FORMAT_RGBA8888,usage);
        if (!texture || texture->IsError() || texture->GetActualWidth() < movie.width ||
            texture->GetActualHeight() < movie.height) return false;
        texture->SetTextureRegenerator(this);
        KeyValues *params = new KeyValues("UnlitGeneric");
        params->SetString("$basetexture",key);
        params->SetInt("$nofog",1);
        params->SetInt("$nodecal",1);
        params->SetInt("$ignorez",1);
        material = system->CreateMaterial(name,params);
        return material && !material->IsErrorMaterial();
    }
};

class BrowserVideo final : public CBaseAppSystem<IBik> {
    IMaterialSystem *system = nullptr;
    Screen *slots[256] = {};
    int allocations = 0;
    unsigned next = 0;
    Screen *lookup(BIKMaterial_t h) const {
        Screen *s = slots[h % 256];
        return s && s->handle == h ? s : nullptr;
    }
public:
    bool Connect(CreateInterfaceFn factory) override {
        system = factory ? static_cast<IMaterialSystem *>(factory(MATERIAL_SYSTEM_INTERFACE_VERSION,nullptr)) : nullptr;
        return system != nullptr;
    }
    void *QueryInterface(const char *id) override {
        return id && !strcmp(id,BIK_INTERFACE_VERSION) ? static_cast<IBik *>(this) : nullptr;
    }
    void Shutdown() override {
        for (Screen *&s : slots) { delete s; s=nullptr; }
        EvictAllPrecachedMovies();
    }
    void Disconnect() override { Shutdown(); system = nullptr; }
    BIKMaterial_t CreateMaterial(const char *name,const char *path,const char *,int flags) override {
        for (unsigned attempt=0; attempt<=256; ++attempt) {
            BIKMaterial_t h = next++ % BIKMATERIAL_INVALID;
            auto &slot = slots[h % 256];
            if (slot) continue;
            Screen *s = new Screen;
            if (!s->create(system,name,path,flags,allocations)) {
                delete s;
                break;
            }
            slot = s;
            s->handle = h;
            ++allocations;
            UpdateVolume(h);
            return h;
        }
        return BIKMATERIAL_INVALID;
    }
    void DestroyMaterial(BIKMaterial_t h) override {
        if (auto s = lookup(h)) {
            slots[h % 256] = nullptr;
            delete s;
        }
    }
    bool Update(BIKMaterial_t h) override {
        auto s=lookup(h);
        if (!s) return false;
        const int result=s->movie.update();
        if (result>0) s->texture->Download();
        return result>=0;
    }
    bool ReadyForSwap(BIKMaterial_t h) override {
        auto s=lookup(h);
        // The main menu asks this before the very first Update.
        return !s || s->movie.ready();
    }
    IMaterial *GetMaterial(BIKMaterial_t h) override {
        auto s=lookup(h);
        return s ? s->material : nullptr;
    }
    void GetTexCoordRange(BIKMaterial_t h,float *u,float *v) override {
        auto s=lookup(h);
        if (u) *u = s ? float(s->movie.width)/s->texture->GetActualWidth() : 1;
        if (v) *v = s ? float(s->movie.height)/s->texture->GetActualHeight() : 1;
    }
    void GetFrameSize(BIKMaterial_t h,int *w,int *height) override {
        auto s=lookup(h);
        if (w) *w = s ? s->movie.width : 0;
        if (height) *height = s ? s->movie.height : 0;
    }
    int GetFrameRate(BIKMaterial_t h) override { auto s=lookup(h); return s ? s->movie.rate : 0; }
    int GetFrameCount(BIKMaterial_t h) override { auto s=lookup(h); return s ? s->movie.count : 0; }
    int GetFrame(BIKMaterial_t h) override { auto s=lookup(h); return s ? s->movie.current : 0; }
    void SetFrame(BIKMaterial_t h,float frame) override { if (auto s=lookup(h)) p2_movie_seek(s->movie.id,frame); }
    void Pause(BIKMaterial_t h) override { if (auto s=lookup(h)) p2_movie_pause(s->movie.id,1); }
    void Unpause(BIKMaterial_t h) override { if (auto s=lookup(h)) p2_movie_pause(s->movie.id,0); }
    bool SetSDLDevice(int,uint16,int) override { return false; }
    bool SDLMixerAudioCallback(void *,int) override { return false; }
    int GetGlobalMaterialAllocationNumber() override { return allocations; }
    bool PrecacheMovie(const char *path,const char *) override { return path && p2_movie_cache(path,1); }
    // Encoded bytes live in the browser, never expose a native Bink pointer.
    void *GetPrecachedMovie(const char *) override { return nullptr; }
    void EvictPrecachedMovie(const char *path) override { if (path) p2_movie_cache(path,0); }
    void EvictAllPrecachedMovies() override { p2_movie_cache(nullptr,0); }
    bool IsMovieResidentInMemory(BIKMaterial_t h) override {
        auto s=lookup(h);
        return s && p2_movie_resident(s->movie.id);
    }
    void UpdateVolume(BIKMaterial_t h) override {
        if (auto s=lookup(h)) {
            static ConVarRef master("volume",true), scale("movie_volume_scale",true);
            p2_movie_volume(s->movie.id,(master.IsValid()?master.GetFloat():1.0f) *
                                        (scale.IsValid()?scale.GetFloat():1.0f));
        }
    }
};
BrowserVideo player;
}
EXPOSE_SINGLE_INTERFACE_GLOBALVAR(BrowserVideo,IBik,BIK_INTERFACE_VERSION,player);
