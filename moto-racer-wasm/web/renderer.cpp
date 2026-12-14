// Feed the game's Direct3D execute buffers from the worker to WebGL on the page.
// The game's logical screen stays fixed while the render target can change size.
#include <emscripten.h>
#include <algorithm>
#include <array>
#include <cstring>
#include <cmath>
#include <map>
#include <vector>
#include "dx/d3d_gpu.h"
#include "dx/ddraw_internal.h"
#include "host/host_video.h"
#include "host/host_gpu.h"
#include "game/settings.h"

extern void browser_tick();

EM_JS(int, has_gl, (), { return Module['graphics'] ? 1 : 0; });
bool use_webgl() { return has_gl(); }

namespace dx::gpu {
namespace {
using namespace rt;
#include "textures.inc"

EM_JS(void, texture, (uint32_t id, int w, int h, const uint32_t *pixels), {
    Module['graphics'].texture(id,w,h,HEAPU8.subarray(pixels,pixels+4*w*h));
});
EM_JS(void, drop, (uint32_t id), {
    Module['graphics'].remove(id);
});
EM_JS(void, render, (int w, int h, const void *v, uint32_t vb, const uint32_t *i, uint32_t ni,
                     const void *commands, uint32_t words, int present), {
    Module['graphics'].render(w,h,HEAPU8.subarray(v,v+vb),HEAPU32.subarray(i>>>2,(i>>>2)+ni),
        HEAPU32.subarray(commands>>>2,(commands>>>2)+words),present);
});
EM_JS(void, download, (uint16_t *dst, uint32_t pitch), {
    Module['graphics'].readback(HEAPU16,dst>>>1,pitch>>>1);
});

Surface *target = nullptr;
bool dirty = false, stale = false;
struct Version { uint32_t pixels, palette; };
std::map<Surface*, Version> cached;
std::vector<uint32_t> pixels, indices;
std::vector<TLVertex> vertices;
uint32_t g_w=0, g_h=0;
struct GpuVertex { float x,y,z,w; };
std::vector<GpuVertex> frame_vertices;
#include "hud.inc"
struct State {
    uint32_t tex, depth, blend, sampler, mode, fog, alpha;
};
struct Command {
    uint32_t first, count;
    State state;
};
static_assert(sizeof(Command)==9*4);
static_assert(sizeof(TLVertex)==32);
std::vector<Command> commands;

void reset() {
    hud_quads.clear();
    frame_vertices.clear();
    vertices.clear();
    indices.clear();
    commands.clear();
}

uint32_t key(Surface *s) { return reinterpret_cast<uintptr_t>(s); }

void upload(Surface *s) {
    auto it = cached.find(s);
    uint32_t pv = s->palette ? s->palette->version : 0;
    if (it != cached.end() && it->second.pixels==s->version && it->second.palette==pv) return;
    surface_to_rgba(*s,pixels);
    texture(key(s),s->w,s->h,pixels.data());
    cached[s] = {s->version,pv};
}

void flush(bool present) {
    if (!target) return;
    if (!hud_quads.empty()) {
        hud_apply();
        for (const auto &quad : hud_quads) for (uint32_t vi : quad.verts) {
            const auto &v=frame_vertices[vi];
            vertices[vi].sx=(v.x/v.w+1.f)*.5f*g_w;
            vertices[vi].sy=(1.f-v.y/v.w)*.5f*g_h;
        }
        hud_quads.clear();
    }
    if (dirty) {
        surface_to_rgba(*target,pixels);
        texture(0,target->w,target->h,pixels.data());
        dirty=false;
    }
    render(target->w,target->h,vertices.data(),vertices.size()*sizeof(TLVertex),indices.data(),
           indices.size(),commands.data(),commands.size()*9,present);
    stale=true;
    if (present) reset();
    else { indices.clear(); commands.clear(); }
}

bool present(Surface *s, Surface *display) {
    if (!target || target!=s || commands.empty()) return false;
    host::gpu::set_game_size(display->w,display->h);
    browser_tick();
    flush(true);
    host::count_frame();
    return true;
}
} // namespace

bool init() { return use_webgl(); }
void set_target(Surface *s) {
    if (s==target) return;
    reset();
    target=s;
    g_w=s?s->w:0;
    g_h=s?s->h:0;
    hud_tracks.clear();
    dirty=stale=false;
}
void execute_buffer_locked(uint32_t,uint32_t) {}
bool direct_span(uint32_t,uint32_t,DirectSpan*) { return false; }
bool direct_process(uint32_t,uint32_t,uint32_t,uint32_t,uint32_t*) { return false; }
void execute_done(uint32_t) {}
uint32_t add_vertices(const TLVertex *source, uint32_t count) {
    uint32_t base=vertices.size();
    vertices.insert(vertices.end(),source,source+count);
    if (g_w>640) for (uint32_t i=0;i<count;i++) {
        const auto &p=source[i];
        const float w=p.rhw>1e-8f?1.f/p.rhw:1.f;
        frame_vertices.push_back({(2*p.sx/g_w-1)*w,(1-2*p.sy/g_h)*w,p.sz*w,w});
    }
    return base;
}
void draw(const uint32_t *rs, Surface *s, uint32_t base, uint32_t count, const uint16_t *idx, uint32_t triangles) {
    if (!target || !count || !triangles || base>=vertices.size() || count>vertices.size()-base) return;
    if (s) upload(s);
    if (g_w>640 && hud_factor()>1.f) hud_record(base,count,idx,triangles,commands.size());
    // D3D 5 render states. Batch adjacent triangles sharing the same material.
    State state = {
        key(s), (rs[7]?1u:0u) | (rs[14]?2u:0u) | rs[23]<<8 | rs[22]<<16,
        rs[27] ? rs[19] | rs[20]<<8 : 0u,
        (rs[17]>=2?1u:0u) | (rs[18]>=2?2u:0u) | (rs[3]==3?4u:0u),
        rs[21] | (rs[28]?256u:0u) | (rs[29]?512u:0u), rs[34],
        (rs[24]&255) | (rs[15]?256u:0u) | (rs[41] && s && s->ckey_src?512u:0u) |
            (s && (s->amask || s->gmask==0xf0 || s->ckey_src)?1024u:0u)
    };
    if (commands.empty() || !commands.back().count ||
        std::memcmp(&commands.back().state,&state,sizeof(state))) {
        commands.push_back({uint32_t(indices.size()),0,state});
    }
    for (uint32_t i=0;i<triangles*3;i++) indices.push_back(base + (idx[i]<count?idx[i]:0));
    commands.back().count+=triangles*3;
}
void clear(uint32_t flags,uint32_t color,float z) {
    uint32_t bits;
    std::memcpy(&bits,&z,sizeof(bits));
    commands.push_back({flags,0,{color,bits,0,0,0,0,0}});
}
void sync_to_cpu(Surface *s) {
    if (!s || s!=target) return;
    if (!commands.empty()) flush(false);
    if (stale && s->bpp==16) {
        download(reinterpret_cast<uint16_t*>(M+s->mem),s->pitch);
        stale=false;
    }
}
void cpu_wrote(Surface *s) { if (s && s==target) dirty=true; }
void surface_destroyed(Surface *s) {
    if (cached.erase(s)) drop(key(s));
    if (target==s) set_target(nullptr);
}
bool present_flip(Surface *s) { return present(s,s); }
bool present_blt(Surface *src,Surface *dst,int32_t,int32_t,uint32_t w,uint32_t h) {
    return src && src->w==w && src->h==h && present(src,dst);
}
} // namespace dx::gpu
