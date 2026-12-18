// Load the v9 static-prop directory and sample ambient lighting in the occupied BSP leaf for
// each rigid model. The server supplied the other instances from entities.
bool collectInstances(RoomMesh &mesh,const Vector &eye,LightDesc_t *lamps) {
    RoomLump<byte> storage(LUMP_GAME_LUMP);
    if (!storage.range(0,sizeof(dgamelumpheader_t))) return false;
    dgamelumpheader_t header;
    memcpy(&header,storage.data,sizeof(header));
    if (header.lumpCount<1 || header.lumpCount>64) return false;
    for (int i=0;i<header.lumpCount;++i) {
        dgamelump_t game;
        int position=sizeof(header)+i*sizeof(game);
        if (!storage.range(position,sizeof(game))) return false;
        memcpy(&game,storage.data+position,sizeof(game));
        if (game.id!=GAMELUMP_STATIC_PROPS) continue;
        if (game.version!=GAMELUMP_STATIC_PROPS_VERSION || game.flags) return false;
        int start=game.fileofs-storage.section.LumpOffset();
        if (!storage.range(start,game.filelen)) return false;
        const byte *p=storage.data+start,*end=p+game.filelen;
        auto block=[&](int &count,int stride) -> const byte * {
            if(end-p<4) return nullptr;
            memcpy(&count,p,4);p+=4;
            if(count<0 || count>(end-p)/stride) return nullptr;
            const byte *base=p;p+=count*stride;
            return base;
        };
        int names,leaves,objects;
        auto *dict=block(names,sizeof(StaticPropDictLump_t));
        if (!dict || !block(leaves,sizeof(StaticPropLeafLump_t))) return false;
        auto *records=block(objects,sizeof(StaticPropLump_t));
        if(!records || p!=end) return false;
        for (int j=0;j<objects;j++) {
            StaticPropLump_t prop;
            memcpy(&prop,records+j*sizeof(prop),sizeof(prop));
            if(prop.m_PropType>=names) return false;
            RoomInstance obj={};
            for(int k=0;k<3;k++) {
                obj.pos[k]=prop.m_Origin[k];
                obj.angles[k]=prop.m_Angles[k];
            }
            if(!obj.near(eye.Base())) continue;
            auto *path=reinterpret_cast<const char *>(dict+prop.m_PropType*sizeof(StaticPropDictLump_t));
            if(!memchr(path,0,sizeof(obj.path)) || mesh.instances>=64) return false;
            V_strncpy(obj.path,path,sizeof(obj.path));
            obj.skin=prop.m_Skin;
            mesh.actors[mesh.instances++]=obj;
        }
    }
    RoomLump<dleaf_t> leaves(LUMP_LEAFS);
    RoomLump<dleafambientindex_t> links(LUMP_LEAF_AMBIENT_INDEX_HDR);
    RoomLump<dleafambientlighting_t> samples(LUMP_LEAF_AMBIENT_LIGHTING_HDR);
    if (!leaves.count || links.count!=leaves.count) return false;
    RoomLump<dnode_t> nodes(LUMP_NODES);
    RoomLump<dplane_t> planes(LUMP_PLANES);
    RoomLump<dworldlight_t> lights(LUMP_WORLDLIGHTS_HDR);
    mesh.lights=0;
    for(int i=0;i<lights.count;i++) {
        const auto &light=lights[i];
        if(light.type!=emit_surface || light.flags&DWL_FLAGS_INAMBIENTCUBE ||
            (eye-light.origin).LengthSqr()>650*650) continue;
        if(mesh.lights>=64) return false;
        dworldlight_t world=light;
        if(!WorldLightToMaterialLight(&world,lamps[mesh.lights])) return false;
        auto &emitter=mesh.emitters[mesh.lights++];
        emitter.radius=light.radius;
        for(int k=0;k<3;k++) {
            emitter.pos[k]=light.origin[k];
            emitter.normal[k]=light.normal[k];
            emitter.intensity[k]=light.intensity[k];
        }
    }
    for(int a=0;a<mesh.instances;++a) {
        auto &obj=mesh.actors[a];
        if (obj.brush) continue;
        // Furniture models can span much of the room. The lighting position
        // is relative to the model transform.
        char path[sizeof(obj.path)];
        V_strncpy(path,obj.path,sizeof(path));
        V_FixSlashes(path,'/');
        V_strlower(path);
        const size_t length=strlen(path);
        if(length<12 || strncmp(path,"models/",7) || strstr(path,"..") || strcmp(path+length-4,".mdl")) return false;
        FileHandle_t model=g_pFileSystem->Open(path,"rb","GAME");
        if(!model) return false;
        alignas(studiohdr_t) byte raw[sizeof(studiohdr_t)];
        int size=g_pFileSystem->Read(raw,sizeof(raw),model);
        g_pFileSystem->Close(model);
        auto *hdr=reinterpret_cast<studiohdr_t *>(raw);
        if(size!=sizeof(raw) || memcmp(raw,"IDST",4) || hdr->version!=STUDIO_VERSION ||
           !hdr->illumposition.IsValid()) return false;
        matrix3x4_t world;
        AngleMatrix(QAngle(obj.angles[0],obj.angles[1],obj.angles[2]),
                    Vector(obj.pos[0],obj.pos[1],obj.pos[2]),world);
        Vector origin;
        VectorTransform(hdr->illumposition,world,origin);
        if(!origin.IsValid()) return false;
        for(int k=0;k<3;k++) obj.illumination[k]=origin[k];
        // Bias positions exactly on a brush plane toward the occupied room.
        origin+=(eye-origin)*.001f;
        int index=0;
        for(int depth=0;index>=0;depth++) {
            if(depth>256 || !nodes.valid(index)) return false;
            const auto &node=nodes[index];
            if(!planes.valid(node.planenum)) return false;
            const auto &plane=planes[node.planenum];
            index=node.children[DotProduct(plane.normal,origin)>=plane.dist?0:1];
        }
        index=-(index+1);
        if(!links.valid(index)) return false;
        if(!links[index].ambientSampleCount && links[index].firstAmbientSample)
            index=links[index].firstAmbientSample;
        if(!links.valid(index)) return false;
        const auto &leaf=leaves[index];
        const auto &link=links[index];
        if (!link.ambientSampleCount || !samples.range(link.firstAmbientSample,link.ambientSampleCount)) return false;
        float weight=0;
        for (int j=0;j<link.ambientSampleCount;++j) {
            const auto &s=samples[link.firstAmbientSample+j];
            const int fraction[]={s.x,s.y,s.z};
            float distance=0;
            for(int k=0;k<3;k++) {
                float delta=leaf.mins[k]+(leaf.maxs[k]-leaf.mins[k])*fraction[k]/255.f-origin[k];
                distance+=delta*delta;
            }
            float factor=1.f/(distance+1.f);
            weight+=factor;
            for(int k=0;k<6;k++) {
                const auto &c=s.cube.m_Color[k];
                const float scale=ldexpf(factor,c.exponent);
                obj.ambient[k][0]+=c.r*scale;
                obj.ambient[k][1]+=c.g*scale;
                obj.ambient[k][2]+=c.b*scale;
            }
        }
        for (auto &color:obj.ambient) for (float &channel:color) channel/=weight;
    }
    return true;
}
