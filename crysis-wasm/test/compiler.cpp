#include "graphics.hpp"
#define CHECK(x) do {if(!(x)){fprintf(stderr,"failed line %d: %s\n",__LINE__,#x);return 1;}}while(0)
int main(){
    const char *tests[]={"float4 scale; float4 vs(float4 p:POSITION):POSITION{return p*scale;}",
      "sampler2D tex; float4 ps(float2 t:TEXCOORD0):COLOR0{return tex2D(tex,t);}"};
    for(int i=0;i<2;++i) {
        ID3DXBuffer *program=nullptr,*errors=nullptr,*disassembly=nullptr;
        ID3DXConstantTable *table=nullptr;
        auto hr=D3DXCompileShader(tests[i],strlen(tests[i]),nullptr,nullptr,i?"ps":"vs",
            i?"ps_3_0":"vs_3_0",0,&program,&errors,&table);
        if(errors){puts((char*)errors->GetBufferPointer());errors->Release();}
        CHECK(SUCCEEDED(hr) && program && table);
        auto *src=(DWORD*)program->GetBufferPointer();
        CHECK(ce2::shaderSize(src)==program->GetBufferSize());
        D3DXSEMANTIC sem[64];UINT n=0;
        CHECK(SUCCEEDED(D3DXGetShaderInputSemantics(src,sem,&n)));
        CHECK(n==1 && sem[0].Usage==(i?D3DDECLUSAGE_TEXCOORD:D3DDECLUSAGE_POSITION));
        D3DXCONSTANTTABLE_DESC desc;
        CHECK(SUCCEEDED(table->GetDesc(&desc)) && desc.Constants==1);
        D3DXCONSTANT_DESC uniform;
        CHECK(SUCCEEDED(table->GetConstantDesc(table->GetConstant(nullptr,0),&uniform,&n)));
        CHECK(n==1 && !strcmp(uniform.Name,i?"tex":"scale"));
        CHECK(uniform.RegisterSet==(i?D3DXRS_SAMPLER:D3DXRS_FLOAT4));
        CHECK(SUCCEEDED(D3DXDisassembleShader(src,0,nullptr,&disassembly)));
        printf("%s: %u bytes, %s at %u, disassembled %u bytes\n",i?"PS":"VS",
            program->GetBufferSize(),uniform.Name,uniform.RegisterIndex,disassembly->GetBufferSize());
        disassembly->Release();table->Release();program->Release();
    }
    ID3DXBuffer *program=nullptr,*errors=nullptr;
    CHECK(FAILED(D3DXCompileShader("broken",6,nullptr,nullptr,"test","ps_3_0",0,&program,&errors,nullptr)));
    CHECK(!program && errors);errors->Release();
    return 0;
}
