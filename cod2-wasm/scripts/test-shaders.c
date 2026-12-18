// Three separate translation units keep GL4ES's desktop headers out of GLES.
#if defined(TEST_D3DX)
#include "Mac/DirectX_9/D3DXShader.c"
#include <assert.h>

char *fixture_arb(const char *text, int size, int vertex) {
    void *blob = NULL;
    HRESULT hr = D3DXCompileShader(text, size, NULL, NULL, "main",
                                   vertex ? "vs_2_0" : "ps_2_0", 0, &blob, NULL, NULL);
    assert(hr == 0 && blob);
    char *result = strdup(CD3DXBuffer_GetBufferPointer(blob));
    assert(result && strlen(result) + 1 == CD3DXBuffer_GetBufferSize(blob));
    CD3DXBuffer_Release(blob);
    return result;
}

#elif defined(TEST_GL4ES)
#include "gl/arbconverter.h"
#include "gl/shaderconv.h"
#include "gl/init.h"
#include "glx/hardext.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

const char *fpeshader_signature = "// FPE_Shader generated\n";
globals4es_t globals4es;
hardext_t hardext = { .maxtex = 8, .highp = 1, .maxvarying = 16, .maxvattrib = 16 };

extern char *fixture_arb(const char *text, int size, int vertex);

void fixture_glsl(const char *text, int size, char **vs, char **fs) {
    // The fragment stage requests individual varyings. Use its needs for the
    // vertex stage too, as GL4ES does when it reconciles attached stages.
    shaderconv_need_t needs = { .need_texcoord = -1 };
    for (int vertex = 0; vertex < 2; ++vertex) {
        char *arb = fixture_arb(text, size, vertex);
        char *error = NULL;
        int offset = -1;
        char *desktop = gl4es_convertARB(arb, vertex, &error, &offset);
        if (!desktop || offset != -1) {
            fprintf(stderr, "%s at byte %d: %s\n", vertex ? "VP" : "FP", offset,
                    error ? error : "conversion failed");
            exit(1);
        }
        char *es = ConvertShader(desktop, vertex, &needs);
        assert(es);
        *(vertex ? vs : fs) = es;
        free(error);
        free(desktop);
        free(arb);
    }
}
#else
#include <EGL/egl.h>
#include <GLES2/gl2.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern void fixture_glsl(const char *text, int size, char **vs, char **fs);

static void attach(GLuint program, GLenum type, const char *source) {
    GLuint shader = glCreateShader(type);
    glShaderSource(shader, 1, &source, NULL);
    glCompileShader(shader);
    GLint ok;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetShaderInfoLog(shader, sizeof(log), NULL, log);
        fprintf(stderr, "%s\n%s\n", log, source);
        exit(1);
    }
    glAttachShader(program, shader);
    glDeleteShader(shader);
}

static void test(const char *text, int size, const GLubyte expected[4]) {
    char *vs, *fs;
    fixture_glsl(text, size, &vs, &fs);
    GLuint program = glCreateProgram();
    attach(program, GL_VERTEX_SHADER, vs);
    attach(program, GL_FRAGMENT_SHADER, fs);
    glLinkProgram(program);
    GLint ok;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[2048];
        glGetProgramInfoLog(program, sizeof(log), NULL, log);
        fprintf(stderr, "%s\n%s\n%s\n", log, vs, fs);
        exit(1);
    }
    free(vs);
    free(fs);
    glUseProgram(program);

    const GLfloat matrix[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
    const GLfloat positions[6] = {-1,-1, 3,-1, -1,3};
    GLint matrixId = glGetUniformLocation(program, "_gl4es_TModelViewProjectionMatrix");
    GLint position = glGetAttribLocation(program, "_gl4es_Vertex");
    assert(matrixId >= 0 && position >= 0);
    glUniformMatrix4fv(matrixId, 1, GL_FALSE, matrix);
    glVertexAttribPointer(position, 2, GL_FLOAT, GL_FALSE, 0, positions);
    glEnableVertexAttribArray(position);
    GLint color = glGetAttribLocation(program, "_gl4es_Color");
    if (color >= 0) glVertexAttrib4f(color, 0.5f, 1, 0.5f, 0.5f);
    GLint uv = glGetAttribLocation(program, "_gl4es_MultiTexCoord0");
    if (uv >= 0) glVertexAttrib2f(uv, 0.25f, 0.5f);
    GLint light = glGetAttribLocation(program, "_gl4es_MultiTexCoord1");
    if (light >= 0) glVertexAttrib2f(light, 0.75f, 0.5f);
    glUniform1i(glGetUniformLocation(program, "_gl4es_Sampler2D_0"), 0);
    glUniform1i(glGetUniformLocation(program, "_gl4es_Sampler2D_1"), 1);
    glUniform1i(glGetUniformLocation(program, "_gl4es_SamplerCube_0"), 0);
    glClear(GL_COLOR_BUFFER_BIT);
    glDrawArrays(GL_TRIANGLES, 0, 3);
    GLubyte pixel[4];
    glReadPixels(2, 2, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixel);
    assert(glGetError() == GL_NO_ERROR);
    for (int i = 0; i < 4; i++) {
        if (abs((int)pixel[i] - expected[i]) > 2) {
            fprintf(stderr, "%.*s channel %d was %u, expected %u\n", size, text, i, pixel[i], expected[i]);
            exit(1);
        }
    }
    printf("PASS %.*s -> RGBA %u %u %u %u\n", size, text, pixel[0], pixel[1], pixel[2], pixel[3]);
    glDisableVertexAttribArray(position);
    glUseProgram(0);
    glDeleteProgram(program);
}

static void texture(GLuint id, GLenum target, const GLubyte *rgba) {
    glBindTexture(target, id);
    glTexParameteri(target, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(target, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    if (target == GL_TEXTURE_2D) {
        glTexImage2D(target, 0, GL_RGBA, 2, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    } else {
        for (int i = 0; i < 6; ++i)
            glTexImage2D(GL_TEXTURE_CUBE_MAP_POSITIVE_X + i, 0, GL_RGBA, 1, 1, 0,
                         GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    }
}

int main(void) {
    EGLDisplay display = eglGetDisplay(EGL_DEFAULT_DISPLAY);
    assert(display != EGL_NO_DISPLAY && eglInitialize(display, NULL, NULL));
    const EGLint config[] = {EGL_SURFACE_TYPE,EGL_PBUFFER_BIT, EGL_RENDERABLE_TYPE,EGL_OPENGL_ES2_BIT,
                             EGL_RED_SIZE,8, EGL_GREEN_SIZE,8, EGL_BLUE_SIZE,8, EGL_ALPHA_SIZE,8, EGL_NONE};
    EGLConfig chosen;
    EGLint count;
    assert(eglChooseConfig(display, config, &chosen, 1, &count) && count == 1);
    const EGLint es2[] = {EGL_CONTEXT_CLIENT_VERSION,2, EGL_NONE};
    EGLContext context = eglCreateContext(display, chosen, EGL_NO_CONTEXT, es2);
    const EGLint extent[] = {EGL_WIDTH,4, EGL_HEIGHT,4, EGL_NONE};
    EGLSurface surface = eglCreatePbufferSurface(display, chosen, extent);
    assert(eglMakeCurrent(display, surface, surface, context));
    glDisable(GL_DITHER);
    GLuint ids[3];
    glGenTextures(3, ids);
    texture(ids[0], GL_TEXTURE_2D, (GLubyte[]){200,100,60,128, 0,0,0,0});
    texture(ids[1], GL_TEXTURE_CUBE_MAP, (GLubyte[]){9,22,144,255});
    glActiveTexture(GL_TEXTURE1);
    texture(ids[2], GL_TEXTURE_2D, (GLubyte[]){0,0,0,0, 128,64,255,0});
    glActiveTexture(GL_TEXTURE0);

    // Use only synthetic shader markers. Ignore texCUBE after the supplied length.
    test("color texCUBE", 5, (GLubyte[]){128,255,128,128});
    test("tex2D", 5, (GLubyte[]){100,100,30,64});
    test("colorMapSampler", 15, (GLubyte[]){100,100,30,64});
    test("lightmap tex2D", 14, (GLubyte[]){50,25,30,64});
    test("lmapCoords", 10, (GLubyte[]){50,25,30,64});
    test("texCUBE", 7, (GLubyte[]){9,22,144,0});
    test("cubeMapSampler", 14, (GLubyte[]){9,22,144,0});
    glDeleteTextures(3, ids);
    eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
    eglDestroySurface(display, surface);
    eglDestroyContext(display, context);
    eglTerminate(display);
    return 0;
}
#endif
