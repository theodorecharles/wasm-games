// Emscripten 6.0.6 legacy GL. Apply once after the OpenQ4 GL transform.
// Changing GL_TEXTURE_ENV_COLOR must not build new GLSL programs per frame.
// Retain separate shader variants for structural state, including matrix mode.
export function optimizeRenderer(source) {
  function replace(marker, updated) {
    if (source.split(marker).length !== 2) {
      throw Error('Unexpected OpenQ4 renderer integration point: ' + marker.slice(0,72));
    }
    source = source.replace(marker, () => updated);
  }
  replace('The tuple (key0,key1,key2) uniquely identifies the state of the variables in CTexEnv.',
          'key0 and key1 describe combiner state. Color is a per-unit uniform.');
  replace('this.key2 = 0;', 'this.q4EnvVersion = 0;');
  replace(`          // TODO: remove this. The color should not be part of the key!
          this.computeKey2 = function() {
            return this.envColor[0] * 16777216 + this.envColor[1] * 65536 + this.envColor[2] * 256 + 1 + this.envColor[3];
          }
`, '');
  replace('            this.key2 = this.computeKey2();\n', '');
  replace('              keyView.next(this.env.key2);\n', '');
  replace(`                    env.invalidateKey(); // We changed FFP emulation renderer state.
                    env.envColor[i] = param;`,
          `                    env.envColor[i] = param;
                    env.q4EnvVersion++;`);
  replace(`          var constantExpr = [
            'vec4(',
              valToFloatLiteral(this.envColor[0]),
              ', ',
              valToFloatLiteral(this.envColor[1]),
              ', ',
              valToFloatLiteral(this.envColor[2]),
              ', ',
              valToFloatLiteral(this.envColor[3]),
            ')',
          ].join('');`, `          var constantExpr = 'u_q4EnvColor' + texUnitID;`);
  replace('getUsedTexUnitList: () => s_requiredTexUnitsForPass,',
          `getUsedTexUnitList: () => s_requiredTexUnitsForPass,
          q4TextureEnv: unit => s_texUnits[unit].env,`);

  // Point primitives and the first use of a texture matrix both change GLSL.
  // Neither necessarily invalidates the immediate-mode renderer shortcut.
  replace('if (GLImmediate.currentRenderer) {',
          `if (GLImmediate.currentRenderer && (GL.currProgram || (
            GLImmediate.currentRenderer.q4Points === (GLImmediate.mode == GLctx.POINTS) &&
            GLImmediate.currentRenderer.q4TextureMatrix === GLImmediate.useTextureMatrix))) {`);
  replace('GLImmediate.TexEnvJIT.traverseState(keyView);',
          `keyView.next(GLImmediate.useTextureMatrix ? 1 : 0);
          GLImmediate.TexEnvJIT.traverseState(keyView);`);
  replace('this.usedTexUnitList = GLImmediate.TexEnvJIT.getUsedTexUnitList();',
          `this.q4Points = GLImmediate.mode == GLctx.POINTS;
              this.q4TextureMatrix = GLImmediate.useTextureMatrix;
              this.usedTexUnitList = GLImmediate.TexEnvJIT.getUsedTexUnitList().slice();
              var q4EnvDeclarations = '';`);
  replace('for (var texUnit of this.usedTexUnitList) {',
          `for (var texUnit of this.usedTexUnitList) {
                var q4EnvName = 'u_q4EnvColor' + texUnit;
                if (fsTexEnvPass.includes(q4EnvName + '.')) {
                  q4EnvDeclarations += 'uniform vec4 ' + q4EnvName + ';\\n';
                  (this.q4EnvSlots ||= []).push({
                    name: q4EnvName, env: GLImmediate.TexEnvJIT.q4TextureEnv(texUnit), version: -1
                  });
                }`);
  replace("                'precision mediump float;',\n                texUnitVaryingList,",
          "                'precision mediump float;',\n                q4EnvDeclarations,\n                texUnitVaryingList,");
  replace('GLImmediate.q4Border.get(GLctx).linkProgram(this.program);',
          `GLImmediate.q4Border.get(GLctx).linkProgram(this.program);
              if (this.q4EnvSlots) {
                for (const slot of this.q4EnvSlots) {
                  slot.location = GLImmediate.q4Border.get(GLctx).getUniformLocation(this.program, slot.name);
                }
                this.q4SyncEnvColors = function() {
                  for (const slot of this.q4EnvSlots) {
                    if (slot.location !== null && slot.version !== slot.env.q4EnvVersion) {
                      GLctx.uniform4fv(slot.location, slot.env.envColor);
                      slot.version = slot.env.q4EnvVersion;
                    }
                  }
                };
              }`);
  // A version of zero is the initial identity matrix. A new program has no
  // uploaded matrix yet, even when the GL matrix has never been modified.
  replace('this.textureMatrixVersion = [ 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 ];',
          'this.textureMatrixVersion = [];');
  replace('if (canSkip) return;', `if (canSkip) {
              if (this.q4EnvSlots) this.q4SyncEnvColors();
              return;
            }`);
  replace(`                GLImmediate.fixedFunctionProgram = this.program;
              }`, `                GLImmediate.fixedFunctionProgram = this.program;
              }
              if (this.q4EnvSlots) this.q4SyncEnvColors();`);
  // Point size, alpha threshold and constant vertex color can change between
  // identical buffer draws. Keep the program, but refresh that draw's state.
  replace('  currentRenderer:null,', '  currentRenderer:null,\n  q4ConstantRevision:0,');
  replace('GLEmulation.pointSize = size;',`if (GLEmulation.pointSize !== size) GLImmediate.q4ConstantRevision++;
      GLEmulation.pointSize = size;`);
  replace('GLEmulation.alphaTestRef = ref;',`if (GLEmulation.alphaTestRef !== ref) GLImmediate.q4ConstantRevision++;
          GLEmulation.alphaTestRef = ref;`);
  replace('GLImmediate.clientColor[0] = r;',`const prev = GLImmediate.clientColor;
        if (prev[0] !== r || prev[1] !== g || prev[2] !== b || prev[3] !== a) GLImmediate.q4ConstantRevision++;
        GLImmediate.clientColor[0] = r;`);
  replace('var canSkip = this == lastRenderer &&',`var canSkip = this == lastRenderer &&
                          this.q4ConstantRevision === GLImmediate.q4ConstantRevision &&`);
  replace('GLImmediate.lastRenderer = this;',`GLImmediate.lastRenderer = this;
            this.q4ConstantRevision = GLImmediate.q4ConstantRevision;`);
  return source;
}
