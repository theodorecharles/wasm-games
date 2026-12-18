#pragma once
#include <cmath>

// Follow the single-player CHUD::UpdateTimers timing without depending
// on a loaded Flash movie, the visible HUD or a particular render rate.
struct BrowserRecovery {
    bool armed=false;
    float start=-1.f;

    void reset() { armed=false; start=-1.f; }

    int tick(float now,int health) {
        if(health>0) {
            armed=true;
            start=-1.f;
            return -1;
        }
        // The local actor can exist before its initial health is assigned.
        if(!armed)return -1;
        if(start<0 || now<start)start=now;
        const float elapsed=now-start;
        if(elapsed<=3.f)return -1;
        if(elapsed>=14.f)return 0;
        return static_cast<int>(std::ceil(14.f-elapsed));
    }
};
