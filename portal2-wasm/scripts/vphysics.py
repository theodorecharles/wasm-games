"""Build VPhysics with the supplied game's public ABI. Leave inputs intact."""
import ast
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from compile_flags import flags

out=Path('/out/native/vphysics')
base=Path('/legacy')
overlay=out/'overlay'
overlay.mkdir(exist_ok=True)
def edit(name,changes):
    text=(base/name).read_text(encoding='latin1')
    for pattern,replacement,count in changes:
        text,actual=re.subn(pattern,replacement,text,flags=re.MULTILINE)
        if actual!=count:
            raise ValueError((name,pattern,actual,count))
    (overlay/name).write_text(text,encoding='latin1')
for p in base.iterdir():
    if p.suffix in ('.cpp','.h'):
        edit(p.name,[])
edit('main.cpp',[(r'^#include "vphysics_interfaceV30.h"$','',1)])
edit('vcollide_parse_private.h',[(r'\bOUT_Z_ARRAY ', '',2)])
edit('vcollide_parse.cpp',[
    # Portal 2 reads the contents mask from solid_t. Its game key handler
    # supplies default object parameters and ignores unknown keys.
    (r'pSolid->params.enableCollisions = false;',r'\g<0>'+'\n\tpSolid->contents = CONTENTS_SOLID;',1),
    (r'(?=^\t\telse if \( !Q_stricmp\( key, "massCenterOverride" \) \))','''        else if (!Q_stricmp(key, "contents"))
        {
            pSolid->contents = static_cast<int>(strtoul(value,nullptr,10));
        }
''',1),
    (r'V_strcpy_safe\( ([\w>.-]+), ([^;]+) \);',r'V_strncpy( \1, \2, sizeof(\1) );',2),
    (r'(?=^\tvoid\s+ParseCustom\( void \*pCustom)', '''
    void ParseCollisionRules(ragdollcollisionrules_t *,IVPhysicsKeyHandler *) override;
    void ParseRagdollAnimatedFriction(ragdollanimatedfriction_t *,IVPhysicsKeyHandler *) override;
''',1),
    (r'\Z','\n#include "/bridge/physics-keys.inc"\n',1)])
edit('vphysics_saverestore.h',[
    (r'\{ offsetof\(classNameTypedef,name\), 0 \}', 'offsetof(classNameTypedef,name)',3)])
edit('physics_constraint.cpp',[(r'(MatrixGetColumn\( constraintToWorld, [^,]+, )&pHingeOut',r'\1pHingeOut',2)])
for src,count in [('ledgewriter',3),('physics_vehicle',2),('physics_virtualmesh',1),('physics_shadow',2)]:
    edit(src+'.cpp',[(r'\b(?:max|min)(?=\()',lambda m:m[0].upper(),count)])
edit('trace.cpp',[
    (r'\b(?:max|min)(?=\()',lambda m:m[0].upper(),4),
    (r'AssertMsg\( simplex.vertCount == 3,','AssertMsg1( simplex.vertCount == 3,',1)])
edit('physics_collide.cpp',[
    (r'\b(TetrahedronVolume|TriangleArea)\(',r'IVP\1(',5),
    (r'(?=^\tvirtual void\s+VCollideLoad\()', '''
    IVPhysicsKeyParser *VPhysicsKeyParserCreate(vcollide_t *) override;
    float CollideGetRadius(const CPhysCollide *) override;
    void *VCollideAllocUserData(vcollide_t *,size_t) override;
    void VCollideFreeUserData(vcollide_t *) override;
    void VCollideCheck(vcollide_t *,const char *) override;
    bool TraceBoxAA(const Ray_t &,const CPhysCollide *,trace_t *) override;
''',1),
    (r'(?<=memset\( pOutput, 0, sizeof\(\*pOutput\) \);)\n\tint position = 0;', '''
    if(!pBuffer || solidCount<0 || solidCount>32767 || bufferSize<0) return;
    int end=0;
    for(int i=0;i<solidCount;i++) {
        if(bufferSize-end<4) return;
        int size;
        memcpy(&size,pBuffer+end,4);
        end+=4;
        if(size<=0 || size>bufferSize-end) return;
        end+=size;
    }
    int position = 0;''',1),
    (r'pOutput->pKeyValues = new char\[keySize\];',
     'pOutput->pKeyValues = new char[keySize+1];\\n\\tpOutput->pKeyValues[keySize] = 0;',1),
    (r'pOutput->descSize = 0;', 'pOutput->descSize = MIN(keySize,65535);',1),
    (r'^\tdelete\[\] pVCollide->solids;',r'\tVCollideFreeUserData(pVCollide);\n\g<0>',1),
    (r'\Z','\n#include "/bridge/physics-collision.inc"\n',1)])
edit('physics_shadow.cpp',[
    (r'^\tbool IsInContact\( void \);',r'\g<0>\n\tuint32 GetContactState(uint16 flags) override;',1),
    (r'^bool CPlayerController::IsInContact\( void \)\n\{[\s\S]*?^\}', '''bool CPlayerController::IsInContact() {
    return (GetContactState(0) & PLAYER_CONTACT_PHYSICS)!=0;
}
uint32 CPlayerController::GetContactState(uint16 flags) {
    if(!m_pObject) return 0;
    auto *self=m_pObject->GetObject();
    if(!self || !self->flags.collision_detection_enabled) return 0;
    uint32 state=0;
    extern IVP_Real_Object *GetOppositeSynapseObject(IVP_Synapse_Friction *);
    for(auto *s=self->get_first_friction_synapse();s;s=s->get_next()) {
        auto *object=GetOppositeSynapseObject(s);
        if(!object || !object->flags.collision_detection_enabled) continue;
        auto *body=static_cast<CPhysicsObject *>(object->client_data);
        if(!body) continue;
        if(body->GetGameFlags() & flags) state|=PLAYER_CONTACT_GAMEOBJECT;
        auto *core=object->get_core();
        if(!core->physical_unmoveable && !core->pinned && !body->IsControlledByGame())
            state|=PLAYER_CONTACT_PHYSICS;
    }
    return state;
}''',1)])
edit('physics_material.cpp',[
    (r'(?=^\s*virtual int\s+SurfacePropCount\( void \) const;)', '\tISaveRestoreOps *GetMaterialIndexDataOps() const override;\n',1),
    (r'\Z','\n#include "/bridge/physics-material.inc"\n',1),
    (r'(m_props|m_fileList)\.Size\(\)',r'\1.Count()',6),
    (r'V_isdigit\( value\[0\]\)','isdigit(static_cast<unsigned char>(value[0]))',1),
    (r'prop.data.sounds.stepleft =','prop.data.sounds.walkStepLeft = prop.data.sounds.runStepLeft =',1),
    (r'prop.data.sounds.stepright =','prop.data.sounds.walkStepRight = prop.data.sounds.runStepRight =',1)])

edit('physics_object.h',[
    (r'class CPhysicsObject : public IPhysicsObject','class CPhysicsObject : public IPredictedPhysicsObject',1),
    (r'void\s+RecheckContactPoints\(\);','''void RecheckContactPoints(bool search = false) override;
    void SetSphereRadius(float radius) override;
    void SetUseAlternateGravity(bool on) override;
    void SetCollisionHints(uint32 hints) override { m_collisionHints = hints; }
    uint32 GetCollisionHints() const override { return m_collisionHints; }
    IPredictedPhysicsObject *GetPredictedInterface() const override;
    void SyncWith(IPhysicsObject *source) override;
    void SetErrorDelta_Position(const Vector &delta) override;
    void SetErrorDelta_Velocity(const Vector &delta) override;''',1),
    (r'(?=^[ \t]*unsigned short\s+m_materialIndex;)', '''
    uint32 m_collisionHints;
    bool m_alternateGravity;
    friend class CPhysicsEnvironment;
''',1)])
edit('physics_object.cpp',[
    (r'CPhysicsObject::RecheckContactPoints\(\)','CPhysicsObject::RecheckContactPoints(bool search)',1),
    (r'^\tDestroyFrictionSnapshot\( pSnapshot \);',r'\g<0>'+'\n\tif (search) RecheckCollisionFilter();',1),
    (r'm_pObject->get_core\(\)->environment->get_gravity_controller\(\)',
     r'(m_alternateGravity ? GetVPhysicsEnvironment()->AlternateController() : \g<0>)',2),
    (r'\Z','\n#include "/bridge/physics-object.inc"\n',1)])
edit('physics_environment.h',[
    (r'^class IVP_Environment;', 'class IVP_Environment;\nclass IVP_Standard_Gravity_Controller;\nstruct PredictionFrame;',1),
    (r'(?=^[ \t]*void\s+SetGravity\()', '''
    void SetAlternateGravity(const Vector &gravity) override;
    void GetAlternateGravity(Vector *out) const override { *out = m_alternateGravity; }
    IVP_Controller *AlternateController() const;
    float GetDeltaFrameTime(int maxTicks) const override;
    void ForceObjectsToSleep(IPhysicsObject **objects, int count) override;
    void DestroyCollideOnDeadObjectFlush(CPhysCollide *model) override;
    void SetPredicted(bool enabled) override;
    bool IsPredicted() override { return m_predicted; }
    bool HasPrediction() const { return m_predicted; }
    void SetPredictionCommandNum(int n) override { m_command = n; }
    int GetPredictionCommandNum() override { return m_command; }
    void DoneReferencingPreviousCommands(int command) override;
    void RestorePredictedSimulation() override;
    void CorrectHistory(IPhysicsObject *body, const Vector *position, const Vector *velocity);
''',1),
    (r'(?=^[ \t]*IVP_Environment\s+\*m_pPhysEnv;)', '''
    void RecordPrediction();
    void ForgetObject(IPhysicsObject *body);
    void FlushShapes();
    IVP_Standard_Gravity_Controller *m_alternateController;
    Vector m_alternateGravity;
    CUtlVector<CPhysCollide *> m_retiredShapes;
    CUtlVector<PredictionFrame *> m_history;
    int m_command = -1;
    bool m_predicted = false;
''',1)])
edit('physics_environment.cpp',[
    (r'^\s*m_pPhysEnv = env_manager->create_environment[^;]+;',r'\g<0>'+'''
    m_alternateController = new IVP_Standard_Gravity_Controller;
    SetAlternateGravity(vec3_origin);''',1),
    (r'^\tdelete m_pPhysEnv;', '    SetPredicted(false);\n    delete m_pPhysEnv;\n    delete m_alternateController;',1),
    (r'(?=^[ \t]*m_objects.FastRemove\( (?:iIndex|index) \);)', '\n    ForgetObject(pObject);\n',2),
    (r'^\tpPhysics->ForceSilentDelete\(\);','''    const uint32 hints = pPhysics->GetCollisionHints();
    const bool alternate = pPhysics->m_alternateGravity;
    pPhysics->ForceSilentDelete();''',1),
    (r'^\tpDest->m_objects.AddToTail\( pObject \);',r'\g<0>'+'''
    pPhysics->SetCollisionHints(hints);
    pPhysics->SetUseAlternateGravity(alternate);''',1),
    (r'^\tVirtualMeshPSI\(\);','\tVirtualMeshPSI();\n    if (m_predicted && m_command >= 0) RecordPrediction();',1),
    (r'^\tm_pDeleteQueue->DeleteAll\(\);','\tm_pDeleteQueue->DeleteAll();\n    FlushShapes();',1),
    (r'\Z','\n#include "/bridge/physics-environment.inc"\n',1)])

options=[x for x in flags if not x.startswith('-Igame/') and x not in ('-DUSES_SAVERESTORE','-DPORTAL')]
options+=['-Ipublic/mathlib','-I'+str(overlay),'-DVPHYSICS_EXPORTS','-DHAVANA_CONSTRAINTS','-DHAVOK_MOPP',
          '-DIVP_VERSION_SDK','-Wno-register','-Wno-deprecated-register','-Wno-nontrivial-memcall',
          '-Wno-error=c++11-narrowing','-Wno-macro-redefined','-Wno-writable-strings']
options+=['-I/ivp/'+d for d in ('ivp_intern','ivp_collision','ivp_physics','ivp_surface_manager',
                               'ivp_utility','ivp_controller','ivp_compact_builder','havana/havok','havana')]
tree=ast.parse((base/'wscript').read_text())
names,=[ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n,ast.Assign)
        and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='source']
units=[overlay/n if '/' not in n else Path('public/filesystem_helpers.cpp')
       for n in names if n!='../public/tier0/memoverride.cpp']
assert len(units)==21 and len(set(units))==len(units) and all(p.is_file() for p in units)
def compile_one(src):
    obj=out/(src.name+'.o')
    log=out/(src.name+'.log')
    with log.open('wb') as stream:
        rc=subprocess.run(['em++',*options,'-c',src,'-o',obj],stdout=stream,stderr=stream).returncode
    if rc:
        return src.name,None,next((line for line in log.read_text(errors='replace').splitlines() if 'error:' in line),'compile failed')
    return src.name,{'obj':obj.name,'sha256':sha256(obj.read_bytes()).hexdigest()},None
archive=out/'vphysics.a'
archive.unlink(missing_ok=True)
with ThreadPoolExecutor(5) as workers:
    results=list(workers.map(compile_one,units))
objects={n:v for n,v,e in results if v}
failures={n:e for n,v,e in results if e}
(out/'build.json').write_text(json.dumps(dict(source=os.environ['REVISION'],sdk=os.environ['SDK'],
    ivp=os.environ['IVP'],flags=options,objects=objects,failures=failures,missing=[]),indent=2))
print('VPhysics',len(objects),'compiled,',len(failures),'failed')
if failures:
    print(*list(dict.fromkeys(failures.values()))[:6],sep='\n')
    raise SystemExit(1)
subprocess.run(['emar','rcs',archive,*[out/v['obj'] for v in objects.values()]],check=True)
