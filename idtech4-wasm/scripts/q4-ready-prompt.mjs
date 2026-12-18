import {createHash} from 'node:crypto';

// Browser MP side module only. Match the supplied AllPlayersReady reason block.
// All readiness checks, command handlers and user bindings stay untouched.
const marker = '\tif( notReady ) {\n';
const endMarker = '\n\t\treturn false;\n\t}\n\n\treturn true;\n}';
const originalHash = 'cd5d52a3aa892329ddc2b280f6da24f1d97705ec54264b988880b0ccd202ff23';

const prompt = `		if ( reason && gameLocal.GetLocalPlayer() ) {
			// The stock ready command is one-way. Only show a key that performs the requested action.
			const bool isReady = gameLocal.GetLocalPlayer()->IsReady();
			const char *commands[] = { isReady ? "notready" : "ready", "readyup", "_impulse17", "unready" };
			const int commandCount = isReady ? 4 : 3;
			const char *unbound = common->GetLocalizedString( "#str_07133" );
			const char *key = NULL;
			for ( int n = 0; n < commandCount; ++n ) {
				const char *label = common->KeysFromBindingForPrompt( commands[n] );
				if ( label && *label && idStr::Cmp( label, unbound ) != 0 ) {
					key = label;
					break;
				}
			}
			if ( key ) {
				const bool tourney = gameLocal.gameType == GAME_TOURNEY;
				const char *promptId = isReady ? ( tourney ? "#str_110018" : "#str_107711" )
				                               : ( tourney ? "#str_110017" : "#str_107710" );
				*reason = va( common->GetLocalizedString( promptId ), key );
			} else {
				*reason = common->GetLocalizedString( isReady ? "#str_41324" : "#str_104248" );
			}
		}`;

export function withQ4ManagedReadyPrompt(input) {
  if (typeof input !== 'string' || /[^\x00-\xff]/.test(input))
    throw new TypeError('Expected a latin1 MultiplayerGame.cpp string.');
  const signature = 'bool idMultiplayerGame::AllPlayersReady( idStr* reason ) {';
  const fn = input.indexOf(signature);
  const markerAt = input.indexOf(marker, fn);
  const start = markerAt + marker.length;
  const stop = input.indexOf(endMarker, start);
  if (fn < 0 || fn !== input.lastIndexOf(signature) || markerAt < 0 || stop < 0 ||
      input.indexOf('\n}', fn) !== stop + endMarker.length - 2 ||
      createHash('sha256').update(input.slice(start, stop), 'latin1').digest('hex') !== originalHash)
    throw new Error('Expected the original Quake 4 multiplayer readiness prompt.');
  return input.slice(0, start) + prompt + input.slice(stop);
}
