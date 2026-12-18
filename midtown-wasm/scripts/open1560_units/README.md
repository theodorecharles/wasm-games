# Open1560 portable source modules

The build stages the pinned Open1560 sources privately, verifies the
assembly digest and invokes modules in the explicit order in
`__init__.py`. It also checks the original hash before modifying any
C++ source or header. The derived files stay in the build directory.
The checkout, game archives and the original media checks stay intact.

Each module can supply three items.

- `generate(assembly)` returns a C++ translation unit for methods and
  storage in the supplied source. The target includes `arts_pch.h`.
- `PORTS` maps a checkout-relative C++ path to a SHA-256 and a text
  transform. The registry rejects overlapping patches.
- `SOURCES` lists additional existing checkout source files to compile.

The `mm1_engine_link` target uses the application entry, compiled
Open1560 sources and real static libraries. Missing definitions are
link errors. Test-only host fixtures run separately. A method exercised
in a fixture can still depend on unported systems in the full engine.

## Ordered startup inventory

Run this from the repository root with the pinned checkout and a private
output directory.

```sh
python3 -B scripts/open1560_units/statics.py \
  "$OPEN1560_ROOT/code/midtown/game.asm" > "$build/static-initializers.tsv"
```

The inventory follows all 222 startup slots in order and records the
associated procedures and cleanup callbacks. It distinguishes literal
vectors and matrices from class registrations and constructors.

`crt.py` verifies the entire original table before generating
`GameStaticInit`. It checks the pre-main C++ registry, retains the root
and engine-specific types, and places the 118 existing game classes in
their original registration order. This preserves their identities and
existing destructors. The startup sequence also invokes 36 deferred
callbacks, including the globals with late lifetimes, and resolves the
13 field codecs. The remaining slots cover 20 globals constructed by
C++, 33 constant data definitions and two initializers with no stores.
Existing native constructors run once. The gameplay entry still calls
the engine's normal class fixup after registration.

`test_crt.py` executes the real registry and codecs with synthetic class
records, verifies the table against the supplied assembly, rejects a
corrupt registration and checks a second startup call. The strict
engine target separately links the actual class implementations. A
passing registry fixture gives no evidence about a full game launch.

## Boundaries of the offline checks

The controller tests use engine button identifiers 1 through 32. Buttons
13 through 32 occupy a separate range after the axis identifiers. The
supplied SDL controller adapter reports only ten physical buttons. Its
unsupported force-feedback effects and automatic centering stay unsupported.

The sound tests supply in-memory records. The menu sound loader reads 26
entries per bank and checks their sizes before allocation. A failed reload
keeps the prior bank. Named WAV files and indexed records pass through the
same PCM validation and Web Audio buffer implementation. A duplicate
buffer shares samples while retaining its own position and controls.
Spatial wrappers hold their backing buffers until release. The engine
releases active voices, the duplicate cache and the listener before closing
the audio context.

The adapter uses the browser's default output and retries a suspended
context on a trusted gesture. Hardware EAX effects remain unavailable.
The commentary implementation decodes each one-shot cue in memory and
rejects inputs larger than 16 MiB and segmented or repeating schedules.
Node tests record calls against a simulated audio graph. Neither the
synthetic host tests nor the WebAssembly fixtures play actual audio.
The original disc playback and media check dependencies remain external.

The local driver-removal tests exercise an explicitly confirmed menu action.
The port archives that profile and the old directory index under
`players/removed-playerN-M` in the mounted filesystem. It checks the active
slot and profile identity before moving files. A failed load never triggers
that action. These tests use temporary profiles only.

Tests for multiplayer modes exercise local timers, vehicle slots, scores,
roster rows and menu callbacks. They do not create a DirectPlay session or
exchange data with another computer. The strict engine link retains any
unresolved OS entry points and the original disc check.
