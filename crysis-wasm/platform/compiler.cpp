#include <emscripten.h>
#include <cstdlib>
// A bad cache miss must not poison the game module's allocator or stack.
EM_JS(int, ce_compile, (const char *s,size_t n,const char *entry,const char *profile,void **out,size_t *size,char **log), {
    const copy=(p,bytes)=>{HEAPU32[p>>2]=0;if(bytes && bytes.length){
        const q=_malloc(bytes.length);
        HEAPU8.set(bytes,q);HEAPU32[p>>2]=q;
    }};
    const result=Module['compileShader'](HEAPU8.subarray(s,s+n),UTF8ToString(entry),UTF8ToString(profile));
    copy(out,result.bytes);
    HEAPU32[size>>2]=result.bytes?.length||0;
    copy(log,result.error?new TextEncoder().encode(result.error+String.fromCharCode(0)):null);
    return result.bytes?.length?0:-1;
});
