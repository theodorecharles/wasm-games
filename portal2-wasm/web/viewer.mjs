// Geometry diagnostic only. Draw the world model from the local Steam opening map.
const vertex = `#version 300 es
layout(location=0) in vec3 point;
uniform vec3 eye;
uniform vec3 ahead;
uniform float aspect;
out vec3 position;
void main() {
  vec3 right = normalize(cross(ahead, vec3(0,0,1)));
  vec3 up = cross(right, ahead);
  vec3 p = point - eye;
  float z = dot(p, ahead);
  gl_Position = vec4(dot(p,right)*1.5/aspect, dot(p,up)*1.5, z*1.0002-2.0, z);
  position = point;
}`;
const fragment = `#version 300 es
precision highp float;
in vec3 position;
uniform vec3 eye;
out vec4 color;
void main() {
  vec3 n = normalize(cross(dFdx(position),dFdy(position)));
  vec3 pos = position/64.;
  vec3 grid = abs(fract(pos+0.5)-0.5)/max(fwidth(pos),vec3(.0001)) + 4.*pow(abs(n),vec3(8.));
  float line = 1.-smoothstep(.15,1.1,min(min(grid.x,grid.y),grid.z));
  vec3 paint = mix(vec3(.38,.53,.61),vec3(.78,.89,.94),abs(n.z));
  vec3 lit = paint*(.66+.34*dot(n,normalize(vec3(.7,.45,1.))))-line*.09;
  color = vec4(mix(lit,vec3(.025,.065,.1),1.-exp(-length(position-eye)/1150.)),1.);
}`;

export function view(canvas, data, exit) {
  const gl=canvas.getContext('webgl2',{alpha:false});
  if (!gl) throw Error('This preview needs WebGL 2.');
  if (data.length < 14 || (data.length-5)%9 !== 0) throw Error('Invalid world response');
  const program=gl.createProgram();
  for (const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
    const shader=gl.createShader(type);
    gl.shaderSource(shader,source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program,shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const points=gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER,points);
  gl.bufferData(gl.ARRAY_BUFFER,data.subarray(5),gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0,3,gl.FLOAT,false,0,0);
  gl.enable(gl.DEPTH_TEST);
  const eye=gl.getUniformLocation(program,'eye'), ahead=gl.getUniformLocation(program,'ahead');
  gl.uniform1f(gl.getUniformLocation(program,'aspect'),canvas.width/canvas.height);
  const keys = new Set();
  const controls=new AbortController(), signal=controls.signal;
  let x,y,z,yaw,pitch,frame,last=performance.now();
  function reset() {
    [x,y,z,yaw,pitch] = data;
    z += 64; yaw *= Math.PI/180; pitch *= -Math.PI/180;
  }
  reset();
  function stop() {
    controls.abort();
    cancelAnimationFrame(frame);
    gl.deleteBuffer(points);
    gl.deleteProgram(program);
    exit();
  }
  window.addEventListener('keydown', e=>{
    if(e.key==='Escape') return stop();
    if(e.code==='KeyR') reset();
    keys.add(e.code);
  },{signal});
  window.addEventListener('keyup',e=>keys.delete(e.code),{signal});
  window.addEventListener('blur',()=>keys.clear(),{signal});
  canvas.addEventListener('pointermove',e=>{
    if(e.buttons&1){yaw-=e.movementX*.004; pitch-=e.movementY*.004;}
  },{signal});
  canvas.addEventListener('webglcontextlost',stop,{signal});
  const axis=(a,b)=>Number(keys.has(a))-Number(keys.has(b));
  function draw(now){
    const dt=Math.min(.05,(now-last)/1000); last=now;
    yaw+=dt*1.8*axis('ArrowLeft','ArrowRight');
    pitch=Math.min(1.52,Math.max(-1.52,pitch+dt*axis('ArrowUp','ArrowDown')*1.3));
    const c=Math.cos(yaw),s=Math.sin(yaw),t=Math.cos(pitch);
    const step=(keys.has('ShiftLeft')?480:150)*dt;
    const forward=axis('KeyW','KeyS')*step, side=axis('KeyD','KeyA')*step;
    x+=c*forward+s*side; y+=s*forward-c*side; z+=step*axis('KeyE','KeyQ');
    gl.viewport(0,0,canvas.width,canvas.height);
    gl.clearColor(.02,.05,.08,1);
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
    gl.uniform3f(eye,x,y,z);gl.uniform3f(ahead,t*c,t*s,Math.sin(pitch));
    gl.drawArrays(gl.TRIANGLES,0,(data.length-5)/3);
    frame=requestAnimationFrame(draw);
  }
  draw(last);
  return stop;
}
