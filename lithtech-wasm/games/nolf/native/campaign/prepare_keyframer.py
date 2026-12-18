"""Select NOLF's original keyframer routines for the private LT2 build."""
import re


def prepare_keyframer(read, method, write, parser_src, parser_h, utilities):
    source = read('NOLF/ObjectDLL/KeyFramer.cpp', '7295929a8c0f4778181e4133f5002eeb1013ff4065b6b1224916adebd8cbc08f')
    key = read('NOLF/ObjectDLL/Key.cpp', '6e6e4bde4fe7413e23b431e006c709f6a8bde3669c8880cfc957aedef2d3162b')
    data = read('NOLF/ObjectDLL/KeyData.cpp', '999cf920065ae9bee66acccb730a5882b180c47012a7aa8d692bff7ff892d8f9')
    bezier = read('sdk/inc/ltbeziercurve.h', '982fd6499c4fcdc552b366aaf77af4c2e0412544e2a9bf6bc5b5cac0be9d958c')
    quat = read('sdk/inc/ltquatbase.cpp', '73616a8f9914603b35a2c1d8fc6a9559ae807851718240364cd70d3588d2161f')
    geometry = read('runtime/shared/src/geomroutines.cpp', '6e613e26d9be3d8a91f66bcea93e4a531816fa0abcd6d5a1a00d7f73ac9ddf20')

    # The host binds DAT properties before the first tick. Its clock replaces
    # the Win32 scheduler and the load-game player synchronization barrier.
    update = method(source, 'void KeyFramer::Update')
    update = 'void KeyFramer::Update() {\n' + update[update.index('float fTime = g_pLTServer'):]
    process = method(source, 'void KeyFramer::ProcessCurrentKey')
    # Queue the original sound/message/print flags for the host, so a message
    # cannot destroy an object in the middle of a key traversal.
    process = (process[:process.index('if (pOldCurKey->keyData.m_nKeyType & SOUND_KEY)')]
               + 'dispatch(pOldCurKey->keyData);\n' + process[process.index('if (m_pDestinationKey)'):])
    # The host validates one complete command list before handing it to the
    # SDK. Derive its recognized verb set from the checked dispatch function.
    trigger = method(source, 'void KeyFramer::TriggerMsg')
    verbs = re.findall(r'_stricmp\(parse\.m_Args\[0\], ("[A-Z]+")\)', trigger)
    commands = 'constexpr const char* commands[] = {' + ', '.join(verbs) + '};'
    trigger = trigger.replace('HOBJECT hSender', 'HOBJECT').replace('atof(', 'finiteOffset(')
    # Decode all per-key metadata through the SDK. The DAT object is already
    # resolved so property access need not go through the global engine.
    props = method(key, 'LTBOOL Key::ReadProp').replace('GetServerDE()', '&properties')
    copy = method(data, 'LTBOOL KeyData::Copy').replace('BaseClass::GetServerDE()', 'pKey ? &pKey->properties : nullptr')
    waves = ''.join(method(utilities, signature) for signature in (
        'float WaveFn_Linear', 'float WaveFn_Sine', 'float WaveFn_SlowOff',
        'float WaveFn_SlowOn', 'WaveFn GetWaveFn', 'WaveType ParseWaveType'))
    routines = ''.join(method(source, signature) for signature in (
        'LTBOOL KeyFramer::ReadProps', 'LTFLOAT GetKFWaveValue', 'void KeyFramer::CalculateVelocityInfo', 'LTBOOL KeyFramer::CalcCurPos',
        'KEYNODE* KeyFramer::FindKey', 'void KeyFramer::GoToKey', 'void KeyFramer::MoveToKey',
        'void KeyFramer::On', 'void KeyFramer::Off', 'void KeyFramer::Pause', 'void KeyFramer::Resume',
        'void KeyFramer::Forward', 'void KeyFramer::Backward', 'void KeyFramer::ToggleDir'))
    write('lt2_keyframer.inc', '\n'.join((
        parser_h, parser_src[parser_src.index('#define QUOTE_CHAR'):],
        bezier[bezier.index('#define DEFAULT_BEZIER_SUBDIVISIONS'):bezier.rindex('#endif')],
        quat[quat.index('static int g_QNext'):quat.index('void quat_ConvertToMatrix')],
        method(quat, 'void quat_ConvertFromMatrix'), method(quat, 'void quat_Slerp'),
        method(geometry, 'void gr_SetupMatrixEuler'),
        source[source.index('#define CURVE_PTS'):source.index('#define KF_UPDATE_DELTA')],
        waves, props, copy, routines, process, update, commands, trigger)))
