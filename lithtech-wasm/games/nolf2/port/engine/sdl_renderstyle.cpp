#include "bdefs.h"
#include "iltrenderstyles.h"
#include "client_filemgr.h"
#include "ltb.h"
#include <vector>

class SDLRenderStyle : public CRenderStyle {
    LightingMaterial material;
    std::vector<RenderPassOp> passes;
    RSD3DOptions options;
public:
    SDLRenderStyle() { SetDefaults(); IncRefCount(); }
    virtual bool SetLightingMaterial(LightingMaterial& m) { material=m; return true; }
    virtual bool GetLightingMaterial(LightingMaterial* m) { if(!m) return false; *m=material; return true; }
    virtual bool AddRenderPass(RenderPassOp& p) { if(passes.size()>=4) return false; passes.push_back(p); return true; }
    virtual bool RemoveRenderPass(uint32 i) { if(i>=passes.size()) return false; passes.erase(passes.begin()+i); return true; }
    virtual bool SetRenderPass(uint32 i,RenderPassOp& p) { if(i>=passes.size()) return false; passes[i]=p; return true; }
    virtual bool GetRenderPass(uint32 i,RenderPassOp* p) { if(!p || i>=passes.size()) return false; *p=passes[i]; return true; }
    virtual uint32 GetRenderPassCount() { return passes.size(); }
    virtual bool SetDirect3D_Options(RSD3DOptions& o) { options=o; return true; }
    virtual bool GetDirect3D_Options(RSD3DOptions* o) { if(!o) return false; *o=options; return true; }
    virtual bool Compile() { return IsSupportedOnDevice(); }
    virtual bool IsSupportedOnDevice() { return !options.bUseEffectShader; }
    virtual bool CopyRenderStyle(CRenderStyle* src) {
        if(!src || !src->GetLightingMaterial(&material)) return false;
        passes.clear(); src->GetDirect3D_Options(&options);
        for(uint32 i=0;i<src->GetRenderPassCount();++i) { RenderPassOp p; if(!src->GetRenderPass(i,&p) || !AddRenderPass(p)) return false; }
        return true;
    }
    virtual void SetDefaults() {
        memset(&options,0,sizeof(options));
        material.Ambient=FourFloatColor(1,1,1,1);
        material.Diffuse=FourFloatColor(.8f,.8f,.8f,1);
        material.Emissive=material.Specular=FourFloatColor(0,0,0,1);
        material.SpecularPower=20;
        RenderPassOp p; memset(&p,0,sizeof(p));
        p.BlendMode=RENDERSTYLE_NOBLEND; p.ZBufferMode=RENDERSTYLE_ZRW;
        p.CullMode=RENDERSTYLE_CULL_CCW; p.FillMode=RENDERSTYLE_FILL;
        p.ZBufferTestMode=RENDERSTYLE_ALPHATEST_LESSEQUAL;
        p.AlphaRef=128; p.TextureFactor=0x80808080; p.DynamicLight=true;
        for(uint32 i=0;i<4;++i) {
            TextureStageOps& t=p.TextureStages[i];
            t.TextureParam=RENDERSTYLE_NOTEXTURE;
            t.ColorOp=RENDERSTYLE_COLOROP_DISABLE; t.AlphaOp=RENDERSTYLE_ALPHAOP_DISABLE;
            t.ColorArg1=RENDERSTYLE_COLORARG_TEXTURE; t.ColorArg2=RENDERSTYLE_COLORARG_DIFFUSE;
            t.AlphaArg1=RENDERSTYLE_ALPHAARG_TEXTURE; t.AlphaArg2=RENDERSTYLE_ALPHAARG_DIFFUSE;
            t.UVSource=RENDERSTYLE_UVFROM_MODELDATA_UVSET1;
            t.UAddress=t.VAddress=RENDERSTYLE_UVADDR_WRAP;
            t.TexFilter=RENDERSTYLE_TEXFILTER_TRILINEAR; t.TexCoordCount=2;
            for(int j=0;j<16;++j) t.UVTransform_Matrix[j]=(j%5==0)?1:0;
        }
        p.TextureStages[0].TextureParam=RENDERSTYLE_USE_TEXTURE1;
        p.TextureStages[0].ColorOp=RENDERSTYLE_COLOROP_MODULATE;
        p.TextureStages[0].AlphaOp=RENDERSTYLE_ALPHAOP_MODULATE;
        passes.assign(1,p);
    }
    virtual bool Load_LTBData(ILTStream* file) {
        LTB_Header header; uint32 total=0,count=0;
        file->Read(&header,sizeof(header)); *file >> total >> count;
        if(header.m_iFileType!=LTB_D3D_RENDERSTYLE_FILE || total>1000000 || count>32) return false;
        uint32 length=0; file->GetLen(&length);
        for(uint32 n=0;n<count;++n) {
            uint32 size=0,start=0,numPasses=0; *file >> size; file->GetPos(&start);
            if(size>length-start) return false;
            file->Read(&material,sizeof(material)); *file >> numPasses;
            if(numPasses>4) return false;
            passes.clear(); bool shader=false;
            for(uint32 i=0;i<numPasses;++i) {
                RenderPassOp p; uint8 custom=0;
                file->Read(&p,sizeof(p)); *file >> custom;
                if(custom) {
                    bool vertex=false,pixel=false; int vertexID=0,pixelID=0;
                    *file >> vertex >> vertexID >> pixel >> pixelID;
                    shader|=vertex || pixel;
                }
                passes.push_back(p);
            }
            // Retail version 3 ends after the passes; effect-shader options
            // were appended by a later renderer.
            uint32 pos=0; file->GetPos(&pos);
            memset(&options,0,sizeof(options));
            if(pos>start+size) return false;
            if(start+size-pos>=sizeof(options)) file->Read(&options,sizeof(options));
            if(file->ErrorStatus()!=LT_OK) return false;
            if(!shader && IsSupportedOnDevice()) return true;
            file->SeekTo(start+size);
        }
        return false;
    }
};

static IClientFileMgr* styleFiles;
define_holder(IClientFileMgr, styleFiles);

class SDLRenderStyles : public ILTRenderStyles {
public:
    declare_interface(SDLRenderStyles);
    virtual CRenderStyle* CreateRenderStyle(bool=true) { return new SDLRenderStyle; }
    virtual CRenderStyle* DuplicateRenderStyle(CRenderStyle* source) {
        SDLRenderStyle* copy=new SDLRenderStyle;
        if(!copy->CopyRenderStyle(source)) { delete copy; return NULL; }
        return copy;
    }
    virtual CRenderStyle* LoadRenderStyle(const char* filename) {
        if(!styleFiles || !filename) return NULL;
        FileRef ref; ref.m_FileType=FILE_CLIENTFILE; ref.m_pFilename=filename;
        ILTStream* file=styleFiles->OpenFile(&ref); if(!file) return NULL;
        SDLRenderStyle* style=new SDLRenderStyle;
        bool loaded=style->Load_LTBData(file); file->Release();
        if(!loaded) { dsi_PrintToConsole("Unsupported render style: %s",filename); delete style; return NULL; }
        style->SetFilename(filename); return style;
    }
    virtual void FreeRenderStyle(CRenderStyle* style) {
        if(style && style->DecRefCount()==0) delete style;
    }
};
define_interface(SDLRenderStyles, ILTRenderStyles);
