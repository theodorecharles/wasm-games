"""Host-only ABI checks for the supplied Open1560 provider integration."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import player_registration, provider_platform as platform
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import player_registration
    import provider_platform as platform
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / 'code/midtown'
NETWORK = CODE / 'mmnetwork/network.cpp'


class PlatformTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaises(ValueError):
            platform.generate("")
        with self.assertRaises(ValueError):
            platform.network("")

    @unittest.skipUnless(NETWORK.is_file(), "requires owner DX6 headers")
    def test_declarations(self):
        ids = {}
        for header, digest, table, index in (
            ("dplay", "22482fe24b3440d8ed9bc6b237bab6cb5904f130357cc393f0ff00c5a3216f23", "IDirectPlay4",
             {18:"GetPlayerAddress", 38:"InitializeConnection"}),
            ("dplobby", "df9c92a0bf7cb7a328d7351c2c066510a630ad942fa3d023fed731125418f1b8", "IDirectPlayLobby3",
             {2:"Release", 5:"EnumAddress", 8:"GetConnectionSettings", 12:"SetConnectionSettings",
              14:"CreateCompoundAddress", 15:"ConnectEx"})):
            raw = (ENGINE_ROOT / ("vendor/dx6/include/" + header + ".h")).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            text = raw.decode("latin1")
            methods = text.split("#define INTERFACE " + table,1)[1].split("};",1)[0]
            slots = re.findall(r"STDMETHOD(?:_\(ULONG,|\()(\w+)\)", methods)
            self.assertEqual({i:slots[i] for i in index}, index)
            ids.update(re.findall(r"DEFINE_GUID\((\w+),([^)]*)\);",text))
        values = re.findall(r"constexpr GUID (\w+) \{([^;]+)\};",platform.WINDOWS)
        self.assertEqual(len(values),13)
        for key, body in values:
            def numbers(row):
                return [int(x.strip(),0) for x in row.replace("{","").replace("}","").split(",")]
            self.assertEqual(numbers(body),numbers(ids[key]),key)

    @unittest.skipUnless(NETWORK.is_file() and shutil.which("c++"), "requires supplied headers and multilib")
    def compile_case(self, native):
        implementation = platform.network(NETWORK.read_text())
        assembly = (CODE / "game.asm").read_text()
        settings = platform.generate(assembly)
        players = player_registration.generate(assembly)
        TEST_ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as directory:
            root=Path(directory)
            stage_headers(root)
            header=root / "mmnetwork/network.h"
            raw=header.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(),
                             "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            staged=raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"')
            for field in ("in_session_","in_lobby_"):
                staged=staged.replace("b32 " + field + ";", "i32 " + field + ";")
            header.unlink()
            header.write_text(staged)
            run=dict(cwd=root,env=dict(os.environ,TMPDIR=directory),text=True,check=True,timeout=36)
            flags=[os.environ.get("OPEN1560_HOST_CXX","c++"),"-std=c++17","-m32","-DARTS_STANDALONE",
                   "-DARTS_TARGET_BUILD=1560","-D__wasm__","-include","cstring","-include",str(CODE/"arts_pch.h"),
                   "-I"+directory,"-I"+str(header.parent),"-I"+str(PORT),"-I"+str(ENGINE_ROOT/"vendor/hedley"),
                   "-I"+str(ENGINE_ROOT/"vendor/mem"),"-fsanitize=address,undefined","-fno-sanitize-recover=all"]
            if native:
                flags.append("-D_WIN32")
            for name,source in (("host",implementation),("settings",settings),("players",players)):
                subprocess.run(flags+["-x","c++","-","-c","-o",name+".o"],input=source,**run)
            names=subprocess.run(["nm","-C","host.o","settings.o"],capture_output=True,**run).stdout
            for service in ("CoInitialize","CoUninitialize","CoCreateInstance","GetProcAddress","LoadLibraryA"):
                self.assertEqual(" U "+service+"\n" in names,native)
            for method in ("Initialize","InitializeLobby","Disconnect","Logout","JoinLobbySession","QueryModems","SetProtocol"):
                self.assertIn(" T asNetwork::"+method+"(",names)
            header.write_text(staged.replace("private:\n    i32 state_;","public:\n    i32 state_;"))
            fixture = FIXTURE if native else FIXTURE.split('static RosterMethods deviceMethods')[0] + UNAVAILABLE
            subprocess.run(flags+["host.o","settings.o","players.o","-x","c++","-","-no-pie","-o","probe"],
                           input='#include "mmnetwork/network.h"\n'+platform.abi()+fixture,**run)
            subprocess.run(["./probe"],**run)

    def test_host(self):
        self.compile_case(True)

    def test_without_windows_runtime(self):
        self.compile_case(False)


UNAVAILABLE = r"""
int main()
{
    asNetwork net;
    assert(!directPlayRuntime() && beginProviderUse()==providerUnavailable);
    assert(!net.Initialize(8,0,5) && !net.InitializeLobby(8,0));
    mem::cmd_param::set("dplay","1");
    for (int i=0;i<4;++i)
    {
        assert(!net.Initialize(8,0,5) && !net.InitializeLobby(8,0));
        assert(!net.JoinLobbySession() && !net.QueryModems() && !net.SetProtocol(0,nullptr));
        assert(!net.dplay_ && !net.dp_lobby_ && !net.in_session_ && !net.in_lobby_);
        net.Disconnect();
        net.Logout();
    }
}
"""


FIXTURE = r"""
#include <mem/cmd_param-inl.h>
#include <cassert>
#include <cstdlib>
void Errorf(const char*, ...) {}
void Warningf(const char*, ...) {}
void Displayf(const char*, ...) {}
void Debugf(const char*, ...) {}
void* arts_malloc(std::size_t n) { return std::malloc(n); }
void arts_free(void* ptr) { std::free(ptr); }
i32 sym_6A8980;
asNetwork::asNetwork() : dplay_(nullptr), dp_lobby_(nullptr), player_id_(0), dp_connection_(nullptr),
    app_guid_(nullptr), recv_buffer_(nullptr), recv_buffer_size_(0), in_session_(false), in_lobby_(false),
    secure_(0), caps_(0), is_host_(false) {}
asNetwork::~asNetwork() { Logout(); }
static RosterMethods deviceMethods {};
static LobbyMethods lobbyMethods {};
static LegacyMethods legacyMethods {};
static IDirectPlay4A device {&deviceMethods};
static IDirectPlayLobby3A lobby {&lobbyMethods};
static IDirectPlay legacy {&legacyMethods};
static i32 devices, lobbies, roots, com, lookups, connects, closures, serial;
static i32 registrations, retired;
static int failure=-1;
static bool same(const GUID& a, const GUID& b) { return !std::memcmp(&a,&b,16); }
static u32 ARTS_STDCALL releaseDevice(IDirectPlay4A* p)
{
    assert(p==&device && devices>0);
    return --devices;
}
static u32 ARTS_STDCALL releaseLobby(IDirectPlayLobby3A* p)
{
    assert(p==&lobby && lobbies>0);
    return --lobbies;
}
static u32 ARTS_STDCALL releaseRoot(IDirectPlay* p)
{
    assert(p==&legacy && roots>0);
    return --roots;
}
static i32 ARTS_STDCALL factory(GUID* type, IDirectPlay** out, IUnknown* outer)
{
    assert(same(*type,DPSPGUID_MODEM) && !outer);
    if(failure==10) return -1;
    ++roots;
    *out=&legacy;
    return 0;
}
static i32 ARTS_STDCALL query(IDirectPlay* p,const GUID& type,void** out)
{
    assert(p==&legacy && roots==1 && same(type,IID_IDirectPlay4A));
    if(failure==11) return -1;
    ++devices;
    *out=&device;
    return 0;
}
extern "C" HMODULE ARTS_STDCALL LoadLibraryA(const char* name)
{
    assert(!std::strcmp(name,"DPLAYX.DLL"));
    ++lookups;
    return failure==1 ? nullptr : &legacy;
}
extern "C" HostProc ARTS_STDCALL GetProcAddress(HMODULE module,const char* name)
{
    assert(module==&legacy && !std::strcmp(name,"DirectPlayCreate"));
    return failure==2 ? nullptr : reinterpret_cast<HostProc>(&factory);
}
extern "C" HRESULT ARTS_STDCALL CoInitialize(void* reserved)
{
    assert(!reserved);
    if(failure==3) return -1;
    return com++!=0;
}
extern "C" void ARTS_STDCALL CoUninitialize() { assert(com>0); --com; }
extern "C" HRESULT ARTS_STDCALL CoCreateInstance(const GUID& cls,IUnknown* outer,u32 flags,
                                                 const GUID& type,void** out)
{
    assert(!outer && com>0 && flags==1 && !*out);
    if(failure==4) return -1;
    if(failure==5) return 0; // Faulty provider returned no object
    if(same(cls,CLSID_DirectPlay)) {
        assert(same(type,IID_IDirectPlay4A));
        *out=&device;
        ++devices;
    } else {
        assert(same(cls,CLSID_DirectPlayLobby) && same(type,IID_IDirectPlayLobby3A));
        *out=&lobby;
        ++lobbies;
    }
    return 0;
}
static i32 ARTS_STDCALL getSettings(IDirectPlayLobby3A*,u32 app,void* out,u32* n)
{
    assert(!app);
    if(!out) {
        assert(!*n);
        *n=failure==20 ? ~0u : 160;
        return i32(bufferTooSmall);
    }
    if(failure==21) return -1;
    auto* bytes=static_cast<u8*>(out);
    assert(*n==160);
    std::memset(bytes,0,160);
    bytes[0]=40;
    bytes[4]=failure==29 ? 1 : 2;
    u8* desc=bytes+(failure==22 ? 140 : 40);
    u8* profile=bytes+120;
    std::memcpy(bytes+8,&desc,4);
    std::memcpy(bytes+12,&profile,4);
    bytes[40]=failure==23 ? 79 : 80;
    bytes[44]=0x90;
    profile[0]=16;
    u8* name=bytes+(failure==24 ? 160 : 136);
    std::memcpy(profile+8,&name,4);
    std::memcpy(bytes+136,"Sample",7);
    if(failure==25) std::memset(bytes+136,'r',24);
    return 0;
}
static i32 ARTS_STDCALL changeSettings(IDirectPlayLobby3A*,u32 flags,u32 app,DPLCONNECTION* data)
{
    auto* bytes=reinterpret_cast<const u8*>(data);
    assert(flags==0 && app==0 && bytes[44]==0xd4 && bytes[80]==8);
    return failure==26 ? -1 : 0;
}
static i32 ARTS_STDCALL connect(IDirectPlayLobby3A*,u32 flags,const GUID& cls,void** result,void* outer)
{
    assert(!flags && !outer && same(cls,IID_IDirectPlay4A));
    if(failure==27) return -1;
    if(failure==28) return 0;
    *result=&device;
    ++devices;
    return 0;
}
static i32 ARTS_STDCALL closeSession(IDirectPlay4A* p) { assert(p==&device); ++closures; return 0; }
static i32 ARTS_STDCALL registerRow(IDirectPlay4A* p, DPID* id, DPNAME* name, void* event,
                                   void* row, u32 length, u32 flags)
{
    assert(p==&device && id && !*id && !event && row && length==180 && !flags);
    assert(name->size==16 && !std::strcmp(name->shortName,"Sample"));
    *id=0x1000+registrations++;
    return 0;
}
static i32 ARTS_STDCALL retireRow(IDirectPlay4A* p, DPID id)
{
    assert(p==&device && id==u32(0x1000+registrations-1));
    ++retired;
    return 0;
}
static i32 ARTS_STDCALL address(IDirectPlay4A*,DPID id,void* out,u32* n)
{
    assert(id==0);
    if(!out) { *n=failure==12?0:8; return i32(bufferTooSmall); }
    if(failure==13) return -1;
    assert(*n==8);
    std::memset(out,45,*n);
    return 0;
}
static i32 ARTS_STDCALL labels(IDirectPlayLobby3A*, decltype(&EnumModemAddress) callback,
                                const void* data,u32 bytes,void* context)
{
    assert(bytes==8 && static_cast<const char*>(data)[7]==45 && !context);
    const char names[]="Row 1\0Row 2\0Row 3\0Row 4\0Row 5\0Row 6\0";
    callback(DPAID_Phone,sizeof(names),names,nullptr);
    callback(DPAID_Modem,3,names,nullptr);
    assert(sym_6A8980==0);
    callback(DPAID_Modem,sizeof(names),names,nullptr);
    assert(sym_6A8980==5);
    return failure==14?-1:0;
}
static i32 ARTS_STDCALL compound(IDirectPlayLobby3A*,const LobbyElement* e,u32 count,void* out,u32* n)
{
    assert(same(e[0].type,DPAID_ServiceProvider) && e[0].size==16);
    auto& type=*static_cast<const GUID*>(e[0].value);
    if(same(type,DPSPGUID_IPX)) assert(count==1);
    else if(same(type,DPSPGUID_TCPIP)) assert(count==2 && same(e[1].type,DPAID_INet) && e[1].size==1);
    else if(same(type,DPSPGUID_MODEM)) {
        assert(count==3 && same(e[1].type,DPAID_Modem) && same(e[2].type,DPAID_Phone));
        assert(e[1].size==5 && !std::memcmp(e[1].value,"Row 5",5) && !e[2].size);
    } else {
        assert(same(type,DPSPGUID_SERIAL) && count==2 && same(e[1].type,DPAID_ComPort));
        const u32 expected[]={3,11,22,33,44};
        assert(e[1].size==20 && !std::memcmp(e[1].value,expected,20));
        ++serial;
    }
    if(!out) { *n=failure==30?0:65; return i32(bufferTooSmall); }
    assert(*n==65);
    if(failure==31) return -1;
    if(failure==32) { *n=66; return 0; }
    std::memset(out,71,65);
    return 0;
}
static i32 ARTS_STDCALL selectAddress(IDirectPlay4A*,void* data,u32 flags)
{
    assert(!flags && static_cast<u8*>(data)[64]==71);
    ++connects;
    return failure==33 ? -1 : 0;
}
int main()
{
    deviceMethods.Release=releaseDevice;
    deviceMethods.InitializeConnection=selectAddress;
    deviceMethods.GetPlayerAddress=address;
    deviceMethods.Close=closeSession;
    deviceMethods.CreatePlayer=registerRow;
    deviceMethods.DestroyPlayer=retireRow;
    lobbyMethods.Release=releaseLobby;
    lobbyMethods.GetConnectionSettings=getSettings;
    lobbyMethods.SetConnectionSettings=changeSettings;
    lobbyMethods.ConnectEx=connect;
    lobbyMethods.EnumAddress=labels;
    lobbyMethods.CreateCompoundAddress=compound;
    legacyMethods.QueryInterface=query;
    legacyMethods.Release=releaseRoot;
    asNetwork net;
    assert(!net.Initialize(8,0,5) && !net.InitializeLobby(8,0));
    assert(!lookups && !com);
    mem::cmd_param::set("dplay","1");
    for(failure=1;failure<=5;++failure) {
        assert(!net.Initialize(8,0,5) && !net.InitializeLobby(8,0));
        assert(!com && !devices && !lobbies);
    }
    assert(lookups==5);
    for(int iteration=0; iteration<20; ++iteration) {
        failure=0;
        for(int i=0;i<2;++i) {
            assert(net.Initialize(8,0,5) && net.InitializeLobby(8,0));
            assert(com==2 && devices==1 && lobbies==1);
        }
        for(failure=10;failure<=14;++failure) {
            assert(!net.QueryModems() && !sym_6A8980);
            assert(com==2 && devices==1 && lobbies==1 && !roots);
        }
        failure=0;
        assert(net.QueryModems() && sym_6A8980==5);
        NETCOMMPACK fields {2,11,22,33,44,4,{},{}};
        assert(!net.SetProtocol(-1,&fields) && !net.SetProtocol(4,&fields));
        for(int i=0;i<4;++i) assert(net.SetProtocol(i,i?&fields:nullptr));
        assert(serial==2*iteration+2);
        for(failure=30;failure<=33;++failure) assert(!net.SetProtocol(1,&fields));
        assert(connects==(iteration+1)*5);
        fields.dword14=5;
        std::memset(fields.char18,'A',40);
        assert(!net.SetProtocol(1,&fields) && !net.SetProtocol(2,&fields));
        for(failure=20;failure<=28;++failure) {
            assert(!net.JoinLobbySession() && !net.in_lobby_);
            assert(com==2 && devices==1 && lobbies==1);
        }
        failure=0;
        assert(net.JoinLobbySession() && net.is_host_ && net.dp_connection_);
        u8 row[180] {};
        assert(net.CreatePlayer(nullptr,row,sizeof(row)) && net.player_id_!=0);
        failure=29;
        assert(net.JoinLobbySession() && !net.is_host_ && net.in_session_);
        assert(net.player_id_==0 && net.CreatePlayer(nullptr,row,sizeof(row)));
        failure=4;
        net.Disconnect();
        assert(!net.dp_connection_ && !net.dplay_ && com==1 && !devices);
        assert(!net.in_lobby_ && !net.is_host_ && !net.player_id_);
        failure=0;
        net.Disconnect();
        assert(net.dplay_ && devices==1 && com==2);
        net.Logout(); net.Logout();
        assert(retired==iteration);
        assert(net.InitializeLobby(8,0) && net.JoinLobbySession() && net.CreatePlayer(nullptr,row,sizeof(row)));
        net.Logout(); net.Logout();
        assert(retired==iteration+1);
        assert(!com && !devices && !lobbies && !roots && closures==2*(iteration+1));
    }
}
"""
