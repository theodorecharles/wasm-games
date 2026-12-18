// Only the DX9 system boundary lives here. All scene commands come from CryEngine.
#include "dx-device.hpp"
#include <emscripten.h>

namespace ce2 {
// GLSL ES has no default sampler3D precision. Leave native shader tokens intact.
static void shaderSource(GLuint shader,GLsizei count,const GLchar *const *strings,const GLint *lengths) {
    std::string source;
    for(int i=0;i<count;++i)
        source.append(strings[i],lengths && lengths[i]>=0?lengths[i]:strlen(strings[i]));
    // DX9 shader registers default to full precision. The fog and cloud
    // passes square world-space distances and sample floating-point depth.
    // ES mediump can overflow on geometry just 256 meters from the eye.
    const std::string fp="precision mediump float;";
    auto at=source.find(fp);
    if(at!=std::string::npos)
        source.replace(at,fp.size(),"precision highp float;\nprecision highp sampler2D;\nprecision highp samplerCube;");
    if(source.find("sampler3D")!=std::string::npos) {
        size_t line=source.find("precision ");
        if(line==std::string::npos)line=source.find('\n')+1;
        source.insert(line,"precision highp sampler3D;\n");
    }
    // DX9 integer pixel centers are half a pixel above and to the left
    // of GL's. The render target flip has already put Y in image order.
    // Apply the offset in clip space so it survives perspective division.
    auto entry=source.find("void main()");
    if(entry!=std::string::npos && source.find("gl_Position")!=std::string::npos) {
        source.replace(entry,11,"void ceVertex()");
        source+=R"glsl(
uniform highp vec2 cePixel;
void main() {
    ceVertex();
    gl_Position.xy += gl_Position.w * cePixel;
}
)glsl";
    } else if(entry!=std::string::npos && source.find("_gl_FragData_0")!=std::string::npos) {
        source.replace(entry,11,"void cePixelShader()");
        source+=R"glsl(
uniform highp ivec2 ceAlpha;
void main() {
    cePixelShader();
    int f=ceAlpha.x;
    if(f!=8) {
        int a=int(clamp(_gl_FragData_0.a,0.0,1.0)*255.0+0.5);
        int b=ceAlpha.y;
        if(f==1 || (f==2 && a>=b) || (f==3 && a!=b) || (f==4 && a>b) ||
           (f==5 && a<=b) || (f==6 && a==b) || (f==7 && a<b))discard;
    }
}
)glsl";
        for(auto axis:{"gl_FragCoord.x","gl_FragCoord.y"}){
            auto pos=source.find(axis);
            if(pos!=std::string::npos)source.replace(pos,strlen(axis),std::string("floor(")+axis+")");
        }
    }
    const char *text=source.c_str();
    glShaderSource(shader,1,&text,nullptr);
}
struct RasterUniforms {
    GLint pixel=-1,alpha=-1;
    unsigned width=0,height=0,func=0,ref=0;
};
static std::unordered_map<GLuint,RasterUniforms> programs;
static RasterUniforms *bound=nullptr;
static void bindProgram(GLuint id) {
    glUseProgram(id);
    if(!id){bound=nullptr;return;}
    auto pair=programs.emplace(id,RasterUniforms{});
    bound=&pair.first->second;
    if(pair.second){
        bound->pixel=glGetUniformLocation(id,"cePixel");
        bound->alpha=glGetUniformLocation(id,"ceAlpha");
    }
}
static void deleteProgram(GLuint id){
    auto it=programs.find(id);
    if(it!=programs.end()){
        if(bound==&it->second)bound=nullptr;
        programs.erase(it);
    }
    glDeleteProgram(id);
}
void rasterState(unsigned w,unsigned h,unsigned func,unsigned ref){
    if(!bound)return;
    if(bound->pixel>=0 && (w!=bound->width || h!=bound->height)){
        glUniform2f(bound->pixel,1.0f/w,1.0f/h);
        bound->width=w;bound->height=h;
    }
    if(bound->alpha>=0 && (func!=bound->func || ref!=bound->ref)){
        glUniform2i(bound->alpha,func,ref);
        bound->func=func;bound->ref=ref;
    }
}
static void *lookup(const char *name,void *) {
    if(!strcmp(name,"glUseProgram"))return (void*)bindProgram;
    if(!strcmp(name,"glDeleteProgram"))return (void*)deleteProgram;
    if(!strcmp(name,"glShaderSource"))return (void*)shaderSource;
    return emscripten_webgl_get_proc_address(name);
}
bool Adapter::init() {
    EmscriptenWebGLContextAttributes attr;
    emscripten_webgl_init_context_attributes(&attr);
    attr.alpha=false;attr.depth=true;attr.stencil=true;attr.antialias=false;
    attr.majorVersion=2;attr.enableExtensionsByDefault=false;
    attr.powerPreference=EM_WEBGL_POWER_PREFERENCE_HIGH_PERFORMANCE;
    context=emscripten_webgl_create_context("#canvas",&attr);
    if(context<=0 || emscripten_webgl_make_context_current(context)!=EMSCRIPTEN_RESULT_SUCCESS) {
        fprintf(stderr,"CryEngine: WebGL2 initialization failed (%ld)\n",long(context));return false;
    }
    s3tc=emscripten_webgl_enable_extension(context,"WEBGL_compressed_texture_s3tc");
    floatRT=emscripten_webgl_enable_extension(context,"EXT_color_buffer_float");
    floatLinear=emscripten_webgl_enable_extension(context,"OES_texture_float_linear");
    translator=MOJOSHADER_glCreateContext(MOJOSHADER_PROFILE_GLSLES3,lookup,nullptr,nullptr,nullptr,nullptr);
    if(!translator) {
        fprintf(stderr,"Shader context: %s\n",MOJOSHADER_glGetError());return false;
    }
    MOJOSHADER_glMakeContextCurrent(translator);
    fprintf(stderr,"CryEngine: %s, s3tc=%d floatRT=%d\n",glGetString(GL_VERSION),s3tc,floatRT);
    return true;
}
Adapter::~Adapter() {
    if(translator)MOJOSHADER_glDestroyContext(translator);
    if(context>0)emscripten_webgl_destroy_context(context);
}
HRESULT Adapter::GetAdapterIdentifier(UINT n,DWORD,D3DADAPTER_IDENTIFIER9 *out) {
    if(n || !out)return D3DERR_INVALIDCALL;
    *out={};
    snprintf(out->Driver,sizeof(out->Driver),"WebGL2");
    snprintf(out->Description,sizeof(out->Description),"%s",glGetString(GL_RENDERER));
    snprintf(out->DeviceName,sizeof(out->DeviceName),"canvas");
    return S_OK;
}
HRESULT Adapter::CheckDeviceFormat(UINT n,D3DDEVTYPE t,D3DFORMAT,DWORD usage,D3DRESOURCETYPE rt,D3DFORMAT f) {
    if(!adapter(n,t))return D3DERR_NOTAVAILABLE;
    if(usage&D3DUSAGE_QUERY_VERTEXTEXTURE)return D3DERR_NOTAVAILABLE;
    // Only depth-stencil render surfaces are supported. Depth textures would
    // advertise NVIDIA hardware PCF shadow maps, which WebGL2 sampler2D lacks.
    if(usage&D3DUSAGE_DEPTHSTENCIL)return rt==D3DRTYPE_SURFACE && depthFormat(f)?S_OK:D3DERR_NOTAVAILABLE;
    bool target=usage&D3DUSAGE_RENDERTARGET;
    if(blockBytes(f))return !target && s3tc && rt!=D3DRTYPE_VOLUMETEXTURE?S_OK:D3DERR_NOTAVAILABLE;
    switch(f) {
    case D3DFMT_R32F: case D3DFMT_G32R32F:case D3DFMT_A32B32G32R32F:
        if(!floatLinear && (usage&D3DUSAGE_QUERY_FILTER))return D3DERR_NOTAVAILABLE;
        if(usage&D3DUSAGE_QUERY_POSTPIXELSHADER_BLENDING)return D3DERR_NOTAVAILABLE;
        // fall through
    case D3DFMT_R16F:case D3DFMT_G16R16F:case D3DFMT_A16B16G16R16F:
        return target && !floatRT?D3DERR_NOTAVAILABLE:S_OK;
    case D3DFMT_X8R8G8B8:case D3DFMT_A8R8G8B8:case D3DFMT_A8B8G8R8:case D3DFMT_X8B8G8R8:
        return S_OK;
    case D3DFMT_R5G6B5:case D3DFMT_A4R4G4B4:case D3DFMT_A1R5G5B5:
    case D3DFMT_A8:case D3DFMT_L8:case D3DFMT_A8L8:case D3DFMT_V8U8:case D3DFMT_Q8W8V8U8:
        return target?D3DERR_NOTAVAILABLE:S_OK;
    default:return D3DERR_NOTAVAILABLE;
    }
}
HRESULT Adapter::GetDeviceCaps(UINT n,D3DDEVTYPE t,D3DCAPS9 *p) {
    if(!p || !adapter(n,t))return D3DERR_NOTAVAILABLE;
    *p={};
    p->DeviceType=t;p->AdapterOrdinal=n;
    p->PresentationIntervals=D3DPRESENT_INTERVAL_ONE|D3DPRESENT_INTERVAL_IMMEDIATE;
    p->Caps2=D3DCAPS2_CANAUTOGENMIPMAP|D3DCAPS2_DYNAMICTEXTURES;
    p->DevCaps=D3DDEVCAPS_HWTRANSFORMANDLIGHT|D3DDEVCAPS_HWRASTERIZATION|D3DDEVCAPS_DRAWPRIMITIVES2EX;
    p->DevCaps2=D3DDEVCAPS2_STREAMOFFSET;
    p->PrimitiveMiscCaps=D3DPMISCCAPS_CULLNONE|D3DPMISCCAPS_CULLCW|D3DPMISCCAPS_CULLCCW|
        D3DPMISCCAPS_COLORWRITEENABLE|D3DPMISCCAPS_BLENDOP|D3DPMISCCAPS_SEPARATEALPHABLEND;
    p->RasterCaps=D3DPRASTERCAPS_SCISSORTEST|D3DPRASTERCAPS_DEPTHBIAS|D3DPRASTERCAPS_SLOPESCALEDEPTHBIAS;
    p->ZCmpCaps=0xff;p->SrcBlendCaps=p->DestBlendCaps=0x7ff;
    p->TextureCaps=D3DPTEXTURECAPS_ALPHA|D3DPTEXTURECAPS_MIPMAP|D3DPTEXTURECAPS_CUBEMAP|
        D3DPTEXTURECAPS_MIPCUBEMAP|D3DPTEXTURECAPS_VOLUMEMAP|D3DPTEXTURECAPS_MIPVOLUMEMAP;
    p->TextureFilterCaps=p->VolumeTextureFilterCaps=p->CubeTextureFilterCaps=
        D3DPTFILTERCAPS_MINFPOINT|D3DPTFILTERCAPS_MINFLINEAR|D3DPTFILTERCAPS_MAGFPOINT|
        D3DPTFILTERCAPS_MAGFLINEAR|D3DPTFILTERCAPS_MIPFPOINT|D3DPTFILTERCAPS_MIPFLINEAR;
    p->TextureAddressCaps=p->VolumeTextureAddressCaps=D3DPTADDRESSCAPS_WRAP|
        D3DPTADDRESSCAPS_MIRROR|D3DPTADDRESSCAPS_CLAMP|D3DPTADDRESSCAPS_INDEPENDENTUV;
    p->MaxTextureWidth=p->MaxTextureHeight=limit(GL_MAX_TEXTURE_SIZE);
    p->MaxVolumeExtent=limit(GL_MAX_3D_TEXTURE_SIZE);p->MaxAnisotropy=1;
    p->StencilCaps=0xff|D3DSTENCILCAPS_TWOSIDED;
    p->MaxSimultaneousTextures=std::min(16,limit(GL_MAX_TEXTURE_IMAGE_UNITS));
    p->MaxStreams=std::min(16,limit(GL_MAX_VERTEX_ATTRIBS));p->MaxStreamStride=255;
    p->MaxVertexIndex=0xffffff;p->MaxPrimitiveCount=0xffffff;
    p->VertexShaderVersion=D3DVS_VERSION(3,0);p->PixelShaderVersion=D3DPS_VERSION(3,0);
    p->MaxVertexShaderConst=std::min(256,limit(GL_MAX_VERTEX_UNIFORM_VECTORS));
    p->MaxVertexShader30InstructionSlots=p->MaxPixelShader30InstructionSlots=512;
    p->NumSimultaneousRTs=std::min(4,limit(GL_MAX_DRAW_BUFFERS));
    p->StretchRectFilterCaps=D3DPTFILTERCAPS_MINFLINEAR|D3DPTFILTERCAPS_MAGFLINEAR;
    p->DeclTypes=D3DDTCAPS_UBYTE4|D3DDTCAPS_UBYTE4N|D3DDTCAPS_SHORT2N|D3DDTCAPS_SHORT4N|
        D3DDTCAPS_USHORT2N|D3DDTCAPS_USHORT4N|D3DDTCAPS_FLOAT16_2|D3DDTCAPS_FLOAT16_4;
    return S_OK;
}
}
IDirect3D9 *WINAPI Direct3DCreate9(UINT sdk) {
    if(sdk!=D3D_SDK_VERSION || !EM_ASM_INT({return typeof OffscreenCanvas!='undefined'||typeof document!='undefined';}))return nullptr;
    std::unique_ptr<ce2::Adapter> d(new ce2::Adapter);
    return d->init()?d.release():nullptr;
}
