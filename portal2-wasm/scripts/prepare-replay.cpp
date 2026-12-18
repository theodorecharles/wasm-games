// Prepare single-player Portal 2 demos without changing recorded inputs.
#include "demogobbler/freddie.hpp"
#include <algorithm>
#include <iostream>
#include <string>
using namespace std;
using freddie::demo_t;
void check(dg_parse_result res) {
  if (res.error) throw runtime_error(res.error_message ? res.error_message : "demo reader failure");
}
int main(int argc,char** argv) try {
  if (argc != 3) throw runtime_error("usage: prepare FILE.dem OUTPUT.dem");
  demo_t a;
  check(demo_t::parse_demo(&a,argv[1]));
  auto &hdr = a.header;
  if (string(hdr.game_directory) != "portal2" || hdr.net_protocol != 2001 || hdr.demo_protocol != 4 ||
      string(hdr.map_name).rfind("sp_a", 0) != 0)
    throw runtime_error("wrong game, map or protocol");
  if (!a.get_datatables()) throw runtime_error("missing tables");
  // A recording that crosses into another level can contain the next map's
  // (negative) clock after the final frame. Play each map separately.
  int last=-1, packets=0, inputs=0, end=0, removed=0;
  auto &frames = a.packets;
  frames.erase(remove_if(frames.begin(), frames.end(),[&](auto &fr) {
    if (holds_alternative<dg_consolecmd>(fr->packet) || holds_alternative<dg_customdata>(fr->packet))
      return true;
    if (holds_alternative<dg_usercmd>(fr->packet)) inputs++;
    auto *p = get_if<packet_parsed>(&fr->packet);
    if (!p) return false;
    if (p->orig.preamble.converted_type==dg_type_packet) {
      auto t = p->orig.preamble.tick;
      if (t < 0 && last>0) { end++; return true; }
      // The packet after unpausing can be one tick behind the pause.
      if (t<last-1 || end) throw runtime_error("unexpected packet order");
      last=t; packets++;
    }
    unsigned k=0;
    for (unsigned j=0;j<p->message_count;j++) {
      auto &msg=p->messages[j];
      if (msg.mtype==net_stringcmd || msg.mtype==net_setconvar) { removed++; continue; }
      if (j!=k) p->messages[k]=msg;
      k++;
    }
    if (k!=p->message_count) p->leftover_bits=dg_bitstream_create(nullptr,0);
    p->message_count=k;
    return false;
  }), frames.end());
  if (last<=0 || !inputs || !packets) throw runtime_error("no recorded motion");
  hdr.tick_count=last;
  hdr.seconds=last/60.0f;
  hdr.frame_count=packets;
  check(a.write_demo(argv[2]));
  demo_t b;
  check(demo_t::parse_demo(&b,argv[2]));
  if (b.header.tick_count!=last || string(b.header.map_name)!=hdr.map_name || b.packets.size()!=frames.size())
    throw runtime_error("inconsistent output");
  for (auto &fr : b.packets) {
    if (holds_alternative<dg_consolecmd>(fr->packet)||holds_alternative<dg_customdata>(fr->packet))
      throw runtime_error("unexpected commands or plugin data");
    auto *p=get_if<packet_parsed>(&fr->packet);
    if (!p) continue;
    for (unsigned i=0;i<p->message_count;i++)
      if (p->messages[i].mtype==net_stringcmd || p->messages[i].mtype==net_setconvar)
        throw runtime_error("unexpected command or setting");
  }
  cout<<hdr.map_name<<" "<<last<<" "<<packets<<" "<<inputs<<" "<<end<<" "<<removed<<endl;
  return 0;
} catch(const exception &e) {
  cerr<<e.what()<<endl;
  return 1;
}
