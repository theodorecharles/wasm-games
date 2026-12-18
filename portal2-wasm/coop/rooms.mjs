import { randomBytes } from 'node:crypto';

// Discovery and seat allocation only. Native campaign state belongs to a game server.
const opaque = () => randomBytes(24).toString('hex');
export class Rooms {
  #rooms = new Map();
  #clock;
  #lease;
  #limit;

  constructor({ clock = Date.now, leaseMs = 120_000, limit = 32 } = {}) {
    this.#clock = clock;
    this.#lease = leaseMs;
    this.#limit = limit;
  }

  #snapshot(room) {
    return { id: room.id, name: room.name, players: room.partner ? 2 : 1, capacity: 2 };
  }

  #seat() {
    return { token: opaque(), until: this.#clock() + this.#lease };
  }

  #prune() {
    const now = this.#clock();
    for (const [id, room] of this.#rooms) {
      if (room.host.until <= now) this.#rooms.delete(id);
      else if (room.partner?.until <= now) room.partner = null;
    }
  }

  list() {
    this.#prune();
    return [...this.#rooms.values()].filter(r => !r.partner).map(r => this.#snapshot(r));
  }

  // There is no await between checking an open slot and reserving it.
  act(action, { id, token } = {}) {
    this.#prune();
    const conflict = { status: 409, error: 'This session is no longer open.' };
    if (action === 'host') {
      if (this.#rooms.size >= this.#limit) return { status: 429, error: 'No free rooms right now.' };
      const id = opaque();
      const room = { id, name: 'Campaign ' + id.slice(0, 6).toUpperCase(), host: this.#seat(), partner: null };
      this.#rooms.set(id, room);
      return { status: 201, room: this.#snapshot(room), role: 'host', token: room.host.token };
    }
    const room = this.#rooms.get(id);
    if (action === 'join') {
      if (!room || room.partner) return conflict;
      room.partner = this.#seat();
      return { status: 200, room: this.#snapshot(room), role: 'partner', token: room.partner.token };
    }
    const role = room && token && (room.host.token === token ? 'host' : room.partner?.token === token ? 'partner' : null);
    if (!role) return { status: 410, error: 'Session closed or seat expired.' };
    if (action === 'leave') {
      if (role === 'host') this.#rooms.delete(id);
      else room.partner = null;
      return { status: 200, left: true };
    }
    if (action !== 'renew') return { status: 400, error: 'Unknown operation.' };
    room[role].until = this.#clock() + this.#lease;
    return { status: 200, room: this.#snapshot(room), role };
  }
}
