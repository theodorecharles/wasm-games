#ifndef COD2_DOWNSTREAM_WEB_GL_COMPAT_H
#define COD2_DOWNSTREAM_WEB_GL_COMPAT_H

/* The Mac reconstruction declares GLenum, GLint etc. as long, and duplicates
 * declarations from the system GL headers. The two sets have matching sizes
 * on wasm32 but incompatible C typedefs. Use the public GL4ES symbol namespace
 * and explicit prototypes here to keep function calls typed across the ABI.
 * This also directs the old extension names to their desktop core equivalents. */
#define COD2_GL(result, name, params, target) \
    result gl##name params __asm__("gl4es_gl" #target)
#define COD2_GL_VOID(name, params) COD2_GL(void, name, params, name)

COD2_GL(void, ActiveTextureARB, (unsigned), ActiveTexture);
COD2_GL_VOID(AlphaFunc, (unsigned, float));
COD2_GL_VOID(BindProgramARB, (unsigned, unsigned));
COD2_GL_VOID(BindTexture, (unsigned, unsigned));
COD2_GL_VOID(BindVertexArray, (unsigned));
COD2_GL_VOID(BlendFunc, (unsigned, unsigned));
COD2_GL(void, BlendFuncSeparateEXT, (unsigned, unsigned, unsigned, unsigned), BlendFuncSeparate);
COD2_GL_VOID(Clear, (unsigned));
COD2_GL_VOID(ClearColor, (float, float, float, float));
COD2_GL_VOID(ClearDepth, (double));
COD2_GL_VOID(ClearStencil, (int));
COD2_GL(void, ClientActiveTextureARB, (unsigned), ClientActiveTexture);
COD2_GL_VOID(Color4f, (float, float, float, float));
COD2_GL_VOID(ColorMask, (unsigned char, unsigned char, unsigned char, unsigned char));
COD2_GL_VOID(ColorPointer, (int, unsigned, int, const void *));
COD2_GL(void, CompressedTexImage2DARB, (unsigned, int, unsigned, int, int, int, int, const void *), CompressedTexImage2D);
COD2_GL(void, CompressedTexImage3DARB, (unsigned, int, unsigned, int, int, int, int, int, const void *), CompressedTexImage3D);
COD2_GL_VOID(CompressedTexSubImage2D, (unsigned, int, int, int, int, int, unsigned, int, const void *));
COD2_GL_VOID(CompressedTexSubImage3D, (unsigned, int, int, int, int, int, int, int, unsigned, int, const void *));
COD2_GL_VOID(DeleteProgramsARB, (int, const unsigned *));
COD2_GL_VOID(DeleteTextures, (int, const unsigned *));
COD2_GL_VOID(DepthFunc, (unsigned));
COD2_GL_VOID(DepthMask, (unsigned char));
COD2_GL_VOID(DepthRange, (double, double));
COD2_GL_VOID(Disable, (unsigned));
COD2_GL_VOID(DisableClientState, (unsigned));
COD2_GL_VOID(DrawArrays, (unsigned, int, int));
COD2_GL_VOID(DrawBuffer, (unsigned));
COD2_GL_VOID(DrawElements, (unsigned, int, unsigned, const void *));
COD2_GL_VOID(DrawRangeElements, (unsigned, unsigned, unsigned, int, unsigned, const void *));
COD2_GL_VOID(Enable, (unsigned));
COD2_GL_VOID(EnableClientState, (unsigned));
COD2_GL_VOID(Finish, (void));
COD2_GL_VOID(Fogfv, (unsigned, const float *));
COD2_GL_VOID(GenProgramsARB, (int, unsigned *));
COD2_GL_VOID(GenTextures, (int, unsigned *));
COD2_GL(void, GenVertexArraysAPPLE, (int, unsigned *), GenVertexArrays);
COD2_GL(unsigned, GetError, (void), GetError);
COD2_GL_VOID(GetIntegerv, (unsigned, int *));
COD2_GL(const unsigned char *, GetString, (unsigned), GetString);
COD2_GL_VOID(LoadIdentity, (void));
COD2_GL_VOID(LoadMatrixf, (const float *));
COD2_GL_VOID(MatrixMode, (unsigned));
COD2_GL_VOID(NormalPointer, (unsigned, int, const void *));
COD2_GL_VOID(Ortho, (double, double, double, double, double, double));
COD2_GL_VOID(PolygonOffset, (float, float));
COD2_GL_VOID(PopAttrib, (void));
COD2_GL_VOID(PopClientAttrib, (void));
COD2_GL_VOID(ProgramEnvParameter4fvARB, (unsigned, unsigned, const float *));
COD2_GL_VOID(ProgramStringARB, (unsigned, unsigned, int, const void *));
COD2_GL_VOID(PushAttrib, (unsigned));
COD2_GL_VOID(PushClientAttrib, (unsigned));
COD2_GL_VOID(ReadBuffer, (unsigned));
COD2_GL_VOID(ReadPixels, (int, int, int, int, unsigned, unsigned, void *));
COD2_GL_VOID(Scalef, (float, float, float));
COD2_GL_VOID(StencilMask, (unsigned));
COD2_GL_VOID(TexCoordPointer, (int, unsigned, int, const void *));
COD2_GL_VOID(TexEnvf, (unsigned, unsigned, float));
COD2_GL_VOID(TexEnvfv, (unsigned, unsigned, const float *));
COD2_GL_VOID(TexEnvi, (unsigned, unsigned, int));
COD2_GL_VOID(TexImage2D, (unsigned, int, int, int, int, int, unsigned, unsigned, const void *));
COD2_GL_VOID(TexImage3D, (unsigned, int, int, int, int, int, int, unsigned, unsigned, const void *));
COD2_GL_VOID(TexParameteri, (unsigned, unsigned, int));
COD2_GL_VOID(TexSubImage2D, (unsigned, int, int, int, int, int, unsigned, unsigned, const void *));
COD2_GL_VOID(TexSubImage3D, (unsigned, int, int, int, int, int, int, int, unsigned, unsigned, const void *));
COD2_GL_VOID(VertexPointer, (int, unsigned, int, const void *));
COD2_GL_VOID(Viewport, (int, int, int, int));

#undef COD2_GL_VOID
#undef COD2_GL

void glGenFencesAPPLE(int count, unsigned *names);
void glDeleteFencesAPPLE(int count, const unsigned *names);
void glSetFenceAPPLE(unsigned name);
int glTestFenceAPPLE(unsigned name);

#endif
