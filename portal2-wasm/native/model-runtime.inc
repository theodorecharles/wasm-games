// The renderer, studio cache and model cache have circular interface
// dependencies. Connect them all before initializing their data stores.
#include "datacache/idatacache.h"
#include "datacache/imdlcache.h"
#include "istudiorender.h"
#include "studio.h"

namespace {
struct ModelRuntime {
    IAppSystem *systems[3]={};
    IMDLCache *cache=nullptr;
    IStudioRender *studio=nullptr;
    int connected=0,initialized=0;
    MDLHandle_t handles[64];
    int count=0;
    void release() {
        for(int i=0;i<count;i++) if(handles[i]!=MDLHANDLE_INVALID) cache->Release(handles[i]);
        count=0;
    }
    void shutdown() {
        release();
        while(initialized) systems[--initialized]->Shutdown();
        while(connected) systems[--connected]->Disconnect();
        cache=nullptr;
        studio=nullptr;
    }
    int start() {
        if(connected || initialized) return -40;
        systems[0]=static_cast<IDataCache *>(findService(DATACACHE_INTERFACE_VERSION,nullptr));
        systems[1]=cache=static_cast<IMDLCache *>(findService(MDLCACHE_INTERFACE_VERSION,nullptr));
        systems[2]=studio=static_cast<IStudioRender *>(findService(STUDIO_RENDER_INTERFACE_VERSION,nullptr));
        for(;connected<3;connected++) {
            if(!systems[connected] || !systems[connected]->Connect(findService)) {
                int status=-41-connected;
                shutdown();
                return status;
            }
        }
        for(;initialized<3;initialized++) {
            if(systems[initialized]->Init()!=INIT_OK) {
                int status=-44-initialized;
                shutdown();
                return status;
            }
        }
        cache->SetAsyncLoad(MDLCACHE_STUDIOHWDATA,false);
        cache->SetAsyncLoad(MDLCACHE_VERTEXES,false);
        cache->SetAsyncLoad(MDLCACHE_ANIMBLOCK,false);
        StudioRenderConfig_t config={};
        studio->GetCurrentConfig(config);
        config.drawEntities=1;
        config.bFlex=true;
        config.bEyes=true;
        config.bTeeth=true;
        studio->UpdateConfig(config);
        printf("Started data cache, MDL cache and StudioRender\n");
        return 1;
    }
    int draw(IMatRenderContext *ctx,const RoomMesh &room,const MaterialLightingState_t *lights,
             const Vector &origin,const Vector &right,const Vector &up,const Vector &forward) {
        if(!count || count!=room.instances) return -1;
        cache->BeginLock();
        studio->BeginFrame();
        studio->SetViewState(origin,right,up,forward);
        int triangles=0;
        for(int i=0;i<count;i++) {
            if(handles[i]==MDLHANDLE_INVALID) continue;
            const auto &obj=room.actors[i];
            DrawModelInfo_t info={};
            info.m_pStudioHdr=cache->GetStudioHdr(handles[i]);
            info.m_pHardwareData=cache->GetHardwareData(handles[i]);
            if(!info.m_pStudioHdr || !info.m_pHardwareData || !info.m_pHardwareData->m_pLODs) {
                triangles=-2;
                break;
            }
            info.m_Skin=obj.skin;
            info.m_Lod=info.m_pHardwareData->m_RootLOD;
            info.m_LightingState=lights[i];
            ctx->SetLightingState(lights[i]);
            studio->SetAmbientLightColors(lights[i].m_vecAmbientCube);
            studio->SetLocalLights(lights[i].m_nLocalLightCount,lights[i].m_pLocalLightDesc);
            matrix3x4_t transform;
            AngleMatrix(QAngle(obj.angles[0],obj.angles[1],obj.angles[2]),
                        Vector(obj.pos[0],obj.pos[1],obj.pos[2]),transform);
            studio->DrawModelStaticProp(info,transform,STUDIORENDER_DRAW_ENTIRE_MODEL|STUDIORENDER_SKIP_DECALS);
            triangles+=info.m_pHardwareData->m_pLODs[info.m_Lod].m_NumFaces;
        }
        studio->EndFrame();
        cache->EndLock();
        cache->MarkFrame();
        return triangles;
    }
    int load(const RoomMesh &room) {
        if(initialized!=3 || count || room.instances<1 || room.instances>64) return -1;
        count=room.instances;
        for(int i=0;i<count;i++) handles[i]=MDLHANDLE_INVALID;
        int models=0,rigid=0,vertices=0,meshes=0;
        cache->BeginLock();
        int result=1;
        for(int i=0;i<room.instances && result==1;i++) {
            const auto &obj=room.actors[i];
            if(obj.brush) continue;
            const auto handle=cache->FindMDL(obj.path);
            if(handle==MDLHANDLE_INVALID) {result=-2;break;}
            auto *hdr=cache->GetStudioHdr(handle);
            if(!hdr || memcmp(&hdr->id,"IDST",4) || hdr->version!=STUDIO_VERSION ||
               cache->IsErrorModel(handle) || hdr->numbones<1) result=-3;
            else if(hdr->numbones==1) {
                auto *vvd=cache->GetVertexData(handle);
                if(!vvd || vvd->checksum!=hdr->checksum || vvd->numLODs<1 ||
                   vvd->numLODVertexes[0]<1) result=-4;
                else {
                    vertices+=vvd->numLODVertexes[0];
                    rigid++;
                    auto *hw=cache->GetHardwareData(handle);
                    if(!hw || !hw->m_pLODs || hw->m_NumLODs<1 || hw->m_NumStudioMeshes<1) result=-5;
                    else meshes+=hw->m_NumStudioMeshes;
                }
            }
            if(result<0) printf("MDL cache failed %d on %s\n",result,obj.path);
            if(result==1 && hdr->numbones==1) handles[i]=handle;
            else cache->Release(handle);
            ++models;
        }
        cache->EndLock();
        printf("MDL cache %d models, %d rigid, %d vertices, %d GPU meshes\n",models,rigid,vertices,meshes);
        return result;
    }
};
ModelRuntime models;
}
