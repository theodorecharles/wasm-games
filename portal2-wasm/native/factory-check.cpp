// Load the browser modules, including both sides of the game.
// Each must return its own singleton and reject every unrelated version.
#include <algorithm>
#include <clocale>
#include <deque>
#include <map>
#include <string>
#include <vector>
#include <dlfcn.h>
#include <cstdio>
#include <emscripten/emscripten.h>
#include "tier0/icommandline.h"
#include "filesystem.h"
#include "gametrace.h"
#include "cmodel.h"
#include "vphysics_interface.h"
#include "vcollide.h"
#include "vphysics/player_controller.h"
#include "vcollide_parse.h"
#include "bspfile.h"
#include "worldsize.h"
#include "world-mesh.h"
#include "icvar.h"
#include "materialsystem/imaterialsystem.h"
#include "materialsystem/imaterial.h"
#include "materialsystem/ishadersystem.h"
#include "materialsystem/materialsystem_config.h"
#include "appframework/ilaunchermgr.h"
#include "engine_launcher_api.h"
#include "browser-host.h"
#include "inputsystem/iinputsystem.h"
#include <cstring>
#include "cdll_int.h"
#include "eiface.h"
#include "dt_recv.h"
#include "client_class.h"
#include "server_class.h"
#include "vscript/ivscript.h"
#include "tier1/checksum_crc.h"
#include "tier1/utlstring.h"
#include "localization.inc"

namespace {
struct Base {
    virtual int invoke(int x) { return x-1; }
    int square(int x) const { return x*x; }
};
struct Derived : Base {
    int offset=12;
    int invoke(int x) override { return x+offset; }
};
int triple(int x) { return x*3; }
__attribute__((noinline)) bool invokeBinding(ScriptBindingFunc_t call,ScriptFunctionBindingStorageType_t ptr,void *obj,int expected) {
    ScriptVariant_t arg(5), result;
    return call(ptr,obj,&arg,1,&result) && result.m_type==FIELD_INTEGER && int(result)==expected;
}
using Factory=void *(*)(const char *,int *);
IPhysics *physics=nullptr;
using DrawCheck=int (*)(unsigned char *);
DrawCheck drawCheck=nullptr;
using ReadRoom=int (*)(IFileSystem *,const char *,RoomMesh *,const float *,LightDesc_t *);
using OpenRoom=int (*)(IFileSystem *,RoomMesh *,int);
using DrawRoom=int (*)(const float *,const float *,int,int,unsigned char *);
using RoomActors=int (*)(const char *,const float *,RoomMesh *);
RoomActors roomActors=nullptr;
ReadRoom readRoom=nullptr;
OpenRoom openRoom=nullptr;
DrawRoom drawRoom=nullptr;
void (*closeRoom)()=nullptr;
IFileSystem *files=nullptr;
ICvar *variables=nullptr;
IBaseClientDLL *client=nullptr;
IServerGameDLL *server=nullptr;
IScriptManager *scripts=nullptr;
IAppSystem *engineConsole=nullptr;
IInputSystem *inputSystem=nullptr;
IMaterialSystem *materialSystem=nullptr;
IAppSystem *shaderManager=nullptr;
IEngineAPI *launcher=nullptr;
IBrowserHost *browserHost=nullptr;
bool engineConnected=false;
IAppSystem *windowMgr=nullptr;
IAppSystem *(*windowFactory)()=nullptr;
int (*presentCheck)()=nullptr;
using ReadLump=int(*)(IFileSystem *,const char *,char *,int,int);
using EntityClasses=int(*)(const char *,char *,int);
ReadLump readLump=nullptr;
EntityClasses entityClasses=nullptr;
char entities[1024*1024];
using FontLine=int(*)(unsigned char *,int,int);
IAppSystem *surface=nullptr;
IAppSystem *gui=nullptr;
FontLine fontLine=nullptr;
unsigned char input[1024*1024];
char route[8192];
unsigned routeLength;
void RecordCampaignMap(const char *map) {
    if(!map || strncmp(map,"sp_",3)) return;
    const size_t length=strlen(map);
    if(routeLength+length+2>sizeof(route)) return;
    memcpy(route+routeLength,map,length);
    routeLength+=length;
    route[routeLength++]='\n';
    route[routeLength]='\0';
}
struct Library {
    const char *path;
    const char *version;
};
constexpr Library targets[]={
#include "targets.inc"
};
Factory services[sizeof(targets)/sizeof(targets[0])]={};
void *findService(const char *version,int *rc) {
    if(!strcmp(version,LOCALIZE_INTERFACE_VERSION)) {
        if(rc) *rc=0;
        return static_cast<ILocalize *>(&translations);
    }
    if(windowMgr && !strcmp(version,"SDLMgrInterface001")) {
        if(rc) *rc=0;
        return windowMgr;
    }
    // VGUI exposes IMatSystemSurface through its ISurface instance.
    if(surface && !strcmp(version,MAT_SYSTEM_SURFACE_INTERFACE_VERSION)) {
        auto *result=surface->QueryInterface(version);
        if(rc) *rc=result?0:1;
        return result;
    }
    if(auto *obj=CreateInterface(version,rc)) return obj;
    for(auto create:services) if(create) {
        if(auto *obj=create(version,rc)) return obj;
    }
    return nullptr;
}
}

extern "C" EMSCRIPTEN_KEEPALIVE int verify_bindings() {
    Derived obj;
    Base *base=&obj;
    return invokeBinding(ScriptCreateBinding(&triple),ScriptConvertFreeFuncPtrToVoid(&triple),nullptr,15)
        && invokeBinding(ScriptCreateBinding(base,&Base::square),ScriptConvertFuncPtrToVoid(&Base::square),base,25)
        && invokeBinding(ScriptCreateBinding(base,&Base::invoke),ScriptConvertFuncPtrToVoid(&Base::invoke),base,17);
}

extern "C" EMSCRIPTEN_KEEPALIVE int verify_factories() {
    int count=0;
    IShaderDLLInternal *shaderLibs[3]={};
    int libraries=0;
    for(auto &row:targets) {
        void *lib=dlopen(row.path,RTLD_NOW | RTLD_LOCAL);
        if(!lib) {printf("Cannot load %s: %s\n",row.path,dlerror());return -1;}
        auto create=reinterpret_cast<Factory>(dlsym(lib,"CreateInterface"));
        if(!create) {printf("No factory for %s\n",row.path);return -2;}
        services[count]=create;
        int rc=-1;
        void *instance=create(row.version,&rc);
        if(rc!=0 || !instance || instance!=create(row.version,nullptr)) {
            printf("Invalid factory result for %s (%d)\n",row.version,rc);
            return -3;
        }
        if(create("UnavailableBrowserInterface000",&rc) || rc==0) return -4;
        if(!strcmp(row.path,"materialsystem.wasm")) materialSystem=static_cast<IMaterialSystem *>(instance);
        if(!strcmp(row.path,"shaderapidx9.wasm")) {
            shaderManager=static_cast<IAppSystem *>(instance);
            windowFactory=reinterpret_cast<IAppSystem *(*)()>(dlsym(lib,"portal2_window"));
            presentCheck=reinterpret_cast<int (*)()>(dlsym(lib,"portal2_present_check"));
            if(!windowFactory || !presentCheck) return -15;
            drawCheck=reinterpret_cast<DrawCheck>(dlsym(lib,"portal2_draw_check"));
            openRoom=reinterpret_cast<OpenRoom>(dlsym(lib,"portal2_open_room"));
            drawRoom=reinterpret_cast<DrawRoom>(dlsym(lib,"portal2_draw_room"));
            closeRoom=reinterpret_cast<void (*)()>(dlsym(lib,"portal2_close_room"));
            if(!drawCheck || !openRoom || !drawRoom || !closeRoom) return -12;
        }
        if(!strcmp(row.path,"vphysics.wasm")) physics=static_cast<IPhysics *>(instance);
        if(!count) files=static_cast<IFileSystem *>(instance);
        if(!strcmp(row.path,"vgui2.wasm")) gui=static_cast<IAppSystem *>(instance);
        if(!strcmp(row.path,"vguimatsurface.wasm")) {
            surface=static_cast<IAppSystem *>(instance);
            fontLine=reinterpret_cast<FontLine>(dlsym(lib,"portal2_font_line"));
        }
        if(!strcmp(row.path,"client.wasm")) client=static_cast<IBaseClientDLL *>(instance);
        if(!strcmp(row.path,"server.wasm")) {
            server=static_cast<IServerGameDLL *>(instance);
            roomActors=reinterpret_cast<RoomActors>(dlsym(lib,"portal2_room_entities"));
            if (!roomActors) return -14;
        }
        if(!strcmp(row.path,"server.wasm"))
            entityClasses=reinterpret_cast<EntityClasses>(dlsym(lib,"portal2_entity_classes"));
        if(!strcmp(row.path,"vscript.wasm")) scripts=static_cast<IScriptManager *>(instance);
        if(!strcmp(row.path,"engine.wasm")) {
            launcher=static_cast<IEngineAPI *>(instance);
            readRoom=reinterpret_cast<ReadRoom>(dlsym(lib,"portal2_read_room"));
            if(!readRoom) return -13;
            readLump=reinterpret_cast<ReadLump>(dlsym(lib,"portal2_read_lump"));
            browserHost=static_cast<IBrowserHost *>(create(BROWSER_HOST_VERSION,nullptr));
            if(!browserHost) return -30;
            engineConsole=static_cast<IAppSystem *>(create("BrowserEngineConsole001",nullptr));
            if(!engineConsole) return -8;
            auto *video=create("VBik001",&rc);
            if(!video || rc!=0 || video!=create("VBik001",nullptr)) return -6;
            printf("Resolved VBik001 in %s\n",row.path);
        }
        if(!strcmp(row.path,"inputsystem.wasm")) {
            inputSystem=static_cast<IInputSystem *>(instance);
            const ButtonCode_t codes[]={KEY_W,KEY_SPACE,KEY_E,MOUSE_LEFT,MOUSE_RIGHT,JOYSTICK_BUTTON(0,0)};
            for(auto code:codes) {
                const char *name=inputSystem->ButtonCodeToString(code);
                if(!name || !*name || inputSystem->StringToButtonCode(name)!=code) return -7;
                printf("Input binding %s = %d\n",name,code);
            }
        }
        // The base library and both shader libraries all export ShaderDLL004.
        // Each must return its own dictionary despite the shared version.
        if(auto *libShaders=static_cast<IShaderDLLInternal *>(create(SHADER_DLL_INTERFACE_VERSION,nullptr))) {
            if(libraries>=3) return -16;
            for(int i=0;i<libraries;i++) if(libShaders==shaderLibs[i]) return -17;
            shaderLibs[libraries++]=libShaders;
            printf("Shader library %s registered %d shaders\n",row.path,libShaders->ShaderCount());
        }
        for(auto &other:targets) {
            if(strcmp(row.version,other.version) && strcmp(other.version,SHADER_DLL_INTERFACE_VERSION)
                && create(other.version,nullptr)) {
                printf("Crossed factory registration: %s / %s\n",row.path,other.version);
                return -5;
            }
        }
        printf("Resolved %s in %s\n",row.version,row.path);
        ++count;
    }
    return libraries==3 ? count : -18;
}

// These linked lists are populated by static constructors inside each DLL.
// A valid CreateInterface response alone cannot prove those constructors ran.
extern "C" EMSCRIPTEN_KEEPALIVE int check_classes() {
    if(!client || !server) return -1;
    auto *first=client->GetAllClasses();
    unsigned total=0, received=0, matched=0, mismatched=0;
    bool player=false, portal=false;
    for(auto *c=first;c;c=c->m_pNext)
        if(++received>4096 || !c->GetName() || !c->m_pRecvTable) return -2;
    for(auto *s=server->GetAllServerClasses();s;s=s->m_pNext) {
        if(++total>4096 || !s->GetName() || !s->m_pTable) return -3;
        for(auto *c=first;c;c=c->m_pNext) {
            // Match CBaseClientState::FindClientClass and LinkClasses.
            // In the supplied build CWorld uses DT_WORLD and DT_World.
            if(Q_stricmp(s->GetName(),c->GetName())) continue;
            const char *table=s->m_pTable->GetName();
            if(!table || !c->m_pRecvTable->GetName()) return -4;
            if(Q_stricmp(table,c->m_pRecvTable->GetName())) {
                printf("Table mismatch on %s: %s / %s\n",s->GetName(),table,c->m_pRecvTable->GetName());
                ++mismatched;
                break;
            }
            if(!strcmp(table,"DT_Portal_Player")) player=true;
            if(!strcmp(table,"DT_Prop_Portal")) portal=true;
            ++matched;
            break;
        }
    }
    printf("Registered %u server and %u client classes, %u matching network tables\n",total,received,matched);
    if(mismatched || total!=matched) return -4;
    return player && portal ? static_cast<int>(matched) : -5;
}

extern "C" EMSCRIPTEN_KEEPALIVE unsigned char *input_buffer() {return input;}
extern "C" EMSCRIPTEN_KEEPALIVE char *entity_buffer() {return entities;}
static int start_display(bool test) {
    if(!windowFactory || windowMgr) return -10;
    windowMgr=windowFactory();
    if(!windowMgr || !windowMgr->Connect(findService) || windowMgr->Init()!=INIT_OK) return -11;
    if(windowMgr->QueryInterface("SDLMgrInterface001")!=windowMgr) return -12;
    return test?presentCheck():1;
}
extern "C" EMSCRIPTEN_KEEPALIVE int check_rendering() {
    return drawCheck ? drawCheck(input) : -10;
}
#include "model-runtime.inc"
#include "material-room.inc"
extern "C" EMSCRIPTEN_KEEPALIVE int load_room(float x,float y,float z,int upload) {
    const float eye[]={x,y,z};
    if(retainedRoom) return -20;
    auto *mesh=new RoomMesh();
    int status=roomActors(entities,eye,mesh);
    if(status>0) status=readRoom(files,"maps/sp_a1_intro1.bsp",mesh,eye,roomLights);
    if(status>0 && upload) {
        const int checked=models.load(*mesh);
        if(checked<0) status=checked-300;
    }
    if(status>0) {
        // Mode 2 compares both renderers. Mode 3 draws only through Source.
        status=openRoom(files,mesh,upload==3?0:upload);
        if(status>0) {
            snprintf(reinterpret_cast<char *>(input),sizeof(input),
                "{\"triangles\":%d,\"faces\":%d,\"materials\":%d,\"samples\":%d,\"texels\":%d,\"props\":%d,\"brushes\":%d,\"animated\":%d,\"lights\":%d}",
                mesh->points/3,mesh->faces,mesh->materials,mesh->samples,status,mesh->props,mesh->brushes,mesh->animated,mesh->lights);
        } else status-=100;
    }
    if(status>0 && (upload==2 || upload==3)) retainedRoom=mesh;
    else delete mesh;
    return status;
}
extern "C" EMSCRIPTEN_KEEPALIVE int draw_room(float x,float y,float z,float yaw,float pitch,
        int width,int height,int capture) {
    if(width<1 || height<1 || (capture && (width>640 || height>360))) return -3;
    const float eye[]={x,y,z,float(width)/height};
    const float a=DEG2RAD(yaw),b=DEG2RAD(pitch);
    const float look[]={cosf(a)*cosf(b),sinf(a)*cosf(b),-sinf(b),4.f/3.f};
    return drawRoom(eye,look,width,height,capture ? input : nullptr);
}
#include "room-walk.inc"
extern "C" EMSCRIPTEN_KEEPALIVE void release_room() {
    models.release();
    roomMaterials.release();
    delete retainedRoom;
    retainedRoom=nullptr;
    openingView.close();
    closeRoom();
}
#include "physics-check.inc"
#include "level-physics.inc"
extern "C" EMSCRIPTEN_KEEPALIVE int check_font() {
    if(!surface || !fontLine || (!engineConnected && !surface->Connect(findService))) return -6;
    const int advance=fontLine(input,384,64);
    if(!engineConnected) surface->Disconnect();
    return advance;
}
extern "C" EMSCRIPTEN_KEEPALIVE int check_archive(unsigned size, unsigned expected) {
    auto file=files->Open(reinterpret_cast<const char *>(input),"rb","GAME");
    if(!file) return -1;
    if(files->Size(file)!=size) { files->Close(file);return -2; }
    CRC32_t crc;
    CRC32_Init(&crc);
    for(unsigned left=size;left;) {
        const int n=files->Read(input,left>sizeof(input)?sizeof(input):left,file);
        if(n<=0 || unsigned(n)>left) { files->Close(file);return -3; }
        CRC32_ProcessBuffer(&crc,input,n);
        left-=n;
    }
    files->Close(file);
    CRC32_Final(&crc);
    return crc==expected ? 1 : -4;
}
extern "C" EMSCRIPTEN_KEEPALIVE int inspect_level(int parse) {
    if(!readLump || !entityClasses) return -10;
    if(parse) return entityClasses(entities,reinterpret_cast<char *>(input),sizeof(input));
    return readLump(files,reinterpret_cast<const char *>(input),entities,sizeof(entities),LUMP_ENTITIES);
}
// Establish the initial swap chain and device state before loading any
// map lightmaps. Allocations preceding the first swap lose their contents.
static bool startSwapChain(int width,int height) {
    materialSystem->BeginFrame(0);
    if(!materialSystem->IsInFrame()) return false;
    // First use of StudioRender creates its glint render target. Finish
    // any render-target resets before loading hardware meshes and lightmaps.
    models.studio->BeginFrame();
    auto *ctx=materialSystem->GetRenderContext();
    ctx->BeginRender();
    ctx->SetRenderTarget(nullptr);
    ctx->Viewport(0,0,width,height);
    ctx->ClearColor4ub(9,13,16,255);
    ctx->ClearBuffers(true,true,true);
    ctx->EndRender();
    ctx->Release();
    models.studio->EndFrame();
    materialSystem->EndFrame();
    materialSystem->SwapBuffers();
    return !materialSystem->IsInFrame();
}
extern "C" EMSCRIPTEN_KEEPALIVE int mount_campaign(int graphics,int trace) {
    if(!files) return -1;
    // The GL bridge has no D3D vertex samplers. Select the engine's
    // software morph path rather than requesting hardware morph shaders.
    CommandLine()->CreateCmdLine("portal2 -game portal2 -language english -windowed -small -noasync -disallowhwmorph -browser-init-only -minmemory -threads 1 -nominidumps -noip -NoQueuedPacketThread");
    if(trace&1) CommandLine()->AppendParm("-browser-trace",nullptr);
    if(trace&2) CommandLine()->AppendParm("-browser-audio-check",nullptr);
    variables=static_cast<ICvar *>(CreateInterface(CVAR_INTERFACE_VERSION,nullptr));
    if(!variables || !variables->Connect(CreateInterface)) return -8;
    if(variables->Init()!=INIT_OK) {variables->Disconnect();return -9;}
    if(!files->Connect(CreateInterface)) {
        variables->Shutdown();variables->Disconnect();return -2;
    }
    if(files->Init()!=INIT_OK) {
        files->Disconnect();variables->Shutdown();variables->Disconnect();return -3;
    }
    files->AddSearchPath("/portal2","GAME",PATH_ADD_TO_TAIL);
    files->AddSearchPath("/platform","GAME",PATH_ADD_TO_TAIL);
    files->AddSearchPath("/platform","PLATFORM",PATH_ADD_TO_TAIL);
    // The mod's writable config is an ephemeral in-memory mount.
    files->AddSearchPath("/userdata","DEFAULT_WRITE_PATH",PATH_ADD_TO_HEAD);
    files->MarkPathIDByRequestOnly("DEFAULT_WRITE_PATH",true);
    files->AddSearchPath("/userdata","MOD",PATH_ADD_TO_HEAD);
    files->MarkPathIDByRequestOnly("MOD",true);
    files->AddSearchPath("/update","GAME",PATH_ADD_TO_HEAD);
    // Source tests save names through the unqualified GAME path as well
    // as DEFAULT_WRITE_PATH. Installed content keeps precedence.
    if(graphics==2) files->AddSearchPath("/userdata","GAME",PATH_ADD_TO_TAIL);
    if(graphics) {
        const int display=start_display(graphics==2);
        if(display!=1) return display-100;
        if(!materialSystem || !shaderManager || !launcher) return -20;
        materialSystem->SetShaderAPI("shaderapidx9");
        if(materialSystem->QueryInterface("ShaderDeviceMgr001")!=shaderManager) return -21;
        if(!inputSystem || !inputSystem->Connect(findService)) return -34;
        if(inputSystem->Init()!=INIT_OK) return -35;
        printf("Started input system\n");
        if(!materialSystem->Connect(findService)) return -22;
        if(!launcher->Connect(findService)) return -23;
        engineConnected=true;
        if(materialSystem->Init()!=INIT_OK) return -24;
        const int count=materialSystem->ShaderCount();
        printf("Material system resolved %d shaders\n",count);
        if(count!=126) return -27;
        IShader *list[126]={};
        if(materialSystem->GetShaders(0,126,list)!=count) return -28;
        const char *required[]={"LightmappedGeneric","VertexLitGeneric","Portal_DX90","PortalRefract_dx9"};
        for(const char *name:required) {
            bool present=false;
            for(auto *s:list) if(s && !V_stricmp(s->GetName(),name)) present=true;
            if(!present) {printf("Missing material shader %s\n",name);return -29;}
        }
        const int adapters=materialSystem->GetDisplayAdapterCount();
        if(adapters!=1) return -25;
        const int modes=materialSystem->GetModeCount(0);
        if(modes<=0) return -26;
        auto *sdl=static_cast<ILauncherMgr *>(windowMgr);
        uint w=0,h=0;
        sdl->DisplayedSize(w,h);
        if(w<1 || h<1 || !sdl->GetWindowRef()) return -30;
        char width[16],height[16];
        snprintf(width,sizeof(width),"%u",w);
        snprintf(height,sizeof(height),"%u",h);
        if(graphics==2) CommandLine()->AppendParm("-browser-game",nullptr);
        CommandLine()->AppendParm("-width",width);
        CommandLine()->AppendParm("-height",height);
        if(!translations.Connect(findService) || translations.Init()!=INIT_OK) return -51;
        const int language=loadMenuLanguage();
        if(language!=1) return language;
        if(!gui || !gui->Connect(findService)) return -52;
        if(!surface || !surface->Connect(findService)) return -53;
        if(gui->Init()!=INIT_OK) return -54;
        if(surface->Init()!=INIT_OK) return -55;
        printf("Started VGUI and material surface\n");
        StartupInfo_t startup={};
        startup.m_pBaseDirectory="/";
        startup.m_pInitialMod="portal2";
        startup.m_pInitialGame="portal2";
        // Desktop GL cache entries refer to driver-specific shader pairs.
        // The WebGL translator compiles the combinations it actually sees.
        if(auto *autocache=variables->FindVar("mat_autoload_glshaders")) autocache->SetValue(0);
        if(!launcher->SetStartupInfo(startup)) return -36;
        printf("Configured engine startup for %s\n",startup.m_pInitialMod);
        if(launcher->Init()!=INIT_OK) return -37;
        if(graphics==2 && !browserHost->CheckServices()) return -60;
        printf("Engine startup completed\n");
        int actualWidth=0,actualHeight=0;
        materialSystem->GetBackBufferDimensions(actualWidth,actualHeight);
        if(actualWidth!=int(w) || actualHeight!=int(h)) {
            printf("Engine mode %dx%d, expected %ux%u\n",actualWidth,actualHeight,w,h);
            return -31;
        }
        materialSystem->SetThreadMode(MATERIAL_SINGLE_THREADED);
        const int modelStatus=models.start();
        if(modelStatus!=1) return modelStatus;
        if(!startSwapChain(w,h)) return -33;
        printf("Selected %ux%u mode\n",w,h);
        printf("Connected Portal 2 engine, material system, ShaderAPI and SDL (%d adapter, %d modes)\n",adapters,modes);
    } else {
        if(!engineConsole->Connect(CreateInterface) || engineConsole->Init()!=INIT_OK) return -10;
    }
    if(!variables->FindVar("developer")) return -11;
    return 1;
}
// Exercise the standard frame lifecycle, including the actual swap chain.
// The worker reads the browser's default framebuffer after each swap.
extern "C" EMSCRIPTEN_KEEPALIVE int present_frame(int alternate,int width,int height) {
    if(!engineConnected || !materialSystem) return -1;
    int w=0,h=0;
    materialSystem->GetBackBufferDimensions(w,h);
    if(w!=width || h!=height) return -2;
    IMaterial *wall=nullptr;
    int tw=0,th=0;
    if(alternate==2) {
        wall=materialSystem->FindMaterial("motel/hotel_interior_walls001",TEXTURE_GROUP_WORLD);
        if(IsErrorMaterial(wall)) return -5;
        tw=wall->GetMappingWidth();
        th=wall->GetMappingHeight();
        const char *shader=wall->GetShaderName();
        printf("Wall shader %s, base %dx%d\n",shader,tw,th);
        if(!shader || !V_stristr(shader,"LightmappedGeneric") || tw<1 || th<1) return -6;
    }
    materialSystem->BeginFrame(1.f/60);
    if(!materialSystem->IsInFrame()) return -3;
    auto *context=materialSystem->GetRenderContext();
    context->BeginRender();
    context->SetRenderTarget(nullptr);
    context->Viewport(0,0,w,h);
    context->ClearColor4ub(alternate?255:0,alternate?0:255,alternate?255:0,255);
    context->ClearBuffers(true,true,true);
    if(wall) {
        context->BindLightmapPage(MATERIAL_SYSTEM_LIGHTMAP_PAGE_WHITE);
        context->DrawScreenSpaceRectangle(wall,0,0,w,h,0,0,tw-1,th-1,tw,th);
    }
    context->EndRender();
    context->Release();
    materialSystem->EndFrame();
    materialSystem->SwapBuffers();
    return materialSystem->IsInFrame()?-4:1;
}
extern "C" EMSCRIPTEN_KEEPALIVE int read_campaign(int removeUpdate) {
    if(removeUpdate && !files->RemoveSearchPath("/update","GAME")) return -4;
    auto file=files->Open("scripts/vscripts/transitions/sp_transition_list.nut","rb","GAME");
    if(!file) return -5;
    const unsigned size=files->Size(file);
    const int n=(size>0 && size<=sizeof(input)) ? files->Read(input,size,file) : -6;
    files->Close(file);
    return n==int(size)?n:-7;
}
extern "C" EMSCRIPTEN_KEEPALIVE int run_campaign(int bytes) {
    if(!scripts || bytes<=0 || size_t(bytes)>=sizeof(input) || memchr(input,0,bytes)) return -1;
    input[bytes]=0;
    if(!scripts->Connect(CreateInterface)) return -2;
    if(scripts->Init()!=INIT_OK) {scripts->Disconnect();return -3;}
    IScriptVM *vm=scripts->CreateVM(SL_SQUIRREL);
    int result=-4;
    if(vm) {
        routeLength=0;
        ScriptRegisterFunction(vm,RecordCampaignMap,"Record a map from the campaign transition script");
        if(vm->Run(reinterpret_cast<const char *>(input))==SCRIPT_DONE &&
           vm->Run("foreach (map in MapPlayOrder) { RecordCampaignMap(map); }")==SCRIPT_DONE) {
            memcpy(input,route,routeLength);
            result=routeLength;
        } else result=-5;
        scripts->DestroyVM(vm);
    }
    scripts->Shutdown();
    scripts->Disconnect();
    return result;
}
extern "C" EMSCRIPTEN_KEEPALIVE int start_host() {
    return engineConnected && physicsReady && browserHost && browserHost->Load();
}
extern "C" EMSCRIPTEN_KEEPALIVE int host_frame() {
    return engineConnected && browserHost ? browserHost->Frame() : -1;
}
extern "C" EMSCRIPTEN_KEEPALIVE int read_game_audio(int frames) {
    if(!engineConnected || !browserHost || frames<1 || frames>8192) return -1;
    return browserHost->ReadAudio(input,frames);
}
extern "C" EMSCRIPTEN_KEEPALIVE int game_input(int buttons,int dx,int dy) {
    return engineConnected && browserHost && browserHost->Controls(buttons,dx,dy);
}
extern "C" EMSCRIPTEN_KEEPALIVE int game_view() {
    static float view[6];
    if(!engineConnected || !browserHost || !browserHost->View(view)) return 0;
    return reinterpret_cast<int>(view);
}
extern "C" EMSCRIPTEN_KEEPALIVE int start_intro(int mode) {
    return engineConnected && browserHost && browserHost->Begin(mode);
}
extern "C" EMSCRIPTEN_KEEPALIVE int save_game() {
    return engineConnected && browserHost ? browserHost->Save() : -1;
}
extern "C" EMSCRIPTEN_KEEPALIVE int intro_tick() {
    return engineConnected && browserHost ? browserHost->IntroTick() : -1;
}
extern "C" EMSCRIPTEN_KEEPALIVE int unmount_campaign() {
    if(engineConnected && browserHost) browserHost->Unload();
    models.shutdown();
    if (physicsReady) {physics->Shutdown();physics->Disconnect();physicsReady=false;}
    if(engineConnected) {
        launcher->Shutdown();
        surface->Shutdown();
        gui->Shutdown();
        translations.Shutdown();
        materialSystem->Shutdown();
        inputSystem->Shutdown();
        launcher->Disconnect();
        surface->Disconnect();
        gui->Disconnect();
        translations.Disconnect();
        materialSystem->Disconnect();
        inputSystem->Disconnect();
        engineConnected=false;
    } else {
        engineConsole->Shutdown();
        engineConsole->Disconnect();
    }
    if(windowMgr) {
        windowMgr->Shutdown();
        windowMgr->Disconnect();
        windowMgr=nullptr;
    }
    // Search path removal does not destroy the VPK stores. Each store owns
    // the open file handles for the split archives it read.
    CUtlVector<CUtlString> packs,remaining;
    files->GetVPKFileNames(packs);
    for(int i=packs.Count()-1;i>=0;--i) files->RemoveVPKFile(packs[i].String());
    files->GetVPKFileNames(remaining);
    files->RemoveAllSearchPaths();
    files->Shutdown();
    files->Disconnect();
    variables->Shutdown();
    variables->Disconnect();
    return remaining.Count() ? -1 : packs.Count();
}
