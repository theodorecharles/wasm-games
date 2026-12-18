// Minimal native slot fixtures for test-server-lifecycle.js. No engine,
// connection, map or game data is required.
#include <string.h>

#ifdef IDTECH2_NETQUAKE
typedef struct { int driver, disconnected; } qsocket_t;
typedef struct { int active, spawned; qsocket_t *netconnection; char name[32]; } client_t;
static struct { const char *name; } net_drivers[] = {{"Datagram"}, {"Bot"}};
static struct { int maxclients; client_t clients[16]; } svs;
static qsocket_t sockets[16];
#else
enum { cs_free, cs_zombie, cs_connected, cs_spawned };
typedef struct { int state; char name[32]; } client_t;
typedef struct { int inuse, client, svflags; } edict_t;
static struct { client_t clients[16]; } svs;
static struct cvar { int value; } limit = {16}, *maxclients = &limit;
static edict_t edicts[16];
#define CLNUM_EDICT(i) (&edicts[i])
#define SVF_MONSTER 4
#define SVF_NOCLIENT 1
#endif

#include "../server/native-roster.h"

int main(void)
{
	// Neither the connecting client nor the departing client is admitted.
#ifdef IDTECH2_NETQUAKE
	svs.maxclients = 16;
	svs.clients[0] = (client_t){1, 0, &sockets[0], "Joining"};
	svs.clients[1] = (client_t){1, 1, &sockets[1], "Leaving"};
	sockets[1].disconnected = 1;
	svs.clients[2] = (client_t){0, 1, &sockets[2], "Inactive"};
#else
	svs.clients[0].state = cs_connected;
	svs.clients[1].state = cs_zombie;
	edicts[2] = (edict_t){1, 0, SVF_MONSTER};
#endif
	ID2_ReportRoster();
	ID2_ReportRoster(); // unchanged frames should be suppressed

#ifdef IDTECH2_NETQUAKE
	sockets[15].driver = 1;
	svs.clients[15] = (client_t){1, 1, &sockets[15], "Ordinary"};
#else
	edicts[15] = (edict_t){1, 1, SVF_MONSTER};
#endif
	ID2_ReportRoster();

	for (int i = 3; i <= 5; i++)
	{
#ifdef IDTECH2_NETQUAKE
		svs.clients[i] = (client_t){1, 1, &sockets[i], ""};
#else
		svs.clients[i].state = cs_spawned;
		edicts[i] = (edict_t){1, 1, i == 5 ? SVF_NOCLIENT : 0};
#endif
		strcpy(svs.clients[i].name, i == 5 ? "BrowserBot1" : "FrikBot");
	}
	ID2_ReportRoster();
	strcpy(svs.clients[4].name, "Renamed");
	ID2_ReportRoster();

	memset(&svs.clients[3], 0, 2 * sizeof(client_t));
	ID2_ReportRoster(); // one spectator remains
	memset(&svs.clients[5], 0, sizeof(client_t));
	ID2_ReportRoster();
#ifdef IDTECH2_NETQUAKE
	svs.clients[15].active = 0;
#else
	edicts[15].inuse = 0;
#endif
	ID2_ReportRoster();
	return 0;
}
