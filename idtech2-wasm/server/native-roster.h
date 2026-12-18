// Shared by the two Linux dedicated server builds. Each snapshot is exactly
// 16 slots of 32 bytes. Only the supervisor creates the private pipe on fd 3.
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define ID2_SLOTS 16
typedef unsigned char id2_roster_t[ID2_SLOTS][32];

static void ID2_ReportRoster(void)
{
	static id2_roster_t previous;
	static int sent, enabled = -1;
	id2_roster_t slots = {{0}};
	size_t offset = 0;

	if (enabled < 0)
	{
		const char *fd = getenv("IDTECH2_ROSTER_FD");
		enabled = fd && !strcmp(fd, "3");
	}
	if (!enabled)
		return;

	for (int i = 0; i < ID2_SLOTS; i++)
	{
#ifdef IDTECH2_NETQUAKE
		if (i >= svs.maxclients)
			break;
		const client_t *cl = &svs.clients[i];
		const qsocket_t *socket = cl->netconnection;
		if (!cl->active || !cl->spawned || !socket || socket->disconnected)
			continue;
		if (!strcmp(net_drivers[socket->driver].name, "Bot"))
		{
			slots[i][0] = 'B';
			continue;
		}
#else
		if (i >= maxclients->value)
			break;
		const client_t *cl = &svs.clients[i];
		if (cl->state != cs_spawned)
		{
			// 3ZB2 occupies player edicts without network clients.
			const edict_t *ent = CLNUM_EDICT(i);
			if (ent->inuse && ent->client && (ent->svflags & SVF_MONSTER))
				slots[i][0] = 'B';
			continue;
		}
#endif
		// Spectators are admitted too. Names are labels, never identities.
		slots[i][0] = 'H';
		for (size_t j = 0; j < sizeof(cl->name) && j < sizeof(slots[i])-1 && cl->name[j]; j++)
			slots[i][j+1] = (unsigned char)cl->name[j];
	}

	if (sent && !memcmp(previous, slots, sizeof(slots)))
		return;
	while (offset < sizeof(slots))
	{
		ssize_t n = write(3, (const unsigned char *)slots + offset, sizeof(slots) - offset);
		if (n < 0 && errno == EINTR)
			continue;
		if (n <= 0)
		{
			enabled = 0;
			return;
		}
		offset += (size_t)n;
	}
	memcpy(previous, slots, sizeof(slots));
	sent = 1;
}
