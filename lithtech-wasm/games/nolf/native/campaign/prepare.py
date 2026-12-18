"""Compile owner NOLF 1.003 routines outside the original Win32 project.

Nothing generated here belongs in the source tree. Verify complete inputs,
then bind the selected original methods to the LT2 single-player host.
"""
import argparse
import hashlib
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from prepare_keyframer import prepare_keyframer

parser = argparse.ArgumentParser()
parser.add_argument('--lithtech', required=True, type=Path)
parser.add_argument('--sdk', type=Path)
parser.add_argument('--output', required=True, type=Path)
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)

def read(path, digest):
    raw = (args.lithtech / path).read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f'Wrong owner source for {path}. Expected commit 0eab1828.')
    if args.sdk and path.startswith('NOLF/'):
        original = (args.sdk / path).read_bytes().replace(b'\r\n', b'\n')
        if original != raw:
            raise ValueError(f'Restored SDK mismatch for {path}')
        raw = original
    return raw.decode('latin1')

def method(src, signature):
    start = src.index('\n' + signature + '(') + 1
    return src[start:src.index('\n}', start)+2] + '\n'

def write(name, text):
    destination = args.output / name
    if not destination.is_file() or destination.read_bytes() != text.encode('utf-8'):
        destination.write_text(text, encoding='utf-8')

command = read('NOLF/ObjectDLL/CommandMgr.cpp','069602d58403c88c8778a3ca4382d821324e1a5d539782a5bb9aa2142bd880ac')
command_h = read('NOLF/ObjectDLL/CommandMgr.h','67b6c4277073745155c177f6081744104ffce266d39208f3eb0dce3743ea34c2')
trigger = read('NOLF/ObjectDLL/Trigger.cpp','e914cfa23f55dff4f824d87c4d9766425d3b2121f9e4e0e6a99f1e2e2b1f278a')
exit_trigger = read('NOLF/ObjectDLL/ExitTrigger.cpp','9f0a27730cffec3da223a6ac63114471ee81f2d5da06b97312f3ed28b3dacd8d')
player = read('NOLF/ObjectDLL/PlayerObj.cpp','956d1c0de5d447fc418a6ca93549e5c7aa0358d03aad231703c47ff7f34b54ef')
stats = read('NOLF/ClientShellDLL/PlayerStats.cpp','1b3ae5e621361de72735897845a3e86b9d127c2bedc939fbec90346f598ff668')
objectives = read('NOLF/Shared/Objectives.h','8912849728fa4698cbdf9a7f20b332650c9ee6e2ddc5d84a0e1c4f654cf6d395')
utilities = read('NOLF/Shared/CommonUtilities.cpp','18d29b57bf6591a64caa8a3d89714089975fd652e9d152cd192a537c29772e60')
messages = read('NOLF/Shared/MsgIDs.h','7f2afda0b94e1512dce515ee4ed199b50d8a83edba8888e72c5f4387e20df459')
parser_src = read('runtime/shared/src/conparse.cpp','27ecc38b928d66b6fdf350aef5609a1313fa203d30d7faec9d9efc82c66f4367')
parser_h = read('runtime/shared/src/conparse.h','715999adc3caccf820fdd30cebaa4d31438a777bdd7f3bed4d79d4aad3ed75b2')

# Keep the original protocol identifiers for the single-player client.
defines = '\n'.join(line for line in messages.splitlines() if re.match(
    r'#define\s+(?:MID_PLAYER_(?:INFOCHANGE|TRANSMISSION|CREDITS|POPUPTEXT)|'
    r'IC_(?:FADE_SCREEN|OBJECTIVE|MISSION_TEXT|MISSION_FAILED)_ID|OBJECTIVE_\w+_ID)\s+', line))
write('lt2_defs.inc', defines+'\n'+parser_h+'\n'+command_h+'\n'+
      objectives.replace('#include "ltbasedefs.h"',''))
command = command[command.index('CCommandMgr* g_pCmdMgr'):]
command = command.replace('vsprintf(pMsg, msg, marker)', 'vsnprintf(pMsg, sizeof(pMsg), msg, marker)')
command = command.replace('CPrint(s_ValidCmds[i].pSyntax)', 'CPrint("%s", s_ValidCmds[i].pSyntax)')
random = utilities[utilities.index('int GetRandom()'):utilities.index('// WAVE FUNCTIONS.')]
random = random.replace('rand()', 'campaignRandom()').replace('/ RAND_MAX','/ static_cast<float>(RAND_MAX)')
trigger_funcs = ''.join(method(trigger, signature) for signature in (
    'LTBOOL Trigger::ReadProp','void Trigger::ObjectTouch','void Trigger::Save','void Trigger::Load',
    'void Trigger::HandleTriggerMsg','void Trigger::DoTrigger','void Trigger::RequestActivate',
    'LTBOOL Trigger::Update','void Trigger::UpdateDelayingActivate','LTBOOL Trigger::Activate'))
update = method(stats,'void CPlayerStats::UpdateObjectives')
update = update[:update.index('if (g_pGameClientShell')] + update[update.index('switch (nType)'):]
objective = method(player,'LTBOOL CPlayerObj::HandleObjectiveMessage')
objective = objective[:objective.index('GameType eGameType')] + 'uint8 nTeam = 0;\n' + objective[objective.index('HMESSAGEWRITE hMessage'):]
player_messages = ''.join(method(player, 'LTBOOL CPlayerObj::Handle' + name + 'Message')
                          for name in ('MissionText', 'MissionFailed', 'Transmission',
                                       'FadeScreen', 'Credits', 'Popup'))
write('lt2_methods.inc', '\n'.join((
    parser_src[parser_src.index('#define QUOTE_CHAR'):], random, command, trigger_funcs,
    method(exit_trigger,'LTBOOL ExitTrigger::ReadProp'), method(exit_trigger,'void ExitTrigger::PostPropRead'),
    method(exit_trigger,'LTBOOL ExitTrigger::Activate'), method(player,'void CPlayerObj::StartLevel'),
    objective, update, player_messages)))
door = read('NOLF/ObjectDLL/Door.cpp', '377bca3664dde83064c9bc4a7bd455388e9df98f17c1c5a3826c1fe94f6055ba')
rotating = read('NOLF/ObjectDLL/RotatingDoor.cpp', '9828c73465d0d248e0cd048cb80ffd745022ec9b2f78078d42031322c8c1a631')
switch = read('NOLF/ObjectDLL/Switch.cpp', '21827bb1e906e0694722b5b555a712189347e6fd6cdd9f4f809f85cc1d4eba39')
write('lt2_movers.inc', '\n'.join((
    method(door, 'LTFLOAT GetDoorWaveValue'),
    method(door, 'void Door::CalculateNewPos'),
    method(door, 'void Door::TriggerHandler'),
    method(door, 'void Door::TriggerLink'),
    method(door, 'void Door::TriggerClose'),
    method(rotating, 'LTBOOL RotatingDoor::CalcAngle'),
    method(switch, 'void Switch::SetOpening'),
    method(switch, 'void Switch::SetClosing'))))
prepare_keyframer(read, method, write, parser_src, parser_h, utilities)
print('Prepared NOLF 1.003 single-player routines and console parser from checked owner sources.')
