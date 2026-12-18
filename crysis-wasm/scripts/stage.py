#!/usr/bin/env python3
"""Stage the owner's CE2 Code directory, leaving the original read-only."""
from pathlib import Path
from xml.etree import ElementTree
import os, json, hashlib, re, sys
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / '.work'
SOURCE = Path(os.environ.get('CRYENGINE_CODE',
    Path.home()/'wasm-game-data/crysis-source/SDK/CryENGINE2/Main/Code')).resolve()
STAGE = WORK/'Code'
SOLUTION = Path('Solutions/UnifiedCrysis.sln')
SKIP = {'XRenderD3D10','XRenderNULL'}
CONFIG = 'Release|Win32'
def save(file, data):
    content = data.encode() if isinstance(data,str) else data
    if file.exists() and file.read_bytes()==content:
        return
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_bytes(content)

def relative(folder, name):
    path = Path(os.path.normpath(folder / name.replace('\\','/')))
    if path.is_absolute() or '..' in path.parts:
        raise ValueError(name)
    return path

def projects(source, names):
    solution=(source/SOLUTION).read_text(encoding='utf-8-sig',errors='replace')
    result={}
    for name,project in re.findall(r'^Project\("[^"]+"\) = "([^"]+)", "([^"]+\.vcproj)"',solution,re.M|re.I):
        project=relative(SOLUTION.parent,project)
        if project.parts[0] not in ['CryEngine','Crysis'] or name in SKIP:continue
        folder=project.parent
        project=names[str(project).lower()]
        doc=ElementTree.parse(source/project)
        config=doc.find('./Configurations/Configuration[@Name="'+CONFIG+'"]')
        if config is not None and config.get('ConfigurationType')=='10':continue
        cfg=doc.find('./Configurations/Configuration[@Name="'+CONFIG+'"]/Tool[@Name="VCCLCompilerTool"]')
        if cfg is None:raise ValueError(str(project)+' missing '+CONFIG)
        includes=[]
        for d in cfg.get('AdditionalIncludeDirectories','').split(';'):
            if not d or '$' in d:continue
            inc=relative(folder,d.strip(' "'))
            if (source/inc).is_dir():includes.append(str(inc))
        files=[]
        for f in doc.iter('File'):
            raw=f.get('RelativePath','')
            if not raw.lower().endswith(('.cpp','.c','.cxx','.cc')):continue
            excluded=any(c.get('Name')==CONFIG and c.get('ExcludedFromBuild','').lower()=='true'
                         for c in f.iter('FileConfiguration'))
            # Native builds link a precompiled JPEG library. Build the bundled
            # decoder from the same renderer project instead.
            if excluded and not (name=='XRenderD3D9' and 'jpeg6' in raw.lower()):continue
            key=str(relative(folder,raw)).lower()
            files.append(str(names.get(key,key)))
        result[name]=dict(project=str(project),includes=includes,sources=sorted(set(files)))
    return result

def transform(path,text):
    if str(path) in lines:
        rows=text.split('\n')
        for num,(pattern,value) in lines[str(path)].items():
            i=int(num)-1
            if rows[i].count(pattern)!=1:raise ValueError(f'{path}:{num}: missing {pattern}')
            rows[i]=rows[i].replace(pattern,value)
        text='\n'.join(rows)
    for old,new in changes.get(str(path),[]):
        if old not in text:raise ValueError(f'{path}: missing {old}')
        text=text.replace(old,new)
    text=text.replace('__DATE__" "__TIME__','__DATE__ " " __TIME__')
    if str(path) in extras:
        text+='\n'+extras[str(path)]+'\n'
    return text

def main():
    os.umask(0o077)
    if not (SOURCE/SOLUTION).is_file():sys.exit('Set CRYENGINE_CODE to the private CE2 Main/Code directory')
    files=[f.relative_to(SOURCE) for d in ['CryEngine','Crysis','SDKs'] for f in (SOURCE/d).rglob('*')
           if not f.is_symlink() and f.is_file() and f.suffix.lower() in
              {'.h','.hpp','.inc','.inl','.cpp','.c','.cc','.cxx','.hxx','.vcproj','.def','.i','.ipp','.tbl','.asm','.actions'}]
    names={str(p).lower():p for p in files}
    manifest=projects(SOURCE,names)
    basename=defaultdict(set)
    for p in files:basename[p.name.lower()].add(p.name)
    include=re.compile(r'(^[ \t]*#\s*include\s*[<"])([^">\n]+)',re.M)
    for p in files:
        if p.suffix.lower()=='.vcproj':continue
        data=(SOURCE/p).read_bytes()
        if b'\0' in data[:256]:continue
        src=transform(p,data.decode('latin1').replace('\r\n','\n'))
        def fix(m):
            raw=m[2].replace('\\','/')
            if raw.lower()=='stdafx.h' and (names.get(str(p.parent/'stdafx.h'))==p.parent/'StdAfx.h' or p.parts[1]=='CrySystem'):
                return m[1]+'StdAfx.h'
            known=basename[raw.split('/')[-1].lower()]
            if len(known)==1:raw=raw[:raw.rfind('/')+1]+next(iter(known))
            return m[1]+raw
        save(STAGE/p,include.sub(fix,src).encode('latin1'))
    save(WORK/'projects.json',json.dumps(manifest,indent=2)+'\n')
    for name,info in manifest.items():
        missing=[f for f in info['sources'] if not (STAGE/f).is_file()]
        print(f"{name:20} {len(info['sources']):4} files  {len(missing):3} missing",*missing[:2])

changes={
    'CryEngine/Cry3DEngine/terrain.h':[('pLayerMat != NULL','pLayerMat.get() != nullptr')],
    'CryEngine/CryCommon/Linux32Specific.h':[
        ('#define _CPU_X86','#define _CPU_WASM32'),
        ('#include <sys/dir.h>','#include <dirent.h>'),('#include <sys/io.h>','')],
    'CryEngine/CryCommon/LinuxSpecific.h':[('</usr/include/ctype.h>','<ctype.h>')],
}

lines=json.loads((ROOT/'scripts/edits.json').read_text())
extras={
    'CryEngine/CryEntitySystem/Entity.cpp':'IEntitySystem* CEntity::GetEntitySystem() const { return g_pIEntitySystem; }',
    'CryEngine/CryEntitySystem/Area.cpp':'IEntitySystem* CArea::GetEntitySystem() { return m_pAreaManager->GetEntitySystem(); }',
}
for key,patches in json.loads((ROOT/'scripts/port.json').read_text()).items():
    changes.setdefault(key,[]).extend(patches)

if __name__=='__main__':main()
