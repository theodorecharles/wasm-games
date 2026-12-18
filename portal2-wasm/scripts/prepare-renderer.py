"""Prepare an isolated copy of the pinned GL ES translation layer."""
import os
from pathlib import Path
import json
import re
import shutil
import subprocess
import tempfile

parent=Path('../source-wasm')
legacy=Path(os.environ.get('PORTAL2_RENDERER_ROOT',Path.home()/'.local/share/source-wasm/portal-side-63f8364-20260912/source'))
pin=json.loads((parent/'side-module-reference.json').read_text())['sourceCommit']
assert subprocess.check_output(['git','-C',legacy,'rev-parse','HEAD'],text=True).strip()==pin
out=Path('.work/compile/renderer')
out.mkdir(exist_ok=True,parents=True)
with tempfile.TemporaryDirectory(prefix='portal2-gles-') as temp:
    target=Path(temp)/'tree'
    subprocess.run(['git','clone','--quiet','--shared','--no-checkout',legacy,target],check=True)
    subprocess.run(['git','-C',target,'checkout',pin,'--','public/togles','togles'],check=True)
    for patch in ('renderer-address','texture-upload','srgb-write','present-transfer'):
        subprocess.run(['python3','-B',parent/'scripts'/f'apply-{patch}-patches.py',target],check=True)
    # These desktop-only functions have no callers in the GLES build.
    # Removing their declarations makes an accidental use a compile error.
    header=target/'public/togles/linuxwin/glfuncs.h'
    contents=header.read_text()
    for name in ('glAlphaFunc','glDrawRangeElementsBaseVertex','glClientActiveTexture',
                 'glGetTexLevelParameteriv','glColor4f'):
        contents,n=re.subn(r'^GL_FUNC_VOID\(OpenGL,true,'+name+r',.*\n','',contents,flags=re.MULTILINE)
        assert n==1,name
    header.write_text(contents)
    # WebGL 2 does sRGB writes according to the color attachment and has
    # no sampler border color. Clamp at the edge for border addressing.
    api=target/'public/togles/linuxwin'
    header=api/'glmgr.h'
    contents,n=re.subn(r'glSetEnable\( GL_FRAMEBUFFER_SRGB_EXT, src->enable != 0 \);',
                       '(void)src;',header.read_text())
    assert n==1
    header.write_text(contents)
    header=api/'cglmtex.h'
    contents,n=re.subn(r'^\s*gGL->gl(?:Sampler|Tex)Parameterfv\( [^\n]+GL_TEXTURE_BORDER_COLOR[^\n]*',
                       '',header.read_text(),flags=re.MULTILINE)
    assert n==3
    contents,n=re.subn('GL_CLAMP_TO_BORDER','GL_CLAMP_TO_EDGE',contents)
    assert n==3
    header.write_text(contents)
    for part in ('public','togles'):
        shutil.copytree(target/part,out/part,dirs_exist_ok=True)
