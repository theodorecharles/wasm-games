// Lobby discovery and transport only. The game owns race logic and synchronization.
const {WebSocketServer, WebSocket} = require('ws');

function createService({port = 28269, origin = 'http://127.0.0.1:28268'} = {}) {
  const server = new WebSocketServer({host: '127.0.0.1', port, maxPayload: 131072,
    verifyClient: ({origin: from}) => from === origin || !from});
  const rooms = new Map();
  let serial = 1;
  const send = (client, obj) => {
    if (client.readyState === WebSocket.OPEN) client.send(JSON.stringify(obj));
  };
  const players = room => room.seats.filter(c => c.rider).map(c => c.rider);
  function leave(client) {
    const room = client.room;
    if (!room) return;
    client.room = null;
    const host = room.seats[0] === client;
    room.seats = room.seats.filter(other => other !== client);
    if (host) rooms.delete(room.id);
    for (const other of room.seats) {
      if (host) {
        other.room = null;
        other.rider = null;
        send(other, {event:'lost'});
      } else if (client.rider) send(other, {event:'left', id: client.rider.id});
    }
    client.rider = null;
  }
  function handle(client, msg) {
    const room = client.room;
    switch (msg.op) {
      case 'list':
        return {rooms: [...rooms.values()].filter(r => r.seats.length === 1 && r.seats[0].rider && !(r.flags & 33))
          .map(r => ({id:r.id, name:r.name, flags:r.flags, users:r.users, riders:players(r)}))};
      case 'host': {
        if (room || rooms.size >= 16) return {error:'No room available'};
        const id = serial++;
        client.room = {id, name:String(msg.name || 'Speed Bay').slice(0,31),
          users:msg.users, flags:msg.flags >>> 0, seats:[client]};
        rooms.set(id, client.room);
        return {id, local:101, riders:[]};
      }
      case 'join': {
        const target = rooms.get(msg.id);
        if (room || !target || target.seats.length !== 1 || !target.seats[0].rider || target.flags & 33)
          return {error:'Race is full or has closed'};
        target.seats.push(client);
        client.room = target;
        return {id:target.id, local:102, riders:players(target)};
      }
      case 'player': {
        if (!room || client.rider) return {error:'No empty seat'};
        const id = room.seats[0] === client ? 101 : 102;
        const name = String(msg.name || (id===101?'RIDER 1':'RIDER 2')).slice(0,15);
        client.rider = {id,name,data:msg.data};
        for (const other of room.seats) if (other !== client) send(other, {event:'joined',rider:client.rider});
        return {id, riders:players(room)};
      }
      case 'send':
        if (room && client.rider && Array.isArray(msg.data) && msg.data.length <= 16384) {
          for (const other of room.seats) if (other !== client && other.rider &&
              (msg.to === 0 || msg.to === other.rider.id))
            send(other, {event:'game', from:client.rider.id, to:msg.to, data:msg.data});
        }
        return;
      case 'leave':
        leave(client);
        return {ok:true};
      default: return {error:'Unknown race operation'};
    }
  }
  server.on('connection', client => {
    client.on('message', raw => {
      try {
        const msg = JSON.parse(raw);
        const reply = handle(client, msg);
        if (reply) send(client, {seq:msg.seq, reply});
      } catch { client.close(1003); }
    });
    client.on('close', () => leave(client));
    client.on('error', () => leave(client));
  });
  return server;
}
module.exports = {createService};
if (require.main === module) {
  const port = Number(process.argv[2] || 28269);
  const service = createService({port, origin:'http://127.0.0.1:' + (port-1)});
  service.on('listening', () => console.log('Local Play Link ready on port', port));
}
