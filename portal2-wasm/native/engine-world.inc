#include "world-mesh.h"
#include "gamebspfile.h"
#include "l_studio.h"
#include "studio.h"

namespace {
template <typename T> struct RoomLump {
    CMapLoadHelper section;
    const T *data;
    int count;
    explicit RoomLump(int id) : section(id),
        data(reinterpret_cast<const T *>(section.LumpBase())),
        count(data && section.LumpSize()%sizeof(T)==0 ? int(section.LumpSize()/sizeof(T)) : 0) {}
    bool valid(int i) const {return i>=0 && i<count;}
    bool range(int start,int n) const {return start>=0 && n>=0 && start<=count && n<=count-start;}
    const T &operator[](int i) const {return data[i];}
};

#include "room-lighting.inc"

int buildRoom(RoomMesh &mesh,const Vector &eye,LightDesc_t *lamps)
{
    RoomLump<dmodel_t> models(LUMP_MODELS);
    RoomLump<dface_t> faces(LUMP_FACES_HDR);
    RoomLump<dvertex_t> vertices(LUMP_VERTEXES);
    RoomLump<dedge_t> edges(LUMP_EDGES);
    RoomLump<int> sides(LUMP_SURFEDGES);
    RoomLump<texinfo_t> info(LUMP_TEXINFO);
    RoomLump<dtexdata_t> materials(LUMP_TEXDATA);
    RoomLump<int> offsets(LUMP_TEXDATA_STRING_TABLE);
    RoomLump<char> names(LUMP_TEXDATA_STRING_DATA);
    RoomLump<ColorRGBExp32> light(LUMP_LIGHTING_HDR);
    if (!models.count || !faces.range(models[0].firstface,models[0].numfaces) || !light.count) return -2;
    mesh.points=mesh.faces=mesh.materials=mesh.samples=0;
    int x=0,y=0,row=0;
    if (!collectInstances(mesh,eye,lamps)) return -15;
    for (int b=-1;b<mesh.instances;b++) {
      int index=b<0?0:mesh.actors[b].brush;
      if (b>=0 && !index) continue;
      if (!models.valid(index) || !faces.range(models[index].firstface,models[index].numfaces)) return -16;
      const float *translation=b<0?nullptr:mesh.actors[b].pos;
      if (b>=0) ++mesh.brushes;
      for (int i=0;i<models[index].numfaces;++i) {
        const dface_t &face=faces[models[index].firstface+i];
        if (!info.valid(face.texinfo) || !sides.range(face.firstedge,face.numedges)) return -3;
        const texinfo_t &ti=info[face.texinfo];
        if ((ti.flags & (SURF_NODRAW|SURF_SKY|SURF_SKY2D)) || face.numedges<3) continue;
        if (face.numedges>512) return -4;
        const Vector *points[512];
        bool close=b>=0;
        for(int j=0;j<face.numedges;++j) {
            int edge=sides[face.firstedge+j];
            if(edge<=-edges.count || edge>=edges.count) return -5;
            const int id=edges[abs(edge)].v[edge<0?1:0];
            if(!vertices.valid(id) || !vertices[id].point.IsValid()) return -6;
            points[j]=&vertices[id].point;
            if (points[j]->DistToSqr(eye)<1200.f*1200.f) close=true;
        }
        if(!close) continue;
        if (!materials.valid(ti.texdata)) return -7;
        const dtexdata_t &td=materials[ti.texdata];
        if(td.width<=0 || td.height<=0 || !offsets.valid(td.nameStringTableID)) return -8;
        int offset=offsets[td.nameStringTableID];
        if(!names.valid(offset) || !memchr(names.data+offset,0,MIN(128,names.count-offset))) return -9;
        const char *name=names.data+offset;
        int texture=0;
        while(texture<mesh.materials && V_stricmp(name,mesh.names[texture])) ++texture;
        if(texture==mesh.materials) {
            if(texture>=RoomMesh::MaxMaterials) return -10;
            V_strncpy(mesh.names[texture],name,sizeof(mesh.names[texture]));
            ++mesh.materials;
        }
        const bool lit=face.lightofs>=0;
        const int w=lit?face.m_LightmapTextureSizeInLuxels[0]+1:1;
        const int h=lit?face.m_LightmapTextureSizeInLuxels[1]+1:1;
        if(w<1 || h<1 || w>RoomMesh::Atlas || h>RoomMesh::Atlas) return -11;
        if(x+w>RoomMesh::Atlas) {x=0;y+=row;row=0;}
        if(y+h>RoomMesh::Atlas) return -12;
        const bool directional=lit && (ti.flags&SURF_BUMPLIGHT);
        if(lit && (face.lightofs%4 || !light.range(face.lightofs/4,w*h*(directional?4:1)))) return -13;
        for(int v=0;v<h;++v) for(int u=0;u<w;++u) {
            float *rgb=mesh.lighting[(y+v)*RoomMesh::Atlas+x+u];
            if(lit) {
                const int start=face.lightofs/4+v*w+u;
                const auto &sample=light[start];
                if(directional) {
                    for(int plane=0;plane<3;plane++)
                        memcpy(mesh.bump[plane][(y+v)*RoomMesh::Atlas+x+u],&light[start+(plane+1)*w*h],4);
                }
                const float scale=ldexpf(1.f,sample.exponent);
                rgb[0]=sample.r*scale;rgb[1]=sample.g*scale;rgb[2]=sample.b*scale;
            } else rgb[0]=rgb[1]=rgb[2]=1.f;
            rgb[3]=1;
        }
        if(lit) mesh.samples+=w*h;
        const int n=3*(face.numedges-2);
        if(mesh.points+n>RoomMesh::MaxPoints || mesh.faces>=RoomMesh::MaxFaces) return -14;
        mesh.draws[mesh.faces++]={mesh.points,n,texture,x,y,lit?w:0,lit?h:0,directional,-1};
        for(int j=1;j+1<face.numedges;++j) for(int k=0;k<3;++k) {
            const Vector &p=*points[k==0?0:j+k-1];
            RoomVertex &out=mesh.vertices[mesh.points++];
            for(int component=0;component<3;component++)
                out.xyz[component]=p[component]+(translation?translation[component]:0);
            for(int axis=0;axis<2;++axis) {
                auto project=[&](const float *m){return m[0]*p.x+m[1]*p.y+m[2]*p.z+m[3];};
                out.uv[axis]=project(ti.textureVecsTexelsPerWorldUnits[axis])/(axis?td.height:td.width);
                float lux=project(ti.lightmapVecsLuxelsPerWorldUnits[axis])-face.m_LightmapTextureMinsInLuxels[axis];
                lux=clamp(lux,0.f,float((axis?h:w)-1));
                out.light[axis]=(lux+(axis?y:x)+.5f)/RoomMesh::Atlas;
            }
        }
        x+=w;
        row=MAX(row,h);
      }
    }
    return mesh.faces;
}
}

extern "C" EMSCRIPTEN_KEEPALIVE int portal2_read_room(IFileSystem *fs,const char *path,RoomMesh *mesh,const float *eye,LightDesc_t *lamps)
{
    if (!fs || !mesh || !eye || !lamps || !path || CMapLoadHelper::GetRefCount() || !fs->FileExists(path,"GAME")) return -1;
    auto *prior=g_pFileSystem;
    if (prior && prior!=fs) return -1;
    g_pFileSystem=fs;
    CMapLoadHelper::Init(nullptr,path);
    int status=buildRoom(*mesh,Vector(eye[0],eye[1],eye[2]),lamps);
    CMapLoadHelper::Shutdown();
    g_pFileSystem=prior;
    return status;
}
