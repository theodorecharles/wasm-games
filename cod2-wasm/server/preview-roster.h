/* Dedicated preview only. Descriptor 3 belongs to the parent, separate from
 * console output, player names and network traffic. */
#include <stdio.h>
#include <string.h>
#include <unistd.h>

extern int COD2_LoopbackBound(void);

static void COD2_PublishRoster(const client_t *clients, int capacity, const char *map, int now)
{
    static int lastHumans = -1, lastBots = -1, lastTick;
    char frame[64];
    int humans = 0, bots = 0, i, bytes;
    if (!COD2_LoopbackBound() || !clients || capacity < 1 || capacity > 8 || !map ||
        strcmp(map, "mp_toujane") != 0)
        return;
    for (i = 0; i < capacity; ++i) {
        /* sv_client_mp.c sets CS_ACTIVE (4) after admission, including
         * spectators. Ignore connecting, primed and disconnecting slots. */
        if (clients[i].state != 4)
            continue;
        if (clients[i].bIsTestClient)
            ++bots;
        else
            ++humans;
    }
    if (humans == lastHumans && bots == lastBots && now >= lastTick && now - lastTick < 1000)
        return;
    bytes = snprintf(frame, sizeof(frame), "mp_toujane %d %d\n", humans, bots);
    if (bytes > 0 && bytes < (int)sizeof(frame) && write(3, frame, (size_t)bytes) == bytes) {
        lastHumans = humans;
        lastBots = bots;
        lastTick = now;
    }
}
