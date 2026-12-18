/* Standalone 16x16 synthetic RoQ test. No game initialization or data files. */
#include <assert.h>
#include <stdarg.h>
#include "PC/win32/cinematics.c"

static byte movie[] = {
    0x84,0x10,255,255,255,255,30,0,
    1,0x10,8,0,0,0,0,0, 16,0,16,0,8,0,4,0,
    0x20,0x10,4,0,0,0,0,0, 1,2,3,4,
    2,0x10,10,0,0,0,1,1, 96,96,96,96,128,128,0,0,0,0,
    0x11,0x10,6,0,0,0,0,0, 0,0xaa,0,0,0,0,
    0x11,0x10,2,0,0,0,0,0, 0,0
};
static int cursor, clockMs, reads, closes, testChannels, samples, ends, starts;
static clientConnection_t connection, *active = &connection;
static dvar_t testNext, *nextSlot = &testNext;
static refexport_t renderer;
static int sound = 1;
void *imp_re = &renderer, *imp_clc = &active, *imp_g_snd = &sound;
void *imp_nextmap = &nextSlot, *imp_cl_inGameVideo = &nextSlot, *imp_cls = &cls;
clientStatic_t cls;
struct cinematics_t cin;
cin_cache cinTable[16];
long ROQ_YY_tab[256], ROQ_UB_tab[256], ROQ_UG_tab[256], ROQ_VR_tab[256], ROQ_VG_tab[256];
unsigned short vq2[16384], vq4[65536], vq8[262144];

int FS_FOpenFileRead(const char *name, fileHandle_t *handle, int unique) {
    *handle = 5;
    cursor = 0;
    return sizeof(movie);
}
void FS_FCloseFile(fileHandle_t f) { assert(f == 5); ++closes; }
int FS_Read(void *buf, int bytes, fileHandle_t f) {
    assert(f == 5 && bytes >= 0 && cursor + bytes <= sizeof(movie));
    memcpy(buf, movie + cursor, bytes);
    cursor += bytes;
    ++reads;
    return bytes;
}
int Sys_StreamedRead(void *buf, int size, int count, fileHandle_t f) {
    return FS_Read(buf, size * count, f);
}
void Sys_BeginStreamedFile(fileHandle_t f, int size) { assert(f == 5); ++starts; }
void Sys_EndStreamedFile(fileHandle_t f) { assert(f == 5); ++ends; }
int CL_ScaledMilliseconds(void) { return clockMs; }
void SND_RawSamples(int n, int rate, int width, int ch, const byte *buf) {
    assert(n == 4 && rate == 22050 && width == 2 && ch == 1);
    const short *pcm = (const short *)buf;
    assert(pcm[0] == 1 && pcm[1] == 5 && pcm[2] == 14 && pcm[3] == 30);
    samples += n;
    testChannels = ch;
}
void SND_EndRawSamples(void) { testChannels = 0; }
void SND_StopSounds(int mode) {}
void SND_FadeAllSounds(float f, int t) {}
void Con_Close(void) {}
void Com_Memcpy(void *dst, const void *src, int n) { memcpy(dst, src, n); }
void Com_Memset(void *dst, int c, int n) { memset(dst, c, n); }
void Com_DPrintf(const char *fmt, ...) {}
int Com_sprintf(char *dst, int n, const char *fmt, ...) {
    va_list args;
    va_start(args, fmt);
    int ret = vsnprintf(dst, n, fmt, args);
    va_end(args);
    return ret;
}
int I_stricmp(const char *x, const char *y) { return strcmp(x,y); }
qboolean UI_SetActiveMenu(int menu) { assert(!menu); return 1; }
char *Cmd_Argv(int idx) { return idx == 1 ? "test" : ""; }
char *va(const char *fmt, ...) { __builtin_trap(); }
void Cbuf_ExecuteText(int when, const char *text) { __builtin_trap(); }
void Dvar_SetString(void *opt, const char *value) { __builtin_trap(); }
void CL_StopLogo(void) { __builtin_trap(); }
void Com_Error(int level, const char *fmt, ...) { __builtin_trap(); }

static int draws;
void CL_LookupColor(int code, float *rgba) {
    assert(code == 0x30);
    memset(rgba, 0, sizeof(float) * 4);
}
static void clearVideo(int mask, const vec_t *color, float depth, int stencil) {
    assert(mask == 1 && color && !depth && !stencil);
}
static void drawVideo(int x, int y, int w, int h, int cols, int rows,
                      byte *buf, int client, int dirty) {
    assert(!x && !y && w == 640 && h == 480 && cols == 16 && rows == 16);
    assert(client == CL_handle && buf == cinTable[client].buf);
    assert(dirty == (draws != 1));
    ++draws;
}

int main(void) {
    cls.vidConfig.width = 640;
    cls.vidConfig.height = 480;
    cls.vidConfig.aspectRatioWindow = 640.f / 480.f;
    renderer.ClearScreen = (void (*)())clearVideo;
    renderer.DrawStretchRaw = (void (*)())drawVideo;
    testNext.current.string = "";
    ROQ_PlayCinematic_f();
    assert(CL_handle == 0 && connection.state == CA_CINEMATIC && active == &connection);
    assert(cinTable[0].numQuads == 1 && cinTable[0].buf && samples == 4 && testChannels == 1);
    for (int i = 0; i < 16 * 16; ++i) {
        const byte *pixel = cinTable[0].buf + 4*i;
        assert(pixel[0] == 97 && pixel[1] == 96 && pixel[2] == 97 && pixel[3] == 255);
    }
    ROQ_DrawCinematic();
    int before = reads;
    clockMs = 5000;
    ROQ_RunCinematic();
    assert(reads == before);
    clockMs += 32;
    ROQ_RunCinematic();
    ROQ_DrawCinematic();
    assert(reads == before);
    clockMs += 2;
    ROQ_RunCinematic();
    assert(cinTable[0].numQuads == 2 && cursor == sizeof(movie));
    ROQ_DrawCinematic();
    assert(draws == 3);
    clockMs += 33;
    ROQ_RunCinematic();
    assert(connection.state == CA_DISCONNECTED && CL_handle == -1 && !testChannels);
    ROQ_RunCinematic();
    assert(closes == 1 && ends == 1);
    CL_handle = ROQ_PlayCinematic("test", 0, 0, 640, 480, 1);
    assert(CL_handle == 0 && !cinTable[0].buf);
    ROQ_StopCinematic();
    assert(connection.state == CA_DISCONNECTED && CL_handle == -1 && closes == 2);
    movie[12] = 1;
    ROQ_PlayCinematic_f();
    assert(connection.state == CA_DISCONNECTED && CL_handle == -1 && closes == 3);
    assert(ends == starts);
    puts("RoQ passed RGBA, raw render callbacks, mono PCM, clock, EOF, early stop and short stream checks");
}
