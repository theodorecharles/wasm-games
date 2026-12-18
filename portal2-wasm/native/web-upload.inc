// CGLMTex::WriteTexels. WebGL 2's filterable RGBA16F can hold the
// normalized Source HDR page without the optional EXT_texture_norm16.
// Convert a private rectangle. Updating the source here would corrupt
// neighboring surfaces when the next lock reuses the same backing.
const bool hdr=intformat==GL_RGBA16;
const auto d3d=format->m_d3dFormat;
const bool bgra=d3d==D3DFMT_A8R8G8B8 || d3d==D3DFMT_X8R8G8B8;
const bool bgr=d3d==D3DFMT_R8G8B8;
// Render targets have GPU storage, and the compressed formats already
// describe their channel layout. Only rearrange actual BGR texture data.
const bool color=(bgr || bgra) && !(m_layout->m_key.m_texFlags & kGLMTexRenderable);
if((hdr || color) && (target==GL_TEXTURE_2D || target==GL_TEXTURE_CUBE_MAP || target==GL_TEXTURE_3D)) {
    const unsigned pixelBytes=hdr?8:bgr?3:4;
    const unsigned outputBytes=hdr?4*sizeof(float):4;
    const bool is3d=target==GL_TEXTURE_3D;
    const int x=(!is3d && mayUseSubImage)?writeBox.xmin:0,y=(!is3d && mayUseSubImage)?writeBox.ymin:0;
    const int w=(!is3d && mayUseSubImage)?writeBox.xmax-x:slice->m_xSize;
    const int h=(!is3d && mayUseSubImage)?writeBox.ymax-y:slice->m_ySize;
    const int d=is3d?slice->m_zSize:1;
    if(x<0 || y<0 || w<=0 || h<=0 || d<=0 || x+w>slice->m_xSize || y+h>slice->m_ySize ||
       uint64_t(slice->m_xSize)*slice->m_ySize*d*pixelBytes>slice->m_storageSize ||
       uint64_t(w)*h*d*outputBytes>SIZE_MAX)
        Error("Invalid WebGL upload region\n");
    const uint8_t *source=static_cast<const uint8_t *>(sliceAddress);
    void *copy=nullptr;
    if(m_mapped && !noDataWrite) {
        copy=malloc(slice->m_storageSize);
        if(!copy || !m_wasmTextureShadow.Restore(copy,m_layout->m_storageTotalSize,
                                                 slice->m_storageOffset,slice->m_storageSize))
            Error("Cannot read mapped texture data\n");
        source=static_cast<const uint8_t *>(copy);
    }
    void *data=nullptr;
    if(source && !noDataWrite) {
        data=malloc(size_t(w)*h*d*outputBytes);
        if(!data) Error("Cannot allocate WebGL conversion\n");
        const size_t pitch=size_t(slice->m_xSize)*pixelBytes;
        const size_t srcSliceBytes=pitch*size_t(slice->m_ySize);
        const size_t dstSliceBytes=size_t(w)*size_t(h)*outputBytes;
        for(int z=0;z<d;z++) {
            const uint8_t *srcSlice=source+size_t(z)*srcSliceBytes+size_t(y)*pitch+size_t(x)*pixelBytes;
            uint8_t *dstSlice=static_cast<uint8_t *>(data)+size_t(z)*dstSliceBytes;
            if(hdr) {
                for(int row=0;row<h;row++) {
                    const uint16_t *src=reinterpret_cast<const uint16_t *>(srcSlice+size_t(row)*pitch);
                    float *dest=reinterpret_cast<float *>(dstSlice)+4*size_t(row)*w;
                    for(int i=0;i<w*4;i++) dest[i]=src[i]*(1.f/65535.f);
                }
            } else {
                browserColorRows(dstSlice,srcSlice,pitch,w,h,pixelBytes,d3d==D3DFMT_A8R8G8B8);
            }
        }
    }
    free(copy);
    GLint buffer=0;
    gGL->glGetIntegerv(GL_PIXEL_UNPACK_BUFFER_BINDING,&buffer);
    if(buffer) gGL->glBindBuffer(GL_PIXEL_UNPACK_BUFFER,0);
    SourceWasmUnpackState<COpenGLEntryPoints> unpack(gGL,0,0,0);
    if(target==GL_TEXTURE_CUBE_MAP) target=GL_TEXTURE_CUBE_MAP_POSITIVE_X+desc->m_req.m_face;
    const GLenum storage=hdr?GL_RGBA16F:
        (intformat==GL_SRGB8 || intformat==GL_SRGB8_ALPHA8)?GL_SRGB8_ALPHA8:GL_RGBA8;
    const GLenum type=hdr?GL_FLOAT:GL_UNSIGNED_BYTE;
    if(is3d) {
        gGL->glTexImage3D(target,desc->m_req.m_mip,storage,w,h,d,0,GL_RGBA,type,data);
        m_sliceFlags[desc->m_sliceIndex]|=kSliceValid;
    } else if(mayUseSubImage && data)
        gGL->glTexSubImage2D(target,desc->m_req.m_mip,x,y,w,h,GL_RGBA,type,data);
    else {
        gGL->glTexImage2D(target,desc->m_req.m_mip,storage,w,h,0,GL_RGBA,type,data);
        m_sliceFlags[desc->m_sliceIndex]|=kSliceValid;
    }
    if(buffer) gGL->glBindBuffer(GL_PIXEL_UNPACK_BUFFER,buffer);
    free(data);
} else
