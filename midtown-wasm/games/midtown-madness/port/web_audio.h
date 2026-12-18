// Output bridge for the Open1560 port. Handle zero denotes failure.
// PCM and positions use bytes. Gain and pan use DirectSound hundredths of dB.
#pragma once

#include <cstdint>

namespace mm1::audio {
bool open();
bool ready();
void close();
int create(const std::uint8_t* pcm, unsigned bytes, unsigned channels, unsigned bits, unsigned rate);
int duplicate(int handle);
bool fill(int handle, const std::uint8_t* pcm, unsigned bytes);
bool release(int handle);
bool play(int handle, bool loop);
bool stop(int handle);
bool seek(int handle, unsigned bytes);
bool setVolume(int handle, int hundredths);
bool setPan(int handle, int hundredths);
bool setFrequency(int handle, unsigned rate);
bool setMasterVolume(int hundredths);
bool setMasterPan(int hundredths);
bool setStereo(bool stereo);
int cursor(int handle); // -1 on failure
int status(int handle); // -1 on failure, 1 playing, 4 looping
} // namespace mm1::audio
