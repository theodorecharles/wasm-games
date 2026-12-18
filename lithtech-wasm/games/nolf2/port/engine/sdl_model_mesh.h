#ifndef NOLF2_SDL_MODEL_MESH_H
#define NOLF2_SDL_MODEL_MESH_H

#include <float.h>
#include "ltb.h"

// Jupiter LTB geometry follows the original rigid/skel D3D loaders. Keep a
// CPU copy for skinning; the engine still owns animation and node evaluation.
class SDLModelMesh : public CDIModelDrawable
{
    struct Vertex {
        LTVector pos, normal;
        float uv[2], weight[4];
        uint32 bone[4];
        Vertex() : pos(0,0,0), normal(0,1,0) {
            uv[0]=uv[1]=0;
            for (int i=0;i<4;++i) { weight[i]=i ? 0 : 1; bone[i]=0; }
        }
    };
    class Reader {
        ILTStream& stream;
        uint32 end;
    public:
        bool ok;
        Reader(ILTStream& s, uint32 size) : stream(s), ok(true) {
            uint32 pos=0,len=0; s.GetPos(&pos); s.GetLen(&len);
            ok=pos<=len && size<=len-pos; end=ok ? pos+size : pos;
        }
        void bytes(void* dst, uint32 n) {
            uint32 pos=0; stream.GetPos(&pos);
            if (!ok || pos>end || n>end-pos) { ok=false; return; }
            ok=stream.Read(dst,n)==LT_OK;
        }
        template<class T> void value(T& v) { bytes(&v,sizeof(v)); }
        bool finished() { uint32 pos=0; stream.GetPos(&pos); return ok && pos==end; }
    };
    std::vector<Vertex> verts;
    std::vector<uint16> indices;
    uint32 vaNode, vaEffector, vaUnique;
    // Each UV seam keeps its own render vertex but follows a shared animated position.
    std::vector<uint16> vaSource;

    bool LoadVA(ILTStream& file, const LTB_Header& header) {
        if(header.m_iFileType!=LTB_D3D_MODEL_FILE || header.m_iVersion!=CD3D_LTB_LOAD_VERSION)
            return false;
        uint32 size=0;
        if(file.Read(&size,sizeof(size))!=LT_OK || size<48) return false;
        Reader r(file,size);
        uint32 nv=0, unique=0, np=0, triBones=0, vertBones=0;
        uint32 flags[4]={0,0,0,0}, node=0, effector=0;
        r.value(nv); r.value(unique); r.value(np);
        r.value(triBones); r.value(vertBones); r.bytes(flags,sizeof(flags));
        r.value(node); r.value(effector);
        // CD3DVAMesh uses unblended vertices. Support the observed XYZ, normal,
        // UV0 stream only; reject other layouts before reading vertex data.
        if(!r.ok || !nv || nv>65536 || !unique || unique>nv || !np || np>1000000 ||
           triBones || vertBones || flags[0]!=0x13 || flags[1] || flags[2] || flags[3])
            return false;
        // 11 header words, 8 floats per vertex, triangle indices, map count and pairs.
        if(size!=48u+nv*32u+np*6u+(nv-unique)*4u) return false;

        std::vector<Vertex> vertices(nv);
        std::vector<uint16> source(nv), triangles(np*3);
        for(uint32 i=0;i<nv;++i) {
            float fields[8];
            r.bytes(fields,sizeof(fields));
            if(!r.ok) return false;
            for(uint32 j=0;j<8;++j)
                if(!(fields[j]>=-FLT_MAX && fields[j]<=FLT_MAX)) return false;
            vertices[i].pos=LTVector(fields[0],fields[1],fields[2]);
            vertices[i].normal=LTVector(fields[3],fields[4],fields[5]);
            vertices[i].uv[0]=fields[6]; vertices[i].uv[1]=fields[7];
            source[i]=(uint16)i;
        }
        r.bytes(&triangles[0],np*6);
        if(!r.ok) return false;
        for(size_t i=0;i<triangles.size();++i) if(triangles[i]>=nv) return false;
        uint32 duplicates=0;
        r.value(duplicates);
        if(!r.ok || duplicates!=nv-unique) return false;
        for(uint32 i=0;i<duplicates;++i) {
            uint16 src=0,dst=0;
            r.value(src); r.value(dst);
            if(!r.ok || src>=unique || dst<unique || dst>=nv || source[dst]!=dst) return false;
            source[dst]=src;
        }
        if(!r.finished()) return false;
        verts.swap(vertices); indices.swap(triangles); vaSource.swap(source);
        vaNode=node; vaEffector=effector; vaUnique=unique;
        return true;
    }

    // CD3DVAMesh::UpdateVA interpolates positions in the effector's local
    // space. UV seams keep their own texture coordinates on the same point.
    bool VertexPose(ModelInstance* instance, Model* model, std::vector<LTVector>& positions) {
        const AnimTimeRef& time=instance->m_AnimTracker.m_TimeRef;
        if (time.m_pModel!=model || !(time.m_Percent>=0 && time.m_Percent<=1) ||
            vaNode>=model->NumNodes() || vaEffector>=model->NumNodes() ||
            !vaUnique || vaSource.size()!=verts.size() || vaUnique>verts.size()) return false;
        const FrameLocator* frame[]={&time.m_Prev,&time.m_Cur};
        const CDefVertexLst* samples[2];
        for (int f=0;f<2;++f) {
            if (frame[f]->m_iAnim>=model->NumAnims()) return false;
            ModelAnim* anim=model->GetAnim(frame[f]->m_iAnim);
            if (!anim || !anim->GetModel() || vaNode>=anim->GetModel()->NumNodes() ||
                frame[f]->m_iFrame>=anim->NumKeyFrames()) return false;
            AnimNode* node=anim->GetAnimNode(vaNode);
            if (!node) return false;
            samples[f]=node->GetVertexData(frame[f]->m_iFrame);
            if (!samples[f] || samples[f]->size()!=vaUnique) return false;
        }
        LTMatrix world;
        if (!instance->GetCachedTransform(vaEffector,world)) return false;
        for (uint32 i=0;i<vaUnique;++i) {
            const float* a=samples[0]->getValue(i);
            const float* b=samples[1]->getValue(i);
            if (!a || !b) return false;
            LTVector local;
            for (int j=0;j<3;++j) local[j]=a[j]+(b[j]-a[j])*time.m_Percent;
            positions[i]=world*local;
            for (int j=0;j<3;++j)
                if (!(positions[i][j]>=-FLT_MAX && positions[i][j]<=FLT_MAX)) return false;
        }
        for (size_t i=vaUnique;i<verts.size();++i) {
            if (vaSource[i]>=vaUnique) return false;
            positions[i]=positions[vaSource[i]];
        }
        return true;
    }

public:
    explicit SDLModelMesh(RENDER_OBJECT_TYPES type) : vaNode(0), vaEffector(0), vaUnique(0) { m_Type=type; }
    virtual uint32 GetVertexCount() { return (uint32)verts.size(); }
    virtual uint32 GetPolyCount() { return (uint32)indices.size()/3; }
    virtual bool Load(ILTStream& file, LTB_Header& header) {
        if (m_Type==eVAMesh) return LoadVA(file,header);
        if (m_Type!=eRigidMesh && m_Type!=eSkelMesh)
            return CDIModelDrawable::Load(file,header);
        uint32 size=0; file >> size;
        Reader r(file,size);
        uint32 nv=0,np=0,triBones=0,vertBones=0,flags[4]={0,0,0,0};
        uint8 reindexed=0,palette=0;
        uint32 rigidBone=0;
        r.value(nv); r.value(np); r.value(triBones); r.value(vertBones);
        if (m_Type==eSkelMesh) r.value(reindexed);
        r.bytes(flags,sizeof(flags));
        if (m_Type==eRigidMesh) r.value(rigidBone); else r.value(palette);
        if (!r.ok || nv>65536 || np>1000000 || !triBones || triBones>4 ||
            !vertBones || vertBones>4 || reindexed>1 || palette>1) return false;
        const uint32 bones=m_Type==eRigidMesh ? 1 : (palette ? vertBones : triBones);
        std::vector<uint32> boneMap;
        if (palette) {
            uint32 minBone=0,maxBone=0; r.value(minBone); r.value(maxBone);
            if (reindexed) {
                uint32 n=0; r.value(n); if (!r.ok || n>256) return false;
                boneMap.resize(n); if(n) r.bytes(&boneMap[0],n*4);
            }
        }
        verts.resize(nv);
        bool hasPositions=false;
        for (uint32 s=0;s<4;++s) {
            const uint32 f=flags[s]; if(!f) continue;
            // These are the format bits used by GetVertexFlags_and_Size.
            if (f & ~0x1f3u) return false;
            bool posNormal=(f&3)==3;
            if ((f&3) && !posNormal) return false;
            uint32 uvCount=(f&0x10)?1:(f&0x20)?2:(f&0x40)?3:(f&0x80)?4:0;
            for (uint32 i=0;i<nv;++i) {
                Vertex& v=verts[i];
                if (posNormal) {
                    r.bytes(&v.pos,12);
                    float sum=0;
                    for (uint32 b=0;b+1<bones;++b) { r.value(v.weight[b]); sum+=v.weight[b]; }
                    v.weight[bones-1]=1-sum;
                    if (palette) {
                        uint8 ids[4]={0,0,0,0}; r.bytes(ids,4);
                        for(uint32 b=0;b<bones;++b) {
                            if(reindexed && ids[b]>=boneMap.size()) return false;
                            v.bone[b]=reindexed ? boneMap[ids[b]] : ids[b];
                        }
                    } else if(m_Type==eRigidMesh) v.bone[0]=rigidBone;
                    r.bytes(&v.normal,12);
                }
                for(uint32 u=0;u<uvCount;++u) {
                    float uv[2]={0,0}; r.bytes(uv,8);
                    if(!u) { v.uv[0]=uv[0]; v.uv[1]=uv[1]; }
                }
                if(f&0x100) { float basis[6]; r.bytes(basis,sizeof(basis)); }
            }
            hasPositions|=posNormal;
        }
        indices.resize(np*3); if(np) r.bytes(&indices[0],np*6);
        for(size_t i=0;i<indices.size();++i) if(indices[i]>=nv) return false;
        if(m_Type==eSkelMesh && !palette) {
            uint32 sets=0; r.value(sets); if(!r.ok || sets>nv) return false;
            std::vector<uint8> assigned(nv,0);
            for(uint32 s=0;s<sets;++s) {
                uint16 first=0,count=0; uint8 ids[4]={255,255,255,255}; uint32 index=0;
                r.value(first); r.value(count); r.bytes(ids,4); r.value(index);
                if(!r.ok || uint32(first)+count>nv || index>indices.size()) return false;
                for(uint32 i=first;i<uint32(first)+count;++i) {
                    if(assigned[i]) return false;
                    assigned[i]=1;
                    for(uint32 b=0;b<bones;++b) {
                        if(ids[b]==255) { verts[i].weight[b]=0; verts[i].bone[b]=0; }
                        else verts[i].bone[b]=ids[b];
                    }
                }
            }
            for(size_t i=0;i<indices.size();++i) if(!assigned[indices[i]]) return false;
        }
        return hasPositions && r.finished();
    }

    void Draw(ModelInstance* instance) {
        if(indices.empty()) return;
        Model* model=instance->GetModelDB();
        const uint32 nodes=model->NumNodes();
        instance->SetupLODNodePath(this);
        std::vector<LTVector> positions(verts.size());
        if (m_Type==eVAMesh) {
            if (!VertexPose(instance,model,positions)) return;
        } else {
            std::vector<LTMatrix> transforms(nodes);
            for(uint32 i=0;i<nodes;++i) {
                LTMatrix animated;
                instance->GetCachedTransform(i,animated);
                transforms[i]=animated * model->GetNode(i)->GetInvGlobalTransform();
            }
            for(size_t i=0;i<verts.size();++i) {
                const Vertex& v=verts[i]; LTVector p(0,0,0);
                for(int b=0;b<4;++b) {
                    if(v.weight[b]==0) continue;
                    if(v.bone[b]>=nodes) return;
                    const LTMatrix& m=transforms[v.bone[b]];
                    p.x+=v.weight[b]*(m.m[0][0]*v.pos.x+m.m[0][1]*v.pos.y+m.m[0][2]*v.pos.z+m.m[0][3]);
                    p.y+=v.weight[b]*(m.m[1][0]*v.pos.x+m.m[1][1]*v.pos.y+m.m[1][2]*v.pos.z+m.m[1][3]);
                    p.z+=v.weight[b]*(m.m[2][0]*v.pos.x+m.m[2][1]*v.pos.y+m.m[2][2]*v.pos.z+m.m[2][3]);
                }
                positions[i]=p;
            }
        }
        glBegin(GL_TRIANGLES);
        for(size_t i=0;i<indices.size();++i) {
            const uint16 index=indices[i];
            glTexCoord2fv(verts[index].uv);
            const LTVector& p=positions[index]; glVertex3f(p.x,p.y,p.z);
        }
        glEnd();
    }
};

#endif
