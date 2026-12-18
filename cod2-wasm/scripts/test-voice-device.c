/* Isolated no-recorder contract. No game, data or audio devices. */
#include <assert.h>
#include <string.h>
#include "PC/win32/win_voice.c"
byte *voice_freq_ptr;
byte *voice_maxframe_ptr;
const dvar_t *winvoice_mic_mute, *winvoice_mic_reclevel;
const dvar_t *winvoice_save_voice, *winvoice_mic_scaler;
static dvar_t option;
static int registrations, reports;
const dvar_t *Dvar_RegisterBool(const char *name, int value, int flags) {
    ++registrations;
    return &option;
}
const dvar_t *Dvar_RegisterFloat(const char *name, float value, float min, float max, int flags) {
    ++registrations;
    return &option;
}
void Com_Printf(const char *message, ...) {
    assert(strstr(message, "Voice chat unavailable"));
    ++reports;
}
int Record_Init(int callInit, const void *handle) { __builtin_trap(); }
int main(void) {
    int rate=8000, frame=160;
    for(int mode=0;mode<3;mode++){
        voice_freq_ptr=(mode&1)?(byte *)&rate:NULL;
        voice_maxframe_ptr=(mode&2)?(byte *)&frame:NULL;
        assert(Voice_Init()==0);
        assert(!g_voice_initialized);
        assert(rate==8000 && frame==160);
    }
    assert(reports==3 && registrations==12);
    puts("Voice initialization reported all three absent-slot cases, preserving state");
}
