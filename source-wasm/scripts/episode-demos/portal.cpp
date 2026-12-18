// Offline preparation of the original inbounds run for Portal's demo reader.
// Keep the recording's original format, tick clock, motion and portal messages.
#include "demogobbler/freddie.hpp"
#include <algorithm>
#include <iostream>
#include <string>
using namespace std;
using freddie::demo_t;
void test(dg_parse_result result) {
  if (result.error) throw runtime_error(result.error_message ? result.error_message : "parse failed");
}
int main(int argc, char **argv) try {
  if (argc != 3) throw runtime_error("usage: portal input.dem output.dem");
  demo_t source;
  test(demo_t::parse_demo(&source, argv[1]));
  auto &hdr = source.header;
  if (string(hdr.game_directory) != "portal" || hdr.net_protocol != 15 || hdr.demo_protocol != 3)
    throw runtime_error("wrong demo version");
  auto *dt = source.get_datatables();
  if (!dt) throw runtime_error("missing tables");
  // Old server builds listed NextBot. The single-player client has no
  // matching class. Retain its index and reject a demo that actually uses it.
  int legacy = -1;
  for (unsigned i = 0; i < dt->sendtable_count; i++) {
    auto &tbl = dt->sendtables[i];
    if (string(tbl.name) == "DT_NextBot") tbl.needs_decoder = false;
  }
  for (unsigned i = 0; i < dt->serverclass_count; i++)
    if (string(dt->serverclasses[i].datatable_name) == "DT_NextBot") legacy = i;
  if (legacy < 0) throw runtime_error("missing original class list");
  int kept = 0, commands = 0, configs = 0, haptics = 0, teleports = 0;
  auto &frames = source.packets;
  frames.erase(remove_if(frames.begin(), frames.end(),
                         [](auto &item) { return holds_alternative<dg_consolecmd>(item->packet); }),
               frames.end());
  for (auto &fr : frames) {
    auto *pkt = get_if<packet_parsed>(&fr->packet);
    if (!pkt) continue;
    unsigned n = 0;
    for (unsigned j = 0; j < pkt->message_count; j++) {
      auto &m = pkt->messages[j];
      if (m.mtype == net_stringcmd) {
        commands++;
        continue;
      }
      if (m.mtype == net_setconvar) {
        configs++;
        continue;
      }
      if (m.mtype == svc_user_message) {
        auto &u = m.message_svc_user_message;
        // The old haptic events occupy slots now used by the voting UI.
        // Discard only matching feedback payloads. Losing the entire
        // enclosing packet also loses the next frame's entity baseline.
        if ((u.msg_type == 30 && u.length == 32) || (u.msg_type == 33 && u.length == 32) ||
            (u.msg_type == 34 && u.length == 48)) {
          haptics++;
          continue;
        }
        if (u.msg_type == 28) {
          if (u.length != 256) throw runtime_error("unexpected EntityPortalled length");
          teleports++;
        }
        if (u.msg_type > 28) throw runtime_error("unexpected HUD field");
      }
      if (m.mtype == svc_packet_entities) {
        auto *ent = m.message_svc_packet_entities.parsed;
        if (!ent) throw runtime_error("unparsed objects");
        for (unsigned k = 0; k < ent->data.ent_updates_count; k++) {
          auto &change = ent->data.ent_updates[k];
          if ((change.update_type == 0 || change.update_type == 2) && change.datatable_id == legacy)
            throw runtime_error("needs old entity");
        }
      }
      if (n != j) pkt->messages[n] = m;
      n++;
    }
    if (n != pkt->message_count) pkt->leftover_bits = dg_bitstream_create(nullptr, 0);
    pkt->message_count = n;
    kept++;
  }
  if (!kept) throw runtime_error("no packets");
  test(source.write_demo(argv[2]));
  demo_t checked;
  test(demo_t::parse_demo(&checked, argv[2]));
  int saved = 0;
  for (const auto &fr : checked.packets) {
    if (holds_alternative<dg_consolecmd>(fr->packet)) throw runtime_error("console command remaining");
    auto *pkt = get_if<packet_parsed>(&fr->packet);
    if (!pkt) continue;
    for (unsigned i = 0; i < pkt->message_count; i++) {
      auto &m = pkt->messages[i];
      if (m.mtype == net_stringcmd || m.mtype == net_setconvar) throw runtime_error("settings remaining");
      if (m.mtype == svc_user_message && m.message_svc_user_message.msg_type == 28) saved++;
    }
  }
  if (saved != teleports) throw runtime_error("portal messages changed");
  if (checked.header.net_protocol != 15 || string(checked.header.map_name) != hdr.map_name ||
      checked.packets.size() != frames.size())
    throw runtime_error("inconsistent output");
  cout << hdr.map_name << " packets " << kept << " removed " << commands << " commands and " << configs
       << " settings, " << haptics << " haptic events, kept " << teleports << " portal messages" << endl;
  return 0;
} catch (const exception &e) {
  cerr << e.what() << endl;
  return 1;
}
