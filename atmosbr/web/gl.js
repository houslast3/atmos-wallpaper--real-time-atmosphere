// Motor de desenho WebGL2. Tudo que se move e calculado na GPU a partir do relogio:
// nenhum objeto e recriado por quadro, entao o custo de CPU e quase zero.
const COMMON = `#version 300 es
precision highp float; precision highp sampler2D;
uniform vec2 uC,uH,uPx,uD; uniform float uTime,uDpr;
vec4 clip(vec2 p){ vec2 q=(p-uC)/uH; return vec4(q.x,-q.y,0.,1.); }
vec2 edge(vec2 p){ return smoothstep(vec2(0.),vec2(.045),p)*smoothstep(vec2(0.),vec2(.14,.045),1.-p); }
float hash(vec2 p){ vec3 a=fract(vec3(p.xyx)*.1031); a+=dot(a,a.yzx+33.33); return fract((a.x+a.y)*a.z); }
float bic(sampler2D s,vec2 uv){ vec2 z=vec2(textureSize(s,0)),p=uv*z-.5,f=fract(p); p-=f;
 vec2 f2=f*f,f3=f2*f,w0=(1.-f)*(1.-f)*(1.-f)/6.,w1=(4.-6.*f2+3.*f3)/6.,w3=f3/6.,w2=1.-w0-w1-w3,g0=w0+w1,g1=w2+w3;
 vec2 a=(p-.5+w1/g0)/z,b=(p+1.5+w3/g1)/z;
 return (texture(s,a).r*g0.x+texture(s,vec2(b.x,a.y)).r*g1.x)*g0.y+(texture(s,vec2(a.x,b.y)).r*g0.x+texture(s,b).r*g1.x)*g1.y; }
`;
const QUAD_V = COMMON + `out vec2 vP; void main(){ vec2 q=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.); gl_Position=vec4(q,0.,1.); vP=uC+vec2(q.x,-q.y)*uH; }`;

const FIELD_F = COMMON + `in vec2 vP; out vec4 o; uniform sampler2D uF0,uF1,uLut; uniform float uMix,uA; uniform vec4 uR; // min,max,raiz,isolinha
void main(){ if(any(lessThan(vP,vec2(0.)))||any(greaterThan(vP,vec2(1.)))) discard;
 float v=mix(bic(uF0,vP),bic(uF1,vP),uMix); float x=clamp((v-uR.x)/(uR.y-uR.x),0.,1.); if(uR.z>.5) x=sqrt(x);
 vec4 c=texture(uLut,vec2(x,.5)); float a=c.a*uA;
 if(uR.w>0.){ float k=v/uR.w; float d=abs(fract(k-.5)-.5)/max(fwidth(k),1e-5); float l=1.-smoothstep(.5,1.4,d); c.rgb=mix(c.rgb,vec3(1.),l*.45); a=max(a,l*.4*step(.02,c.a)); }
 vec2 e=edge(vP); a*=e.x*e.y; o=vec4(c.rgb*a,a); }`;

const ATMOS_F = COMMON + `in vec2 vP; out vec4 o;
uniform sampler2D uSA,uSB,uRA,uRB,uFl,uFr,uTa,uLut,uCov; uniform vec3 uSt,uRt; // horas desde A, horas ate B, peso
uniform float uCl,uRn,uDrop,uFade,uShowCov;
float cloudAt(vec2 p,vec2 f){ float a=bic(uSA,p-f*uSt.x); if(uSt.z>0.) a=mix(a,bic(uSB,p+f*uSt.y),uSt.z); return a; }
float drops(vec2 p,float I){ p.x-=p.y*.16; float c=floor(p.x/6.); float h=hash(vec2(c,3.)); float y=p.y/40.+uTime*(1.5+h)+h*31.; float r=floor(y),f=fract(y);
 float on=step(hash(vec2(c,r)),I); float w=abs(fract(p.x/6.)-.5)*6.; return on*smoothstep(1.,.15,w)*smoothstep(0.,.34,f)*(1.-smoothstep(.34,.4,f)); }
void main(){ if(any(lessThan(vP,vec2(0.)))||any(greaterThan(vP,vec2(1.)))) discard;
 vec3 c=vec3(0.); float a=0.;
 if(uCl>0.){ vec2 f=texture(uFl,vP).xy; float s=cloudAt(vP,f); float bt=310.-s*130.; float d=texture(uTa,vP).r+273.15-bt;
  float k=smoothstep(11.,52.,d); vec2 L=vec2(-1.6,-1.9)/2048.; float sh=(s-cloudAt(vP+L,f))*4.2; sh=clamp(sh,-.30,.30);
  float top=smoothstep(232.,196.,bt); vec3 cc=mix(vec3(.30,.38,.46),vec3(.66,.72,.79),smoothstep(.1,1.,k))*(1.+sh*(.5+.6*k)); cc=mix(cc,vec3(.86,.90,.95),top*.35);
  a=k*.86*uCl; c=clamp(cc,0.,1.15)*a; }
 if(uRn>0.){ vec2 f=texture(uFr,vP).xy; float r=bic(uRA,vP-f*uRt.x); if(uRt.z>0.) r=mix(r,bic(uRB,vP+f*uRt.y),uRt.z); r*=63.75;
  float ra=smoothstep(7.,17.,r)*uRn; if(ra>.003){ vec3 q=texture(uLut,vec2(r/63.75,.5)).rgb; float cv=texture(uCov,vP).r; float al=ra*mix(.62,.86,cv);
   c=q*al+c*(1.-al); a=al+a*(1.-al);
   if(uDrop>0.){ float g=drops(gl_FragCoord.xy/uDpr,clamp((r-6.)/42.,0.,.95))*ra*uDrop; c+=vec3(.80,.92,1.)*g*.5; a=min(1.,a+g*.25); } } }
 if(uShowCov>0.){ float cv=texture(uCov,vP).r; float e=1.-smoothstep(.0,.5,abs(cv-.5)); c+=vec3(.34,.84,.76)*e*.35; a=min(1.,a+e*.35); }
 vec2 e=edge(vP); float ed=e.x*e.y*uFade; o=vec4(c,a)*ed; }`;

const TRAIL_V = COMMON + `uniform sampler2D uW,uSA; uniform ivec2 uOrg,uGrid; uniform float uCell,uLen,uMode,uW2; out float vE,vA,vS; out float vHw;
const int K=9;
vec2 W(vec2 p){ vec2 w=texture(uW,p).xy; return uMode<.5?vec2(w.x,-w.y):w*1430.; }
void main(){ ivec2 ij=ivec2(gl_InstanceID%uGrid.x,gl_InstanceID/uGrid.x)+uOrg; vec2 id=vec2(ij); float h=hash(id+7.);
 float ph=uTime/(3.2+2.6*h)+h*17.; float n=floor(ph); ph-=n; vec2 cell=vec2(uCell,uCell*uD.x/uD.y);
 vec2 p=(id+vec2(hash(id+n*1.7),hash(id.yx+n*2.3+5.)))*cell; int k=min(gl_VertexID/2,K); float side=(gl_VertexID%2==0)?-1.:1.;
 vec2 w=W(p); float sp=length(w); float fade=sin(3.14159*ph); float dens=1.;
 if(uMode>.5){ float bt=310.-texture(uSA,p).r*130.; dens=smoothstep(278.,255.,bt); }
 float L=clamp(sp*uLen,13.,150.); float s=ph*L, tail=min(L*.5,s); float fr=float(k)/float(K); float tg=s-tail*(1.-fr); vec2 dir=vec2(1.,0.);
 float ds=L/9.; for(int i=0;i<9;i++){ vec2 v=W(p); float m=length(v); dir=m>1e-4?v/m:dir; float r=tg-float(i)*ds; if(r<=0.) break; p+=dir*min(ds,r)/uD; }
 { vec2 v=W(p); float m=length(v); if(m>1e-4) dir=v/m; }
 float hw=uW2*(.75+min(sp*.035,.8)); int e=gl_VertexID/2-K; float fwd=0.; float q=hw*mix(.35,1.,fr);
 if(e==1) q=hw*3.1; if(e==2){ q=0.; fwd=hw*5.2; }
 float ex=q+(e==2?0.:2.4); vec2 px=vec2(-dir.y,dir.x)*side*ex+dir*fwd; vE=side*ex; vHw=q; vA=fade*mix(.0,1.,fr*fr)*dens*smoothstep(.25,1.2,sp); vS=sp;
 vec2 eg=edge(clamp(p,0.,1.)); vA*=eg.x*eg.y; gl_Position=fade*dens*sp<.02?vec4(2.,2.,2.,1.):clip(p+px/uD); }`;
const TRAIL_F = COMMON + `in float vE,vA,vS,vHw; out vec4 o; uniform float uMode,uAl;
void main(){ float a=vA*uAl*(1.-smoothstep(vHw-.35,vHw+.8,abs(vE)));
 vec3 c=uMode>.5?vec3(1.,.80,.42):mix(vec3(.62,.86,.93),vec3(1.),smoothstep(2.,14.,vS)); if(uMode<.5) c=mix(c,vec3(1.,.62,.45),smoothstep(17.,28.,vS)); float sh=vA*uAl*.5*(1.-smoothstep(vHw,vHw+2.4,abs(vE))); o=vec4(c*a,a+sh*(1.-a)); }`;

const LINE_V = COMMON + `in vec2 aP; void main(){ gl_Position=clip(aP); }`;
const LINE_F = COMMON + `out vec4 o; uniform vec4 uCol; void main(){ o=vec4(uCol.rgb*uCol.a,uCol.a); }`;

const LTG_V = COMMON + `in vec4 aP; uniform float uNow,uReplay; out float vG; out float vE; void main(){ gl_Position=clip(aP.xy); float g=uNow-aP.z; vG=g; vE=aP.w; float s;
 if(uReplay>.5){ g=abs(g); vG=g; s=g<150.?9.:0.; } else s=g<0.?0.:g<1.2?mix(26.,64.,aP.w):g<600.?6.5:0.;
 if(s==0.) gl_Position=vec4(2.,2.,2.,1.); gl_PointSize=s*uDpr; }`;
const LTG_F = COMMON + `in float vG,vE; out vec4 o; uniform float uReplay; void main(){ vec2 p=gl_PointCoord*2.-1.; float r=length(p);
 if(uReplay>.5){ float a=smoothstep(1.,0.,r)*(1.-vG/150.)*.8; o=vec4(vec3(1.,.9,.5)*a,a*.4); return; }
 if(vG<1.2){ float f=exp(-vG*3.6)*(.65+.35*sin(vG*70.)); float core=smoothstep(.16,0.,r); float x=max(0.,1.-abs(p.x)*22.)*max(0.,1.-abs(p.y)*1.3)+max(0.,1.-abs(p.y)*22.)*max(0.,1.-abs(p.x)*1.3);
  float g=pow(max(0.,1.-r),2.2)*.75+core*1.3+x*.8; o=vec4(vec3(.86,.90,1.)*g*f,g*f*.15); }
 else { float k=clamp(vG/600.,0.,1.); vec3 c=mix(vec3(1.,.95,.55),vec3(.95,.38,.16),smoothstep(0.,.7,k)); vec2 q=abs(p); float b=min(q.x,q.y); float a=(1.-smoothstep(.16,.42,b))*(1.-smoothstep(.75,1.,max(q.x,q.y)))*(1.-k)*.9; o=vec4(c*a,a); } }`;

const DOT_V = COMMON + `in vec2 aP; in vec4 aC; in vec3 aS; uniform float uNow,uSc; out vec4 vC; out vec3 vS; void main(){ gl_Position=clip(aP); vC=aC; float u=uNow-aS.y;
 float r=aS.x*uSc; float pulse=u>=0.&&u<2.2?1.:0.; float d=max(r+1.2,max(pulse*(r+13.),aS.z>0.?r+9.:0.)); vS=vec3(r/d,pulse>0.?u/2.2:-1.,aS.z); gl_PointSize=2.*d*uDpr; }`;
const DOT_F = COMMON + `in vec4 vC; in vec3 vS; out vec4 o; uniform float uNow; void main(){ float r=length(gl_PointCoord*2.-1.); float w=fwidth(r)*1.2; float R=vS.x; float a=1.-smoothstep(R-w,R+w,r); float rim=smoothstep(R*.62,R*.86,r);
 vec4 c=vec4(mix(vC.rgb,vC.rgb*.25,rim*.75),1.)*a*vC.a;
 if(vS.y>=0.){ float q=R+(1.-R)*vS.y; float g=(1.-smoothstep(0.,.09,abs(r-q)))*(1.-vS.y)*.8; c+=vec4(vC.rgb,1.)*g*(1.-c.a); }
 if(vS.z>0.){ float t=fract(uNow*.7); float q=R+(1.-R)*t; float g=(1.-smoothstep(0.,.12,abs(r-q)))*(1.-t); c+=vec4(1.,.42,.25,1.)*g*(1.-c.a)*vC.a; }
 o=c; }`;

const ICON_V = COMMON + `in vec4 aP,aV; in vec4 aC; in vec4 aE; uniform float uNow,uSc; out vec2 vT; out vec4 vC; // P:x,y,ang,tipo V:vx,vy,t0,tam E:ex,ey,t1
void main(){ vec2 q=vec2((gl_VertexID&1)==0?-1.:1.,gl_VertexID<2?-1.:1.); float dt=clamp(uNow-aV.z,0.,150.); vec2 p=aP.xy+aV.xy*dt+aE.xy*exp(-max(0.,uNow-aE.z)*1.6);
 float c=cos(aP.z),s=sin(aP.z); vec2 r=vec2(q.x*c-q.y*s,q.x*s+q.y*c)*aV.w*uSc; gl_Position=clip(p+r/uD); vT=vec2((q.x*.5+.5+aP.w)/4.,q.y*.5+.5); vC=aC; }`;
const ICON_F = COMMON + `in vec2 vT; in vec4 vC; out vec4 o; uniform sampler2D uIc; void main(){ vec4 t=texture(uIc,vT); o=vec4(vC.rgb*t.r,t.a)*vC.a; }`;

export class Renderer {
  constructor(canvas) {
    const gl = this.gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, powerPreference: 'low-power' });
    if (!gl) throw new Error('WebGL2 indisponível');
    this.cv = canvas;
    this.max = gl.getParameter(gl.MAX_TEXTURE_SIZE);
    this.p = {};
    const mk = (n, v, f, at = []) => {
      const p = gl.createProgram();
      for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
        const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h);
        if (!gl.getShaderParameter(h, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(n + ': ' + gl.getShaderInfoLog(h));
        gl.attachShader(p, h);
      }
      at.forEach((a, i) => gl.bindAttribLocation(p, i, a));
      gl.linkProgram(p);
      const u = {}; const N = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS) || 0;
      for (let i = 0; i < N; i++) { const a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
      this.p[n] = { p, u };
    };
    mk('field', QUAD_V, FIELD_F); mk('atmos', QUAD_V, ATMOS_F); mk('trail', TRAIL_V, TRAIL_F);
    mk('line', LINE_V, LINE_F, ['aP']); mk('ltg', LTG_V, LTG_F, ['aP']); mk('dot', DOT_V, DOT_F, ['aP', 'aC', 'aS']);
    mk('icon', ICON_V, ICON_F, ['aP', 'aV', 'aC', 'aE']);
    this.empty = gl.createVertexArray();
    this.vb = {};
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    this.zero = this.texData(1, 1, new Uint8Array([0]), 'r8');
    this.zero2 = this.texData(1, 1, new Float32Array([0, 0]), 'rg16f');
    this.warm = this.texData(1, 1, new Float32Array([24]), 'r16f');
  }
  tex(filter) {
    const gl = this.gl, t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, filter || gl.LINEAR], [gl.TEXTURE_MAG_FILTER, filter || gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    return t;
  }
  texData(w, h, d, fmt) {
    const gl = this.gl, t = this.tex();
    const F = { r8: [gl.R8, gl.RED, gl.UNSIGNED_BYTE], rgba8: [gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE], r16f: [gl.R16F, gl.RED, gl.FLOAT], rg16f: [gl.RG16F, gl.RG, gl.FLOAT], rgba16h: [gl.RGBA16F, gl.RGBA, gl.HALF_FLOAT] }[fmt];
    gl.texImage2D(gl.TEXTURE_2D, 0, F[0], w, h, 0, F[1], F[2], d); return t;
  }
  texImage(img, rgba) {
    const gl = this.gl, t = this.tex();
    if (rgba) { gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); }
    else gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, gl.RED, gl.UNSIGNED_BYTE, img);
    return t;
  }
  del(t) { if (t && t !== this.zero && t !== this.zero2 && t !== this.warm) this.gl.deleteTexture(t); }
  // attrs: [local, tamanho, tipo, normalizado, deslocamento]
  buffer(name, data, stride, attrs, inst) {
    const gl = this.gl; let b = this.vb[name];
    if (!b) {
      b = this.vb[name] = { vao: gl.createVertexArray(), buf: gl.createBuffer() };
      gl.bindVertexArray(b.vao); gl.bindBuffer(gl.ARRAY_BUFFER, b.buf);
      for (const [l, n, t, nm, off] of attrs) { gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, n, t, nm, stride, off); if (inst) gl.vertexAttribDivisor(l, 1); }
      gl.bindVertexArray(null);
    }
    gl.bindBuffer(gl.ARRAY_BUFFER, b.buf); gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
    b.n = data.byteLength / stride;
  }
  begin(v) {
    const gl = this.gl; this.v = v;
    const w = Math.round(v.w * v.dpr), h = Math.round(v.h * v.dpr);
    if (this.cv.width !== w || this.cv.height !== h) { this.cv.width = w; this.cv.height = h; }
    gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
  }
  use(n, tex = {}) {
    const gl = this.gl, { p, u } = this.p[n], v = this.v; gl.useProgram(p);
    gl.uniform2f(u.uC, v.cx, v.cy); gl.uniform2f(u.uH, v.hx, v.hy); gl.uniform2f(u.uD, v.dx, v.dy); gl.uniform1f(u.uTime, v.time); gl.uniform1f(u.uDpr, v.dpr);
    let i = 0; for (const k in tex) { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, tex[k]); gl.uniform1i(u[k], i++); }
    return u;
  }
  field(f) {
    const gl = this.gl, u = this.use('field', { uF0: f.a || f.b, uF1: f.b, uLut: f.lut });
    gl.uniform1f(u.uMix, f.mix); gl.uniform1f(u.uA, f.alpha); gl.uniform4fv(u.uR, f.range);
    gl.bindVertexArray(this.empty); gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  atmos(a) {
    const gl = this.gl, z = this.zero, s = a.sat, r = a.rain;
    const u = this.use('atmos', { uSA: s?.a || z, uSB: s?.b || z, uFl: s?.f || this.zero2, uRA: r?.a || z, uRB: r?.b || z, uFr: r?.f || this.zero2, uTa: a.temp || this.warm, uLut: a.lut, uCov: a.cov || z });
    gl.uniform3f(u.uSt, s?.ta || 0, s?.tb || 0, s?.w || 0); gl.uniform3f(u.uRt, r?.ta || 0, r?.tb || 0, r?.w || 0);
    gl.uniform1f(u.uCl, s ? a.cloud : 0); gl.uniform1f(u.uRn, r ? a.rainA : 0); gl.uniform1f(u.uDrop, a.drops); gl.uniform1f(u.uFade, a.fade); gl.uniform1f(u.uShowCov, a.showCov ? 1 : 0);
    gl.bindVertexArray(this.empty); gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  trails(o) {
    const gl = this.gl, v = this.v, u = this.use('trail', { uW: o.tex, uSA: o.sat || this.zero });
    // celulas ancoradas no mapa; tamanho na tela entre 1x e 2x o passo pedido
    const cell = 2 ** -Math.floor(Math.log2(v.dx / o.step));
    const gx = Math.ceil(2 * v.hx / cell) + 3, cy = cell * v.dx / v.dy, gy = Math.ceil(2 * v.hy / cy) + 3;
    gl.uniform2i(u.uOrg, Math.floor((v.cx - v.hx) / cell) - 1, Math.floor((v.cy - v.hy) / cy) - 1); gl.uniform2i(u.uGrid, gx, gy);
    gl.uniform1f(u.uCell, cell); gl.uniform1f(u.uLen, o.len); gl.uniform1f(u.uMode, o.mode); gl.uniform1f(u.uAl, o.alpha); gl.uniform1f(u.uW2, o.width || 1);
    gl.bindVertexArray(this.empty); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 24, Math.min(gx * gy, 6000));
  }
  lines(name, from, n, col) {
    const gl = this.gl, b = this.vb[name]; if (!b) return; const u = this.use('line'); gl.uniform4fv(u.uCol, col); gl.bindVertexArray(b.vao); gl.drawArrays(gl.LINES, from, n);
  }
  points(prog, name, set) {
    const gl = this.gl, b = this.vb[name]; if (!b || !b.n) return; const u = this.use(prog); for (const k in set) gl.uniform1f(u[k], set[k]);
    if (prog === 'ltg') gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.bindVertexArray(b.vao); gl.drawArrays(gl.POINTS, 0, b.n);
  }
  icons(name, atlas, set) {
    const gl = this.gl, b = this.vb[name]; if (!b || !b.n) return; const u = this.use('icon', { uIc: atlas }); for (const k in set) gl.uniform1f(u[k], set[k]);
    gl.bindVertexArray(b.vao); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, b.n);
  }
}

export function lut(R, stops, n = 256) {
  // stops: [posicao 0..1, '#rrggbb', alfa]
  const d = new Uint8Array(n * 4), hx = c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16));
  for (let i = 0; i < n; i++) {
    const x = i / (n - 1); let k = 0; while (k < stops.length - 2 && x > stops[k + 1][0]) k++;
    const [a, ca, aa = 1] = stops[k], [b, cb, ab = 1] = stops[k + 1], t = Math.min(1, Math.max(0, (x - a) / (b - a || 1))), p = hx(ca), q = hx(cb);
    for (let j = 0; j < 3; j++) d[i * 4 + j] = p[j] + (q[j] - p[j]) * t;
    d[i * 4 + 3] = 255 * (aa + (ab - aa) * t);
  }
  return R.texData(n, 1, d, 'rgba8');
}

export function iconAtlas(R) {
  // 0 aviao, 1 helicoptero, 2 navio, 3 radar
  const c = document.createElement('canvas'); c.width = 256; c.height = 64; const g = c.getContext('2d');
  const paint = (i, d) => { g.save(); g.translate(i * 64 + 32, 32); const p = new Path2D(d); g.lineJoin = 'round'; g.strokeStyle = '#000'; g.lineWidth = 6; g.stroke(p); g.fillStyle = '#fff'; g.fill(p); g.restore(); };
  paint(0, 'M0-26C2.6-26 3.6-21 3.6-16V-8L25 6V11L3.6 5V16L10 21V25L0 22L-10 25V21L-3.6 16V5L-25 11V6L-3.6-8V-16C-3.6-21-2.6-26 0-26Z');
  paint(1, 'M-3-14A3 5 0 0 1 3-14V-3L20-20L22-18L5 0V8L2 10V22H7V25H-7V22H-2V10L-5 8V0L-22-18L-20-20L-3-3Z');
  paint(2, 'M0-24L9-8V18L6 22H-6L-9 18V-8Z');
  paint(3, 'M-18-6A19 19 0 0 0 18-6L3-3L0 22H-3L-3-3Z');
  return R.texImage(c, true);
}
