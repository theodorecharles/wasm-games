/* Isolated Emscripten fixture. Include the actual patched sound driver and
 * link web_audio.c, without the engine entry point, game or browser.
 * Use the downstream target's include paths and feature flags, plus
 * -O2 --no-entry -sMODULARIZE=1 -sENVIRONMENT=node -o fixture.js
 * then run node scripts/test-audio.js /absolute/path/to/fixture.js. */
#include <stdlib.h>
#include <string.h>
#include "PC/win32/snd_driver.c"
#include <emscripten.h>

#define CHECK(expression) do { if (!(expression)) return __LINE__; } while (0)

snd_local_t g_snd;
static dvar_t hz = {.current.integer = 44}, bits = {.current.integer = 16};
static dvar_t enabled = {.current.enabled = 1}, disabled;
static dvar_t provider = {.current.string = "Web Audio stereo"};
static dvar_t *ratePtr = &hz, *bitsPtr = &bits, *stereoPtr = &enabled, *reverbPtr = &disabled;
void *imp_snd_khz = &ratePtr, *imp_snd_bits = &bitsPtr;
void *imp_snd_stereo = &stereoPtr, *imp_snd_enableReverb = &reverbPtr;
const dvar_t *mss_q3fs, *mss_3d_provider;
const dvar_t *Dvar_RegisterBool(const char *k, int v, int f) { return &enabled; }
const dvar_t *Dvar_RegisterString(const char *k, const char *v, int f) { return &provider; }
void Dvar_SetString(const dvar_t *d, const char *v) {}
int Dvar_GetInt(const char *name) { return 0; }
int stricmp(const char *a, const char *b) { return strcmp(a, b); }
void Com_Printf(const char *fmt, ...) {}
void Com_DPrintf(const char *fmt, ...) {}
void Com_Error(int code, const char *fmt, ...) { abort(); }
void Com_Memcpy(void *to, const void *from, int bytes) { memcpy(to, from, bytes); }
void *Hunk_AllocNoZeroInternal(int bytes) { return malloc(bytes); }

static unsigned char wav[54 + 32000] = {
    'R','I','F','F',0x2e,0x7d,0,0,'W','A','V','E',
    'J','U','N','K',1,0,0,0,1,0,
    'f','m','t',' ',16,0,0,0,1,0,2,0,0x40,0x1f,0,0,
    0,0x7d,0,0,4,0,16,0,'d','a','t','a',0,0x7d,0,0,
    0,0x40,0,0xc0
};
/* Two MPEG1 Layer III frame headers suffice for the duration path.
 * The JavaScript fixture supplies a mock decoder. */
static unsigned char mp3[10 + 2*417] = {
    'I','D','3',3,0,0,0,0,0,0,0xff,0xfb,0x90,0x00,
    [427]=0xff,0xfb,0x90,0x00
};
int FS_ReadFile(const char *name, void **data)
{
    int compressed = !strcmp(name, "sound/fixture.mp3");
    if (!compressed && strcmp(name, "sound/fixture.wav")) return -1;
    if (data) *data = compressed ? mp3 : wav;
    return compressed ? sizeof(mp3) : sizeof(wav);
}
void FS_FreeFile(void *p) {}
int FS_FOpenFileReadStream(const char *name, unsigned long *out, int unique) { return -1; }
void FS_FCloseFile(fileHandle_t h) {}
int FS_Seek(int f, long n, int origin) { return -1; }
int FS_FTell(int f) { return -1; }
int FS_Read(void *buf, int n, int f) { return -1; }
const char *FS_ShortOSFilePath(const char *name) { return name; }
void *Com_GetSoundFileMem(const void *alias) { return ((const snd_alias_t *)alias)->soundFile->fileMem; }
const char *Com_GetSoundFileName(const void *alias) { return ((const snd_alias_t *)alias)->soundFile->soundName; }
int SND_FindFree2DChannel(int client, int type) { return 52; }
int SND_FindFree3DChannel(int client, int type) { return 31; }
Bool SND_IsAliasChannel3D(int channel) { return 0; }
float SND_Attenuate(void *curve, float d, float a, float b) { return 0.5f; }
float SND_GetLerpedSlavePercentage(float gain) { return gain; }
int SND_GetListenerIndexNearestToOrigin(const float *origin) { return 0; }
float Vec3Distance(const float *a, const float *b) { return 1; }
float Vec3Normalize(float *v) { return 1; }
void SND_SetChannelInfo(int index, int ent, const void *a, const void *b, float lerp,
                        const float *org, float gain, float pitch, int channels, int rate,
                        int total, int start, int delay, int master, int system)
{
    g_snd.chaninfo[index].pAlias0 = a;
    g_snd.chaninfo[index].pAlias1 = b;
}

EMSCRIPTEN_KEEPALIVE int cod2_audio_fixture(void)
{
    CHECK(SND_InitDriver());
    CHECK(g_snd.Initialized2d && g_snd.Initialized3d && g_snd.max_2D_channels == 8);
    CHECK(g_snd.max_stream_channels == 13 && g_snd.max_3D_channels == 32);
    g_snd.volume = 1;
    g_snd.effect = &g_snd.envEffects[0];
    g_snd.channelvol = &g_snd.channelVolGroups[0];
    g_snd.channelvol->channelvol[0].volume = 1;
    g_snd.listeners[0].orient.axis[1][1] = 1;

    AILSOUNDINFO info;
    CHECK(!Cod2_WaveInfo(wav, sizeof(wav)-1, &info));
    wav[50] = 1;
    CHECK(!Cod2_WaveInfo(wav, sizeof(wav), &info));
    wav[50] = 0;
    SoundFile file = {.soundName = "fixture.wav", .isStreamFound = 1};
    snd_alias_t alias = {.soundFile = &file};
    SND_LoadSoundFile(&file);
    CHECK(file.fileMem && file.fileMem->info.samples == 8000);
    CHECK(file.fileMem->info.data_ptr != wav + 54);
    int channel = -1;
    CHECK(SND_StartAlias2DSample(&alias, &alias, 0, 0, 1, 2, 0, .25f, 0, 0, &channel, 0) == 500);
    CHECK(channel == 52 && !SND_Is2DChannelFree(channel));
    SND_Set2DChannelPlaybackRate(channel, 8000);
    SND_Pause2DChannel(channel);
    SND_Unpause2DChannel(channel, 1);
    SND_Stop2DChannel(channel);
    CHECK(SND_Is2DChannelFree(channel));

    float pos[3] = {0, -1, 0};
    alias.flags = 1;
    CHECK(SND_StartAlias3DSample(&alias, &alias, 0, 0, pos, 1, 1, 0, 0, 0, 0, &channel, 0) == 0);
    CHECK(channel == 31 && !SND_Is3DChannelFree(channel));
    pos[1] = 1;
    SND_Set3DPosition(channel, pos);
    SND_Stop3DChannel(channel);
    CHECK(SND_Is3DChannelFree(channel));
    free(file.fileMem);

    file.soundName = "fixture.mp3";
    alias.flags = 0;
    CHECK(SND_StartAliasStreamOnChannel(&alias, &alias, 0, 0, pos, 1, 1, 0, 0, 0, 0, 44, 0) == 53);
    CHECK(SND_GetStreamChannelPlaybackRate(44) == 44100);
    SND_StopStreamChannel(44);
    CHECK(SND_IsStreamChannelFree(44));
    SND_ShutdownDriver();
    return 0;
}
