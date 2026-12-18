// First textured static-world pass. Use the engine's file system and VTF
// decoder and the same GL entry points as the ShaderAPI side module.
#include "togles/rendermechanism.h"
#include "filesystem.h"
#include "tier1/keyvalues.h"
#include "tier1/utlbuffer.h"
#include "vtf/vtf.h"
#include "world-mesh.h"
#include "studio.h"
#include "optimize.h"

namespace {
COpenGLEntryPoints *api;
GLuint textureIds[RoomMesh::MaxMaterials+1],program,buffer;
RoomFace draws[RoomMesh::MaxFaces];
int drawCount,textureCount;
int materialPass[RoomMesh::MaxMaterials];

const char *vertex=R"GLSL(#version 300 es
layout(location=0) in vec3 point;
layout(location=1) in vec2 texCoord;
layout(location=2) in vec2 luxCoord;
layout(location=3) in vec3 diffuse;
out vec3 ambient;
uniform vec4 eye;
uniform vec4 direction;
out vec2 uv;
out vec2 lux;
void main() {
    vec3 right=normalize(cross(direction.xyz,vec3(0.,0.,1.)));
    vec3 up=cross(right,direction.xyz);
    vec3 p=point-eye.xyz;
    float depth=dot(direction.xyz,p);
    gl_Position=vec4(dot(p,right)*direction.w/eye.w,dot(p,up)*direction.w,
                     depth*1.0002-2.0,depth);
    uv=texCoord;
    lux=luxCoord;
    ambient=diffuse;
}
)GLSL";

const char *fragment=R"GLSL(#version 300 es
precision highp float;
in vec2 uv;
in vec2 lux;
in vec3 ambient;
uniform int pass;
uniform sampler2D base;
uniform sampler2D lighting;
out vec4 result;
void main() {
    vec3 albedo=texture(base,uv).rgb;
    vec3 illumination=lux.x<0.?ambient*255.:texture(lighting,lux).rgb;
    vec3 radiance=albedo*illumination*.085;
    vec3 mapped=radiance/(1.+radiance);
    if(pass==1) mapped=albedo;
    if(pass==2) mapped=albedo*vec3(1.,.89,.81);
    result=vec4(pow(mapped,vec3(1./2.2)),1.);
}
)GLSL";

bool buildProgram()
{
    program=api->glCreateProgram();
    if (!program) return false;
    for(int i=0;i<2;i++) {
        GLuint shader=api->glCreateShader(i?GL_FRAGMENT_SHADER:GL_VERTEX_SHADER);
        const char *source=i?fragment:vertex;
        api->glShaderSource(shader,1,&source,nullptr);
        api->glCompileShader(shader);
        GLint ok=0;
        api->glGetShaderiv(shader,GL_COMPILE_STATUS,&ok);
        if (ok) api->glAttachShader(program,shader);
        else {
            char log[512]={};
            api->glGetShaderInfoLog(shader,sizeof(log),nullptr,log);
            printf("Room shader: %s\n",log);
        }
        api->glDeleteShader(shader);
        if (!ok) return false;
    }
    api->glLinkProgram(program);
    GLint linked=0;
    api->glGetProgramiv(program,GL_LINK_STATUS,&linked);
    return linked!=0;
}

void bindImage(GLuint handle,bool tiled)
{
    api->glBindTexture(GL_TEXTURE_2D,handle);
    api->glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MAG_FILTER,GL_LINEAR);
    api->glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_MIN_FILTER,GL_LINEAR);
    const GLenum wrap=tiled?GL_REPEAT:GL_CLAMP_TO_EDGE;
    api->glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_S,wrap);
    api->glTexParameteri(GL_TEXTURE_2D,GL_TEXTURE_WRAP_T,wrap);
}

bool contentPath(char *out,int length,const char *name,const char *extension)
{
    if (!name || !name[0] || name[0]=='/' || name[0]=='\\' || strstr(name,"..") ||
        strchr(name,':') || strlen(name)+16>=size_t(length)) return false;
    V_snprintf(out,length,"materials/%s.%s",name,extension);
    V_FixSlashes(out,'/');
    V_strlower(out);
    return true;
}

// Base and baked lighting only. More complex shaders need their own passes.
int readTexture(IFileSystem *fs,const char *name,GLuint handle,int &pass)
{
    char path[256];
    if (!contentPath(path,sizeof(path),name,"vmt")) return -1;
    KeyValues *kv=new KeyValues("material");
    bool ok=kv->LoadFromFile(fs,path,"GAME");
    pass=!V_stricmp(kv->GetName(),"UnlitGeneric") ? 1 : !V_stricmp(kv->GetName(),"Refract") ? 2 : 0;
    ok=ok && (pass || !V_stricmp(kv->GetName(),"LightmappedGeneric") || !V_stricmp(kv->GetName(),"VertexLitGeneric"))
          && contentPath(path,sizeof(path),kv->GetString("$basetexture",""),"vtf");
    kv->deleteThis();
    if (!ok) return -2;
    CUtlBuffer bytes;
    if (!fs->ReadFile(path,"GAME",bytes,32*1024*1024)) return -3;
    IVTFTexture *image=CreateVTFTexture();
    if (!image) return -4;
    int size=0;
    if (image->Unserialize(bytes) && image->Width()>0 && image->Width()<=2048 &&
        image->Height()>0 && image->Height()<=2048 && image->Depth()==1 && image->FrameCount()==1) {
        image->ConvertImageFormat(IMAGE_FORMAT_RGBA8888,false);
        auto *bits=image->ImageData(0,0,0);
        if (bits && image->Format()==IMAGE_FORMAT_RGBA8888) {
            size=image->Width()*image->Height();
            if (handle) {
                bindImage(handle,true);
                api->glTexImage2D(GL_TEXTURE_2D,0,GL_SRGB8_ALPHA8,image->Width(),image->Height(),0,GL_RGBA,GL_UNSIGNED_BYTE,bits);
                if (api->glGetError()!=GL_NO_ERROR) size=-6;
            }
        }
    }
    DestroyVTFTexture(image);
    return size?size:-5;
}
}

#include "room-models.inc"

extern "C" EMSCRIPTEN_KEEPALIVE void portal2_close_room()
{
    if (!api) return;
    if (program) api->glDeleteProgram(program);
    if (textureCount) api->glDeleteTextures(textureCount,textureIds);
    if (buffer) api->glDeleteBuffers(1,&buffer);
    memset(textureIds,0,sizeof(textureIds));
    drawCount=textureCount=program=buffer=0;
    api=nullptr;
}

extern "C" EMSCRIPTEN_KEEPALIVE int portal2_open_room(IFileSystem *fs,RoomMesh *mesh,int upload)
{
    if (!fs || !mesh || mesh->materials<1 || mesh->materials>RoomMesh::MaxMaterials ||
        mesh->faces<1 || mesh->faces>RoomMesh::MaxFaces || mesh->points<3 || mesh->points>RoomMesh::MaxPoints) return -10;
    portal2_close_room();
    for(int i=0;i<mesh->instances;++i) {
        const auto &obj=mesh->actors[i];
        if(obj.brush) continue;
        int loaded=appendModel(fs,*mesh,obj);
        if(loaded<0) { printf("Model %s failed %d\n",obj.path,loaded);return loaded; }
    }
    if (upload) {
        api=GetOpenGLEntryPoints(nullptr);
        if (!api || !buildProgram()) return -11;
        api->glActiveTexture(GL_TEXTURE0);
        textureCount=mesh->materials+1;
        api->glGenTextures(textureCount,textureIds);
    }
    int decoded=0;
    for (int i=0;i<mesh->materials;++i) {
        int texels=readTexture(fs,mesh->names[i],textureIds[i],materialPass[i]);
        if (texels<=0) {
            printf("Room texture %s failed (%d)\n",mesh->names[i],texels);
            return texels;
        }
        decoded+=texels;
    }
    if (!upload) return decoded;
    bindImage(textureIds[textureCount-1],false);
    api->glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA16F,RoomMesh::Atlas,RoomMesh::Atlas,0,GL_RGBA,GL_FLOAT,mesh->lighting);
    api->glGenBuffers(1,&buffer);
    api->glBindBuffer(GL_ARRAY_BUFFER,buffer);
    api->glBufferData(GL_ARRAY_BUFFER,sizeof(RoomVertex)*mesh->points,mesh->vertices,GL_STATIC_DRAW);
    api->glBindBuffer(GL_ARRAY_BUFFER,0);
    drawCount=mesh->faces;
    memcpy(draws,mesh->draws,drawCount*sizeof(RoomFace));
    return api->glGetError()==GL_NO_ERROR ? decoded : -12;
}

extern "C" EMSCRIPTEN_KEEPALIVE int portal2_draw_room(const float *eye,const float *direction,
    int width,int height,unsigned char *pixels)
{
    if (!api || !program || !drawCount || width<=0 || height<=0) return -1;
    api->glViewport(0,0,width,height);
    api->glEnable(GL_DEPTH_TEST);
    api->glClearColor(.02f,.02f,.02f,1);
    api->glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
    api->glUseProgram(program);
    api->glUniform4fv(api->glGetUniformLocation(program,"eye"),1,eye);
    api->glUniform4fv(api->glGetUniformLocation(program,"direction"),1,direction);
    api->glUniform1i(api->glGetUniformLocation(program,"base"),0);
    api->glUniform1i(api->glGetUniformLocation(program,"lighting"),1);
    api->glActiveTexture(GL_TEXTURE1);
    api->glBindTexture(GL_TEXTURE_2D,textureIds[textureCount-1]);
    api->glActiveTexture(GL_TEXTURE0);
    api->glBindBuffer(GL_ARRAY_BUFFER,buffer);
    for (int i=0;i<4;i++) {
        api->glEnableVertexAttribArray(i);
        const size_t at=i==0?0:i==1?offsetof(RoomVertex,uv):i==2?offsetof(RoomVertex,light):offsetof(RoomVertex,ambient);
        api->glVertexAttribPointer(i,(i==0 || i==3)?3:2,GL_FLOAT,GL_FALSE,sizeof(RoomVertex),reinterpret_cast<void *>(at));
    }
    GLint pass=api->glGetUniformLocation(program,"pass");
    int last=-1;
    for (int i=0;i<drawCount;i++) {
        const RoomFace &face=draws[i];
        if (face.material!=last) {
            api->glBindTexture(GL_TEXTURE_2D,textureIds[face.material]);
            api->glUniform1i(pass,materialPass[face.material]);
            last=face.material;
        }
        api->glDrawArrays(GL_TRIANGLES,face.start,face.count);
    }
    if (pixels) api->glReadPixels(0,0,width,height,GL_RGBA,GL_UNSIGNED_BYTE,pixels);
    for (int i=0;i<4;i++) api->glDisableVertexAttribArray(i);
    api->glBindBuffer(GL_ARRAY_BUFFER,0);
    api->glUseProgram(0);
    api->glDisable(GL_DEPTH_TEST);
    return api->glGetError()==GL_NO_ERROR ? drawCount : -2;
}
