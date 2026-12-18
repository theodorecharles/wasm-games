/* Isolated C fixture. No engine object files, UDP endpoint or game data. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

typedef struct { int state; int bIsTestClient; } client_t;
static int bound;
int COD2_LoopbackBound(void) { return bound; }
static char frames[256];
static ssize_t publish(int fd, const void *buffer, size_t count)
{
    assert(fd == 3 && strlen(frames) + count < sizeof(frames));
    strncat(frames, buffer, count);
    return (ssize_t)count;
}
#define write publish
#include "preview-roster.h"
#undef write

int main(void)
{
    client_t slots[8] = {{0, 0}, {1, 0}, {2, 0}, {3, 0}, {4, 1}, {4, 0}, {4, 0}};
    COD2_PublishRoster(slots, 8, "mp_toujane", 0);
    bound = 1;
    COD2_PublishRoster(slots, 8, "different", 0);
    COD2_PublishRoster(slots, 9, "mp_toujane", 0);
    assert(!frames[0]);
    COD2_PublishRoster(slots, 8, "mp_toujane", 20);
    COD2_PublishRoster(slots, 8, "mp_toujane", 30);
    assert(!strcmp(frames, "mp_toujane 2 1\n"));
    slots[5].state = 1;
    slots[6].state = 0;
    COD2_PublishRoster(slots, 8, "mp_toujane", 40);
    COD2_PublishRoster(slots, 8, "mp_toujane", 1040);
    assert(!strcmp(frames, "mp_toujane 2 1\nmp_toujane 0 1\nmp_toujane 0 1\n"));
    return 0;
}
