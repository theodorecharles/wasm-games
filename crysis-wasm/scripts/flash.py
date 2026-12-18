#!/usr/bin/env python3
"""Build only Ruffle's player core, our IFlashPlayer bindings and the WebGL renderer."""
import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from stage import ROOT, WORK, save

FILES = ROOT / 'platform/flash'
BUILD = WORK / 'flash'
SOURCE = BUILD / 'ruffle'
BRIDGE = BUILD / 'bridge'
RUNTIME = WORK / 'runtime'
REV = 'ab7d3917478008746ea4371dfa41bd965e1e504c'
SOURCE_HASH = 'bf7287e5494eb4f43d6fc82bd723e35c12a8117fafd61cc9724c1d0b3f1d6d50'
JRE = ('https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/'
       'OpenJDK21U-jre_x64_linux_hotspot_21.0.13.1_2.tar.gz')
JRE_HASH = '18f44fab9065217f3ba61d0eef8a7b5f3c3713aa7293001b0d4ac10ede3850f0'
BINDGEN = '0.2.127'
TARGET = 'wasm32-unknown-unknown'


def run(*args, cwd=BUILD):
    subprocess.run(args, cwd=cwd, check=True)


def unpack(url, digest, archive, destination, *extra):
    path = BUILD / archive
    if not path.exists():
        run('curl', '--fail', '--location', '--silent', '--show-error', '--retry', '2',
            url, '-o', str(path) + '.part')
        Path(str(path)+'.part').replace(path)
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise SystemExit(f'Unexpected dependency digest for {path}')
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        run('tar', '-xzf', path, '--strip-components=1', *extra, '-C', temp)
        # Refresh pinned sources after revision changes, preserving the build cache.
        shutil.copytree(temp, destination, dirs_exist_ok=True)


def stage_maps(core):
    # Feed the native texture into Ruffle's ordinary image/movie-clip path.
    # Decoding it as RGB avoids re-encoding a 2048-square map as PNG.
    def apply(path, before, after, count=1):
        text=path.read_text()
        if text.count(after)==count:
            return
        if text.count(before)!=count:
            raise SystemExit(f'Unknown Ruffle map loader API in {path}')
        save(path,text.replace(before,after))

    save(core/'ce_map.rs',(FILES/'map.rs').read_bytes())
    apply(core.parent/'Cargo.toml', 'features = ["png", "jpeg"]', 'features = ["png", "jpeg", "dds"]')
    src=core/'loader.rs'
    apply(src,'pub enum ContentType {','pub enum ContentType {\n    Dds,')
    apply(src,'Self::Png => write!(f, "PNG"),','Self::Png => write!(f, "PNG"),\n            Self::Dds => write!(f, "DDS"),')
    apply(src,'impl ContentType {','#[path = "ce_map.rs"]\nmod ce_map;\n\nimpl ContentType {')
    apply(src,'fn sniff(data: &[u8]) -> ContentType {',
          'fn sniff(data: &[u8]) -> ContentType {\n        if data.starts_with(b"DDS ") { return ContentType::Dds; }')
    apply(src,'ContentType::JpegXr | ContentType::Png => {',
          'ContentType::JpegXr | ContentType::Png | ContentType::Dds => {',2)
    apply(src,'ruffle_render::utils::decode_define_bits_jpeg_dimensions(data)\n                        .unwrap_or((0, 0))',
          'if sniffed_type == ContentType::Dds { ce_map::dimensions(data)? } else {\n'
          '                        ruffle_render::utils::decode_define_bits_jpeg_dimensions(data).unwrap_or((0, 0))\n'
          '                    }')
    apply(src,'let bitmap = ruffle_render::utils::decode_define_bits_jpeg(data, None, None)?;',
          'let bitmap = if sniffed_type == ContentType::Dds { ce_map::decode(data)? } else {\n'
          '                    ruffle_render::utils::decode_define_bits_jpeg(data, None, None)?\n'
          '                };')
    apply(core/'avm2/globals/flash/display/loader_info.rs','ContentType::Png => "image/png",',
          'ContentType::Png => "image/png",\n            ContentType::Dds => "image/vnd-ms.dds",')


def stage():
    marker = BUILD / 'revision'
    if not marker.exists() or marker.read_text() != REV or not (SOURCE/'Cargo.toml').exists():
        unpack(f'https://codeload.github.com/ruffle-rs/ruffle/tar.gz/{REV}',
               SOURCE_HASH, 'source.tar.gz', SOURCE, '--exclude=*/tests/tests')
        save(marker, REV)
    # Worker-side drawing needs the OffscreenCanvas overload of getContext.
    for name in ['Cargo.toml', 'src/lib.rs']:
        path = SOURCE / 'render/webgl' / name
        text = path.read_text().replace('HtmlCanvasElement', 'OffscreenCanvas')
        if 'OffscreenCanvas' not in text:
            raise SystemExit('Unexpected WebGL backend version')
        save(path, text)
    # Keep Ruffle internals private. The extension is compiled next to Player
    # and exposes just the scalar calls the original CE2 HUD uses.
    player = SOURCE / 'core/src/player.rs'
    include = 'include!("ce_player.rs");'
    if include not in player.read_text():
        save(player, player.read_text() + '\n' + include + '\n')
    save(player.with_name('ce_player.rs'), (FILES/'player.rs').read_bytes())
    core = SOURCE / 'core/src'
    stage_maps(core)
    for target, extension in [('backend/navigator.rs','include!("ce_navigator.rs");'),
                               ('lib.rs','pub mod ce_text;')]:
        path = core/target
        if extension not in path.read_text():
            save(path,path.read_text()+'\n'+extension+'\n')
    save(core/'backend/ce_navigator.rs',(FILES/'navigator.rs').read_bytes())
    save(core/'ce_text.rs',(FILES/'text.rs').read_bytes())
    edit = core/'display_object/edit_text.rs'
    text = edit.read_text()
    if 'crate::ce_text::translate' not in text:
        for anchor, snippet in [
            ('let text = swf_tag.initial_text().unwrap_or_default().decode(encoding);',
             'let text = crate::ce_text::translate(&text,swf_tag.is_html()).map(std::borrow::Cow::Owned).unwrap_or(text);'),
            ("pub fn set_text(self, text: &WStr, context: &mut UpdateContext<'gc>) {",
             'let label = crate::ce_text::translate(text,false); let text = label.as_deref().unwrap_or(text);'),
            ("pub fn set_html_text(self, text: &WStr, context: &mut UpdateContext<'gc>) {",
             'let label = crate::ce_text::translate(text,true); let text = label.as_deref().unwrap_or(text);')]:
            if text.count(anchor) != 1:
                raise SystemExit('Unknown Ruffle text API')
            text = text.replace(anchor,anchor+'\n        '+snippet)
        save(edit,text)
    for name in ['Cargo.toml', 'Cargo.lock', 'lib.rs', 'render.rs', 'fonts.rs']:
        dest = BRIDGE / ('src' if name.endswith('.rs') else '') / name
        save(dest, (FILES/name).read_bytes())


def build():
    os.umask(0o077)
    BUILD.mkdir(parents=True, exist_ok=True)
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if not shutil.which('java'):
        if not (BUILD/'jre/bin/java').exists():
            if (platform.system(), platform.machine()) != ('Linux','x86_64'):
                raise SystemExit('Provide java on PATH to build the ActionScript runtime')
            unpack(JRE, JRE_HASH, 'jre.tar.gz', BUILD/'jre')
        os.environ['PATH'] = str(BUILD/'jre/bin') + os.pathsep + os.environ['PATH']
    if shutil.which('rustup'):
        installed = subprocess.check_output(['rustup','target','list','--installed'],text=True)
        if TARGET not in installed.splitlines():
            run('rustup','target','add',TARGET)
    tool = BUILD/'tools/bin/wasm-bindgen'
    jobs = os.environ.get('JOBS','6')
    if not tool.is_file() or subprocess.check_output([tool,'--version'],text=True).strip() != 'wasm-bindgen '+BINDGEN:
        run('cargo','install','--root',BUILD/'tools','--locked','--version',BINDGEN,
            '--jobs',jobs,'wasm-bindgen-cli')
    stage()
    os.environ['RUSTFLAGS'] = f'--cfg=web_sys_unstable_apis --remap-path-prefix={Path.home()}=~'
    os.environ['CARGO_NET_GIT_FETCH_WITH_CLI'] = 'true'
    run('cargo','build','--locked','--release','--target',TARGET,'--jobs',jobs,cwd=BRIDGE)
    run(tool,BRIDGE/'target'/TARGET/'release/ce_flash.wasm','--target','web','--no-typescript',
        '--out-dir',RUNTIME,'--out-name','ce-ui')
    glue = RUNTIME/'ce-ui.js'
    notices = [f'https://github.com/ruffle-rs/ruffle/tree/{REV}',
               'Modified for OffscreenCanvas and AVM1 access from the game client.',
               *(SOURCE/'LICENSE.md').read_text().splitlines()]
    save(RUNTIME/'ce-ui.mjs',glue.read_text()+'\n'+'\n'.join('// '+s for s in notices)+'\n')
    glue.unlink()


if __name__ == '__main__':
    build()
