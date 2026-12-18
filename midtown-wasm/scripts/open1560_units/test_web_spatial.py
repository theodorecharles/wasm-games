"""Isolated 32-bit Web Audio spatial method checks with native call recorders."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .test_paths import TEST_ROOT
else:
    from test_paths import TEST_ROOT


PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"


class WebSpatialTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("c++"), "requires a 32-bit C++ toolchain")
    def test_spatial_methods(self):
        scratch = TEST_ROOT / "web_spatial"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            binary = Path(tmp) / "spatial"
            subprocess.run(["c++", "-std=c++17", "-m32", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            "-I" + str(PORT), str(PORT / "web_spatial.cpp"),
                            "-x", "c++", "-", "-o", str(binary)],
                           input=RECORDERS + CHECKS, text=True, cwd=tmp,
                           env=dict(os.environ, TMPDIR=tmp), check=True, timeout=30)
            subprocess.run([str(binary)], cwd=tmp, check=True, timeout=5)

    @unittest.skipUnless(shutil.which("node"), "requires node")
    def test_spatial_graph(self):
        subprocess.run(["node", str(PORT / "test_web_spatial.mjs")], check=True, timeout=15)


RECORDERS = r"""
#include "web_spatial.h"
#include "web_sound_buffer.h"
#include <cassert>
#include <cmath>
#include <cstring>
#include <vector>
using u8=std::uint8_t;
using u16=std::uint16_t;
using u32=std::uint32_t;
#include "platform_types.h"
using namespace mm1;
using namespace mm1::spatial;

struct Owner : IDirectSoundBuffer {
    U refs=1;
    int queries=0;
};
U mm1::retainSoundBuffer(IDirectSoundBuffer* p){return ++static_cast<Owner*>(p)->refs;}
U mm1::releaseSoundBuffer(IDirectSoundBuffer* p){return --static_cast<Owner*>(p)->refs;}
I mm1::querySoundBuffer(IDirectSoundBuffer* p,const GUID* id,void** out) {
    ++static_cast<Owner*>(p)->queries;
    assert(id && id->Data1==0x31efac30u); // IKsPropertySet is unsupported
    *out=nullptr;
    return I(0x80004002u);
}
static std::vector<int> changes;
static SourceParams applied[4];
static ListenerParams head;
static int fail=-1;
extern "C" int mm1_spatial_source(int id,const void* p) {
    assert(id>=1 && id<=3);
    changes.push_back(id);
    if (fail==id) return 0;
    applied[id]=*static_cast<const SourceParams*>(p);
    return 1;
}
extern "C" int mm1_spatial_listener(const void* p) {
    changes.push_back(0);
    if (fail==0) return 0;
    head=*static_cast<const ListenerParams*>(p);
    return 1;
}
extern "C" void mm1_spatial_release(int id) { changes.push_back(-10-id); }
"""

CHECKS = r"""
int main() {
    Owner a{},b{},other{};
    assert(!createSpatialBuffer(nullptr,1) && !createSpatialBuffer(&a,0));
    fail=1;
    assert(!createSpatialBuffer(&a,1) && a.refs==1);
    fail=0;
    assert(!createListener());
    fail=-1;
    changes.clear();
    auto* listener=createListener();
    assert(listener && createListener(nullptr)==listener && releaseListener(listener)==1);
    auto& l=*listener->methods;
    GUID listenerId {0x279afa84u,0x4981,0x11ce,{0xa5,0x21,0,0x20,0xaf,0x0b,0xe5,0x60}};
    GUID ks {0x31efac30u,0x515c,0x11d0,{0xa9,0xaa,0,0xaa,0,0x61,0xbe,0x93}};
    void* out=listener;
    assert(l.QueryInterface(listener,&ks,&out)<0 && !out);
    assert(!l.QueryInterface(listener,&listenerId,&out) && out==listener);
    assert(l.Release(listener)==1 && !createListener(&other));
    auto* src=createSpatialBuffer(&a,1);
    auto* second=createSpatialBuffer(&b,2);
    assert(src && second && a.refs==2 && b.refs==2);
    assert(!createSpatialBuffer(&other,1) && !createSpatialBuffer(&a,3));
    auto& m=*src->methods;
    assert(createSpatialBuffer(&a,1)==src && a.refs==2 && m.Release(src)==1);
    assert(m.QueryInterface(src,&ks,&out)<0 && !out && a.queries==1);
    assert(m.AddRef(src)==2 && m.Release(src)==1);
    assert((changes==std::vector<int>{0,1,2}));
    changes.clear();

    const I invalid=I(0x80070057u);
    assert(m.SetPosition(src,NAN,1,2,0)==invalid);
    assert(m.SetConeOrientation(src,0,0,0,1)==invalid);
    assert(m.SetConeAngles(src,60,30,0)==invalid && m.SetConeAngles(src,0,361,1)==invalid);
    assert(m.SetConeOutsideVolume(src,-10001,1)==invalid && m.SetConeOutsideVolume(src,1,0)==invalid);
    assert(m.SetMode(src,3,1)==invalid && m.SetMode(src,0,2)==invalid);
    assert(m.SetMaxDistance(src,-1,1)==invalid && m.SetMinDistance(src,INFINITY,1)==invalid);
    assert(l.SetOrientation(listener,0,0,1,0,0,2,1)==invalid);
    assert(l.SetDistanceFactor(listener,-1,0)==invalid && l.SetRolloffFactor(listener,NAN,1)==invalid);
    assert(l.SetDopplerFactor(listener,11,0)==invalid);
    assert(!m.SetPosition(src,3,4,5,1) && !m.SetVelocity(src,0,0,25,1));
    assert(!m.SetConeAngles(src,60,180,1) && !m.SetConeOrientation(src,1,0,0,1));
    assert(!m.SetConeOutsideVolume(src,-1800,1));
    assert(!m.SetMaxDistance(src,90,1) && !m.SetMinDistance(src,4,1));
    assert(!m.SetMode(src,2,1));
    assert(!m.SetPosition(second,8,9,10,1));
    assert(!l.SetPosition(listener,1,2,3,1) && !l.SetVelocity(listener,0,5,8,1));
    assert(!l.SetDistanceFactor(listener,2,1) && !l.SetRolloffFactor(listener,3,1));
    assert(!l.SetDopplerFactor(listener,4,1) && !l.SetOrientation(listener,1,0,0,0,1,0,1));
    assert(changes.empty());
    // Immediate updates supersede only the affected pending field.
    assert(!m.SetMode(src,1,0) && applied[1].mode==1 && !applied[1].position.x);
    assert(!l.SetPosition(listener,6,7,8,0) && head.position.z==8 && head.doppler==1);
    changes.clear();
    assert(!l.CommitDeferredSettings(listener));
    assert((changes==std::vector<int>{0,2,1}));
    assert(head.position.x==6 && head.velocity.z==8 && head.distance==2 && head.rolloff==3);
    assert(head.doppler==4 && head.forward.x==1 && head.up.y==1);
    SourceParams p;
    assert(!m.GetAllParameters(src,&p) && p.position.x==3 && p.velocity.z==25 && p.mode==1);
    assert(p.direction.x==1 && p.inside==60 && p.outside==180 && p.outsideVolume==-1800);
    assert(p.maximum==90 && p.minimum==4 && applied[2].position.z==10);
    assert(m.GetAllParameters(src,nullptr)==invalid);
    p.size=0;
    assert(m.SetAllParameters(src,&p,0)==invalid && m.GetAllParameters(src,&p)==invalid);
    p.size=sizeof(p);
    changes.clear();
    assert(!l.CommitDeferredSettings(listener) && changes.empty());

    // Failed writes are observable, and pending changes remain retryable.
    p.position.x=99;
    assert(!m.SetAllParameters(src,&p,1));
    fail=1;
    assert(l.CommitDeferredSettings(listener)<0 && applied[1].position.x==3);
    fail=-1;
    assert(!l.CommitDeferredSettings(listener) && applied[1].position.x==99);
    ListenerParams next;
    next.position.y=18;
    fail=0;
    assert(l.SetAllParameters(listener,&next,0)<0 && head.position.y==7);
    fail=-1;
    assert(!l.SetAllParameters(listener,&next,0) && head.position.y==18);

    // Remove a non-head element with outstanding changes. Releasing the
    // original owner first must leave the interface valid until its release.
    assert(releaseSoundBuffer(&a)==1 && !m.SetMode(src,2,1));
    changes.clear();
    assert(!m.Release(src) && !a.refs && !l.CommitDeferredSettings(listener));
    assert((changes==std::vector<int>{-11}));
    assert(!l.Release(listener) && !releaseListener(nullptr));
    assert(!m.Release(second) && b.refs==1);
    assert((changes==std::vector<int>{-11,-10,-12}));
    auto* owned=createListener(&other);
    assert(owned && other.refs==2 && !releaseListener(owned) && other.refs==1);
}
"""

if __name__ == "__main__":
    unittest.main()
