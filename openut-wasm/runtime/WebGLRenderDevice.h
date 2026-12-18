#pragma once
#include "RenderDevice/RenderDevice.h"
#include <GLES3/gl3.h>
#include <map>
#include <vector>

// WebGL2 backend for SurrealEngine's native surface, mesh and canvas contracts.
class WebGLRenderDevice final : public RenderDevice
{
public:
    explicit WebGLRenderDevice(Widget* viewport);
    ~WebGLRenderDevice() override;
    void Flush(bool) override;
    void Lock(vec4, vec4, vec4, uint8_t*, int*) override;
    void Unlock(bool) override;
    void DrawComplexSurface(SceneNode*, SurfaceInfo&, SurfaceFacet&) override;
    void DrawGouraudPolygon(SceneNode*, TextureInfo&, const GouraudVertex*, int, uint32_t) override;
    void DrawTile(SceneNode*, TextureInfo&, float, float, float, float, float, float, float, float, float, vec4, vec4, uint32_t) override;
    void Draw3DLine(SceneNode*, vec4, uint32_t, vec3, vec3) override;
    void Draw2DLine(SceneNode*, vec4, uint32_t, vec3, vec3) override;
    void Draw2DPoint(SceneNode*, vec4, uint32_t, float, float, float, float, float) override;
    void ClearZ() override;
    void PushHit(const uint8_t*, int) override;
    void PopHit(int, bool) override;
    void ReadPixels(TextureColor*) override;
    void EndFlash() override;
    void SetSceneNode(SceneNode*) override;
    void PrecacheTexture(TextureInfo&, uint32_t) override;
    bool SupportsTextureFormat(TextureFormat) override;
    void UpdateTextureRect(TextureInfo&, int, int, int, int) override;
private:
    struct Vertex { vec3 point; vec2 uv[4]; vec4 color; };
    struct Texture { GLuint id = 0; int change = -1; };
    GLuint sceneProgram = 0, presentProgram = 0, vao = 0, vbo = 0;
    GLuint white = 0, fbo = 0, sceneColor = 0, depth = 0, samplers[4] = {};
    std::map<std::pair<uint64_t, bool>, Texture> textures;
    std::vector<Vertex> vertices;
    SceneNode current{};
    mat4 mvp = mat4::identity(), view = mat4::identity();
    vec4 clip = vec4(0.0f), flashScale = vec4(0.5f), flashFog = vec4(0.0f);
    float rfx = 0, rfy = 0;
    int width = 0, height = 0;
    GLuint GetTexture(TextureInfo*, bool);
    void BindTexture(int, TextureInfo*, bool, bool = false, bool = false);
    void Draw(uint32_t, int, GLenum = GL_TRIANGLE_FAN);
    void Resize();
};
