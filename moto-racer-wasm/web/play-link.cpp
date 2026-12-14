// DirectPlay service provider for Moto Racer's Play Link menu.
#include "win32.h"
#include "com.h"
#include <cstring>
#include <emscripten.h>

using namespace rt;
using namespace dx;

STDCALL(DPLAYX, ord2, 2) {
    const uint32_t callback = arg(0), ctx = arg(1);
    if (!callback) return E_INVALIDARG;
    static const Guid ip{0x36e95ee0,0x8577,0x11cf,{0x96,0x0c,0,0x80,0xc7,0x53,0x4e,0x82}};
    static uint32_t guid = heap_alloc(sizeof(ip));
    static uint32_t name = alloc_cstr("Browser Link");
    std::memcpy(M + guid, &ip, sizeof(ip));
    log("Link: provider list\n");
    guest_call_stdcall(callback, {guid, name, 4, 0, ctx});
    return S_OK;
}

namespace {
EM_JS(uint32_t, call_link, (const char *op, uint8_t *mem, uint32_t a, uint32_t b, uint32_t c, uint32_t d, uint32_t e), {
    return Module['playLink'].invoke(UTF8ToString(op),HEAPU8,mem,a,b,c,d,e);
});
uint32_t link_call(const char *op, uint32_t a=0, uint32_t b=0, uint32_t c=0, uint32_t d=0, uint32_t e=0) {
    return call_link(op,M,a,b,c,d,e);
}
struct Race : ComObj {
    ~Race() override { link_call("close"); }
};
uint32_t v1, v2;
COM_METHOD(Query, 2) {
    const auto iid = read_guid(arg(1));
    if (guid_eq(iid, "9D460580-A822-11CF-960C-0080C7534E82")) {
        log("Link: DirectPlay 2A\n");
        WR32(arg(2),expose(obj<Race>(self),"IDirectPlay2A",v2));
    } else if (guid_eq(iid, "5454E9A0-DB65-11CE-921C-00AA006C4972") ||
               guid_eq(iid, "00000000-0000-0000-C000-000000000046")) {
        WR32(arg(2),self);
    } else { log("Link: unavailable interface %s\n",guid_str(iid).c_str()); return E_NOINTERFACE; }
    add_ref(self);
    return S_OK;
}
COM_METHOD(Retain,0) { return add_ref(self); }
COM_METHOD(Drop,0) { return release(self); }
COM_METHOD(Close,0) { return link_call("close"); }
COM_METHOD(Init,1) { return S_OK; }
uint32_t caps_for(uint32_t dst) {
    if (!dst) return E_INVALIDARG;
    uint32_t caps[] = {RD32(dst), 0x60, 16384, 128, 2, 100000, 10, 1, 0, 5000};
    std::memcpy(M+dst, caps, std::min<uint32_t>(sizeof(caps), caps[0]));
    return S_OK;
}
COM_METHOD(Caps2,2) { return caps_for(arg(1)); }
COM_METHOD(PlayerCaps,3) { return caps_for(arg(2)); }
COM_METHOD(List,5) {
    const auto filter = arg(1), cb = arg(3), ctx = arg(4);
    if (!cb || (arg(5) & 32)) return S_OK;
    const auto count = link_call("list");
    const auto info = heap_alloc(128,true);
    WR32(info+120,arg(2));
    for (uint32_t i=0;i<count;i++) {
        if (filter) std::memcpy(M+info+24,M+filter+24,16);
        link_call("describe",info,i);
        if (!guest_call_stdcall(cb,{info,info+120,0,ctx})) break;
    }
    guest_call_stdcall(cb,{0,info+120,1,ctx});
    heap_free(info);
    return S_OK;
}
COM_METHOD(Open,2) { return link_call("open",arg(1),arg(2)); }
COM_METHOD(Player,6) { return link_call("create",arg(1),arg(2),arg(4),arg(5)); }
COM_METHOD(Destroy,1) { return link_call("close"); }
COM_METHOD(Count,2) { return link_call("count",arg(2)); }
COM_METHOD(Receive,5) { return link_call("receive",arg(1),arg(2),arg(3),arg(4),arg(5)); }
COM_METHOD(Send,5) { return link_call("send",arg(2),arg(4),arg(5)); }
COM_METHOD(Name,3) { return link_call("name",arg(1),arg(2),arg(3)); }
COM_METHOD(Description,2) { return link_call("desc",arg(1),arg(2)); }
COM_METHOD(Players,4) {
    auto count=link_call("players",arg(1),arg(4)), cb=arg(2), ctx=arg(3);
    if (!cb) return E_INVALIDARG;
    auto name=heap_alloc(56,true);
    for (uint32_t i=0;i<count;i++) {
        const auto id=link_call("rider",name,i);
        if (!guest_call_stdcall(cb,{id,1,name,RD32(name+48),ctx})) break;
    }
    heap_free(name);
    return S_OK;
}
}

STDCALL(DPLAYX, ord1, 3) {
    log("Link: create game provider\n");
    if (!v1) {
        v1 = make_vtable("IDirectPlay", {Query,Retain,Drop},25);
        v2 = make_vtable("IDirectPlay2A", {Query,Retain,Drop,nullptr,Close,nullptr,Player,nullptr,
            nullptr,Destroy,nullptr,nullptr,Players,List,Caps2,nullptr,nullptr,Count,nullptr,
            PlayerCaps,nullptr,Name,Description,Init,Open,Receive,Send,nullptr,nullptr,nullptr,
            nullptr,nullptr},32);
    }
    WR32(arg(1),expose(new Race, "IDirectPlay",v1));
    return S_OK;
}
