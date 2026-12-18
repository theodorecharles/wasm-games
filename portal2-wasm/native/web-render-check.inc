// Check shader dispatch through ToGLES on the worker's current WebGL 2 context.
extern "C" EMSCRIPTEN_KEEPALIVE int portal2_draw_check(unsigned char *pixels)
{
    if (!pixels) return -1;
    auto *gl=GetOpenGLEntryPoints(nullptr);
    if (!gl || !gl->m_bHave_OpenGL || !gl->glGetString(GL_VERSION)) return -2;
    if (!gl->glCreateProgram || !gl->glCreateShader || !gl->glDrawArrays || !gl->glReadPixels) return -3;
    const char *vert=R"GLSL(#version 300 es
layout(location=0) in vec2 point;
void main() { gl_Position=vec4(point,0.,1.); }
)GLSL";
    const char *frag=R"GLSL(#version 300 es
precision highp float;
out vec4 color;
void main() { color=vec4(0.,1.,.5,1.); }
)GLSL";
    GLuint program=gl->glCreateProgram();
    if (!program) return -4;
    for(int i=0;i<2;++i) {
        const char *text=i?frag:vert;
        GLuint stage=gl->glCreateShader(i?GL_FRAGMENT_SHADER:GL_VERTEX_SHADER);
        gl->glShaderSource(stage,1,&text,nullptr);
        gl->glCompileShader(stage);
        GLint compiled=0;
        gl->glGetShaderiv(stage,GL_COMPILE_STATUS,&compiled);
        if (compiled) gl->glAttachShader(program,stage);
        gl->glDeleteShader(stage);
        if (!compiled) {gl->glDeleteProgram(program);return i?-6:-5;}
    }
    gl->glLinkProgram(program);
    GLint linked=0;
    gl->glGetProgramiv(program,GL_LINK_STATUS,&linked);
    if (!linked) {gl->glDeleteProgram(program);return -7;}
    if (!gl->glMapBufferRange || !gl->glUnmapBuffer || !gl->glDrawRangeElements) {
        gl->glDeleteProgram(program);
        return -8;
    }
    GLuint buffers[2]={};
    gl->glGenBuffers(2,buffers);
    const GLfloat vertices[]={-.75f,-.75f,0,.75f,.75f,-.75f};
    const GLushort indices[]={0,2,1};
    gl->glBindBuffer(GL_ARRAY_BUFFER,buffers[0]);
    gl->glBufferData(GL_ARRAY_BUFFER,sizeof(vertices),nullptr,GL_DYNAMIC_DRAW);
    void *mapped=gl->glMapBufferRange(GL_ARRAY_BUFFER,0,sizeof(vertices),GL_MAP_WRITE_BIT|GL_MAP_INVALIDATE_BUFFER_BIT);
    if (mapped) memcpy(mapped,vertices,sizeof(vertices));
    if (!mapped || !gl->glUnmapBuffer(GL_ARRAY_BUFFER)) {
        gl->glDeleteBuffers(2,buffers);
        gl->glDeleteProgram(program);
        return -9;
    }
    gl->glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,buffers[1]);
    gl->glBufferData(GL_ELEMENT_ARRAY_BUFFER,sizeof(indices),indices,GL_STATIC_DRAW);
    gl->glEnableVertexAttribArray(0);
    gl->glVertexAttribPointer(0,2,GL_FLOAT,GL_FALSE,0,nullptr);
    gl->glUseProgram(program);
    gl->glViewport(0,0,128,128);
    gl->glClearColor(.25f,0,.75f,1);
    gl->glClear(GL_COLOR_BUFFER_BIT);
    gl->glDrawRangeElements(GL_TRIANGLES,0,2,3,GL_UNSIGNED_SHORT,nullptr);
    gl->glReadPixels(0,0,128,128,GL_RGBA,GL_UNSIGNED_BYTE,pixels);
    gl->glDisableVertexAttribArray(0);
    gl->glBindBuffer(GL_ARRAY_BUFFER,0);
    gl->glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,0);
    gl->glDeleteBuffers(2,buffers);
    gl->glUseProgram(0);
    gl->glDeleteProgram(program);
    GLenum error=gl->glGetError();
    if (error!=GL_NO_ERROR) return -int(error);
    return 1;
}
