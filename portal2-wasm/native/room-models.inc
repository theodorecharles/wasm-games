// Rigid opening-room props. A studio mesh indexes VVD vertices indirectly
// through VTX strip groups. Reject mismatched checksums before following them.
namespace {
struct ModelFile {
    CUtlBuffer data;
    bool load(IFileSystem *fs,const char *path) {
        return fs->ReadFile(path,"GAME",data,16*1024*1024) && data.TellPut()>0;
    }
    template<typename T> const T *at(const void *base,int offset,int count=1) {
        const auto *bytes=static_cast<const unsigned char *>(data.Base());
        const int start=base?static_cast<const unsigned char *>(base)-bytes:0;
        int size=data.TellPut();
        if (start<0 || offset<0 || count<=0 || offset>size-start ||
            size_t(count)>size_t(size-start-offset)/sizeof(T)) return nullptr;
        return reinterpret_cast<const T *>(bytes+start+offset);
    }
    const char *text(const void *base,int offset) {
        const char *s=at<char>(base,offset);
        int size=s?data.TellPut()-int(s-static_cast<const char *>(data.Base())):0;
        return s && memchr(s,0,MIN(size,128)) ? s : nullptr;
    }
};

int propMaterial(IFileSystem *fs,RoomMesh &mesh,ModelFile &mdl,const studiohdr_t *header,int skin,int slot) {
    if (skin<0 || skin>=header->numskinfamilies || slot<0 || slot>=header->numskinref ||
        header->numskinfamilies>256 || header->numskinref>256) return -1;
    auto *skins=mdl.at<short>(header,header->skinindex,header->numskinfamilies*header->numskinref);
    auto *textures=mdl.at<mstudiotexture_t>(header,header->textureindex,header->numtextures);
    auto *dirs=mdl.at<int>(header,header->cdtextureindex,header->numcdtextures);
    if (!skins || !textures || !dirs) return -1;
    int id=skins[skin*header->numskinref+slot];
    if (id<0 || id>=header->numtextures) return -1;
    const char *name=mdl.text(&textures[id],textures[id].sznameindex);
    if (!name) return -1;
    for(int i=0;i<header->numcdtextures;++i) {
        const char *dir=mdl.text(header,dirs[i]);
        if (!dir || strlen(dir)+strlen(name)>=128) continue;
        char path[128],material[256];
        V_snprintf(path,sizeof(path),"%s%s",dir,name);
        V_FixSlashes(path,'/');
        V_strlower(path);
        if (!contentPath(material,sizeof(material),path,"vmt") || !fs->FileExists(material,"GAME")) continue;
        for(int k=0;k<mesh.materials;k++) if(!V_stricmp(path,mesh.names[k])) return k;
        if(mesh.materials>=RoomMesh::MaxMaterials) return -1;
        V_strncpy(mesh.names[mesh.materials],path,sizeof(mesh.names[0]));
        return mesh.materials++;
    }
    return -1;
}

int appendModel(IFileSystem *fs,RoomMesh &mesh,const RoomInstance &instance) {
    namespace OM=OptimizedModel;
    char path[160];
    V_strncpy(path,instance.path,sizeof(path));
    V_FixSlashes(path,'/');
    V_strlower(path);
    size_t length=strlen(path);
    if(strncmp(path,"models/",7) || strstr(path,"..") || length<12 || strcmp(path+length-4,".mdl")) return -21;
    ModelFile mdl,vvd,vtx;
    if(!mdl.load(fs,path)) return -22;
    auto *header=mdl.at<studiohdr_t>(nullptr,0);
    if(!header || memcmp(&header->id,"IDST",4) || header->version!=STUDIO_VERSION ||
        header->length!=mdl.data.TellPut()) return -23;
    if(header->numbones!=1) {++mesh.animated;return 0;}
    V_SetExtension(path,"vvd",sizeof(path));
    if(!vvd.load(fs,path)) return -24;
    V_SetExtension(path,"dx90.vtx",sizeof(path));
    if(!vtx.load(fs,path)) return -25;
    auto *verts=vvd.at<vertexFileHeader_t>(nullptr,0);
    auto *strips=vtx.at<OM::FileHeader_t>(nullptr,0);
    if (!verts || !strips || verts->id!=MODEL_VERTEX_FILE_ID || verts->version!=MODEL_VERTEX_FILE_VERSION ||
        header->checksum!=verts->checksum || strips->checkSum!=header->checksum ||
        strips->version!=OPTIMIZED_MODEL_FILE_VERSION || header->numbodyparts!=1 || strips->numBodyParts!=1 ||
        verts->numLODs<1 || verts->numFixups!=0) return -26;
    auto *vertices=vvd.at<mstudiovertex_t>(verts,verts->vertexDataStart,verts->numLODVertexes[0]);
    auto *part=mdl.at<mstudiobodyparts_t>(header,header->bodypartindex);
    auto *groups=vtx.at<OM::BodyPartHeader_t>(strips,strips->bodyPartOffset);
    if(!vertices || !part || !groups || part->nummodels!=1 || groups->numModels!=1) return -27;
    auto *model=mdl.at<mstudiomodel_t>(part,part->modelindex);
    auto *modelStrips=vtx.at<OM::ModelHeader_t>(groups,groups->modelOffset);
    if (!model || !modelStrips || modelStrips->numLODs<1 || model->vertexindex!=0) return -28;
    auto *lod=vtx.at<OM::ModelLODHeader_t>(modelStrips,modelStrips->lodOffset);
    if(!lod || model->nummeshes!=lod->numMeshes) return -29;
    auto *meshes=mdl.at<mstudiomesh_t>(model,model->meshindex,model->nummeshes);
    auto *meshStrips=vtx.at<OM::MeshHeader_t>(lod,lod->meshOffset,lod->numMeshes);
    if(!meshes || !meshStrips) return -30;

    matrix3x4_t transform;
    AngleMatrix(QAngle(instance.angles[0],instance.angles[1],instance.angles[2]),
                Vector(instance.pos[0],instance.pos[1],instance.pos[2]),transform);
    for(int m=0;m<model->nummeshes;++m) {
        const auto &src=meshes[m];
        const auto &parts=meshStrips[m];
        if(src.vertexoffset<0 || src.numvertices<1 || src.numvertices>verts->numLODVertexes[0]-src.vertexoffset) return -31;
        int mat=propMaterial(fs,mesh,mdl,header,instance.skin,src.material);
        if(mat<0) return -32;
        auto *sets=vtx.at<OM::StripGroupHeader_t>(&parts,parts.stripGroupHeaderOffset,parts.numStripGroups);
        if(!sets || mesh.faces>=RoomMesh::MaxFaces) return -33;
        RoomFace &face=mesh.draws[mesh.faces++];
        face={mesh.points,0,mat,0,0,0,0,false,int(&instance-mesh.actors)};
        for(int i=0;i<parts.numStripGroups;++i) {
            const auto &group=sets[i];
            auto *mapping=vtx.at<OM::Vertex_t>(&group,group.vertOffset,group.numVerts);
            auto *indices=vtx.at<unsigned short>(&group,group.indexOffset,group.numIndices);
            auto *batches=vtx.at<OM::StripHeader_t>(&group,group.stripOffset,group.numStrips);
            if(!mapping || !indices || !batches) return -34;
            for(int j=0;j<group.numStrips;++j) {
                const auto &batch=batches[j];
                if (!(batch.flags&OM::STRIP_IS_TRILIST) || batch.numIndices%3 || batch.indexOffset<0 ||
                    batch.numIndices<1 || batch.numIndices>group.numIndices-batch.indexOffset ||
                    batch.numIndices>RoomMesh::MaxPoints-mesh.points) return -35;
                for(int k=0;k<batch.numIndices;k++) {
                    int index=indices[batch.indexOffset+k];
                    if (index>=group.numVerts || mapping[index].origMeshVertID>=src.numvertices) return -36;
                    const auto &v=vertices[src.vertexoffset+mapping[index].origMeshVertID];
                    Vector point,normal;
                    VectorTransform(v.m_vecPosition,transform,point);
                    VectorRotate(v.m_vecNormal,transform,normal);
                    if(!point.IsValid() || !normal.IsValid()) return -37;
                    auto &out=mesh.vertices[mesh.points++];
                    out.light[0]=out.light[1]=-1.f;
                    out.uv[0]=v.m_vecTexCoord.x;
                    out.uv[1]=v.m_vecTexCoord.y;
                    for(int channel=0;channel<3;++channel) {
                        out.xyz[channel]=point[channel];
                        out.normal[channel]=normal[channel];
                        out.ambient[channel]=0;
                        for(int axis=0;axis<3;++axis) {
                            const float n=normal[axis];
                            out.ambient[channel]+=n*n*instance.ambient[axis*2+(n<0)][channel];
                        }
                    }
                    // Use the same Lambert and inverse-square terms as the engine for surface lights.
                    for (int s=0;s<mesh.lights;s++) {
                        const auto &light=mesh.emitters[s];
                        Vector delta(light.pos[0]-point.x,light.pos[1]-point.y,light.pos[2]-point.z);
                        const float d2=MAX(1.f,delta.LengthSqr());
                        if(light.radius>0 && d2>light.radius*light.radius) continue;
                        const float facing=DotProduct(normal,delta);
                        const float source=-DotProduct(delta,Vector(light.normal[0],light.normal[1],light.normal[2]));
                        if(facing<=0 || source<=0) continue;
                        const float factor=facing*source/(d2*d2);
                        for(int channel=0;channel<3;++channel)
                            out.ambient[channel]+=light.intensity[channel]*factor;
                    }
                }
            }
        }
        face.count=mesh.points-face.start;
    }
    ++mesh.props;
    return 1;
}
}
