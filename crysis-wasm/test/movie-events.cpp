#include "movie-cursor.hpp"
#include <cassert>
#include <cstdio>
#include <initializer_list>

int main() {
    for(int hz:{30,60,90,120,144}){
        BrowserMovieCursor start,stop;
        int starts=0,stops=0;
        for(int tick=-hz;tick<=11*hz;++tick){
            const float elapsed=float(tick)/hz;
            const float t=39.0f+elapsed;
            if(start.step(t<39?-1:0,t,39))++starts;
            if(elapsed>=0 && stop.step(elapsed<8.6f?-1:0,elapsed,8.6f))++stops;
        }
        assert(starts==1 && stops==1);
        start.reset();
        assert(start.step(0,39,39));
        assert(!start.step(0,39,39));
        assert(!start.step(0,42,39));
        assert(start.step(1,45,44));
        assert(!start.step(-1,0,0));
        assert(start.step(0,39,39));
    }
    puts("PASS overlapping movie event tracks, reset and replay");
}
