/* Exercise the same client objects used for the browser link, with a private
 * MEMFS and no graphics context or user data. Fail with the C line number. */
#include "common_types.h"
#include <emscripten/emscripten.h>
#include <stdio.h>
#include <string.h>

extern unzFile unzOpen(const char *path);
extern int unzGoToFirstFile(unzFile file);
extern int unzOpenCurrentFile(unzFile file);
extern int unzReadCurrentFile(unzFile file, void *buffer, unsigned length);
extern int unzCloseCurrentFile(unzFile file);
extern int unzClose(unzFile file);
extern void Dvar_Init(void);
extern const dvar_t *Dvar_RegisterBool(const char *, unsigned char, unsigned short);
extern void Dvar_SetBool(const dvar_t *, unsigned char);
extern Bool Dvar_GetBool(const char *);
extern void MacPreferences_PutString(const char *, const char *);
extern unsigned char MacPreferences_GetString(const char *, char *, int, const char *);
extern struct snd_local_t g_snd;
extern void SND_SetChannelInfo(int, int, const snd_alias_t *, const snd_alias_t *,
    float, const vec_t *, float, float, int, int, int, int, int, int, snd_alias_system_t);
extern void SND_GetCurrent3DPosition(int, const vec_t *, vec_t *);

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "Failed %s\n", #expr); return __LINE__; } } while (0)

EMSCRIPTEN_KEEPALIVE int cod2_test_client(void)
{
    static const char message[] = "synthetic compressed archive member";
    char buffer[128] = {0};
    unzFile zip = unzOpen("/test.iwd");
    CHECK(zip != NULL);
    CHECK(unzGoToFirstFile(zip) == 0);
    CHECK(unzOpenCurrentFile(zip) == 0);
    CHECK(unzReadCurrentFile(zip, buffer, 3) == 3);
    CHECK(unzReadCurrentFile(zip, buffer + 3, sizeof(buffer) - 3) == sizeof(message) - 4);
    CHECK(strcmp(buffer, message) == 0);
    CHECK(unzCloseCurrentFile(zip) == 0);
    CHECK(unzClose(zip) == 0);

    MacPreferences_PutString("probe", "before");
    MacPreferences_PutString("probe", "after");
    CHECK(MacPreferences_GetString("probe", buffer, sizeof(buffer), NULL));
    CHECK(strcmp(buffer, "after") == 0);
    CHECK(!MacPreferences_GetString("missing", buffer, 4, "long fallback"));
    CHECK(strcmp(buffer, "lon") == 0);

    static snd_alias_t alias;
    alias.flags = 3 << 7;
    g_snd.time = 100;
    g_snd.looptime = 4;
    g_snd.paused = 1;
    g_snd.pauseSettings[3] = 1;
    const vec3_t position = {1, 2, 3};
    vec3_t actual;
    SND_SetChannelInfo(1, 1022, &alias, NULL, 0, position, .25f, 1, 2, 44100,
                       500, 100, 0, 1, 0);
    const snd_channel_info_t *channel = &g_snd.chaninfo[1];
    CHECK(channel->entchannel == 3 && channel->paused && channel->master);
    CHECK(channel->basevolume == .25f && channel->baserate == 44100);
    CHECK(channel->endtime == 500 && channel->looptime == 4);
    CHECK(channel->pAlias1 == &alias);
    SND_GetCurrent3DPosition(channel->entnum, channel->offset, actual);
    CHECK(memcmp(actual, position, sizeof(position)) == 0);

    Dvar_Init();
    const dvar_t *option = Dvar_RegisterBool("browser_probe", 0, 0);
    CHECK(option != NULL && !Dvar_GetBool("browser_probe"));
    Dvar_SetBool(option, 1);
    CHECK(Dvar_GetBool("browser_probe"));
    return 0;
}

extern void Sys_InitMainThread(void);
extern int setjmp(jmp_buf env);
extern void *Sys_GetValue(int index);
extern language_t Win_InitLocalization(void);
extern void Swap_Init(void);
extern void Cbuf_Init(void);
extern void Cmd_Init(void);
extern void CL_InitKeyCommands(void);
extern void FS_InitFilesystem(void);
extern int FS_ReadFile(const char *qpath, void **buffer);
extern void FS_FreeFile(void *buffer);
extern unsigned long crc32(unsigned long crc, const unsigned char *buffer, unsigned int length);

EMSCRIPTEN_KEEPALIVE int cod2_test_owner_files(void)
{
    /* Match the engine initialization order up to its filesystem boundary.
     * No network, render device or game session is started. */
    Sys_InitMainThread();
    Win_InitLocalization();
    Dvar_Init();
    jmp_buf *abortframe = (jmp_buf *)Sys_GetValue(2);
    CHECK(abortframe != NULL);
    if (setjmp(*abortframe))
        return __LINE__;
    Swap_Init();
    Cbuf_Init();
    Cmd_Init();
    CL_InitKeyCommands();
    FS_InitFilesystem();

    void *buffer = NULL;
    int length = FS_ReadFile("default_mp.cfg", &buffer);
    CHECK(length > 0 && buffer != NULL);
    CHECK(((char *)buffer)[length] == 0 && ((char *)buffer)[0] != 0);
    /* Independent ZIP metadata from the pinned iw_00.iwd. */
    CHECK(length == 2607 && crc32(0, buffer, (unsigned)length) == 0x890192bdUL);
    FS_FreeFile(buffer);
    printf("CoD2 archive configuration read succeeded (%d bytes)\n", length);
    return 0;
}
