// This read-only check uses the same loader and file handles as a world load.
// It runs before a renderer is attached and never replaces a live map.
extern "C" EMSCRIPTEN_KEEPALIVE int portal2_read_lump(IFileSystem *fs, const char *path, char *data, int capacity, int lump) {
    if(lump!=LUMP_ENTITIES && lump!=LUMP_PHYSCOLLIDE) return -4;
    if(!fs || !path || !data || CMapLoadHelper::GetRefCount()!=0 || !fs->FileExists(path,"GAME")) return -1;
    auto *prior=g_pFileSystem;
    if(prior && prior!=fs) return -2;
    g_pFileSystem=fs;
    CMapLoadHelper::Init(nullptr,path);
    int result=-3;
    {
        CMapLoadHelper section(lump);
        const int n=section.LumpSize();
        if(section.LumpBase() && n>0 && n<capacity) {
            memcpy(data,section.LumpBase(),n);
            data[n]=0;
            result=n;
        }
    }
    CMapLoadHelper::Shutdown();
    g_pFileSystem=prior;
    return result;
}

#include "engine-world.inc"
