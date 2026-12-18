#!/usr/bin/env python3
"""Build an event and offset index only. Audio remains in the selected game files."""
import os, sys, struct, json, re
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from collections import Counter
os.umask(0o077)
root=Path(__file__).resolve().parents[1]
game=Path(os.environ.get('CRYSIS_GAME',Path.home()/'wasm-game-data/crysis/Game'))
out=root/'.work/runtime/audio-index.json'
samples=[]
events={}
voices={}
banks={}
def stem(name):
    return Path(name.replace(chr(92),'/')).stem.lower()
def read_bank(archive,path):
    base=data_start(archive,archive.getinfo(path))
    with archive.open(path) as source:
        magic,count,size,pcm,version,flags=struct.unpack('<4sIIIII',source.read(24))
        if magic!=b'FSB3' or count>100000 or size>16*1024*1024:raise ValueError(path)
        table=source.read(size)
    pos=0
    offset=24+size
    names={}
    for _ in range(count):
        length,raw,n,nb,_,_,mode,hz,_,_,_,channels=struct.unpack_from('<H30sIIIIIIHHHH',table,pos)
        if length<64 or pos+length>size or offset+nb>24+size+pcm:raise ValueError((path,pos))
        name=stem(raw.split(b'\0')[0].decode('latin1'))
        fmt='ima' if mode&0x400000 else 'pcm' if mode&0x10 else 'mpeg'
        names.setdefault(name,[]).append(len(samples))
        samples.append([0,base+offset,nb,n,hz,channels,fmt])
        pos+=length
        offset+=nb
    banks[stem(path)]=names
def data_start(archive,entry):
    if entry.compress_type!=0:raise ValueError('Expected stored entry: '+entry.filename)
    archive.fp.seek(entry.header_offset)
    header=archive.fp.read(30)
    if header[:4]!=b'PK\x03\x04':raise ValueError(entry.filename)
    return entry.header_offset+30+sum(struct.unpack_from('<HH',header,26))

def db(node):
    return round(10**(float(node.findtext('volume_db','0'))/20),5)

def wet_gain(event):
    # The FMOD project stores the level of each event's reverb send in dB.
    # Keep old assets and events without an explicit send dry.
    value=float(event.findtext('reverblevel_db','-60'))
    return 0 if value<=-60 else round(10**(value/20),6)

def read_events(project):
    defs={}
    for d in project.iter('sounddef'):
        variants=[]
        for w in d.findall('waveform'):
            bank=banks.get(w.findtext('soundbankname','').lower(),{})
            name=stem(w.findtext('filename',''))
            # FMOD FSB3 sample names occupy at most 30 bytes.
            variants.extend(bank.get(name) or bank.get(name[:30],[]))
        if variants:defs[d.findtext('name').lower()]=(variants,db(d))
    def visit(group,key):
        for e in group.findall('event'):
            if e.findtext('istemplate')=='Yes':continue
            layers=[]
            params={p.findtext('name','').lower():[float(p.findtext('rangemin','0')),float(p.findtext('rangemax','1'))]
                    for p in e.findall('parameter')}
            radius=params.get('distance',[float(e.findtext('mindistance','1')),float(e.findtext('maxdistance','10000'))])
            for layer in e.findall('layer'):
                # Dialogue events place a runtime-supplied voice sample in a
                # placeholder layer. Keep the PC effects on that layer apart
                # from background loops, which are not the spoken line.
                if key=='sounds/dialog:dialog' and layer.findtext('sound/name')=='dummy':
                    filters=[]
                    for env in layer.findall('envelope'):
                        if env.findtext('_PC_enable')=='0' or env.findtext('mute')=='1':continue
                        points=[[float(v) for v in p.text.split(',')[:2]] for p in env.findall('point')]
                        if not points:continue
                        filters.append([env.findtext('dsp_name').removeprefix('FMOD '),
                            int(env.findtext('dsp_paramindex','0')),env.findtext('parametername','').lower(),
                            int(env.findtext('mappingmethod','0')),points])
                    voices[e.findtext('name').lower()]=dict(
                        gain=round(db(e)*float(layer.findtext('sound/volume','1')),5),
                        spatial=e.findtext('mode')=='x_3d',radius=radius,ranges=params,filters=filters,wet=wet_gain(e))
                    continue
                choices=[]
                for s in layer.findall('sound'):
                    ref=defs.get(s.findtext('name','').lower())
                    if not ref:continue
                    ids,gain=ref
                    choices.append([ids,round(float(s.findtext('volume','1'))*gain,5),
                                    float(s.findtext('x','0')),float(s.findtext('width','1')),
                                    s.findtext('loopmode')=='0'])
                if not choices:continue
                curves={}
                for env in layer.findall('envelope'):
                    if env.findtext('dsp_name')!='Volume' or env.findtext('_PC_enable')=='0':continue
                    param=env.findtext('parametername','').lower()
                    points=[[float(v) for v in p.text.split(',')[:2]] for p in env.findall('point')]
                    if param in params and points:curves[param]=points
                layers.append([choices,layer.findtext('controlparameter','').lower(),curves])
            if not layers:continue
            events[key+':'+e.findtext('name').lower()]=[
                layers,db(e),e.findtext('mode')=='x_3d',radius[0],radius[1],e.findtext('oneshot')=='No',
                int(e.findtext('maxplaybacks','8')),params,int(e.findtext('priority','128')),wet_gain(e)]
        for sub in group.findall('eventgroup'):
            visit(sub,key+':'+sub.findtext('name').lower())
    visit(project,'sounds/'+project.findtext('name').lower())

def main():
    archives=['Sounds.pak','Localized/English.pak']
    with ZipFile(game/archives[0]) as p:
        for path in p.namelist():
            if path.lower().endswith('.fsb'):read_bank(p,path)
        for path in p.namelist():
            if path.lower().endswith('.fdp'):read_events(ET.fromstring(p.read(path)))
    # The original Island timeline uses the sound definition's older name.
    # The project's free-fall event points at the same wave and includes its
    # level and loop envelope. The open-parachute event has different levels.
    island='sounds/environment:island_sfx:'
    if island+'parachute_freefall_loop' in events:
        events.setdefault(island+'halo_jump_falling_loop',events[island+'parachute_freefall_loop'])
    bank_count=len(samples)
    dialogue={}
    with ZipFile(game/archives[1]) as z:
        for entry in z.infolist():
            if not entry.filename.lower().endswith('.mp2') or entry.file_size<4:continue
            offset=data_start(z,entry)
            z.fp.seek(offset)
            header=z.fp.read(4)
            if header[:2]!=b'\xff\xfd':raise ValueError(entry.filename)
            hz=(44100,48000,32000)[(header[2]>>2)&3]
            bitrate=(0,32,48,56,64,80,96,112,128,160,192,224,256,320,384)[header[2]>>4]
            count=round(entry.file_size*hz/(144000*bitrate))*1152
            channels=1 if header[3]>>6==3 else 2
            dialogue[entry.filename.lower().removeprefix('languages/')[:-4]]=len(samples)
            samples.append([1,offset,entry.file_size,count,hz,channels,'mpeg'])
    files=[[path,(game/path).stat().st_size] for path in archives]
    if not all(0<=pos<pos+n<=files[f][1] for f,pos,n,*_ in samples):raise ValueError('invalid audio offsets')
    if not events or not dialogue:raise ValueError('Missing event or dialogue metadata')
    out.parent.mkdir(exist_ok=True,parents=True)
    temp=out.with_suffix('.tmp')
    temp.write_text(json.dumps(dict(files=files,events=events,samples=samples,dialogue=dialogue,voices=voices),separators=(',',':')))
    temp.replace(out)
    print(f'Indexed {bank_count} samples, {len(events)} events and {len(dialogue)} dialogue files and {len(voices)} voice presets')
if __name__=='__main__':main()
