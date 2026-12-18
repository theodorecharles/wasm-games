/* Web backend for the reconstructed client's AIL sample API.
 *
 * snd_driver.c still decides which aliases play, when to pause or release a
 * channel, its pitch, volume and distance attenuation. The worker tracks
 * source time for native queries. Only the owning document can mix to output.
 */
#include "common_types.h"
#include <emscripten.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

extern int FS_ReadFile(const char *path, void **bytes);
extern void FS_FreeFile(void *bytes);

enum { VOICES = 8 + 32 + 13 + 1, MAX_BYTES = 16 * 1024 * 1024,
       MAX_STREAM_STORAGE = 64 * 1024 * 1024 };
enum { SAMPLE_DONE = 2, SAMPLE_PLAYING = 4, SAMPLE_PAUSED = 8 };
enum { RESET, PLAY, CHANGE, STOP, RAW };

typedef struct {
    AILSOUNDINFO info;
    void *storage;
    int rate, status, loop, allocated, spatial;
    double frame, since;
    float left, right, position[3];
} Voice;

static Voice voices[VOICES];
static int streamStorage;

EM_JS(void, sendAudio, (int op, int id, const void *bytes, int length, int rate,
      int channels, int bits, int frames, double speed, double offset, int loop,
      float left, float right), {
    if (!Module['onAudio']) return;
    var packet = {
        op: ['reset','play','change','stop','raw'][op], id: id, rate: rate,
        channels: channels, bits: bits, frames: frames, speed: speed, offset: offset,
        loop: !!loop, left: left, right: right
    };
    // Never detach or alias the WASM heap. Only this copy is transferable.
    if (length) packet.data = HEAPU8.slice(bytes, bytes + length);
    Module['onAudio'](packet);
});

static unsigned le16(const uint8_t *b) { return b[0] | b[1] << 8; }
static uint32_t le32(const uint8_t *b) { return le16(b) | (uint32_t)le16(b + 2) << 16; }

/* Parse RIFF chunks rather than assuming a 44-byte WAV header. Retail WAVs
 * include extra chunks, even before fmt, and odd chunk sizes have padding. */
int Cod2_WaveInfo(const void *data, int size, AILSOUNDINFO *info)
{
    const uint8_t *bytes = data, *fmt = NULL, *pcm = NULL;
    if (!data || !info || size < 12 || size > MAX_BYTES ||
        memcmp(bytes, "RIFF", 4) || memcmp(bytes + 8, "WAVE", 4)) return 0;
    uint32_t end = le32(bytes + 4);
    if (end < 4 || end > (uint32_t)size - 8) return 0;
    end += 8;
    uint32_t length = 0;
    for (uint32_t pos = 12; pos + 8 <= end;) {
        const uint8_t *chunk = bytes + pos;
        uint32_t n = le32(chunk + 4);
        pos += 8;
        if (n > end - pos) return 0;
        if (!memcmp(chunk, "fmt ", 4) && n >= 16) fmt = bytes + pos;
        if (!memcmp(chunk, "data", 4)) { pcm = bytes + pos; length = n; }
        pos += n + (n & 1);
    }
    if (!fmt || !pcm || !length || le16(fmt) != 1) return 0;
    unsigned rate = le32(fmt + 4), channels = le16(fmt + 2), bits = le16(fmt + 14);
    unsigned stride = channels * (bits / 8);
    if (rate < 8000 || rate > 96000 || (channels != 1 && channels != 2) ||
        (bits != 8 && bits != 16) || le16(fmt + 12) != stride || length % stride) return 0;
    *info = (AILSOUNDINFO){1, pcm, length, rate, bits, channels, length / stride, stride, pcm};
    return 1;
}

/* Stream duration is needed synchronously by SND_StartAliasStreamOnChannel.
 * Count actual Layer III frames (including variable bitrates), skipping ID3.
 * The browser decodes the original compressed bytes. */
static int mp3Info(const uint8_t *data, unsigned length, AILSOUNDINFO *info)
{
    static const int rates[] = {44100, 48000, 32000};
    static const int kbps[2][15] = {
        {0,8,16,24,32,40,48,56,64,80,96,112,128,144,160},
        {0,32,40,48,56,64,80,96,112,128,160,192,224,256,320}
    };
    unsigned pos = 0, frames = 0, rate = 0, channels = 0;
    if (length >= 10 && !memcmp(data, "ID3", 3)) {
        for (int i = 6; i < 10; ++i) {
            if (data[i] & 128) return 0;
            pos = pos * 128 + data[i];
        }
        pos += 10;
    }
    while (pos + 4 <= length) {
        const uint8_t *h = data + pos;
        int version = (h[1] >> 3) & 3, rateIndex = (h[2] >> 2) & 3, bitrate = h[2] >> 4;
        if (h[0] != 255 || (h[1] & 0xe6) != 0xe2 || version == 1 ||
            rateIndex == 3 || !bitrate || bitrate == 15) break;
        int full = version == 3;
        unsigned hz = rates[rateIndex] >> (full ? 0 : version == 2 ? 1 : 2);
        unsigned bytes = (full ? 144000 : 72000) * kbps[full][bitrate] / hz + ((h[2] >> 1) & 1);
        if (bytes > length - pos || (rate && rate != hz)) break;
        rate = hz;
        channels = (h[3] >> 6) == 3 ? 1 : 2;
        frames += full ? 1152 : 576;
        pos += bytes;
    }
    if (!frames) return 0;
    *info = (AILSOUNDINFO){0x55, data, length, rate, 0, channels, frames, 0, data};
    return 1;
}

static void emit(Voice *v, int op)
{
    AILSOUNDINFO *s = &v->info;
    const int copy = op == PLAY || op == RAW;
    float left = v->left, right = v->right;
    if (v->spatial) {
        /* The driver supplies listener-relative forward, right and up.
         * Distance and master/channel volumes have already been applied. */
        float x = v->position[0], y = v->position[1], z = v->position[2];
        float distance = sqrtf(x*x + y*y + z*z);
        float pan = distance > 0 ? y / distance : 0;
        left *= sqrtf(0.5f * (1 - pan));
        right *= sqrtf(0.5f * (1 + pan));
    }
    sendAudio(op, (int)(v - voices), s->data_ptr, copy ? s->data_len : 0,
              s->rate, s->channels, s->bits, s->samples, s->rate ? (double)v->rate / s->rate : 1,
              s->rate ? v->frame / s->rate : 0, v->loop, left, right);
}

static int voiceStatus(Voice *v)
{
    if (!v) return SAMPLE_DONE;
    if (v->status == SAMPLE_PLAYING) {
        double now = emscripten_get_now();
        v->frame += (now - v->since) * v->rate / 1000.0;
        v->since = now;
        if (v->frame >= v->info.samples) {
            if (v->loop && v->info.samples) v->frame = fmod(v->frame, v->info.samples);
            else { v->frame = v->info.samples; v->status = SAMPLE_DONE; }
        }
    }
    return v->status;
}

static void stop(Voice *v, int next)
{
    if (!v) return;
    voiceStatus(v);
    if (v->status == SAMPLE_PLAYING || next == SAMPLE_DONE) emit(v, STOP);
    if (next == SAMPLE_DONE) v->frame = 0;
    v->status = next;
}

static void play(Voice *v)
{
    if (!v || !v->info.samples || !v->info.data_ptr || !v->rate || voiceStatus(v) == SAMPLE_PLAYING) return;
    if (v->frame >= v->info.samples) v->frame = 0;
    v->status = SAMPLE_PLAYING;
    v->since = emscripten_get_now();
    emit(v, PLAY);
}

static void release(Voice *v)
{
    if (!v) return;
    stop(v, SAMPLE_DONE);
    if (v->storage) {
        streamStorage -= v->info.data_len;
        free(v->storage);
    }
    *v = (Voice){0};
}

static Voice *allocate(void)
{
    for (int i = 0; i < VOICES; ++i) {
        if (voices[i].allocated) continue;
        voices[i] = (Voice){.allocated = 1, .status = SAMPLE_DONE, .left = 1, .right = 1};
        return &voices[i];
    }
    return NULL;
}

void AIL_shutdown(void)
{
    for (int i = 0; i < VOICES; ++i) free(voices[i].storage);
    memset(voices, 0, sizeof(voices));
    streamStorage = 0;
    emit(voices, RESET);
}

int AIL_startup(int count) { AIL_shutdown(); return 1; }
void *AIL_open_digital_driver(int frequency, int bits, int channels, int flags) { return voices; }
int AIL_enumerate_3D_providers(void **iterator, void **provider, const char **name)
{
    if (*iterator) return 0;
    *iterator = *provider = voices;
    *name = "Web Audio stereo";
    return 1;
}
int AIL_open_3D_provider(void *provider) { return 0; }
void AIL_3D_provider_attribute(void *provider, const char *key, int *value) { *value = 32; }
const char *AIL_last_error(void) { return "Missing or unsupported browser audio data"; }
void *AIL_allocate_sample_handle(void *driver) { return allocate(); }
void *AIL_allocate_3D_sample_handle(void *provider) { return allocate(); }
void AIL_release_sample_handle(Voice *v) { release(v); }
void AIL_init_sample(Voice *v)
{
    if (!v) return;
    if (v->info.data_ptr) emit(v, STOP);
    *v = (Voice){.allocated = 1, .status = SAMPLE_DONE, .left = 1, .right = 1};
}
void AIL_set_sample_type(Voice *v, int type, int flags)
{
    v->info.channels = (type & 2) ? 2 : 1;
    v->info.bits = (type & 1) ? 16 : 8;
    v->info.block_size = v->info.channels * (v->info.bits / 8);
}
void AIL_set_sample_address(Voice *v, const void *data, int length)
{
    if (!data || !v->info.block_size || length <= 0 || length > MAX_BYTES) return;
    v->info.data_ptr = data;
    v->info.data_len = length;
    v->info.samples = length / v->info.block_size;
}
int AIL_set_3D_sample_info(Voice *v, const AILSOUNDINFO *sound)
{
    if (!v || !sound || !sound->samples || !sound->rate || sound->data_len > MAX_BYTES) return 0;
    AIL_init_sample(v);
    v->info = *sound;
    v->rate = sound->rate;
    v->spatial = 1;
    return 1;
}

void AIL_set_sample_playback_rate(Voice *v, int hz)
{
    if (!v || hz <= 0 || hz > 768000 || v->rate == hz) return;
    if (!v->info.rate) v->info.rate = hz;
    int active = voiceStatus(v) == SAMPLE_PLAYING;
    v->rate = hz;
    if (active) emit(v, CHANGE);
}
void AIL_set_sample_volume_levels(Voice *v, float left, float right)
{
    if (!v || (v->left == left && v->right == right)) return;
    v->left = left;
    v->right = right;
    if (voiceStatus(v) == SAMPLE_PLAYING) emit(v, CHANGE);
}
void AIL_sample_volume_levels(Voice *v, float *left, float *right)
{
    if (left) *left = v ? v->left : 0;
    if (right) *right = v ? v->right : 0;
}
void AIL_sample_volume_pan(Voice *v, float *volume, float *pan)
{
    float sum = v ? v->left + v->right : 0;
    if (volume) *volume = v && v->info.channels == 2 ? sum / 2 : sum;
    if (pan) *pan = sum ? v->right / sum : 0.5f;
}
void AIL_set_3D_position(Voice *v, float x, float y, float z)
{
    if (!v || (v->position[0] == x && v->position[1] == y && v->position[2] == z)) return;
    v->position[0] = x;
    v->position[1] = y;
    v->position[2] = z;
    if (voiceStatus(v) == SAMPLE_PLAYING) emit(v, CHANGE);
}
void AIL_3D_position(Voice *v, float *x, float *y, float *z)
{
    *x = v->position[0]; *y = v->position[1]; *z = v->position[2];
}
void AIL_sample_ms_position(Voice *v, long *total, long *elapsed)
{
    voiceStatus(v);
    double ms = v && v->rate ? 1000.0 / v->rate : 0;
    if (total) *total = v ? (long)ceil(v->info.samples * ms) : 0;
    if (elapsed) *elapsed = v ? (long)(v->frame * ms) : 0;
}
static void seek(Voice *v, double frame)
{
    int active = voiceStatus(v) == SAMPLE_PLAYING;
    if (active) stop(v, SAMPLE_PAUSED);
    v->frame = fmin(v->info.samples, fmax(0, frame));
    if (active) play(v);
}
void AIL_set_sample_ms_position(Voice *v, int ms) { if (v) seek(v, ms * 0.001 * v->rate); }
void AIL_set_3D_sample_offset(Voice *v, int bytes)
{
    if (v && v->info.block_size) seek(v, bytes / (int)v->info.block_size);
}
unsigned long AIL_sample_position(Voice *v)
{
    voiceStatus(v);
    return v ? (unsigned long)v->frame * v->info.block_size : 0;
}
void AIL_end_sample(Voice *v) { stop(v, SAMPLE_DONE); }
void AIL_stop_sample(Voice *v) { stop(v, SAMPLE_PAUSED); }
void AIL_resume_sample(Voice *v) { play(v); }
void AIL_set_sample_loop_count(Voice *v, int count) { if (v) v->loop = count == 0; }
unsigned long AIL_sample_status(Voice *v) { return voiceStatus(v); }
int AIL_sample_playback_rate(Voice *v) { return v ? v->rate : 0; }
void AIL_end_3D_sample(Voice *v) { stop(v, SAMPLE_DONE); }
void AIL_stop_3D_sample(Voice *v) { stop(v, SAMPLE_PAUSED); }
void AIL_resume_3D_sample(Voice *v) { play(v); }
void AIL_set_3D_sample_loop_count(Voice *v, int count) { AIL_set_sample_loop_count(v, count); }
unsigned long AIL_3D_sample_status(Voice *v) { return voiceStatus(v); }
unsigned long AIL_3D_sample_offset(Voice *v) { return AIL_sample_position(v); }
int AIL_3D_sample_length(Voice *v) { return v ? v->info.data_len : 0; }
int AIL_3D_sample_playback_rate(Voice *v) { return AIL_sample_playback_rate(v); }
void AIL_set_3D_sample_playback_rate(Voice *v, int hz) { AIL_set_sample_playback_rate(v, hz); }
float AIL_3D_sample_volume(Voice *v) { return v ? v->left : 0; }
void AIL_set_3D_sample_volume(Voice *v, float gain) { AIL_set_sample_volume_levels(v, gain, gain); }

/* Only the native virtual filesystem resolves stream paths. Read the bytes
 * before the next FS operation, then release the temporary hunk allocation. */
void *AIL_open_stream(void *driver, const char *path, int flags)
{
    if (!path || strncmp(path, "sound/", 6)) return NULL;
    int length = FS_ReadFile(path, NULL);
    if (length < 1 || length > MAX_BYTES || length > MAX_STREAM_STORAGE - streamStorage) return NULL;
    void *bytes = NULL;
    int read = FS_ReadFile(path, &bytes);
    if (!bytes) return NULL;
    Voice *v = NULL;
    AILSOUNDINFO info;
    if (read == length && (Cod2_WaveInfo(bytes, read, &info) || mp3Info(bytes, read, &info))) {
        v = allocate();
        if (v) {
            v->storage = malloc(info.data_len);
            if (!v->storage) { release(v); v = NULL; }
            else {
                memcpy(v->storage, info.data_ptr, info.data_len);
                streamStorage += info.data_len;
                v->info = info;
                v->info.data_ptr = v->info.initial_ptr = v->storage;
                v->rate = info.rate;
            }
        }
    }
    FS_FreeFile(bytes);
    return v;
}
void AIL_close_stream(Voice *v) { release(v); }
void AIL_pause_stream(Voice *v, long pause) { if (pause) stop(v, SAMPLE_PAUSED); else play(v); }
long AIL_stream_status(Voice *v) { return voiceStatus(v); }
void AIL_set_stream_loop_count(Voice *v, int count) { AIL_set_sample_loop_count(v, count); }
void AIL_set_stream_playback_rate(Voice *v, int hz) { AIL_set_sample_playback_rate(v, hz); }
int AIL_stream_playback_rate(Voice *v) { return AIL_sample_playback_rate(v); }
void AIL_set_stream_volume_levels(Voice *v, float left, float right) { AIL_set_sample_volume_levels(v, left, right); }
void AIL_stream_volume_levels(Voice *v, float *left, float *right) { AIL_sample_volume_levels(v, left, right); }
void AIL_stream_volume_pan(Voice *v, float *vol, float *pan) { AIL_sample_volume_pan(v, vol, pan); }
void AIL_set_stream_ms_position(Voice *v, int ms) { AIL_set_sample_ms_position(v, ms); }
void AIL_stream_ms_position(Voice *v, long *total, long *elapsed) { AIL_sample_ms_position(v, total, elapsed); }
void AIL_stream_info(Voice *v, int *format, int *rate, int *length, int *memory)
{
    if (format) *format = (v->info.channels == 2 ? 2 : 0) | (v->info.bits == 8 ? 0 : 1);
    if (rate) *rate = v->rate;
    if (length) *length = v->info.data_len;
    if (memory) *memory = v->info.data_len;
}

/* Cinematic PCM already arrives in blocks from the driver's native ring. */
int AIL_minimum_sample_buffer_size(void *driver, int hz, int format) { return 8192; }
int AIL_sample_buffer_ready(Voice *v) { return 0; }
void AIL_load_sample_buffer(Voice *v, int slot, void *bytes, int length)
{
    if (!v || !v->rate || !bytes || length <= 0 || length > MAX_BYTES) return;
    AIL_set_sample_address(v, bytes, length);
    v->since = emscripten_get_now();
    v->status = SAMPLE_PLAYING;
    v->frame = 0;
    emit(v, RAW);
}

/* The engine already computes stream pan and attenuation. No legacy device
 * selectors, ADPCM conversion, CPU profiling or environmental reverb. */
int AIL_is_3D_stream(Voice *v) { return 0; }
void AIL_set_3D_stream_position(Voice *v, float x, float y, float z) {}
void AIL_set_3D_sample_distances(Voice *v, float near, float far) {}
void AIL_set_3D_sample_effects_level(Voice *v, float level) {}
void AIL_set_3D_distance_factor(void *provider, float factor) {}
void AIL_set_3D_rolloff_factor(void *provider, float factor) {}
void AIL_set_3D_room_type(void *provider, int type) {}
void AIL_close_3D_provider(void *provider) {}
void AIL_set_sample_adpcm_block_size(Voice *v, int size) {}
void AIL_set_sample_reverb_levels(Voice *v, float dry, float wet) {}
void AIL_set_stream_reverb_levels(Voice *v, float dry, float wet) {}
void AIL_set_digital_master_room_type(void *driver, int type) {}
void AIL_set_digital_master_reverb_levels(void *driver, float dry, float wet) {}
void AIL_set_file_callbacks(void *open, void *close, void *seekFn, void *read) {}
char *AIL_set_redist_directory(char *folder) { return folder; }
int AIL_set_preference(int index, int value) { return 0; }
int AIL_digital_CPU_percent(void *driver) { return 0; }
