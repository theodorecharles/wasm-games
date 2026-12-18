#include "Precomp.h"
#include "WebGLRenderDevice.h"
#include "Packages/Engine/Resources/Level/UModel.h"
#include <surrealwidgets/core/widget.h>
#include <SDL.h>
#include <algorithm>
#include <cstring>
#include <stdexcept>

namespace {
GLuint Program(const char* vs, const char* fs)
{
    GLuint program = glCreateProgram();
    for (auto source : {std::make_pair(GL_VERTEX_SHADER, vs), std::make_pair(GL_FRAGMENT_SHADER, fs)})
    {
        GLuint shader = glCreateShader(source.first);
        glShaderSource(shader, 1, &source.second, nullptr);
        glCompileShader(shader);
        GLint ok = 0;
        glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
        if (!ok) { char log[4096]; glGetShaderInfoLog(shader, sizeof(log), nullptr, log); throw std::runtime_error(log); }
        glAttachShader(program, shader);
        glDeleteShader(shader);
    }
    glLinkProgram(program);
    GLint ok = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    if (!ok) { char log[4096]; glGetProgramInfoLog(program, sizeof(log), nullptr, log); throw std::runtime_error(log); }
    return program;
}
uint32_t Precedence(uint32_t flags)
{
    if (flags == PF_SubpixelFont) return flags;
    if (!(flags & (PF_Translucent | PF_Modulated))) flags |= PF_Occlude;
    else if (flags & PF_Translucent) flags &= ~PF_Masked;
    return flags;
}
const char* sceneVS = R"glsl(#version 300 es
precision highp float;
layout(location=0) in vec3 position;
layout(location=1) in vec2 uv0;
layout(location=2) in vec2 uv1;
layout(location=3) in vec2 uv2;
layout(location=4) in vec2 uv3;
layout(location=5) in vec4 color;
uniform mat4 mvp, view;
uniform vec4 nearClip;
out vec2 tex0, tex1, tex2, tex3;
out vec4 vertexColor;
out float clipDistance;
void main() {
    gl_Position = mvp * vec4(position, 1.0);
    // Engine view coordinates have Y down; OpenGL window coordinates have Y up.
    gl_Position.y = -gl_Position.y;
    clipDistance = dot(nearClip, view * vec4(position, 1.0));
    tex0=uv0; tex1=uv1; tex2=uv2; tex3=uv3; vertexColor=color;
})glsl";
const char* sceneFS = R"glsl(#version 300 es
precision highp float;
precision highp int;
uniform sampler2D texture0, texture1, texture2, texture3;
uniform int flags, masked;
in vec2 tex0, tex1, tex2, tex3;
in vec4 vertexColor;
in float clipDistance;
out vec4 outColor;
vec4 darkClamp(vec4 c) {
    const float cutoff=3.1/255.0;
    return vec4(clamp((c.rgb-cutoff)/(1.0-cutoff),0.0,1.0),c.a);
}
void main() {
    if (clipDistance < 0.0) discard;
    vec4 c=darkClamp(texture(texture0,tex0))*vertexColor;
    if ((flags&32)!=0) c.rgb*=1.5;
    if ((flags&2)!=0) c*=darkClamp(texture(texture2,tex2));
    if ((flags&1)!=0) c.rgb*=clamp(texture(texture1,tex1).rgb,0.0,1.0)*(((flags&64)!=0)?1.0:2.0);
    if ((flags&4)!=0) {
        float fade=clamp(2.0-(1.0/gl_FragCoord.w)/380.0,0.0,1.0);
        c.rgb*=mix(vec3(1.0),(texture(texture3,tex3).rgb-0.5)*0.8+1.0,fade);
    }
    if ((flags&8)!=0) { vec4 f=texture(texture3,tex3); c.rgb=f.rgb+c.rgb*(1.0-f.a); }
    if ((flags&16)!=0) c.rgb=vec3(tex1,tex2.x)+c.rgb*(1.0-tex2.y);
    if (masked!=0 && c.a<0.5) discard;
    outColor=clamp(c,0.0,1.0);
})glsl";
const char* presentVS = R"glsl(#version 300 es
precision highp float;
out vec2 uv;
void main() {
    vec2 p=vec2(float((gl_VertexID<<1)&2),float(gl_VertexID&2));
    uv=p; gl_Position=vec4(p*2.0-1.0,0.0,1.0);
})glsl";
const char* presentFS = R"glsl(#version 300 es
precision highp float;
uniform sampler2D scene;
uniform vec3 inverseGamma;
in vec2 uv;
out vec4 color;
void main() { color=vec4(pow(clamp(texture(scene,uv).rgb,0.0,1.0),inverseGamma),1.0); }
)glsl";
}

WebGLRenderDevice::WebGLRenderDevice(Widget* viewport)
{
    Viewport = viewport;
    Viewport->CreateGLContext();
    Viewport->MakeGLContextCurrent();
    sceneProgram = Program(sceneVS, sceneFS);
    presentProgram = Program(presentVS, presentFS);
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, sizeof(Vertex), reinterpret_cast<void*>(offsetof(Vertex, point)));
    for (int i=0; i<4; ++i) {
        glEnableVertexAttribArray(i+1);
        glVertexAttribPointer(i+1, 2, GL_FLOAT, GL_FALSE, sizeof(Vertex), reinterpret_cast<void*>(offsetof(Vertex, uv)+i*sizeof(vec2)));
    }
    glEnableVertexAttribArray(5);
    glVertexAttribPointer(5, 4, GL_FLOAT, GL_FALSE, sizeof(Vertex), reinterpret_cast<void*>(offsetof(Vertex, color)));
    glGenTextures(1, &white);
    glBindTexture(GL_TEXTURE_2D, white);
    uint32_t pixel=0xffffffff;
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,1,1,0,GL_RGBA,GL_UNSIGNED_BYTE,&pixel);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAX_LEVEL,0);
    glGenSamplers(4,samplers);
    for (int i=0;i<4;++i) {
        glSamplerParameteri(samplers[i],GL_TEXTURE_MIN_FILTER,(i&1)?GL_NEAREST:GL_LINEAR_MIPMAP_LINEAR);
        glSamplerParameteri(samplers[i],GL_TEXTURE_MAG_FILTER,(i&1)?GL_NEAREST:GL_LINEAR);
        glSamplerParameteri(samplers[i],GL_TEXTURE_WRAP_S,(i&2)?GL_CLAMP_TO_EDGE:GL_REPEAT);
        glSamplerParameteri(samplers[i],GL_TEXTURE_WRAP_T,(i&2)?GL_CLAMP_TO_EDGE:GL_REPEAT);
    }
    glUseProgram(sceneProgram);
    for(int i=0;i<4;++i) glUniform1i(glGetUniformLocation(sceneProgram, ("texture"+std::to_string(i)).c_str()),i);
    glGenFramebuffers(1,&fbo);
    glGenTextures(1,&sceneColor);
    glGenRenderbuffers(1,&depth);
    Resize();
}
WebGLRenderDevice::~WebGLRenderDevice()
{
    Flush(false);
    glDeleteTextures(1,&white); glDeleteTextures(1,&sceneColor);
    glDeleteRenderbuffers(1,&depth); glDeleteFramebuffers(1,&fbo);
    glDeleteBuffers(1,&vbo); glDeleteVertexArrays(1,&vao);
    glDeleteSamplers(4,samplers);
    glDeleteProgram(sceneProgram); glDeleteProgram(presentProgram);
}
void WebGLRenderDevice::Resize()
{
    int w=std::max(1,Viewport->GetNativePixelWidth()), h=std::max(1,Viewport->GetNativePixelHeight());
    if(w==width && h==height) return;
    width=w; height=h;
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D,sceneColor);
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,w,h,0,GL_RGBA,GL_UNSIGNED_BYTE,nullptr);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAX_LEVEL,0);
    glBindRenderbuffer(GL_RENDERBUFFER,depth);
    glRenderbufferStorage(GL_RENDERBUFFER,GL_DEPTH_COMPONENT24,w,h);
    glBindFramebuffer(GL_FRAMEBUFFER,fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,sceneColor,0);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER,GL_DEPTH_ATTACHMENT,GL_RENDERBUFFER,depth);
    if(glCheckFramebufferStatus(GL_FRAMEBUFFER)!=GL_FRAMEBUFFER_COMPLETE) throw std::runtime_error("OpenUT scene framebuffer is incomplete");
}
void WebGLRenderDevice::Flush(bool)
{
    for(auto& entry:textures) glDeleteTextures(1,&entry.second.id);
    textures.clear();
}
bool WebGLRenderDevice::SupportsTextureFormat(TextureFormat f)
{
    return f==TextureFormat::P8 || f==TextureFormat::BGRA8 || f==TextureFormat::BGRA8_LM || f==TextureFormat::RGBA8_ || f==TextureFormat::RGB8 || f==TextureFormat::RGBA32_F;
}
GLuint WebGLRenderDevice::GetTexture(TextureInfo* info,bool masked)
{
    if(!info || !info->Mips || info->NumMips<1) return white;
    auto& texture=textures[{info->CacheID,masked}];
    int change=info->Texture?info->Texture->RealtimeChangeCount:0;
    bool update=!texture.id || info->bRealtimeChanged || change!=texture.change;
    if(!texture.id) glGenTextures(1,&texture.id);
    if(!update) return texture.id;
    glBindTexture(GL_TEXTURE_2D,texture.id);
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
    int uploaded=0;
    for(int level=0;level<info->NumMips;++level) {
        const auto& mip=info->Mips[level];
        if(mip.Width<1 || mip.Height<1 || mip.Data.empty()) break;
        size_t count=size_t(mip.Width)*mip.Height;
        std::vector<uint8_t> rgba(count*4);
        size_t bpp=info->Format==TextureFormat::P8?1:info->Format==TextureFormat::RGB8?3:info->Format==TextureFormat::RGBA32_F?16:4;
        if(mip.Data.size()<count*bpp) throw std::runtime_error("Truncated OpenUT texture mip");
        for(size_t i=0;i<count;++i) {
            auto* p=rgba.data()+i*4;
            auto* s=mip.Data.data()+i*bpp;
            if(info->Format==TextureFormat::P8) {
                if(!info->Palette) throw std::runtime_error("Paletted texture has no palette");
                // Native Vulkan P8 uploads palette bytes directly as RGBA8.
                std::memcpy(p,&info->Palette[*s],4);
                if(masked && !*s) std::memset(p,0,4);
            } else if(info->Format==TextureFormat::RGBA32_F) {
                float f[4]; std::memcpy(f,s,16);
                for(int c=0;c<4;++c) p[c]=uint8_t(std::clamp(f[c],0.0f,1.0f)*255.0f+0.5f);
            } else if(info->Format==TextureFormat::BGRA8 || info->Format==TextureFormat::BGRA8_LM) {
                p[0]=s[2]; p[1]=s[1]; p[2]=s[0]; p[3]=s[3];
                if(info->Format==TextureFormat::BGRA8_LM) for(int c=0;c<4;++c) p[c]=uint8_t(p[c]<<1);
            } else if(info->Format==TextureFormat::RGBA8_ || info->Format==TextureFormat::RGB8) {
                p[0]=s[0]; p[1]=s[1]; p[2]=s[2]; p[3]=bpp==4?s[3]:255;
            } else throw std::runtime_error("Unsupported OpenUT texture format "+std::to_string(uint32_t(info->Format)));
        }
        glTexImage2D(GL_TEXTURE_2D,level,GL_RGBA8,mip.Width,mip.Height,0,GL_RGBA,GL_UNSIGNED_BYTE,rgba.data());
        ++uploaded;
    }
    if(!uploaded) throw std::runtime_error("OpenUT texture has no mip pixels");
    glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAX_LEVEL,uploaded-1);
    texture.change=change;
    return texture.id;
}
void WebGLRenderDevice::BindTexture(int slot,TextureInfo* info,bool masked,bool clamp,bool nearest)
{
    glActiveTexture(GL_TEXTURE0+slot);
    glBindTexture(GL_TEXTURE_2D,GetTexture(info,masked));
    glBindSampler(slot,samplers[(clamp?2:0)+(nearest?1:0)]);
}
void WebGLRenderDevice::Lock(vec4 scale,vec4 fog,vec4 clear,uint8_t* hit,int* hitSize)
{
    if(hit && hitSize) *hitSize=0;
    Resize(); flashScale=scale; flashFog=fog;
    glBindFramebuffer(GL_FRAMEBUFFER,fbo);
    glViewport(0,0,width,height);
    glDisable(GL_SCISSOR_TEST); glDisable(GL_CULL_FACE);
    glColorMask(GL_TRUE,GL_TRUE,GL_TRUE,GL_TRUE); glDepthMask(GL_TRUE);
    glClearColor(clear.x,clear.y,clear.z,1.0f); glClearDepthf(1.0f);
    glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
}
void WebGLRenderDevice::Unlock(bool blit)
{
    if(!blit) return;
    glBindFramebuffer(GL_FRAMEBUFFER,0);
    glViewport(0,0,width,height);
    glDisable(GL_SCISSOR_TEST); glDisable(GL_DEPTH_TEST); glDisable(GL_BLEND);
    glColorMask(GL_TRUE,GL_TRUE,GL_TRUE,GL_TRUE);
    glUseProgram(presentProgram);
    float brightness=IsOrtho?1.0f:std::clamp(Brightness*2.0f,0.05f,2.99f);
    glUniform3f(glGetUniformLocation(presentProgram,"inverseGamma"),
        1.0f/std::max(brightness+GammaOffset+GammaOffsetRed,0.001f),
        1.0f/std::max(brightness+GammaOffset+GammaOffsetGreen,0.001f),
        1.0f/std::max(brightness+GammaOffset+GammaOffsetBlue,0.001f));
    glActiveTexture(GL_TEXTURE0); glBindTexture(GL_TEXTURE_2D,sceneColor); glBindSampler(0,0);
    glBindVertexArray(vao); glDrawArrays(GL_TRIANGLES,0,3);
    Viewport->SwapGLBuffers();
}
void WebGLRenderDevice::SetSceneNode(SceneNode* frame)
{
    current=*frame;
    float aspect=frame->FY/frame->FX, proj=std::tan(radians(frame->FovAngle)*0.5f);
    rfx=2.0f*proj/frame->FX; rfy=2.0f*proj*aspect/frame->FY;
    view=frame->WorldToView*frame->ObjectToWorld;
    mvp=mat4::frustum(-proj,proj,-aspect*proj,aspect*proj,1.0f,32768.0f,handedness::left,clipzrange::negative_positive_w)*view;
    clip=frame->NearClip;
    glViewport(frame->XB,height-frame->YB-frame->Y,frame->X,frame->Y);
    glDepthRangef(0.1f,1.0f);
}
void WebGLRenderDevice::Draw(uint32_t poly,int flags,GLenum mode)
{
    poly=Precedence(poly);
    glUseProgram(sceneProgram);
    glUniformMatrix4fv(glGetUniformLocation(sceneProgram,"mvp"),1,GL_FALSE,mvp.matrix);
    glUniformMatrix4fv(glGetUniformLocation(sceneProgram,"view"),1,GL_FALSE,view.matrix);
    glUniform4fv(glGetUniformLocation(sceneProgram,"nearClip"),1,&clip.x);
    glUniform1i(glGetUniformLocation(sceneProgram,"flags"),flags);
    glUniform1i(glGetUniformLocation(sceneProgram,"masked"),poly!=PF_SubpixelFont && (poly&PF_Masked)?1:0);
    glEnable(GL_DEPTH_TEST); glDepthFunc(GL_LEQUAL);
    glDepthMask(poly!=PF_SubpixelFont && (poly&PF_Occlude)?GL_TRUE:GL_FALSE);
    bool visible=poly==PF_SubpixelFont || !(poly&PF_Invisible);
    glColorMask(visible,visible,visible,visible);
    glEnable(GL_BLEND); glBlendEquation(GL_FUNC_ADD);
    if(poly==PF_SubpixelFont) glBlendFunc(GL_CONSTANT_COLOR,GL_ONE_MINUS_SRC_COLOR);
    else if(poly&PF_Translucent) glBlendFunc(GL_ONE,GL_ONE_MINUS_SRC_COLOR);
    else if(poly&PF_Modulated) glBlendFunc(GL_DST_COLOR,GL_SRC_COLOR);
    else if(poly&PF_Highlighted) glBlendFunc(GL_ONE,GL_ONE_MINUS_SRC_ALPHA);
    else glBlendFunc(GL_ONE,GL_ZERO);
    if(poly&(PF_Translucent|PF_Modulated|PF_Highlighted)) { glEnable(GL_POLYGON_OFFSET_FILL); glPolygonOffset(-1,-1); }
    else glDisable(GL_POLYGON_OFFSET_FILL);
    glBindVertexArray(vao); glBindBuffer(GL_ARRAY_BUFFER,vbo);
    glBufferData(GL_ARRAY_BUFFER,vertices.size()*sizeof(Vertex),vertices.data(),GL_STREAM_DRAW);
    glDrawArrays(mode,0,vertices.size());
}
void WebGLRenderDevice::DrawComplexSurface(SceneNode*,SurfaceInfo& s,SurfaceFacet& f)
{
    if(f.VertexCount<3) return;
    uint32_t poly=Precedence(s.PolyFlags);
    bool fog=s.FogMap && s.FogMap->NumMips>0 && !s.FogMap->Mips[0].Data.empty();
    TextureInfo* extra=fog?s.FogMap:(s.FogMap?nullptr:s.DetailTexture);
    TextureInfo* infos[]={s.Texture,s.LightMap,s.MacroTexture,extra};
    int flags=(s.LightMap?1:0)|(s.MacroTexture?2:0)|(extra?(fog?8:4):0)|(LightMode==1?64:0);
    vec2 origin(dot(f.MapCoords.XAxis,f.MapCoords.Origin),dot(f.MapCoords.YAxis,f.MapCoords.Origin));
    vec2 pans[4],mult[4];
    for(int t=0;t<4;++t) {
        auto* info=infos[t];
        BindTexture(t,info,t==0 && (poly&PF_Masked),t==1 || (t==3 && fog),t==0 && (poly&PF_NoSmooth));
        pans[t]=info?origin+info->Pan:vec2(0.0f);
        if(info && (t==1 || (t==3 && fog))) pans[t]=pans[t]-vec2(info->UScale,info->VScale)*0.5f;
        mult[t]=info?vec2(GetUMult(*info),GetVMult(*info)):vec2(0.0f);
    }
    if(extra && !fog) pans[3]=pans[0];
    vertices.resize(f.VertexCount);
    for(uint32_t i=0;i<f.VertexCount;++i) {
        auto& v=vertices[i]; v.point=f.Vertices[i]; v.color=vec4(1.0f);
        vec2 uv(dot(f.MapCoords.XAxis,v.point),dot(f.MapCoords.YAxis,v.point));
        for(int t=0;t<4;++t) v.uv[t]=(uv-pans[t])*mult[t];
    }
    Draw(poly,flags);
}
void WebGLRenderDevice::DrawGouraudPolygon(SceneNode*,TextureInfo& info,const GouraudVertex* pts,int count,uint32_t poly)
{
    if(count<3) return;
    poly=Precedence(poly);
    BindTexture(0,&info,poly&PF_Masked,false,poly&PF_NoSmooth);
    for(int t=1;t<4;++t) BindTexture(t,nullptr,false);
    vertices.resize(count);
    for(int i=0;i<count;++i) {
        auto& v=vertices[i]; v.point=pts[i].Point;
        v.uv[0]=pts[i].UV*vec2(GetUMult(info),GetVMult(info));
        v.uv[1]=vec2(pts[i].Fog.x,pts[i].Fog.y); v.uv[2]=vec2(pts[i].Fog.z,pts[i].Fog.w); v.uv[3]=vec2(0.0f);
        v.color=poly&PF_Modulated?vec4(1.0f):vec4(pts[i].Light,1.0f);
    }
    int flags=(poly&(PF_RenderFog|PF_Translucent|PF_Modulated))==PF_RenderFog?16:0;
    if(!(poly&(PF_Translucent|PF_Modulated)) && LightMode==2) flags|=32;
    Draw(poly,flags);
}
void WebGLRenderDevice::DrawTile(SceneNode* frame,TextureInfo& info,float x,float y,float xl,float yl,float u,float v,float ul,float vl,float z,vec4 color,vec4,uint32_t poly)
{
    poly=Precedence(poly);
    if(poly==PF_SubpixelFont) { glBlendColor(color.x,color.y,color.z,color.w); color=vec4(1.0f); }
    else if(poly&PF_Modulated) color=vec4(1.0f);
    color.w=1.0f;
    float u0=u*GetUMult(info),v0=v*GetVMult(info),u1=(u+ul)*GetUMult(info),v1=(v+vl)*GetVMult(info);
    BindTexture(0,&info,poly!=PF_SubpixelFont && (poly&PF_Masked),u0>=0 && u1<=1.00001f && v0>=0 && v1<=1.00001f,poly&PF_NoSmooth);
    for(int t=1;t<4;++t) BindTexture(t,nullptr,false);
    vertices.assign(4,{});
    for(int i=0;i<4;++i) {
        bool right=i==1 || i==2,bottom=i>=2;
        vertices[i].point=vec3(rfx*z*(x+(right?xl:0)-frame->FX2),rfy*z*(y+(bottom?yl:0)-frame->FY2),z);
        vertices[i].uv[0]=vec2(right?u1:u0,bottom?v1:v0); vertices[i].color=color;
    }
    Draw(poly,0);
}
void WebGLRenderDevice::ClearZ() { glDepthMask(GL_TRUE); glClear(GL_DEPTH_BUFFER_BIT); }
void WebGLRenderDevice::PushHit(const uint8_t*,int) { throw std::runtime_error("Editor hit testing is not supported in OpenUT"); }
void WebGLRenderDevice::PopHit(int,bool) { throw std::runtime_error("Editor hit testing is not supported in OpenUT"); }
void WebGLRenderDevice::ReadPixels(TextureColor* pixels)
{
    std::vector<TextureColor> data(size_t(width)*height);
    glReadPixels(0,0,width,height,GL_RGBA,GL_UNSIGNED_BYTE,data.data());
    for(int y=0;y<height;++y) std::memcpy(pixels+y*width,data.data()+(height-y-1)*width,size_t(width)*4);
}
void WebGLRenderDevice::PrecacheTexture(TextureInfo& info,uint32_t poly) { GetTexture(&info,Precedence(poly)&PF_Masked); }
void WebGLRenderDevice::UpdateTextureRect(TextureInfo& info,int,int,int,int)
{
    // Re-upload every cached variant so masked and opaque uses stay consistent.
    for(auto& entry:textures) if(entry.first.first==info.CacheID) entry.second.change=-1;
}
void WebGLRenderDevice::EndFlash()
{
    vec4 color(flashFog.x,flashFog.y,flashFog.z,1.0f-std::min(flashScale.x*2.0f,1.0f));
    if(color==vec4(0.0f)) return;
    auto savedMvp=mvp,savedView=view; auto savedClip=clip;
    mvp=mat4::identity(); view=mat4::identity(); clip=vec4(0.0f);
    for(int t=0;t<4;++t) BindTexture(t,nullptr,false);
    vertices.assign(4,{});
    vertices[0].point=vec3(-1,-1,0); vertices[1].point=vec3(1,-1,0);
    vertices[2].point=vec3(1,1,0); vertices[3].point=vec3(-1,1,0);
    for(auto& v:vertices) v.color=color;
    Draw(PF_Highlighted,0);
    mvp=savedMvp; view=savedView; clip=savedClip;
}
void WebGLRenderDevice::Draw3DLine(SceneNode*,vec4 color,uint32_t,vec3 p1,vec3 p2)
{
    for(int t=0;t<4;++t) BindTexture(t,nullptr,false);
    vertices.assign(2,{}); vertices[0].point=p1; vertices[1].point=p2;
    vertices[0].color=vertices[1].color=color;
    Draw(PF_Highlighted,0,GL_LINES);
}
void WebGLRenderDevice::Draw2DLine(SceneNode* frame,vec4 color,uint32_t flags,vec3 p1,vec3 p2)
{
    p1=vec3(rfx*p1.z*(p1.x-frame->FX2),rfy*p1.z*(p1.y-frame->FY2),p1.z);
    p2=vec3(rfx*p2.z*(p2.x-frame->FX2),rfy*p2.z*(p2.y-frame->FY2),p2.z);
    Draw3DLine(frame,color,flags,p1,p2);
}
void WebGLRenderDevice::Draw2DPoint(SceneNode* frame,vec4 color,uint32_t,float x1,float y1,float x2,float y2,float z)
{
    TextureInfo info;
    DrawTile(frame,info,x1,y1,x2-x1,y2-y1,0,0,1,1,z,color,vec4(0.0f),PF_Highlighted);
}
