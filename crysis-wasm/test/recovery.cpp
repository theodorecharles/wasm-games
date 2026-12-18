#include "recovery.hpp"
#include <cassert>
#include <cstdio>
#include <initializer_list>

int main() {
    for(int dead:{0,-15}) {
        BrowserRecovery clock;
        assert(clock.tick(0,0)==-1);
        assert(clock.tick(20,0)==-1);
        assert(clock.tick(31,200)==-1);
        assert(clock.tick(32,dead)==-1);
        assert(clock.tick(35,dead)==-1);
        assert(clock.tick(35.1f,dead)==11);
        assert(clock.tick(35.1f,dead)==11);
        for(int i=4;i<=14;++i)assert(clock.tick(32+i,dead)==14-i);
        assert(clock.tick(47,dead)==0);
        assert(clock.tick(48,200)==-1);
        assert(clock.tick(49,dead)==-1);
        assert(clock.tick(54,dead)==9);
        assert(clock.tick(2,dead)==-1);
        assert(clock.tick(6,dead)==10);
        clock.reset();
        assert(clock.tick(32,dead)==-1);
        assert(clock.tick(60,dead)==-1);
    }
    puts("PASS game-time recovery, signed health, pause, clock reset and reload");
}
