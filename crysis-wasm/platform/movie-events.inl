// A single entity node can be animated by overlapping sequences. Each
// sequence owns separate event tracks, including their playback cursors.
#include "EventTrack.h"
static void resetBrowserEvents(IAnimBlock* block) {
    if(!block)return;
    for(int i=0;i<block->GetTrackCount();++i) {
        IAnimTrack *track=nullptr;
        int param=0;
        if(block->GetTrackInfo(i,param,&track) && track && track->GetType()==ATRACK_EVENT)
            static_cast<CEventTrack*>(track)->playback.reset();
    }
}
