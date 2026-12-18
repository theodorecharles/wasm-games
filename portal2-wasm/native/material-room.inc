// A second renderer for the inspection mesh. This path uses only Source's
// render context, material bindings and dynamic mesh API.
#include "materialsystem/imesh.h"
#include "materialsystem/imaterialsystemhardwareconfig.h"

namespace {
RoomMesh *retainedRoom=nullptr;
LightDesc_t roomLights[64];
Vector pointOf(const RoomVertex &v) {return Vector(v.xyz[0],v.xyz[1],v.xyz[2]);}

// Rank nearby surface lights at each rigid model's lighting position. The browser
// device limits how many individual lights the vertex shader can receive.
// Fold the weaker contributions into the six directional ambient samples.
void lightRigidModel(MaterialLightingState_t &state,const RoomInstance &model,
                     const RoomMesh &room,int capacity) {
    auto &origin=state.m_vecLightingOrigin;
    origin.Init(model.illumination[0],model.illumination[1],model.illumination[2]);
    for(int k=0;k<6;k++) {
        const auto &p=model.ambient[k];
        state.m_vecAmbientCube[k].Init(p[0],p[1],p[2]);
    }
    struct Sample {int index;float weight,score;Vector toward;};
    Sample ranked[64];
    int n=0;
    for(int j=0;j<room.lights;j++) {
        const auto &source=roomLights[j];
        Vector toward=source.m_Position-origin;
        const float distance=VectorNormalize(toward);
        if(distance<1 || (source.m_Range>0 && distance>source.m_Range)) continue;
        const float weight=-DotProduct(source.m_Direction,toward)/(distance*distance);
        if(weight<=0) continue;
        const float score=weight*source.m_Color.Length();
        int at=n++;
        while(at && ranked[at-1].score<score) {ranked[at]=ranked[at-1];--at;}
        ranked[at]={j,weight,score,toward};
    }
    state.m_nLocalLightCount=MIN(n,capacity);
    for(int i=0;i<n;i++) {
        const auto &r=ranked[i];
        const auto &light=roomLights[r.index];
        if(i<state.m_nLocalLightCount) {
            state.m_pLocalLightDesc[i]=light;
            continue;
        }
        for(int j=0;j<3;j++) {
            const float c=r.toward[j];
            state.m_vecAmbientCube[j*2+(c<0)]+=light.m_Color*(fabsf(c)*r.weight);
        }
    }
}

// Source packs the base lightmap followed by the three bump basis planes.
// Allocate by material so the sort IDs correspond to contiguous page ranges.
struct SurfacePage {
    int sort, page, offset[2], width, height;
    bool bumped;
};
struct RoomMaterials {
    IMaterial *list[RoomMesh::MaxMaterials]={};
    SurfacePage *pages=nullptr;
    MaterialLightingState_t props[64];
    bool allocated=false, ready=false;
    void release() {
        if(allocated) materialSystem->CleanupLightmaps();
        allocated=ready=false;
        delete[] pages;
        pages=nullptr;
        for(auto &m:list) if(m) {
            m->DecrementReferenceCount();
            m=nullptr;
        }
    }
    int prepare(const RoomMesh &room) {
        if(ready) return 1;
        for(int i=0;i<room.materials;i++) {
            auto *m=materialSystem->FindMaterial(room.names[i],TEXTURE_GROUP_WORLD);
            if(IsErrorMaterial(m)) {printf("Unable to load %s\n",room.names[i]);return -10-i;}
            m->IncrementReferenceCount();
            list[i]=m;
        }
        materialSystem->CacheUsedMaterials();
        auto *config=materialSystem->GetHardwareConfig(MATERIALSYSTEM_HARDWARECONFIG_INTERFACE_VERSION,nullptr);
        if(!config || config->MaxNumLights()<1) return -204;
        const int capacity=MIN(config->MaxNumLights(),int(MATERIAL_MAX_LIGHT_COUNT));
        for(int i=0;i<room.instances;i++) {
            if(!room.actors[i].brush) lightRigidModel(props[i],room.actors[i],room,capacity);
        }
        printf("Room model lighting %d local light slots, %d sources\n",capacity,room.lights);
        printf("Room HDR mode %d, lightmap scale %.3f\n",int(config->GetHDRType()),config->GetLightMapScaleFactor());
        pages=new SurfacePage[room.faces]();
        int maxArea=0;
        for(int i=0;i<room.faces;i++) {
            const auto &face=room.draws[i];
            auto &p=pages[i];
            auto *m=list[face.material];
            p.bumped=m->GetPropertyFlag(MATERIAL_PROPERTY_NEEDS_BUMPED_LIGHTMAPS);
            p.page=p.bumped?MATERIAL_SYSTEM_LIGHTMAP_PAGE_WHITE_BUMP:MATERIAL_SYSTEM_LIGHTMAP_PAGE_WHITE;
            p.sort=-1;
            if(!face.width || !m->GetPropertyFlag(MATERIAL_PROPERTY_NEEDS_LIGHTMAP)) continue;
            if(face.width*(p.bumped?4:1)>512 || face.height>256) return -200;
            maxArea=MAX(maxArea,face.width*face.height);
            p.sort=0;
        }
        if(!maxArea) return -201;
        materialSystem->BeginLightmapAllocation();
        for(int i=0;i<room.materials;i++) {
            for(int j=0;j<room.faces;j++) {
                const auto &face=room.draws[j];
                auto &p=pages[j];
                if(face.material!=i || p.sort<0) continue;
                p.sort=materialSystem->AllocateLightmap(face.width*(p.bumped?4:1),face.height,p.offset,list[i]);
            }
        }
        materialSystem->EndLightmapAllocation();
        allocated=true;
        const int count=materialSystem->GetNumSortIDs();
        if(count<=0) return -202;
        auto *info=new MaterialSystem_SortInfo_t[count]();
        materialSystem->GetSortInfo(info);
        bool valid=true;
        for(int i=0;i<room.faces;i++) {
            auto &p=pages[i];
            if(p.sort<0) continue;
            if(p.sort>=count || info[p.sort].lightmapPageID<0) {valid=false;break;}
            p.page=info[p.sort].lightmapPageID;
            materialSystem->GetLightmapPageSize(p.page,&p.width,&p.height);
            const auto &face=room.draws[i];
            if(p.offset[0]<0 || p.offset[1]<0 || p.offset[0]+face.width*(p.bumped?4:1)>p.width ||
               p.offset[1]+face.height>p.height) {valid=false;break;}
        }
        delete[] info;
        if(!valid) return -203;
        float *data=new float[maxArea*4*4];
        int lit=0,directional=0;
        materialSystem->BeginUpdateLightmaps();
        for(int i=0;i<room.faces;i++) {
            const auto &face=room.draws[i];
            auto &p=pages[i];
            if(p.sort<0) continue;
            ++lit;
            const bool hasBump=p.bumped && face.directional;
            if(hasBump) ++directional;
            const int stride=face.width*face.height*4;
            for(int y=0;y<face.height;y++) for(int x=0;x<face.width;x++) {
                const int at=(face.y+y)*RoomMesh::Atlas+face.x+x;
                float *out=data+(y*face.width+x)*4;
                const auto &base=room.lighting[at];
                for(int c=0;c<3;c++) out[c]=base[c]/255.f;
                out[3]=1;
                if(hasBump) for(int k=0;k<3;k++) {
                    const auto &sample=room.bump[k][at];
                    const float scale=ldexpf(1.f/255.f,static_cast<signed char>(sample[3]));
                    float *dst=out+(k+1)*stride;
                    for(int c=0;c<3;c++) dst[c]=sample[c]*scale;
                    dst[3]=1;
                }
            }
            int size[]={face.width,face.height};
            const int step=hasBump?stride:0;
            materialSystem->UpdateLightmap(p.page,size,p.offset,data,
                p.bumped?data+step:nullptr,p.bumped?data+2*step:nullptr,p.bumped?data+3*step:nullptr);
        }
        materialSystem->EndUpdateLightmaps();
        delete[] data;
        printf("Room lightmaps %d lit, %d directional, %d sort IDs\n",lit,directional,count);
        ready=true;
        return 1;
    }
};
RoomMaterials roomMaterials;

void drawRoomBatch(IMatRenderContext *ctx,const RoomVertex *v,int tris,const RoomFace &face,const SurfacePage &page) {
    const float scaleU=page.sort<0?0.f:1.f/page.width,scaleV=page.sort<0?0.f:1.f/page.height;
    const float offsetU=page.offset[0]-face.x, offsetV=page.offset[1]-face.y;
    IMesh *mesh=ctx->GetDynamicMesh(true);
    CMeshBuilder builder;
    builder.Begin(mesh,MATERIAL_TRIANGLES,tris);
    for(int i=0;i<tris;++i,v+=3) {
        const Vector a=pointOf(v[1])-pointOf(v[0]),b=pointOf(v[2])-pointOf(v[0]);
        Vector normal=CrossProduct(b,a);
        if(VectorNormalize(normal)<.00001f) normal.Init(0,0,1);
        Vector s=a*(v[2].uv[1]-v[0].uv[1])-b*(v[1].uv[1]-v[0].uv[1]);
        if(VectorNormalize(s)<.00001f) s.Init(1,0,0);
        Vector t=CrossProduct(normal,s);
        for(int j=0;j<3;++j) {
            builder.Position3fv(v[j].xyz);
            if(v[j].light[0]<0) builder.Normal3fv(v[j].normal);
            else builder.Normal3f(normal.x,normal.y,normal.z);
            builder.TangentS3f(s.x,s.y,s.z);
            builder.TangentT3f(t.x,t.y,t.z);
            builder.Color4ub(255,255,255,255);
            builder.TexCoord2f(0,v[j].uv[0],v[j].uv[1]);
            builder.TexCoord2f(1,(v[j].light[0]*RoomMesh::Atlas+offsetU)*scaleU,
                (v[j].light[1]*RoomMesh::Atlas+offsetV)*scaleV);
            builder.TexCoord2f(2,page.bumped?face.width*scaleU:0.f,0);
            builder.AdvanceVertex();
        }
    }
    builder.End(false,true);
}
}

extern "C" EMSCRIPTEN_KEEPALIVE int render_world(float x,float y,float z,float yaw,float pitch) {
    if(!engineConnected || !retainedRoom) return -1;
    auto &room=*retainedRoom;
    int w=0,h=0;
    materialSystem->GetBackBufferDimensions(w,h);
    if(!w || !h) return -2;
    const float aspect=float(w)/h;
    const float a=DEG2RAD(yaw),b=DEG2RAD(pitch);
    const Vector eye(x,y,z),forward(cosf(a)*cosf(b),sinf(a)*cosf(b),-sinf(b));
    const Vector right(sinf(a),-cosf(a),0),up=CrossProduct(right,forward);
    const VMatrix view(right.x,right.y,right.z,-DotProduct(right,eye),
        up.x,up.y,up.z,-DotProduct(up,eye),
        -forward.x,-forward.y,-forward.z,DotProduct(forward,eye),
        0,0,0,1);
    int prepared=roomMaterials.prepare(room);
    if(prepared<0) {roomMaterials.release();return prepared;}
    materialSystem->BeginFrame(1.f/60);
    if(!materialSystem->IsInFrame()) return -3;
    auto *ctx=materialSystem->GetRenderContext();
    ctx->BeginRender();
    ctx->SetRenderTarget(nullptr);
    ctx->Viewport(0,0,w,h);
    // The active pre-stasis exposure relay caps this room at 1.5.
    ctx->SetToneMappingScaleLinear(Vector(1.5f,1.5f,1.5f));
    ctx->ClearColor4ub(9,13,16,255);
    ctx->ClearBuffers(true,true,true);
    ctx->MatrixMode(MATERIAL_PROJECTION);
    ctx->PushMatrix();
    ctx->PerspectiveX(RAD2DEG(2*atanf(aspect*.75f)),aspect,1,8192);
    ctx->MatrixMode(MATERIAL_VIEW);
    ctx->PushMatrix();
    ctx->LoadMatrix(view);
    ctx->MatrixMode(MATERIAL_MODEL);
    ctx->PushMatrix();
    ctx->LoadIdentity();
    ctx->CullMode(MATERIAL_CULLMODE_CCW);
    int triangles=0;
    for(int i=0;i<room.faces;i++) {
        const auto &batch=room.draws[i];
        if(!batch.count || batch.instance>=0) continue;
        const auto &page=roomMaterials.pages[i];
        ctx->Bind(roomMaterials.list[batch.material]);
        ctx->BindLightmapPage(page.page);
        for(int j=0;j<batch.count;) {
            int tris=MIN(512,(batch.count-j)/3);
            if(!tris) break;
            drawRoomBatch(ctx,room.vertices+batch.start+j,tris,batch,page);
            j+=3*tris;
            triangles+=tris;
        }
    }
    const int props=models.draw(ctx,room,roomMaterials.props,eye,right,up,forward);
    if(props>0) {
        triangles+=props;
        ctx->SetLights(0,nullptr);
        Vector4D dark[6];
        for(auto &v:dark) v.Init(0,0,0,1);
        ctx->SetAmbientLightCube(dark);
    }
    ctx->MatrixMode(MATERIAL_MODEL);
    ctx->PopMatrix();
    ctx->MatrixMode(MATERIAL_VIEW);
    ctx->PopMatrix();
    ctx->MatrixMode(MATERIAL_PROJECTION);
    ctx->PopMatrix();
    ctx->EndRender();
    ctx->Release();
    materialSystem->EndFrame();
    materialSystem->SwapBuffers();
    return props>0?triangles:props-300;
}
