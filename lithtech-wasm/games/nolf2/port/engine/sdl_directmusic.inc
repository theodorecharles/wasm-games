// ILTDirectMusicMgr is the interface used by NOLF2's CMusic. It is distinct
// from the older SMusicMgr plugin API. Read files through the engine so
// partial archive reads, variant selection and the validated REZ mounts apply.
#include "iltdirectmusic.h"
#include "client_filemgr.h"
static IClientFileMgr *musicFiles;
define_holder(IClientFileMgr, musicFiles);

static bool readMusic(const std::string &path, NolfAudio::Bytes &bytes) {
    if (!musicFiles)
        return false;
    FileRef ref;
    ref.m_FileType = FILE_CLIENTFILE;
    ref.m_pFilename = path.c_str();
    ILTStream *file = musicFiles->OpenFile(&ref);
    if (!file)
        return false;
    const uint32 size = file->GetLen();
    bool ok = false;
    if (size && size <= 16 * 1024 * 1024) {
        bytes.resize(size);
        ok = file->Read(bytes.data(), size) == LT_OK;
    }
    file->Release();
    return ok;
}

void UpdateBrowserMusic() {
    if (!NolfAudio::music.update())
        dsi_PrintToConsole("Could not prepare next music segment");
}
void StopBrowserMusic() {
    NolfAudio::music.stop();
    CSDLSoundSys::m_sys.DigitalHandleRelease(NULL);
}

class SDLDirectMusic : public ILTDirectMusicMgr {
  public:
    declare_interface(SDLDirectMusic);
    LTRESULT Init() override { return LT_OK; }
    LTRESULT Term() override { return TermLevel(); }
    LTRESULT InitLevel(const char *dir, const char *file, const char *, const char *, const char *) override {
        if (!dir || !file)
            return LT_ERROR;
        bool ok = NolfAudio::music.init(dir, file, readMusic);
        if (!ok && strlen(dir) > 4) {
            const std::string path(dir);
            if (NolfAudio::upper(path.substr(path.size() - 4)) == "\\LOW")
                ok = NolfAudio::music.init(path.substr(0, path.size() - 4), file, readMusic);
        }
        dsi_PrintToConsole("SDL score %s/%s: %s", dir, file, ok ? "loaded" : "unavailable");
        return ok ? LT_OK : LT_ERROR;
    }
    LTRESULT TermLevel() override {
        NolfAudio::music = NolfAudio::Player();
        return LT_OK;
    }
    LTRESULT Play() override { return ChangeIntensity(GetInitialIntensity(), LTDMEnactImmediately); }
    LTRESULT Stop(LTDMEnactTypes) override {
        NolfAudio::music.stop();
        return LT_OK;
    }
    LTRESULT Pause(LTDMEnactTypes) override {
        NolfAudio::music.paused = true;
        return LT_OK;
    }
    LTRESULT UnPause() override {
        NolfAudio::music.paused = false;
        return LT_OK;
    }
    LTRESULT SetVolume(long v) override {
        NolfAudio::music.volume(v);
        return LT_OK;
    }
    LTRESULT ChangeIntensity(int id, LTDMEnactTypes when) override {
        if (!id)
            id = GetInitialIntensity();
        if (NolfAudio::music.change(id, int(when)))
            return LT_OK;
        dsi_PrintToConsole("SDL score intensity %d unavailable", id);
        return LT_ERROR;
    }
    // The owner scores use wave-track intensity chains. Unsupported MIDI
    // motifs and independent secondary tracks must report failure.
    LTRESULT PlaySecondary(const char *, LTDMEnactTypes) override { return LT_ERROR; }
    LTRESULT StopSecondary(const char *, LTDMEnactTypes) override { return LT_ERROR; }
    LTRESULT PlayMotif(const char *, const char *, LTDMEnactTypes) override { return LT_ERROR; }
    LTRESULT StopMotif(const char *, const char *, LTDMEnactTypes) override { return LT_ERROR; }
    int GetCurIntensity() override { return NolfAudio::music.intensity(); }
    LTDMEnactTypes StringToEnactType(const char *name) override {
        return name ? LTDMEnactTypes(NolfAudio::timing(name)) : LTDMEnactInvalid;
    }
    void EnactTypeToString(LTDMEnactTypes when, char *name) override {
        static const char *names[] = {"Invalid", "Default", "Immediate", "Beat",
                                      "Measure", "Grid",    "Segment",   "Marker"};
        if (name)
            strcpy(name, names[unsigned(when) < 8 ? unsigned(when) : 0]);
    }
    int GetNumIntensities() override { return NolfAudio::music.score.count; }
    int GetInitialIntensity() override { return NolfAudio::music.score.initial; }
    int GetInitialVolume() override { return NolfAudio::music.score.volume; }
    int GetVolumeOffset() override { return NolfAudio::music.score.offset; }
};
define_interface(SDLDirectMusic, ILTDirectMusicMgr);
