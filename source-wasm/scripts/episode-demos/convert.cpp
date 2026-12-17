// Offline importer for Episode One Done Quick and Lost Coast's E3 recording.
// No archived files, native SDK, parser library or generated demos are bundled.
#include "demogobbler/bitwriter.h"
#include "demogobbler/freddie.hpp"
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>
using namespace std;
using freddie::demo_t;
using freddie::mallocator;
static void require(bool val, string why) {
  if (!val) throw runtime_error(why);
}
static void test(dg_parse_result result) {
  if (result.error) throw runtime_error(result.error_message ? result.error_message : "parse failed");
}
struct Writer {
  dg_bitwriter out{};
  Writer(int size = 1024) { dg_bitwriter_init(&out, size); }
  void finish(dg_bitstream &dest, mallocator &mem, bool align = false) {
    if (align && out.bitoffset % 8) dg_bitwriter_write_uint(&out, 0, 8 - out.bitoffset % 8);
    require(!out.error && out.bitoffset <= out.bitsize, "bitwriter");
    dest = dg_bitstream_create(out.ptr, out.bitoffset);
    mem.attach(out.ptr);
  }
};
struct Import {
  bool coast = false;
  demo_t source;
  estate tables{};
  dg_demver_data old{};
  dg_alloc_state arena{};
  int clbits = 0;
  map<int, bool> obsolete;
  int base = 0, frames = 0, effects = 0;
  map<unsigned, string> baselineNames;
  estate adjusted{};
  struct Slot {
    int out = -1;
    std::vector<int> expanded;
  };
  map<unsigned, std::vector<Slot>> layout;
  map<unsigned, unsigned> batterySlot;
  std::vector<dg_sendtable> modern;
  std::vector<std::vector<dg_sendprop>> lists;
  // In the E3 map the outer and inner monastery were areas 3 and 4.
  // The shipped map uses 2 and 3, and adds a small fisherman's hut (4).
  // Keep the original area transitions. The bounding boxes have different
  // portal indices and splits now, so admit all six faces of each visible
  // volume and let the current BSP perform its own screen-space culling.
  void coastVisibility(unsigned id, dg_ent_update &u) {
    auto &c = tables.class_datas[id];
    if (strcmp(c.dt_name, "DT_HL2_Player")) return;
    for (size_t j = 0; j < u.prop_value_array_size; ++j) {
      auto &v = u.prop_value_array[j];
      auto &p = c.props[v.prop_index];
      if (!p.owner_class) continue;
      string owner = p.owner_class->name;
      if (owner != "m_chAreaBits" && owner != "m_chAreaPortalBits") continue;
      require(v.value.proptype == sendproptype_int && v.value.prop_numbits == 8,
              "unexpected visibility byte");
      auto &bits = v.value.unsigned_val;
      string key = p.name;
      if (owner == "m_chAreaBits" && key == "000") {
        require(bits == 2 || bits == 10 || bits == 24 || bits == 26, "unknown E3 area mask");
        bits = ((bits & 24u) >> 1) | ((bits & 2u) ? 18u : 0u);
      } else if (owner == "m_chAreaPortalBits") {
        if (key == "000") bits = 0xfe; // 1..7
        else if (key == "001") bits = 0xff; // 8..15
        else if (key == "002") bits = 0x0f; // 16..19
        else require(!bits, "unexpected E3 portal");
      } else require(!bits, "unexpected E3 area");
    }
  }
  // The release BSP reordered brush models. Keep table offsets and entity
  // references stable, matching the E3 movers and breakables by type and
  // recorded transforms. Two removed scaffold planks use the corresponding
  // release planks. Unused slots must still have unique model names.
  std::vector<string> coastBrushNames;
  void coastBrushes(dg_sentry &st) {
    require(coastBrushNames.empty() && st.values_length > 117, "unexpected model precache");
    map<unsigned, unsigned> number = {{51,109}, {52,110}, {77,72}, {81,126}, {92,125},
                                       {93,86}, {94,87}, {96,89}, {105,98}, {110,103}, {115,108}};
    for (unsigned k = 46; k <= 50; ++k) number[k] = k - 3;
    for (unsigned k = 53; k <= 69; ++k) number[k] = k - 5;
    for (unsigned k = 71; k <= 74; ++k) number[k] = k - 5;
    for (unsigned k = 83; k <= 90; ++k) number[k] = k - 6;
    std::vector<bool> taken(129);
    for (auto pair : number) {
      require(!taken.at(pair.second), "duplicate BSP model");
      taken[pair.second] = true;
    }
    for (unsigned i = 1; i <= 115; ++i)
      if (!number.count(i) && !taken[i]) { number[i] = i; taken[i] = true; }
    unsigned next = 1;
    coastBrushNames.resize(116);
    for (unsigned i = 1; i <= 115; ++i) {
      if (!number.count(i)) {
        while (taken.at(next)) ++next;
        number[i] = next++;
      }
      auto &v = st.values[i + 1];
      require(v.entry_index == i + 1 && v.has_name, "missing BSP model");
      auto &name = coastBrushNames[i];
      name = "*" + to_string(number.at(i));
      v.stored_string = name.data();
      v.reuse_previous_value = false;
    }
  }
  void reshape(unsigned id, dg_ent_update &u, bool initial) {
    if (coast) coastVisibility(id, u);
    auto line = layout.find(id);
    if (line == layout.end()) return;
    auto &slots = line->second;
    std::vector<prop_value> result;
    result.reserve(u.prop_value_array_size);
    for (size_t j = 0; j < u.prop_value_array_size; j++) {
      auto p = u.prop_value_array[j];
      auto &slot = slots.at(p.prop_index);
      if (!slot.expanded.empty()) {
        auto &values = *p.value.arr_val;
        require(values.array_size <= slot.expanded.size(), "attachment count");
        for (size_t k = 0; k < values.array_size; k++) {
          prop_value dest{};
          dest.prop_index = slot.expanded[k];
          dest.value = values.values[k];
          const auto &target = adjusted.class_datas[id].props[dest.prop_index];
          require(target.proptype == sendproptype_int && dest.value.proptype == sendproptype_int,
                  "attachment type");
          dest.value.prop_numbits = target.prop_numbits;
          result.push_back(dest);
        }
      } else if (slot.out >= 0) {
        p.prop_index = slot.out;
        result.push_back(p);
      }
    }
    if (initial && batterySlot.count(id)) {
      // In the original game the flashlight shared suit power. A separate
      // battery defaulting to zero makes the lamp dark even when switched on.
      // The current game uses -1 to select the recorded suit power.
      prop_value level{};
      level.prop_index = batterySlot.at(id);
      level.value.proptype = sendproptype_float;
      level.value.type = dg_float_noscale;
      level.value.prop_numbits = 32;
      level.value.float_val = -1.0f;
      result.push_back(level);
    }
    sort(result.begin(), result.end(),
         [](const prop_value &a, const prop_value &b) { return a.prop_index < b.prop_index; });
    for (size_t j = 1; j < result.size(); ++j)
      require(result[j - 1].prop_index < result[j].prop_index, "duplicate output slot");
    if (result.size() > u.prop_value_array_size)
      u.prop_value_array =
          (prop_value *)dg_alloc_allocate(&arena, sizeof(prop_value) * result.size(), alignof(prop_value));
    u.prop_value_array_size = result.size();
    if (result.size()) copy(result.begin(), result.end(), u.prop_value_array);
  }
  // A v7 object may have a different parent today. In particular the old
  // grenade class inherited character animation and inventory fields. Applying
  // those fields to a modern projectile broke the Lowlife recording at tick 64.
  // Flatten the two class trees separately, then remap every baseline, effect
  // and frame. Keep only fields shared with the current object.
  void classes(estate_init_args args, map<string, dg_sendtable *> &target) {
    auto dt = args.message;
    dg_sendprop inventory{};
    std::vector<dg_sendprop> view, fov;
    for (size_t i = 0; i < dt->sendtable_count; i++) {
      auto &t = dt->sendtables[i];
      string owner = t.name;
      for (size_t j = 0; j < t.prop_count; ++j) {
        auto &p = t.props[j];
        string key = p.name;
        if (owner == "DT_BCCLocalPlayerExclusive" && key == "m_hMyWeapons") inventory = p;
        if (!coast) continue;
        if (owner == "DT_LocalPlayerExclusive" && key == "m_hViewModel") view.push_back(p);
        if (owner == "DT_Local" && (key == "m_iFOV" || key == "m_iDefaultFOV")) fov.push_back(p);
      }
    }
    if (coast)
      require(view.size() == 2 && view.front().flag_insidearray &&
                  view.back().proptype == sendproptype_array && fov.size() == 2,
              "missing E3 first-person fields");
    require(inventory.name, "missing inventory");
    modern.assign(dt->sendtables, dt->sendtables + dt->sendtable_count);
    for (string key : {"DT_BaseProjectile", "m_hAttachEntity", "m_nAttachIndex"}) {
      require(target[key] != nullptr, "no reference for " + key);
      if (none_of(modern.begin(), modern.end(), [&](auto &t) { return key == t.name; }))
        modern.push_back(*target[key]);
    }
    lists.resize(modern.size());
    map<const char *, std::vector<const char *>> beam;
    for (size_t i = 0; i < modern.size(); i++) {
      auto &t = modern[i];
      auto &ps = lists[i];
      string owner = t.name;
      for (size_t j = 0; j < t.prop_count; j++) {
        auto p = t.props[j];
        string key = p.name;
        if (coast && owner == "DT_Local" && (key == "m_iFOV" || key == "m_iDefaultFOV")) continue;
        if (coast && owner == "DT_LocalPlayerExclusive" && key == "m_hViewModel") continue;
        if (owner == "DT_BCCLocalPlayerExclusive" && key == "m_hMyWeapons") continue;
        if (owner == "DT_BaseGrenade" && key == "baseclass") p.dtname = "DT_BaseProjectile";
        if (owner == "DT_PropVehicleChoreoGeneric" && key == "baseclass") p.dtname = "DT_BaseAnimating";
        // Each old attachment array is now a subtable of numbered slots.
        if (owner == "DT_Beam" && p.proptype == sendproptype_array) {
          require(!ps.empty() && ps.back().flag_insidearray && target.at(key) != nullptr, "beam table");
          ps.pop_back();
          auto &b = *target.at(key);
          for (size_t n = 0; n < b.prop_count; n++)
            beam[p.name].push_back(b.props[n].name);
          auto &b2 = *target.at(owner);
          auto last = b2.props + b2.prop_count;
          auto match = find_if(b2.props, last, [&](auto &v) {
            return key == v.name && v.proptype == sendproptype_datatable;
          });
          require(match != last, "beam reference");
          p = *match;
        }
        ps.push_back(p);
      }
      if (owner == "DT_BaseCombatCharacter") ps.push_back(inventory);
      // Current clients read these from DT_BasePlayer. Leaving them on
      // the old local tables loses the hands or gives them the wrong FOV.
      if (coast && owner == "DT_BasePlayer") {
        ps.insert(ps.end(), fov.begin(), fov.end());
        ps.insert(ps.end(), view.begin(), view.end());
      }
      if (!coast && owner == "DT_HL2Local") {
        const auto &local = *target.at(owner);
        const auto end = local.props + local.prop_count;
        const auto field = find_if(local.props, end, [](auto &p) {
          return string(p.name) == "m_flFlashBattery";
        });
        require(field != end && field->proptype == sendproptype_float && field->flag_noscale,
                "missing flashlight reference");
        ps.push_back(*field);
      }
      for (auto &p : ps)
        p.baseclass = nullptr;
      t.props = ps.data();
      t.prop_count = ps.size();
    }
    dt->sendtables = modern.data();
    dt->sendtable_count = modern.size();
    args.version_data = &source.demver_data;
    test(dg_estate_init(&adjusted, args));
    for (unsigned k = 0; k < tables.serverclass_count; k++) {
      auto &old = tables.class_datas[k];
      auto &cur = adjusted.class_datas[k];
      // Keep pointer identity here. Many distinct properties have the
      // same label (such as "000"). The parser copies the original name
      // pointers on flattening. Reused subtrees are matched in order.
      map<const char *, std::vector<int>> ix;
      for (size_t j = 0; j < cur.prop_count; j++) {
        ix[cur.props[j].name].push_back(j);
        if (!strcmp(cur.props[j].name, "m_flFlashBattery")) batterySlot[k] = j;
      }
      map<const char *, size_t> next;
      std::vector<Slot> slots(old.prop_count);
      bool changed = batterySlot.count(k) != 0;
      for (size_t j = 0; j < old.prop_count; j++) {
        auto key = old.props[j].name;
        auto &dest = slots[j];
        if (beam.count(key)) {
          for (auto field : beam[key]) {
            require(ix[field].size() == 1, "beam field");
            dest.expanded.push_back(ix[field][0]);
          }
        } else if (next[key] < ix[key].size())
          dest.out = ix[key][next[key]++];
        else
          require(obsolete[k] || string(old.dt_name) == "DT_BaseGrenade" ||
                      string(old.dt_name) == "DT_PropVehicleChoreoGeneric",
                  "unmatched property " + string(old.dt_name) + "." + key);
        if (dest.out != int(j)) changed = true;
      }
      if (changed) {
        layout.emplace(k, move(slots));
      }
    }
  }

  void props(unsigned id, dg_bitstream &data, Writer &out) {
    require(!obsolete[id], "unsupported baseline/FX " + to_string(id));
    require(id < tables.serverclass_count, "bad object type " + to_string(id));
    dg_ent_update update{};
    dg_instancebaseline_args args{};
    args.allocator = args.permanent_allocator = &arena;
    args.datatable_id = id;
    args.demver_data = &old;
    args.estate_ptr = &tables;
    args.output = &update;
    args.stream = &data;
    test(dg_parse_instancebaseline(&args));
    reshape(id, update, true);
    dg_bitwriter_write_props(&out.out, &source.demver_data, &update);
  }
  void table(dg_sentry &entry, bool baseline, dg_bitstream &data, mallocator &mem) {
    if (!entry.values_length) {
      require(data.bitsize == data.bitoffset, "missing table");
      return;
    }
    if (baseline) {
      for (unsigned i = 0; i < entry.values_length; ++i) {
        auto &v = entry.values[i];
        if (v.has_name) {
          require(!v.reuse_previous_value, "unexpected abbreviated baseline label");
          baselineNames[v.entry_index] = v.stored_string;
        }
        if (v.has_user_data) {
          int id = stoi(baselineNames.at(v.entry_index));
          Writer w;
          props(id, v.userdata, w);
          require(v.userdata.bitsize - v.userdata.bitoffset < 8, "baseline extra data " + to_string(id));
          w.finish(v.userdata, mem, true);
          v.userdata_length = v.userdata.bitsize / 8;
          ++base;
        }
      }
    }
    Writer w;
    dg_sentry_write_args args{&w.out, &entry};
    test(dg_write_stringtable_entry(&args));
    w.finish(data, mem);
  }
  void temp(dg_svc_temp_entities &t, mallocator &mem) {
    Writer w;
    int cl = 0;
    auto cp = [&](int n) {
      int value = dg_bitstream_read_uint(&t.data, n);
      dg_bitwriter_write_uint(&w.out, value, n);
      return value;
    };
    for (int k = 0; k < max(1, int(t.num_entries)); k++) {
      if (cp(1)) cp(8);
      if (cp(1)) cl = cp(clbits);
      props(cl - 1, t.data, w);
      ++effects;
    }
    require(t.data.bitoffset == t.data.bitsize, "extra effect bits");
    w.finish(t.data, mem);
  }

  unsigned sounds = 0;
  // Repack each original sound, including position, level, delay and pitch.
  // v7 used fixed entity IDs, 31-bit sequence numbers, 8-bit volume and
  // unscaled 15-bit coordinates. Preserve unchanged fields as deltas.
  void audio(dg_svc_sounds &t, mallocator &mem) {
    Writer w;
    auto data = t.data;
    auto read = [&](unsigned n) {
      unsigned v = dg_bitstream_read_uint(&data, n);
      require(!data.overflow, "incomplete sound");
      return v;
    };
    auto write = [&](unsigned v, unsigned n) { dg_bitwriter_write_uint(&w.out, v, n); };
    auto copy = [&](unsigned n, unsigned width = 0) {
      unsigned v = read(n);
      write(v, width ? width : n);
      return v;
    };
    int flags = 0;
    for (unsigned i = 0; i < t.sounds; i++) {
      if (copy(1)) {
        const auto index = read(11);
        write(index < 32, 1);
        write(index, index < 32 ? 5 : 11);
      }
      if (copy(1)) copy(13, 14);
      if (copy(1)) flags = copy(coast ? 7 : 8, 11);
      if (copy(1)) copy(3);
      copy(2);
      if (flags != 4) {
        if (!copy(1) && !copy(1)) write(read(31) & 1023, 10);
        if (copy(1)) {
          unsigned v = read(8);
          write((v * 127 + 127) / 255, 7);
        }
        if (copy(1)) copy(9);
        if (copy(1)) copy(8);
        write(0, 1); // no DSP override
        if (copy(1)) copy(13);
        for (int j = 0; j < 3; j++)
          if (copy(1)) {
            int pos = read(15);
            if (pos >= 16384) pos -= 32768;
            write((pos / 8) & 4095, 12);
          }
        if (copy(1)) copy(12);
      }
      ++sounds;
    }
    require(!data.overflow && data.bitoffset == data.bitsize,
            "extra sound bits " + to_string(data.bitsize - data.bitoffset) + " of " + to_string(t.length) +
                " count " + to_string(t.sounds));
    require(w.out.bitoffset < (t.reliable_sound ? 256 : 65536), "sound too long");
    w.finish(t.data, mem);
    t.length = t.data.bitsize;
  }

  void trans(const char *path, const char *ref, const char *out) {
    test(demo_t::parse_demo(&source, path));
    auto &hdr = source.header;
    coast = string(hdr.map_name) == "d2_lostcoast";
    require(hdr.net_protocol == 7 && hdr.demo_protocol == 3 && string(hdr.game_directory) == "episodic",
            "unexpected source");
    old = source.demver_data;
    arena = dg_arena_create_allocator(&source.arena);
    estate_init_args args{};
    args.allocator = &arena;
    args.flatten_datatables = true;
    args.message = source.get_datatables();
    args.version_data = &old;
    require(args.message, "no tables");
    test(dg_estate_init(&tables, args));
    for (int n = tables.serverclass_count; n; n >>= 1)
      ++clbits;
    demo_t compat;
    test(demo_t::parse_demo(&compat, ref));
    require(compat.header.net_protocol == (coast ? 25 : 24) && compat.get_datatables(),
            "unexpected reference protocol");
    auto dt = compat.get_datatables();
    map<string, dg_sendtable *> target;
    for (size_t k = 0; k < dt->sendtable_count; k++)
      target[dt->sendtables[k].name] = dt->sendtables + k;
    if (coast)
      require(string(compat.header.game_directory) == "lostcoast" &&
                  string(compat.header.map_name) == hdr.map_name && target.count("DT_WeaponOldManHarpoon"),
              "need a recording from the Lost Coast build");
    auto original = source.get_datatables();
    for (unsigned i = 0; i < original->sendtable_count; i++) {
      auto &t = original->sendtables[i];
      if (string(t.name) == "DT_PropCoreBall") t.name = "DT_PropScalable";
      if (!target.count(t.name) && t.needs_decoder) {
        t.needs_decoder = false;
      }
    }
    for (unsigned i = 0; i < original->serverclass_count; i++) {
      auto &sc = original->serverclasses[i];
      if (string(sc.datatable_name) == "DT_PropCoreBall") {
        sc.datatable_name = "DT_PropScalable";
        sc.serverclass_name = "CPropScalable";
      }
      if (!target.count(sc.datatable_name)) {
        obsolete[i] = true;
      }
    }
    // The only team array grew from 32 to 33. Both lengths use six bits.
    for (size_t i = 0; i < original->sendtable_count; i++) {
      auto &t = original->sendtables[i];
      if (string(t.name) == "DT_Team")
        for (size_t j = 0; j < t.prop_count; j++) {
          auto &p = t.props[j];
          if (p.proptype == sendproptype_array) {
            require(p.array_num_elements == 32, "team layout");
            p.array_num_elements = 33;
          }
        }
    }
    hdr.net_protocol = 24;
    if (coast) strcpy(hdr.game_directory, "lostcoast");
    source.demver_data = dg_get_demo_version(&hdr);
    classes(args, target);
    for (auto &t : modern)
      if (string(t.name) == "DT_RopeKeyframe")
        for (size_t i = 0; i < t.prop_count; ++i)
          if (string(t.props[i].name) == "m_iRopeMaterialModel")
            t.props[i].name = "m_iRopeMaterialModelIndex";
    int currentTable = 0, baselineTable = -1;
    for (auto &item : source.packets) {
      auto &mem = item->memory;
      auto pkt = std::get_if<packet_parsed>(&item->packet);
      if (!pkt) continue;
      pkt->leftover_bits = dg_bitstream_create(nullptr, 0);
      unsigned kept = 0;
      for (unsigned j = 0; j < pkt->message_count; ++j) {
        auto &msg = pkt->messages[j];
        switch (msg.mtype) {
        case net_nop:
        case net_stringcmd:
        case net_setconvar:
          continue;
        case svc_classinfo: {
          auto &c = msg.message_svc_classinfo;
          if (!c.create_on_client)
            for (int i = 0; i < c.length; i++) {
              auto &s = c.server_classes[i];
              if (string(s.datatable_name) == "DT_PropCoreBall") {
                s.datatable_name = "DT_PropScalable";
                s.class_name = "CPropScalable";
              }
            }
          break;
        }
        case svc_serverinfo: {
          auto s = msg.message_svc_serverinfo;
          require(string(s->map_name) == hdr.map_name, "map mismatch");
          s->network_protocol = hdr.net_protocol;
          if (coast) s->game_dir = hdr.game_directory;
          s->has_replay = false;
          memset(s->map_md5, 0, sizeof(s->map_md5));
          break;
        }
        case svc_create_stringtable: {
          auto &st = msg.message_svc_create_stringtable;
          if (coast && string(st.name) == "modelprecache") coastBrushes(st.stringtable);
          if (string(st.name) == "instancebaseline") baselineTable = currentTable;
          ++currentTable;
          table(st.stringtable, strcmp(st.name, "instancebaseline") == 0, st.data, mem);
          break;
        }
        case svc_update_stringtable: {
          auto &st = msg.message_svc_update_stringtable;
          table(st.parsed_sentry, baselineTable >= 0 && st.table_id == unsigned(baselineTable), st.data,
                mem);
          break;
        }
        case svc_packet_entities: {
          auto &e = msg.message_svc_packet_entities;
          require(e.parsed, "no objects");
          write_packetentities_args pa{};
          pa.data = &e.parsed->data;
          pa.version = &source.demver_data;
          pa.is_delta = e.is_delta;
          for (size_t k = 0; k < pa.data->ent_updates_count; k++) {
            auto &v = pa.data->ent_updates[k];
            if (v.update_type == 0 || v.update_type == 2) {
              require(v.datatable_id >= 0 && unsigned(v.datatable_id) < tables.serverclass_count &&
                          !obsolete[v.datatable_id],
                      "unsupported entity " + to_string(v.datatable_id));
              reshape(v.datatable_id, v, v.update_type == 2);
            }
          }
          Writer w(e.data.bitsize - e.data.bitoffset + 128);
          dg_bitwriter_write_packetentities(&w.out, pa);
          w.finish(e.data, mem);
          ++frames;
          break;
        }
        case svc_temp_entities:
          temp(msg.message_svc_temp_entities, mem);
          break;
        case svc_sounds:
          audio(msg.message_svc_sounds, mem);
          break;
        case svc_user_message: {
          auto &m = msg.message_svc_user_message;
          // From the archived HUD numbering to the current one. The two higher
          // IDs in these runs are haptic feedback that the web client lacks.
          switch (m.msg_type) {
          case 0:
          case 1:
          case 2:
            break;
          case 6:
          case 8:
          case 10:
          case 11:
          case 13: // E3 suit battery
          case 14:
          case 15:
            ++m.msg_type;
            break;
          case 19:
          case 20:
          case 21:
            m.msg_type += 2;
            break;
          case 25:
          case 29:
            continue;
          default:
            throw runtime_error("unrecognized HUD message");
          }
          break;
        }
        default:
          break;
        }
        if (kept != j) pkt->messages[kept] = msg;
        ++kept;
      }
      pkt->message_count = kept;
    }
    // Drop recorded console commands even when loading the output outside
    // the local harness. Retain camera motion, inputs and simulation ticks.
    auto &frameset = source.packets;
    frameset.erase(remove_if(frameset.begin(), frameset.end(),
                             [](auto &item) { return holds_alternative<dg_consolecmd>(item->packet); }),
                   frameset.end());
    cout << hdr.map_name << " entities " << frames << " baselines " << base << " effects " << effects
         << " sounds " << sounds << endl;
    test(source.write_demo(out));
    demo_t verified;
    test(demo_t::parse_demo(&verified, out));
    require(verified.header.net_protocol == 24 && !strcmp(verified.header.map_name, hdr.map_name),
            "output map changed");
  }
};
int main(int argc, char **argv) {
  try {
    require(argc == 4, "usage: convert original.dem reference.dem output.dem");
    Import io;
    io.trans(argv[1], argv[2], argv[3]);
  } catch (const exception &e) {
    cerr << e.what() << endl;
    return 1;
  }
}
