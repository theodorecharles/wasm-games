#!/usr/bin/env node
// Generate an isolated overlay for the recovered SDK 6.0.6 build trees. The
// original browser patches and earlier release artifacts stay untouched.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import {withQ4ManagedReadyPrompt} from './q4-ready-prompt.mjs';

const [engine, work, output] = process.argv.slice(2);
const roots = {
  base: ['d3wasm/neo', 'd3wasm/neo/game'],
  sabot: ['d3wasm-sabot/neo', 'd3wasm-sabot/neo/game'],
  roe: ['d3wasm/neo', 'd3wasm-roe-game/neo/d3xp'],
  prey: ['prey-d3wasm/neo', 'prey-d3wasm/neo/game'],
  q4: ['openq4/src']
};
assert.ok(Object.hasOwn(roots, engine) && work && output, 'Expected base|sabot|roe|prey|q4, source root, output root');
const [source, game] = roots[engine];
const q4 = engine === 'q4', prey = engine === 'prey';
const managed = engine === 'sabot' || engine === 'base';
const managedQ4 = q4 && process.env.ID4_Q4_MANAGED_MP === '1';
const last = q4 ? 'q4wasmLastBrowserState' : 'd3wasmLastBrowserState';
function overlay(file, transform) {
  const original = path.resolve(work, file);
  const destination = path.resolve(output, file);
  assert.notEqual(original, destination);
  let text = fs.readFileSync(original, 'latin1');
  assert.ok(!text.includes('ID4WASM_'), 'refusing to stack capture overlays');
  const replace = (pattern, replacement, count = 1) => {
    let matches = 0;
    text = text.replace(pattern, (...args) => {
      matches++;
      return typeof replacement === 'function' ? replacement(...args) : replacement;
    });
    assert.equal(matches, count, `${file}: unexpected capture integration point ${pattern}`);
  };
  transform(replace);
  fs.mkdirSync(path.dirname(destination), {recursive: true});
  fs.writeFileSync(destination, text, 'latin1');
  console.log(file);
}

// Only native commands that actually pass the engine's selection/confirmation
// checks authorize capture. Never infer the action from coordinates or logs.
overlay(source + '/framework/Session_menu.cpp', replace => {
  if (managedQ4) {
    // gameDraw menus have their own dispatch path. Only an accepted close
    // (including "join auto close") can consume a pending trusted gesture.
    replace('const char *cmd = game->HandleGuiCommands( menuCommand );', line =>
      `idCmdArgs mpArgs;
        if ( Q4WASM_ManagedNetwork() ) mpArgs.TokenizeString( menuCommand, false );
        ${line}
        if ( !cmd && mpArgs.Argc() && !idStr::Icmp( mpArgs.Argv( mpArgs.Argc() - 1 ), "close" ) ) {
            ID4WASM_MenuIntent( 3 );
        }`);
    replace(/^#include "(?:framework\/)?Session_local\.h"/m, line =>
      line + '\nextern "C" int Q4WASM_ManagedNetwork();');
  }
  replace(/^#include "(?:framework\/)?Session_local\.h"/m, include =>
    `${include}\nextern void ID4WASM_MenuIntent( int kind );`);
  replace(/void idSessionLocal::HandleMainMenuCommands\( const char \*menuCommand \) \{[\s\S]*?(?=\n\})/, body => {
    let starts = 0, joins = 0, resumes = 0;
    body = body.replace(/if \( !idStr::Icmp\( cmd, "start(?:Game|Map)" \) \) \{/g, line => {
      starts++;
      return line + '\n\t\t\tID4WASM_MenuIntent( 1 );';
    });
    body = body.replace(/^\t\t\tcmdSystem->BufferCommandText\( CMD_EXEC_(?:NOW, va\( "[Cc]onnect |APPEND, "SpawnServer)/gm, line => {
      joins++;
      return '\t\t\tID4WASM_MenuIntent( 2 );\n' + line;
    });
    body = body.replace(/if \( !idStr::Icmp\( cmd, "close" \) \) \{[\s\S]*?if \( mapSpawned \) \{\s+ExitMenu\(\);/g, block => {
      resumes++;
      return block.replace('ExitMenu();', 'ID4WASM_MenuIntent( 3 );\n\t\t\t\tExitMenu();');
    });
    assert.deepEqual([starts, joins, resumes], [q4 ? 2 : 1, 3, 1], engine);
    return body;
  });
  replace('sessLocal.LoadGame( loadGameList[choice] );', line => 'ID4WASM_MenuIntent( 1 );\n\t\t\t' + line);
});

if (game) overlay(game + '/Game_local.cpp', replace => {
  if (prey) {
    replace(/$/, `
extern "C" int ID4WASM_PreyPlayerState() {
    // Roadhouse uses a private camera and the Human Head cinematic flag
    // independently of the global cinematic flag.
    if ( gameLocal.inCinematic ) return 5;
    idPlayer *player = gameLocal.GetLocalPlayer();
    if ( !player ) return 6;
    if ( player->GetPrivateCameraView() ) return 5;
    if ( player->IsType( hhPlayer::Type ) && static_cast<hhPlayer *>( player )->InCinematic() ) return 5;
    return 1;
}
`);
  } else {
    replace(/$/, '\nextern "C" bool ID4WASM_InCinematic() { return gameLocal.inCinematic; }\n');
  }
});

if (!q4 && !prey) overlay(source + '/ui/GuiScript.cpp', replace => {
  // Both the base game and expansion defer the final startGame command by
  // 2400ms. Arm intent when the native difficulty action starts that timeline.
  replace('win->win->ResetTime(atoi(*parm));', line => `if ( atoi(*parm) == 0 &&
            !idStr::Icmp( win->win->GetName(), "AnimNewGame" ) &&
            !idStr::Icmp( window->GetGui()->GetSourceFile(), "guis/mainmenu.gui" ) ) {
            extern void ID4WASM_MenuIntent( int );
            ID4WASM_MenuIntent( 4 );
        }
        ${line}`);
});

overlay(source + '/sys/linux/main.cpp', replace => {
  replace(`static int ${last} = -1;`, line => `${line}
${q4 ? '' : prey ? 'extern "C" int ID4WASM_PreyPlayerState();' : 'extern "C" bool ID4WASM_InCinematic();'}
// Apply only the launcher-owned settings. A dedicated setter keeps live
// changes independent of the console, config files and command queues.
extern "C" EMSCRIPTEN_KEEPALIVE int ID4WASM_BrowserPreferences( int level ) {
    if ( !cvarSystem || level < 1 || level > 3 ) return 0;
    char player[32] = { 0 };
    EM_ASM( {
        stringToUTF8( Module["idtech4PlayerName"] || "", $0, $1 );
    }, player, sizeof( player ) );
    if ( player[0] ) cvarSystem->SetCVarString( "ui_name", player );
    cvarSystem->SetCVarInteger( "com_machineSpec", level );
    cvarSystem->SetCVarInteger( "r_skipBump", level == 1 ? 1 : 0 );
    cvarSystem->SetCVarInteger( "image_anisotropy", level == 1 ? 1 : level == 2 ? 4 : 8 );
    // Send readback, including an equality bit instead of the player's name.
    EM_ASM( {
        postMessage( { type: 'native-preferences', level: $0, skipBump: $1,
            anisotropy: $2, nameApplied: !!$3 } );
    }, cvarSystem->GetCVarInteger( "com_machineSpec" ),
       cvarSystem->GetCVarInteger( "r_skipBump" ),
       cvarSystem->GetCVarInteger( "image_anisotropy" ),
       !idStr::Cmp( cvarSystem->GetCVarString( "ui_name" ), player ) );
    return 1;
}

void ID4WASM_MenuIntent( int kind ) {
    // Force a report even if an unavailable save returns to the same menu.
    ${last} = -1;
    EM_ASM( {
        postMessage( { type: 'capture-intent', action: $0 === 1 ? 'map' : ($0 === 2 ? 'join' : 'resume') } );
    }, kind );
}`);
  const gui = q4 || prey ? 'sessLocal.IsGUIActive()' : 'sessLocal.guiActive != NULL';
  const nativeCinematic = q4 ? 'game != NULL && game->InCinematic()' : 'ID4WASM_InCinematic()';
  const intro = prey ? '' : 'if ( sessLocal.guiIntro && sessLocal.guiActive == sessLocal.guiIntro ) return 5;';
  replace(`return ${gui} ? 2 : 1;`, prey ? `if ( sessLocal.IsGUIActive() ) return 2;
    return ID4WASM_PreyPlayerState();` : `${intro}
    if ( ${gui} ) return 2;
    if ( ${nativeCinematic} ) return 5;
    return 1;`);
  replace(/state: \$0 === 1 \? 'gameplay' : \(\$0 === [02] \? '[^']+' : '[^']+'\)/, line =>
    "state: $0 === 5 ? 'loading' : " + line.slice(7));
  if (prey) {
    replace('#include "framework/Session_local.h"', line => line + '\n#include "framework/Console.h"');
    replace('static int PREYWASM_CurrentBrowserState( void ) {', line => line +
      '\n    if ( console->Active() ) return 3;');
    replace("state: $0 === 5 ?", "state: $0 === 5 || $0 === 6 ?");
    replace("$0 === 2 ? 'paused'", "$0 === 2 || $0 === 3 ? 'paused'");
    replace("type: 'engine-state',", `type: 'engine-state',
            cinematicKind: $0 === 5 ? 'scene' : "",
            resumeAvailable: $1 !== 0,
            inputMode: $0 === 6 ? 'loading' : $0 === 5 ? 'cinematic' : $0 === 3 ? 'console' :
                ($0 === 1 ? 'gameplay' : 'menu'),`);
    replace('}, state );', '}, state, state == 3 && sessLocal.IsMapSpawned() && !sessLocal.IsGUIActive() );');
  } else {
    replace("inputMode: $0 === 1 ?", "inputMode: $0 === 5 ? 'cinematic' : $0 === 1 ?");
  }
  if (!q4 && !prey) {
    replace('    d3wasmLastBrowserState = -1;', '    if ( kind != 4 ) d3wasmLastBrowserState = -1;');
    replace('}, kind );', '}, kind == 4 ? 1 : kind );');
    replace('sessLocal.guiActive == sessLocal.guiIntro ) return 5;', 'sessLocal.guiActive == sessLocal.guiIntro ) return 7;');
    replace('}, state, resumeAvailable );', '}, state == 7 ? 5 : state, resumeAvailable, state == 7 );');
    replace("type: 'engine-state',", "type: 'engine-state', cinematicKind: $2 ? 'intro' : ($0 === 5 ? 'scene' : ''),");
    replace(/void D3WASM_BrowserKey\( int scan, int key, int down, int repeat \) \{/, line => `${line}
    if ( down && scan == SDL_SCANCODE_ESCAPE && !console->Active() ) {
        if ( repeat ) return;
        if ( sessLocal.guiIntro && sessLocal.guiActive == sessLocal.guiIntro ) {
            // The native intro GUI binds onESC to its startGame command.
            sessLocal.DispatchCommand( sessLocal.guiActive, "startGame", false );
            D3WASM_ReportBrowserState();
            return;
        }
        if ( sessLocal.mapSpawned && !sessLocal.guiActive && ID4WASM_InCinematic() ) {
            // ProcessEvent invokes the game-specific HandleESC and cinematic
            // skip rules. Never jump the player or advance the clock here.
            D3WASM_BrowserOpenMenu();
            D3WASM_ReportBrowserState();
            return;
        }
    }`);
  }
  if (managedQ4) {
    replace('static bool Q4WASM_MainMenuCanResume() {', line => `extern bool ID4WASM_WaitingForPlayer;
extern "C" int Q4WASM_ManagedNetwork();
${line}
    if ( Q4WASM_ManagedNetwork() && sessLocal.guiActive &&
         sessLocal.guiActive->State().GetBool( "gameDraw" ) ) return true;`);
    replace('if ( !sessLocal.IsMapSpawned() ) return 0;', line =>
      'if ( ID4WASM_WaitingForPlayer && !( sessLocal.guiMsg && sessLocal.guiActive == sessLocal.guiMsg ) ) return 6;\n\t' + line);
    replace("state: $0 === 5 ?", "state: $0 === 5 || $0 === 6 ?");
    replace("inputMode: $0 === 5 ?", "inputMode: $0 === 6 ? 'connecting' : $0 === 5 ?");
  }
  if (managed) {
    replace(/if \( !sessLocal\.mapSpawned \) \{\s+return 0;/, block =>
      block.replace('return 0;', 'return sessLocal.IsMultiplayer() ? 6 : 0;'));
    replace("state: $0 === 5 ?", "state: $0 === 5 || $0 === 6 ?");
    replace("inputMode: $0 === 5 ?", "inputMode: $0 === 6 ? 'connecting' : $0 === 5 ?");
    replace('static void D3WASM_ReportBrowserState() {', line => `static bool ID4WASM_MultiplayerMenu() {
    // Both the multiplayer pause and chat GUIs are owned by mpGame. Use
    // the same discriminator as idSessionLocal::DispatchCommand.
    return sessLocal.mapSpawned && sessLocal.IsMultiplayer() && sessLocal.guiActive &&
        sessLocal.guiActive->State().GetBool( "gameDraw" );
}

${line}`);
    replace('state == 3 || sessLocal.guiActive == sessLocal.guiMainMenu',
      'state == 3 || sessLocal.guiActive == sessLocal.guiMainMenu || ID4WASM_MultiplayerMenu()');
    replace(/void D3WASM_BrowserKey\( int scan, int key, int down, int repeat \) \{/, line => `${line}
    if ( down && scan == SDL_SCANCODE_ESCAPE && !repeat && !console->Active() ) {
        if ( ID4WASM_MultiplayerMenu() ) {
            // The game's close command deactivates the GUI and clears ui_chat.
            // ExitMenu alone would leave its menu and input state inconsistent.
            sessLocal.DispatchCommand( sessLocal.guiActive, "close", false );
            D3WASM_ReportBrowserState();
            return;
        }
    }`);
  }
});

// Memoize RGBA results for the current image only. Keep native exact and
// nearest matches, missing entries and tie handling intact on every miss.
if (q4) overlay(source + '/framework/DeclMatType.cpp', replace => {
  replace(`	for ( int i = 0; i < pixelCount; ++i ) {
		const byte *pixel = pic + ( i * 4 );
		const rvDeclMatType *materialType = MT_FindMaterialTypeByTint( pixel );
		if ( materialType == NULL ) {
			materialType = MT_FindMaterialTypeByClosestTint( pixel );
		}
		array[i] = materialType != NULL ? static_cast<byte>( materialType->Index() ) : 0;
	}`, `	// Material images reuse tints. Keep this lookup local to one image so
	// declaration changes between loads remain visible. Compare all four
	// components and use the original search on every miss or collision.
	unsigned int tintKeys[256];
	byte tintValues[256];
	bool tintValid[256] = {};
	for ( int i = 0; i < pixelCount; ++i ) {
		const byte *pixel = pic + ( i * 4 );
		const unsigned int key = static_cast<unsigned int>( MT_PackTint( pixel ) );
		const unsigned int slot = ( key * 0x9e3779b1u ) >> 24;
		if ( tintValid[slot] && tintKeys[slot] == key ) {
			array[i] = tintValues[slot];
			continue;
		}

		const rvDeclMatType *materialType = MT_FindMaterialTypeByTint( pixel );
		if ( materialType == NULL ) {
			materialType = MT_FindMaterialTypeByClosestTint( pixel );
		}
		array[i] = materialType != NULL ? static_cast<byte>( materialType->Index() ) : 0;
		tintKeys[slot] = key;
		tintValues[slot] = array[i];
		tintValid[slot] = true;
	}`);
});

// Private managed multiplayer build. Ordinary Q4 builds keep the original
// three overlays. The worker opts in independently at runtime.
if (managedQ4) {
  overlay('openq4/.tmp/gamelibs_stage/src/mpgame/MultiplayerGame.cpp', replace => {
    replace(/^[\s\S]+$/, withQ4ManagedReadyPrompt);
  });
  overlay(source + '/sys/posix/posix_net.cpp', replace => {
    replace(/^.*Q4WASM_ManagedNetwork.*$/m, '', 0);
    replace(`#include "../NetworkEndpoint.h"`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
#include <emscripten/em_js.h>

// Worker opt-in supplies one binary datagram peer. No endpoint or command
// text crosses this boundary. The adapter must copy outgoing bytes now.
EM_JS( int, Q4WASM_ManagedNetwork, (), {
	return Module.q4ManagedNetwork ? 1 : 0;
} );
EM_JS( int, Q4WASM_DatagramOpen, (), {
	const peer = Module.q4ManagedNetwork;
	if (!peer) return 0;
	const handle = peer.open();
	return Number.isInteger(handle) && handle > 0 && handle <= 2147483647 ? handle : 0;
} );
EM_JS( void, Q4WASM_DatagramClose, ( int handle ), {
	if (Module.q4ManagedNetwork) Module.q4ManagedNetwork.close(handle);
} );
EM_JS( int, Q4WASM_DatagramReceive, ( int handle, void *data, int capacity ), {
	const peer = Module.q4ManagedNetwork;
	if (!peer || data <= 0 || data + capacity > HEAPU8.length) return 0;
	const count = peer.receive(handle, HEAPU8.subarray(data, data + capacity));
	return Number.isInteger(count) && count > 0 && count <= capacity ? count : 0;
} );
EM_JS( int, Q4WASM_DatagramSend, ( int handle, const void *data, int size ), {
	const peer = Module.q4ManagedNetwork;
	if (!peer || data <= 0 || data + size > HEAPU8.length) return 0;
	return peer.send(handle, HEAPU8.subarray(data, data + size)) === true ? 1 : 0;
} );

// Distinguish a virtual handle from an OS descriptor for its whole lifetime,
// even if the worker has already discarded the adapter at shutdown.
static char q4ManagedPort;
static netadr_t Q4WASM_Loopback( unsigned short port ) {
	netadr_t address = {};
	address.type = NA_LOOPBACK;
	address.ip[0] = 127;
	address.ip[3] = 1;
	address.port = port;
	return address;
}
static bool Q4WASM_ServerAddress( const netadr_t &to ) {
	return ( to.type == NA_LOOPBACK || to.type == NA_IP ) &&
		to.ip[0] == 127 && !to.ip[1] && !to.ip[2] && to.ip[3] == 1 && to.port == PORT_SERVER;
}
#endif`);
    replace(`	}
	memset( a, 0, sizeof( *a ) );
	a->type = NA_BAD;`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	if ( Q4WASM_ManagedNetwork() ) {
		// Match Sys_NetAdrToString's loopback spelling too. No DNS lookup.
		if ( s && ( !strcmp( s, "127.0.0.1" ) || !strcmp( s, "localhost" ) ) ) {
			*a = Q4WASM_Loopback( 0 );
			return true;
		}
		if ( s && ( !strcmp( s, "127.0.0.1:28004" ) || !strcmp( s, "localhost:28004" ) ) ) {
			*a = Q4WASM_Loopback( PORT_SERVER );
			return true;
		}
		return false;
	}
#endif`);
    replace(`void idPort::Close() {`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	if ( platformData == &q4ManagedPort ) {
		Q4WASM_DatagramClose( netSocket );
		netSocket = 0;
	}
#endif`);
    replace(`bool idPort::GetPacket( netadr_t &net_from, void *data, int &size, int maxSize ) {
	size = 0;
	memset( &net_from, 0, sizeof( net_from ) );
	net_from.type = NA_BAD;`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	if ( platformData == &q4ManagedPort ) {
		if ( !data || maxSize <= 0 ) return false;
		const int capacity = maxSize < MAX_MESSAGE_SIZE ? maxSize : MAX_MESSAGE_SIZE;
		const int count = Q4WASM_DatagramReceive( netSocket, data, capacity );
		if ( count <= 0 || count > capacity ) return false;
		net_from = Q4WASM_Loopback( PORT_SERVER );
		size = count;
		packetsRead++;
		bytesRead += count;
		return true;
	}
#endif`);
    replace(`bool idPort::GetPacketBlocking( netadr_t &net_from, void *data, int &size, int maxSize, int timeout ) {`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	// The browser worker receives events only between engine frames.
	if ( platformData == &q4ManagedPort ) return GetPacket( net_from, data, size, maxSize );
#endif`);
    replace(`void idPort::SendPacket( const netadr_t to, const void *data, int size ) {`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	if ( platformData == &q4ManagedPort ) {
		if ( data && size > 0 && size <= MAX_MESSAGE_SIZE && Q4WASM_ServerAddress( to ) &&
				Q4WASM_DatagramSend( netSocket, data, size ) ) {
			packetsWritten++;
			bytesWritten += size;
		}
		return;
	}
#endif`);
    replace(`bool idPort::InitForPort( int portNumber ) {
	Close();`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	if ( Q4WASM_ManagedNetwork() ) {
		// Only the MP client uses a virtual ephemeral port. A listen server
		// may never bind this worker's fixed relay.
		if ( portNumber != PORT_ANY || idStr::Icmp( cvarSystem->GetCVarString( "com_activeGameModule" ), "game_mp" ) ) return false;
		const int handle = Q4WASM_DatagramOpen();
		if ( handle <= 0 ) return false;
		netSocket = handle;
		platformData = &q4ManagedPort;
		bound_to = Q4WASM_Loopback( PORT_SERVER + 1 );
		return true;
	}
#endif`);
  });
  overlay(source + '/framework/async/AsyncClient.cpp', replace => {
    replace(/^.*Q4WASM_ManagedNetwork.*$/m, '', 0);
    replace(`#include "../../sys/NetworkEndpoint.h"`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
extern "C" int Q4WASM_ManagedNetwork();
// A loaded map is still waiting for a local player until the client accepts
// its first snapshot and processes a prediction frame and its menu command.
bool ID4WASM_WaitingForPlayer = false;
#endif`);
    replace(/^[\t ]*active = false;/gm, line => line + '\n\tID4WASM_WaitingForPlayer = false;', 2);
    replace('active = true;', line => line + '\n\tID4WASM_WaitingForPlayer = Q4WASM_ManagedNetwork() != 0;');
    replace('gameInitId = serverGameInitId;', line => line + '\n\tID4WASM_WaitingForPlayer = Q4WASM_ManagedNetwork() != 0;');
    replace('idAsyncNetwork::ExecuteSessionCommand( ret.sessionCommand );', line =>
      line + '\n\t\t\tif ( lastPredictFrame ) ID4WASM_WaitingForPlayer = false;');
    replace(`	// survive into the remote connection.
	arenaCampaign.AbortMatch();
	session->Stop();`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	// An explicit reconnect must discard stale datagrams, including those
	// held by a discovery port or a peer that has already closed.
	if ( Q4WASM_ManagedNetwork() ) ClosePort();
#endif`);
    replace(`		channel.Shutdown();
		clientState = CS_DISCONNECTED;`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
		if ( Q4WASM_ManagedNetwork() ) ClosePort();
#endif`);
    replace(`void idAsyncClient::RunFrame( bool allowBlocking ) {`, prefix => prefix + `
#ifdef __EMSCRIPTEN__
	// Force the existing foreground polling path, even if an archived
	// dedicated setting would otherwise spin while waiting for callbacks.
	if ( allowBlocking && Q4WASM_ManagedNetwork() ) allowBlocking = false;
#endif`);
  });
}
