#!/usr/bin/env python3
"""Generate DX9 COM ABI adapters locally from the installed SDK headers."""
import re
from stage import ROOT, WORK, save

def generate():
    include=WORK/'Code/SDKs/DXSDK/Include'
    out=WORK/'generated'
    out.mkdir(parents=True,exist_ok=True)
    code=['#pragma once', '#include "graphics.hpp"', 'namespace ce2 {',
          'constexpr GUID unknownId = {0,0,0,{0xc0,0,0,0,0,0,0,0x46}};']
    decls={}
    for header in ('d3d9.h','d3dx9core.h','d3dx9shader.h'):
        text=(include/header).read_text(encoding='latin1')
        for name,base,body in re.findall(r'DECLARE_INTERFACE_\((\w+),\s*(\w+)\)\s*\{(.*?)\};',text,re.S):
            if name.endswith('Ex') or (name.startswith('ID3DX') and name not in ('ID3DXBuffer','ID3DXConstantTable')):continue
            decls[name]=base
            bases=[name]
            while bases[-1] in decls:bases.append(decls[bases[-1]])
            assert bases[-1]=='IUnknown',bases
            code.append('class '+name+'Base : public '+name+' {')
            code.append('    std::atomic<ULONG> refs{1};\npublic:')
            code.append('    virtual ~'+name+'Base() = default;')
            code.append('    ULONG AddRef() override { return ++refs; }')
            code.append('    ULONG Release() override { ULONG n=--refs; if(!n)delete this; return n; }')
            code.append('    HRESULT QueryInterface(REFIID id, void **p) override {')
            code.append('        if(!p)return E_INVALIDARG; *p=nullptr;')
            code.append('        if(id!=unknownId && '+' && '.join('id!=IID_'+i for i in bases[:-1])+')return E_NOINTERFACE;')
            code.append('        *p=static_cast<'+name+'*>(this);AddRef();return S_OK;\n    }')
            methods=re.findall(r'STDMETHOD(_?)\(([^()]+)\)\s*\(THIS_?\s*(.*?)\)\s*PURE;',body,re.S)
            assert len(methods)==body.count('STDMETHOD'),name
            for special,sig,args in methods:
                ret,method=map(str.strip,sig.split(',')) if special else ('HRESULT',sig.strip())
                if method in ('AddRef','Release','QueryInterface'):continue
                args=' '.join(args.split())
                failure='unsupported("'+name+'::'+method+'");'
                if ret=='HRESULT': failure='return '+failure
                elif ret!='void':failure+=' return {};'
                code.append('    '+ret+' '+method+'('+args+') override { '+failure+' }')
            code.append('};')
    assert len(decls)>=19,decls
    code.append('}')
    save(out/'com.hpp','\n'.join(code)+'\n')

if __name__=='__main__':generate()
