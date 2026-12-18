#pragma once
#include "Audio/AudioDevice.h"
std::unique_ptr<AudioDevice> CreateWebAudioDevice(int frequency,int voices);
