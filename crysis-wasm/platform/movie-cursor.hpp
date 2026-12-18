#pragma once

// Stored on each event track, since the same entity can participate in two
// simultaneously playing sequences. An inactive track must not rewind its peer.
class BrowserMovieCursor {
    int lastPlayed=-1;
    float lastEvaluated=0;
public:
    void reset() { lastPlayed=-1; }
    bool step(int index,float now,float keyTime) {
        const bool fire=index>=0 && (index!=lastPlayed || (keyTime==now && now!=lastEvaluated));
        lastPlayed=index;
        lastEvaluated=now;
        return fire;
    }
};
