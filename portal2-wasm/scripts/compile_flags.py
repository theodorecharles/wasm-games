"""Consistent target ABI for private Emscripten builds."""
flags="""-std=gnu++14 -msimd128 -msse -msse2 -fno-strict-aliasing -fno-strict-overflow -fPIC
-Igame/shared/econ -Igcsdk/steamextra -Ipublic/gcsdk
-DNO_STEAM -DNO_STEAM_GAMECOORDINATOR -DUSE_SDL=1 -Ithirdparty/SDL2 -Igame/shared/episodic -Igame/client/hl2/elements -O1 -pthread -ferror-limit=12
-include ctime -include emmintrin.h -include cmath -include cstdint -include emscripten/emscripten.h
-DNDEBUG -DPOSIX -D_POSIX -DLINUX -D_LINUX -D__GCC__ -DGNUC
-DPLATFORM_POSIX -DNO_HOOK_MALLOC -DPORTAL2 -DPORTAL -DUSES_SAVERESTORE
-DVERSION_SAFE_STEAM_API_INTERFACES -DDX_TO_GL_ABSTRACTION -Xclang -ivfsoverlay -Xclang /out/vfs.json
-Igame/{role} -Igame/{role}/portal -Igame/{role}/portal2 -Igame/{role}/hl2 -Igame/{role}/episodic
-Igame/shared -Igame/shared/portal -Igame/shared/portal2 -Igame/shared/hl2 -Igame/shared/multiplayer
-Ipublic -Ipublic/tier0 -Ipublic/tier1 -Icommon -Ithirdparty/protobuf-2.3.0/src -Ipublic/engine -Ipublic/steam""".split()

def options_for(role):
    options=[x.format(role=role) for x in flags]+['-Ipublic/meshutils','-Wno-error=c++11-narrowing']
    if role in ('engine','client','server'):
        options+=['-DBINK_VIDEO']
    from projects import LIBRARIES,SYSTEMS
    if role in SYSTEMS and role!='vscript':
        options=[x for x in options if not x.startswith('-Igame/') and x not in ('-DPORTAL','-DUSES_SAVERESTORE')]
        options+=['-Ipublic/mathlib','-I'+SYSTEMS[role].rsplit('/',1)[0]]
        options+={
            'filesystem_stdio':['-DFILESYSTEM_STDIO_EXPORTS','-DDONT_PROTECT_FILEIO_FUNCTIONS','-DPROTECTED_THINGS_ENABLE'],
            'datacache':['-DMDLCACHE_DLL_EXPORT'],
            'matchmaking':['-DNO_STRING_T','-DVECTOR','-DPROTECTED_THINGS_ENABLE','-DMATCHMAKING_DLL',
                           '-Igame/shared','-Icommon/xlast_portal2'],
            'inputsystem':['-DNO_STRING_T','-DPROTECTED_THINGS_ENABLE'],
            'studiorender':['-DSTUDIORENDER_EXPORTS','-DPROTECTED_THINGS_ENABLE'],
            'materialsystem':['-DDEFINE_MATERIALSYSTEM_INTERFACE','-DMATERIALSYSTEM_EXPORTS','-DPROTECTED_THINGS_ENABLE'],
            **{name:['-Imaterialsystem','-Imaterialsystem/stdshaders/fxctmp9',
                '-Imaterialsystem/stdshaders/vshtmp9','-DFAST_MATERIALVAR_ACCESS',
                '-D'+name.upper()+'_DLL_EXPORT'] for name in ('stdshader_dx9','stdshader_dbg')},
            'shaderlib':['-Imaterialsystem','-DFAST_MATERIALVAR_ACCESS'],
            'vgui2':['-Ivgui2/include','-DDONT_PROTECT_FILEIO_FUNCTIONS','-I/out/freetype/dist/include/freetype2'],
            'vgui_surfacelib':['-I/out/freetype/dist/include/freetype2'],
            'vguimatsurface':['-I/out/freetype/dist/include/freetype2','-DBENCHMARK','-DVGUIMATSURFACE_DLL_EXPORT',
                              '-DGAMEUI_EXPORTS','-DDONT_PROTECT_FILEIO_FUNCTIONS','-DPROTECTED_THINGS_ENABLE'],
            'scenefilecache':['-Igame/shared','-DPROTECTED_THINGS_ENABLE'],
            'soundemittersystem':['-Igame/shared','-DSOUNDEMITTERSYSTEM_EXPORTS','-DPROTECTED_THINGS_ENABLE']
        }[role]
    elif role=='vscript':
        options=[x for x in options if not x.startswith('-Igame/') and x not in ('-DPORTAL','-DUSES_SAVERESTORE')]
        options+=['-DVSCRIPT_DLL_EXPORT','-Ipublic/mathlib','-Ivscript','-Ivscript/languages/squirrel/include',
                  '-Ivscript/languages/squirrel/sqplus','-I/out/vscript','-include','functional',
                  '-include','/bridge/squirrel-compat.h']
    elif role in LIBRARIES:
        options=[x for x in options if not x.startswith('-Igame/')]
        options+=['-Ipublic/mathlib','-I'+LIBRARIES[role].split('/')[0],'-I'+LIBRARIES[role].rsplit('/',1)[0]]
        options+={
            'tier2':['-Ipublic/tier2'],
            'tier3':['-Ipublic/tier3'],
            'dmxloader':['-DDMXLOADER_LIB'],
            'raytrace':['-Iutils/common'],
            'videocfg':['-Ipublic/videocfg'],
            'choreoobjects':['-Igame/shared','-Iutils/common'],
            'blobulator':['-DBLOBULATOR_LIB','-Igame/client','-include','tier0/platform.h'],
            'particles':['-DUSE_BLOBULATOR'],
            'vstdlib':['-DVSTDLIB_DLL_EXPORT']
        }.get(role,[])
    elif role=='engine':
        options=[x for x in options if not x.startswith('-Igame/') and x not in ('-DPORTAL','-DUSES_SAVERESTORE')]
        options+='''-I/bridge -Iengine -Iengine/audio -Iengine/audio/private -Iengine/audio/private/snd_op_sys
                    -Iengine/audio/public -Ipublic/mathlib -DUSE_CONVARS
                    -DVOICE_OVER_IP -DBUMPMAP -D__USEA3D -D_ADD_EAX_ -DENGINE_DLL'''.split()
    elif role in ('mathlib','tier1','tier0'):
        options=[x for x in options if not x.startswith('-Igame/')]
        options+=['-Ipublic/mathlib','-I'+role]
        if role=='tier0':
            options+=['-DTIER0_DLL_EXPORT','-DCROSS_PLATFORM_VERSION=1','-DPLATFORM_OVERRIDE_TIER0',
                      '-include','emscripten/threading.h','-include','algorithm','-include','sched.h']
        else:
            options+=['-DMATHLIB_LIB' if role=='mathlib' else '-DTIER1_STATIC_LIB']
    else:
        options+=['-I/out/generated']
        options+=['-DGAME_DLL','-Iutils/common'] if role=='server' else [
            '-DCLIENT_DLL','-DGAMEUI_EMBEDDED','-DGAMEUI_EXPORTS','-DNO_STRING_T',
            '-Igame/client/portal2/gameui','-Igame/client/game_controls']
    if role in ('bzip2','jpeglib'):
        options=['-O1','-fPIC','-pthread','-std=gnu11','-DNDEBUG','-Ipublic','-Iutils/'+role]
        if role=='jpeglib':
            options+=['-Ipublic/jpeglib','-DSTRICT']
    return options
