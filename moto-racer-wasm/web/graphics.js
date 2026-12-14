'use strict';

const vertex = `#version 300 es
precision highp float;
layout(location=0) in vec4 position;
layout(location=1) in vec4 diffuse;
layout(location=2) in vec4 specular;
layout(location=3) in vec2 coords;
uniform vec2 logical;
uniform bool backdrop;
out vec4 color;
out vec4 highlight;
out vec2 uv;
void main() {
  if (backdrop) {
    uv = vec2(gl_VertexID == 1 ? 2.0 : 0.0, gl_VertexID == 2 ? 2.0 : 0.0);
    gl_Position = vec4(uv.x*2.0-1.0, 1.0-uv.y*2.0, 0., 1.);
    color = vec4(1.);
    highlight = vec4(0.);
  } else {
    float w = position.w > 0.00000001 ? 1./position.w : 1.;
    vec2 ndc = ((position.xy + vec2(0.5)) / logical * 2. - 1.) * vec2(1., -1.);
    gl_Position = vec4(ndc, position.z*2.-1., 1.)*w;
    color = diffuse.bgra;
    highlight = specular.bgra;
    uv = coords;
  }
}`;

const fragment = `#version 300 es
precision highp float;
precision highp int;
in vec4 color;
in vec4 highlight;
in vec2 uv;
uniform sampler2D image;
uniform int mode;
uniform int alpha;
uniform vec3 fog;
out vec4 result;
void main() {
  vec4 c = color;
  float opacity = 1.;
  if ((mode & 1024) != 0) {
    vec4 texel = texture(image,uv);
    if ((alpha & 512) != 0 && texel.a < 0.5) discard;
    int op = mode & 255;
    opacity = texel.a;
    if (op == 1 || op == 7) c = texel;
    else if (op == 3) c.rgb = mix(color.rgb, texel.rgb, texel.a);
    else if (op == 4) c *= texel;
    else if (op == 8) c.rgb += texel.rgb;
    else {
      c.rgb *= texel.rgb;
      if ((alpha & 1024) != 0) c.a = texel.a;
    }
  }
  if ((alpha & 2048) != 0) c.a = (alpha & 1024) != 0 ? 0.5*opacity : 0.5;
  if ((mode & 512) != 0) c.rgb = min(vec3(1.), c.rgb + highlight.rgb);
  if ((mode & 256) != 0) c.rgb = mix(fog, c.rgb, highlight.a);
  if ((alpha & 256) != 0 && c.a <= float(alpha & 255)/255.) discard;
  result = c;
}`;

class RaceGraphics {
  constructor(control, publish) {
    this.canvas = new OffscreenCanvas(640,480);
    this.control = control;
    this.publish = publish;
    this.resolution = new RaceResolution();
    const gl = this.gl = this.canvas.getContext('webgl2', {
      alpha:false, antialias:false, depth:true, preserveDrawingBuffer:true, powerPreference:'high-performance'
    });
    if (!gl) throw Error('WebGL 2 unavailable');
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader,source);
      gl.compileShader(shader);
      if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
      gl.attachShader(program,shader);
      gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    this.u = {};
    for (const key of ['logical','backdrop','mode','alpha','fog'])
      this.u[key] = gl.getUniformLocation(program,key);
    gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());
    gl.vertexAttribPointer(0,4,gl.FLOAT,false,32,0);
    gl.vertexAttribPointer(1,4,gl.UNSIGNED_BYTE,true,32,16);
    gl.vertexAttribPointer(2,4,gl.UNSIGNED_BYTE,true,32,20);
    gl.vertexAttribPointer(3,2,gl.FLOAT,false,32,24);
    this.maps = new Map();
    this.samplers = Array.from({length:8},(_,i)=>{
      const s = gl.createSampler();
      gl.samplerParameteri(s,gl.TEXTURE_MIN_FILTER,i&2 ? gl.LINEAR : gl.NEAREST);
      gl.samplerParameteri(s,gl.TEXTURE_MAG_FILTER,i&1 ? gl.LINEAR : gl.NEAREST);
      for (const side of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])
        gl.samplerParameteri(s,side,i&4 ? gl.CLAMP_TO_EDGE : gl.REPEAT);
      return s;
    });
    this.depth = [gl.LEQUAL,gl.NEVER,gl.LESS,gl.EQUAL,gl.LEQUAL,gl.GREATER,gl.NOTEQUAL,gl.GEQUAL,gl.ALWAYS];
    this.blend = [gl.ONE,gl.ZERO,gl.ONE,gl.SRC_COLOR,gl.ONE_MINUS_SRC_COLOR,gl.SRC_ALPHA,
      gl.ONE_MINUS_SRC_ALPHA,gl.DST_ALPHA,gl.ONE_MINUS_DST_ALPHA,gl.DST_COLOR,gl.ONE_MINUS_DST_COLOR,gl.SRC_ALPHA_SATURATE];
    this.texture(-1,1,1,new Uint8Array([255,255,255,255]));
  }

  texture(id,w,h,rgba) {
    const gl = this.gl;
    let tex = this.maps.get(id);
    if (!tex) {
      tex = gl.createTexture();
      this.maps.set(id,tex);
    }
    gl.bindTexture(gl.TEXTURE_2D,tex);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,w,h,0,gl.RGBA,gl.UNSIGNED_BYTE,rgba);
    if (!id) this.backdrop = true;
  }

  remove(id) {
    this.gl.deleteTexture(this.maps.get(id));
    this.maps.delete(id);
  }

  render(w,h,vbo,ibo,commands,present,busy) {
    const {gl,u,canvas,control} = this;
    if (gl.isContextLost()) throw Error('Graphics context lost. Please restart the game.');
    const time = performance.now();
    const [rw,rh] = this.resolution.sample(time,w,h,Atomics.load(control,6),Atomics.load(control,7),busy);
    if (canvas.width !== rw || canvas.height !== rh) {
      canvas.width=rw;
      canvas.height=rh;
    }
    this.width=w;
    this.height=h;
    gl.viewport(0,0,rw,rh);
    gl.uniform2f(u.logical,w,h);
    if (this.backdrop) {
      gl.disable(gl.BLEND);
      gl.disable(gl.DEPTH_TEST);
      gl.disable(gl.CULL_FACE);
      gl.uniform1i(u.backdrop,1);
      gl.uniform1i(u.alpha,0);
      gl.uniform1i(u.mode,1025);
      gl.bindTexture(gl.TEXTURE_2D,this.maps.get(0));
      gl.bindSampler(0,this.samplers[4]);
      for(let i=0;i<4;i++) gl.disableVertexAttribArray(i);
      gl.drawArrays(gl.TRIANGLES,0,3);
      gl.uniform1i(u.backdrop,0);
      this.backdrop=false;
    }
    for(let i=0;i<4;i++) gl.enableVertexAttribArray(i);
    gl.bufferData(gl.ARRAY_BUFFER,vbo,gl.STREAM_DRAW);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,ibo,gl.STREAM_DRAW);
    let tex=-2, depth=-1, sampler=-1, blend=-1, mode=-1, alpha=-1, fog=-1;
    const floats = new Float32Array(commands.buffer,commands.byteOffset,commands.length);
    for(let i=0;i<commands.length;i+=9) {
      const first=commands[i], count=commands[i+1], t=commands[i+2];
      if (!count) {
        let mask=0;
        if (first&1) {
          gl.clearColor(((t>>16)&255)/255,((t>>8)&255)/255,(t&255)/255,1);
          mask|=gl.COLOR_BUFFER_BIT;
        }
        if (first&2) {
          gl.depthMask(true);
          gl.clearDepth(floats[i+3]);
          mask|=gl.DEPTH_BUFFER_BIT;
          depth=-1;
        }
        gl.clear(mask);
        continue;
      }
      if (t!==tex) {
        gl.bindTexture(gl.TEXTURE_2D,this.maps.get(t || -1));
        tex=t;
      }
      const dep=commands[i+3], b=commands[i+4], s=commands[i+5];
      if (sampler!==s) { gl.bindSampler(0,this.samplers[s]); sampler=s; }
      if (depth!==dep) {
        if (dep&1) {
          gl.enable(gl.DEPTH_TEST); gl.depthFunc(this.depth[(dep>>8)&255] ?? gl.LEQUAL);
        } else gl.disable(gl.DEPTH_TEST);
        gl.depthMask(!!(dep&2));
        const cull=dep>>16;
        if (cull===2 || cull===3) {
          gl.enable(gl.CULL_FACE); gl.cullFace(cull===2 ? gl.BACK : gl.FRONT);
        } else gl.disable(gl.CULL_FACE);
        depth=dep;
      }
      if (b!==blend) {
        if (b) {
          gl.enable(gl.BLEND);
          gl.blendFunc(this.blend[b===0x606?5:b&255] ?? gl.ONE, this.blend[b>>8] ?? gl.ZERO);
        } else gl.disable(gl.BLEND);
        blend=b;
      }
      const md = commands[i+6] | (t ? 1024 : 0);
      const f = commands[i+7], a = commands[i+8] | (b===0x606 ? 2048 : 0);
      if (mode!==md) { gl.uniform1i(u.mode,md); mode=md; }
      if (alpha!==a) { gl.uniform1i(u.alpha,a); alpha=a; }
      if (fog!==f) {
        gl.uniform3f(u.fog,((f>>16)&255)/255,((f>>8)&255)/255,(f&255)/255);
        fog=f;
      }
      gl.drawElements(gl.TRIANGLES,count,gl.UNSIGNED_INT,4*first);
    }
    this.cached=null;
    if (present) this.publish({surface:canvas,width:rw,height:rh,logicalWidth:w,logicalHeight:h});
  }

  snapshot() {
    const {gl,canvas}=this;
    if (!this.cached) {
      this.cached=new Uint8Array(canvas.width*canvas.height*4);
      gl.readPixels(0,0,canvas.width,canvas.height,gl.RGBA,gl.UNSIGNED_BYTE,this.cached);
    }
    return this.cached;
  }

  readback(heap,ptr,pitch) {
    const data=this.snapshot();
    const {width:w,height:h}=this.canvas;
    for (let y=0;y<this.height;y++) {
      const row=(h-1-Math.floor(y*h/this.height))*w;
      for (let x=0;x<this.width;x++) {
        const p=(row+Math.floor(x*w/this.width))*4;
        heap[ptr+y*pitch+x]=((data[p]&248)<<8)|((data[p+1]&252)<<3)|(data[p+2]>>3);
      }
    }
  }
}
