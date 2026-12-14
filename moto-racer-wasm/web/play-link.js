'use strict';

// One instance per game. The transport worker stays asynchronous while the
// original DirectPlay callbacks synchronously ask for rooms or players.
class PlayLink {
  constructor(url, note = () => {}, port = null) {
    this.url = url;
    this.port = port;
    this.note = note;
    this.local = this.seq = 0;
    this.rooms = [];
    this.riders = [];
    this.queue = [];
  }
  request(op, args = {}) {
    if (!this.io) {
      const shared = new SharedArrayBuffer(131072 + 16);
      this.state = new Int32Array(shared, 0, 4);
      this.bytes = new Uint8Array(shared, 16);
      this.io = this.port ||
        new (require('node:worker_threads').Worker)(require.resolve('./link-io.js'));
      this.io.postMessage({url: this.url, shared});
    }
    const seq = ++this.seq;
    const last = Atomics.load(this.state, 0);
    this.io.postMessage({op, seq, ...args});
    Atomics.wait(this.state, 0, last, 2000);
    if (Atomics.load(this.state, 0) !== seq) {
      this.io.terminate?.();
      this.io = null;
      this.note('Play Link did not answer');
      return {error:'Link timed out'};
    }
    const reply = JSON.parse(new TextDecoder().decode(this.bytes.slice(0, Atomics.load(this.state, 1))));
    if (reply.error) this.note(reply.error);
    return reply;
  }
  update() {
    if (!this.io || !this.local) return;
    while (Atomics.load(this.state, 2) > 0 && this.queue.length < 128) {
      const msg = this.request('poll');
      if (!msg.event) break;
      if (msg.event === 'joined') {
        this.riders = this.riders.filter(p => p.id !== msg.rider.id).concat(msg.rider);
        this.note('Rider joined');
      }
      if (msg.event === 'left') this.riders = this.riders.filter(p => p.id !== msg.id);
      if (msg.event === 'lost') this.note('Host left the race');
      this.queue.push(msg);
    }
  }

  // Guest buffers are little-endian DirectPlay 2 ANSI structures. Transfers
  // consist only of session fields, rider names and the game's own messages.
  invoke(op, heap, base, a, b, c, d, e) {
    const view = new DataView(heap.buffer, base);
    const get = p => view.getUint32(p, true);
    const set = (p, x) => view.setUint32(p, x, true);
    const str = p => {
      if (!p) return '';
      const bytes = heap.subarray(base+p, base+p+31);
      const end = bytes.indexOf(0);
      return String.fromCharCode(...bytes.subarray(0, end<0 ? bytes.length : end));
    };
    const put = (p, text) => {
      for (let i=0; i<text.length; i++) heap[base+p+i] = text.charCodeAt(i);
      heap[base+p+text.length] = 0;
    };
    const name = (p, text) => {
      set(p,16); set(p+4,0); set(p+8,p+16); set(p+12,p+16); put(p+16,text);
    };
    const desc = (p, room) => {
      set(p,80); set(p+4,room.flags); set(p+8,room.id);
      set(p+40,2); set(p+44,room.riders.length); set(p+48,p+80);
      put(p+80,room.name);
      for(let i=0;i<4;i++) set(p+64+4*i,room.users[i]);
    };
    const small = 0x8877001e, offline = 0x887700aa, empty = 0x887700be;
    switch (op) {
      case 'list': {
        const result = this.request('list');
        this.rooms = result.rooms || [];
        if (!result.error) this.note('Open races: ' + this.rooms.length);
        return this.rooms.length;
      }
      case 'describe': desc(a,this.rooms[b]); return 0;
      case 'open': {
        const create = b === 2;
        const room = create ? {name:str(get(a+48)) || 'Speed Bay', flags:get(a+4),
          users:[0,1,2,3].map(i => get(a+64+i*4))} : {id:get(a+8)};
        const result = this.request(create ? 'host' : 'join', room);
        if (result.error) return offline;
        this.queue = [];
        this.local = result.local;
        this.riders = result.riders;
        this.room = {...(create ? room : this.rooms.find(r=>r.id===room.id)), id:result.id};
        this.note(create?'Hosting a race':'Joined a race');
        return 0;
      }
      case 'create': {
        const result = this.request('player',{name:b ? str(get(b+8)) : '',
          data:Array.from(heap.subarray(base+c,base+c+Math.min(d,4096)))});
        if (result.error) return offline;
        set(a,result.id);
        this.riders = result.riders;
        return 0;
      }
      case 'players': {
        this.update();
        const riders = a ? this.rooms.find(r=>r.id===get(a))?.riders : this.riders;
        this.enumerating = (riders || this.riders).filter(p => !(b&8 && p.id!==this.local) && !(b&16 && p.id===this.local));
        return this.enumerating.length;
      }
      case 'rider': {
        const p = this.enumerating[b];
        name(a,p.name);
        set(a+48,p.id===this.local ? 8 : 16);
        return p.id;
      }
      case 'name': {
        const p = this.riders.find(p=>p.id===a);
        if (!p) return 0x88770096;
        const capacity = get(c), need = 17+p.name.length;
        set(c,need);
        if (!b || capacity < need) return small;
        name(b,p.name);
        return 0;
      }
      case 'desc': {
        if (!this.room) return offline;
        const capacity=get(b), need=81+this.room.name.length;
        set(b,need);
        if (!a || capacity<need) return small;
        desc(a,{...this.room,riders:this.riders});
        return 0;
      }
      case 'count': this.update(); set(a,this.queue.length); return 0;
      case 'send':
        if (!this.local || !this.io || c > 16384) return offline;
        this.io.postMessage({op:'send',to:a,data:Array.from(heap.subarray(base+b,base+b+c))});
        return 0;
      case 'receive': {
        this.update();
        if (!this.queue.length) return empty;
        const index = this.queue.findIndex(m => (!(c&4) || !a || get(a)===(m.from||0)) &&
          (!(c&2) || !b || get(b)===this.local));
        if (index < 0) return empty;
        const msg = this.queue[index];
        const size = msg.event==='game' ? msg.data.length :
          msg.event==='joined' ? 65 + msg.rider.data.length : msg.event==='left' ? 52 : 4;
        const capacity = get(e);
        set(e,size);
        if (!d || capacity<size) return small;
        if (a) set(a,msg.from||0);
        if (b) set(b,this.local);
        if (msg.event === 'game') heap.set(msg.data,base+d);
        else {
          heap.fill(0,base+d,base+d+size);
          if (msg.event==='joined') {
            const rider = msg.rider;
            set(d,3); set(d+4,1); set(d+8,rider.id); set(d+12,this.riders.length);
            if (rider.data.length) {
              set(d+16,d+65); set(d+20,rider.data.length);
              heap.set(rider.data,base+d+65);
            }
            set(d+24,16); set(d+32,d+48); set(d+36,d+48);
            put(d+48,rider.name);
          } else if (msg.event==='left') {
            set(d,5); set(d+4,1); set(d+8,msg.id);
          } else set(d,0x31);
        }
        if (!(c&8)) this.queue.splice(index,1);
        return 0;
      }
      case 'close': {
        if (this.local && this.io) this.request('leave');
        this.local = 0;
        this.room = null;
        this.riders = []; this.queue = [];
        return 0;
      }
    }
    return 0x80004001;
  }
}
if (typeof module !== 'undefined') module.exports = PlayLink;
