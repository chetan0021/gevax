/**
 * GEVAX Signature 3D Fluid Voice Blob - Premium Iridescent Rewrite
 *
 * Aesthetic target: blobmixer.14islands.com smoothness + dark Gemini Live colors.
 * - True iridescent shift: hue rotates with view angle (angle-dependent Fresnel)
 * - Layered multi-octave Simplex noise for smooth organic morphing
 * - Dark obsidian core with deep violet/indigo/cyan/magenta rim
 * - Per-state animation speed, amplitude, and color saturation
 * - Audio-reactive surface deformation on output PCM level
 * - Silky smooth 128×128 sphere with recalculated displaced normals
 */

import * as THREE from "/assets/vendor/three.module.js";

/* ─── Vertex Shader ─────────────────────────────────────────────────────── */
const VERTEX_SHADER = /* glsl */`
  uniform float uTime;
  uniform float uState;   // 0:disconnected 1:idle 2:listening 3:processing 4:speaking 5:interrupted
  uniform float uAudio;   // 0–1 PCM RMS from playback

  varying vec3  vNormal;
  varying vec3  vViewDir;   // view-space direction (for Fresnel)
  varying float vDisp;      // displacement magnitude (for color modulation)
  varying vec3  vWorldPos;

  /* ---- Simplex 3D noise (Ashima Arts) ---------------------------------- */
  vec4 permute(vec4 x) { return mod(((x*34.0)+1.0)*x,289.0); }
  vec4 taylorInvSqrt(vec4 r){ return 1.79284291400159-0.85373472095314*r; }
  float snoise(vec3 v){
    const vec2 C=vec2(1.0/6.0,1.0/3.0);
    const vec4 D=vec4(0.0,0.5,1.0,2.0);
    vec3 i=floor(v+dot(v,C.yyy));
    vec3 x0=v-i+dot(i,C.xxx);
    vec3 g=step(x0.yzx,x0.xyz);
    vec3 l=1.0-g;
    vec3 i1=min(g.xyz,l.zxy);
    vec3 i2=max(g.xyz,l.zxy);
    vec3 x1=x0-i1+C.xxx;
    vec3 x2=x0-i2+2.0*C.xxx;
    vec3 x3=x0-D.yyy;
    i=mod(i,289.0);
    vec4 p=permute(permute(permute(
      i.z+vec4(0.0,i1.z,i2.z,1.0))
      +i.y+vec4(0.0,i1.y,i2.y,1.0))
      +i.x+vec4(0.0,i1.x,i2.x,1.0));
    float n_=0.142857142857;
    vec3 ns=n_*D.wyz-D.xzx;
    vec4 j=p-49.0*floor(p*ns.z*ns.z);
    vec4 x_=floor(j*ns.z);
    vec4 y_=floor(j-7.0*x_);
    vec4 x=x_*ns.x+ns.yyyy;
    vec4 y=y_*ns.x+ns.yyyy;
    vec4 h=1.0-abs(x)-abs(y);
    vec4 b0=vec4(x.xy,y.xy);
    vec4 b1=vec4(x.zw,y.zw);
    vec4 s0=floor(b0)*2.0+1.0;
    vec4 s1=floor(b1)*2.0+1.0;
    vec4 sh=-step(h,vec4(0.0));
    vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;
    vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
    vec3 p0=vec3(a0.xy,h.x);
    vec3 p1=vec3(a0.zw,h.y);
    vec3 p2=vec3(a1.xy,h.z);
    vec3 p3=vec3(a1.zw,h.w);
    vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
    p0*=norm.x; p1*=norm.y; p2*=norm.z; p3*=norm.w;
    vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);
    m=m*m;
    return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
  }

  /* ---- Multi-octave displacement --------------------------------------- */
  float fbm(vec3 p) {
    // 4 octaves — smooth, liquid, organic
    float v = 0.0;
    float a = 0.5;
    vec3 shift = vec3(100.0);
    for (int i = 0; i < 4; i++) {
      v += a * snoise(p);
      p  = p * 2.1 + shift;
      a *= 0.48;
    }
    return v;
  }

  float getDisplacement(vec3 p) {
    // Per-state speed / frequency tuning
    float speed =
      uState < 0.5 ? 0.12 :   // disconnected: barely moves
      uState < 1.5 ? 0.38 :   // idle: slow organic swell
      uState < 2.5 ? 0.68 :   // listening: responsive
      uState < 3.5 ? 1.40 :   // processing: fast morph
      uState < 4.5 ? 0.85 :   // speaking: moderate + audio
                     0.90;    // interrupted: quick

    float freq =
      uState < 0.5 ? 0.60 :
      uState < 1.5 ? 0.75 :
      uState < 2.5 ? 0.90 :
      uState < 3.5 ? 1.10 :
      uState < 4.5 ? 0.80 :
                     1.00;

    float t = uTime * speed;
    // Primary swell — slow large-scale undulation
    float d1 = fbm(p * freq + vec3(t * 0.28, t * 0.19, t * 0.24));
    // High-freq surface detail for richness
    float d2 = snoise(p * 2.2 - vec3(t * 0.5, t * 0.3, t * 0.4)) * 0.25;
    // Smooth pinching wave that creates blobmixer-like lobes
    float d3 = sin(p.y * 2.5 + t * 1.1) * cos(p.z * 2.2 - t * 0.9) * 0.10;

    float raw = d1 + d2 + d3;

    // Amplitude per state
    float amp =
      uState < 0.5 ? 0.04 :
      uState < 1.5 ? 0.19 :
      uState < 2.5 ? 0.30 :
      uState < 3.5 ? 0.42 :
      uState < 4.5 ? (0.22 + uAudio * 0.60) :
                      0.50;

    return raw * amp;
  }

  void main() {
    float d = getDisplacement(position);
    vDisp = d;

    // Recalculate displaced normal via finite difference (smooth shading)
    float e = 0.012;
    float dX = getDisplacement(position + vec3(e, 0.0, 0.0));
    float dY = getDisplacement(position + vec3(0.0, e, 0.0));
    float dZ = getDisplacement(position + vec3(0.0, 0.0, e));
    vec3 dispNormal = normalize(normal - vec3((dX-d)/e, (dY-d)/e, (dZ-d)/e));
    vNormal = normalize(normalMatrix * dispNormal);

    vec3 newPos = position + normal * d;
    vWorldPos = (modelMatrix * vec4(newPos, 1.0)).xyz;

    vec4 mvPos = modelViewMatrix * vec4(newPos, 1.0);
    // view direction from vertex to camera in view space
    vViewDir = normalize(-mvPos.xyz);

    gl_Position = projectionMatrix * mvPos;
  }
`;

/* ─── Fragment Shader ───────────────────────────────────────────────────── */
const FRAGMENT_SHADER = /* glsl */`
  precision highp float;

  uniform float uTime;
  uniform float uState;
  uniform float uAudio;

  varying vec3  vNormal;
  varying vec3  vViewDir;
  varying float vDisp;
  varying vec3  vWorldPos;

  /* ---- Hue to RGB helper ----------------------------------------------- */
  vec3 hue2rgb(float h) {
    // h: 0–1 full hue cycle
    h = fract(h);
    float r = abs(h*6.0-3.0)-1.0;
    float g = 2.0-abs(h*6.0-2.0);
    float b = 2.0-abs(h*6.0-4.0);
    return clamp(vec3(r,g,b),0.0,1.0);
  }

  /* ---- HSL to RGB -------------------------------------------------------- */
  vec3 hsl2rgb(float h, float s, float l) {
    vec3 rgb = hue2rgb(h);
    return l + s * (rgb - 0.5) * (1.0 - abs(2.0*l - 1.0));
  }

  void main() {
    vec3 N = normalize(vNormal);
    vec3 V = normalize(vViewDir);

    // Fresnel — grazing angle factor (0 = face-on, 1 = rim)
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.5);

    // ----- Iridescent hue shift ------------------------------------------
    // Core hue: deep violet-indigo (0.72–0.78 on hue wheel)
    // Rim hue: shifts toward cyan-magenta dynamically with time + angle
    float coreHue  = 0.74 + sin(uTime * 0.18) * 0.04;        // violet-indigo core
    float rimHue   = 0.52 + fresnel * 0.30 + sin(uTime * 0.26 + vWorldPos.x * 0.8) * 0.14;
    // rimHue traverses: cyan(0.5) → blue(0.67) → violet(0.74) → magenta(0.85)

    float dispMod  = clamp(vDisp * 2.5 + 0.4, 0.0, 1.0);
    float bandMod  = sin(vWorldPos.y * 2.8 + uTime * 0.4) * 0.5 + 0.5;

    // ----- Dark obsidian core color ---------------------------------------
    // Very dark, heavily desaturated violet-indigo
    vec3 coreColor = hsl2rgb(coreHue, 0.72, 0.09 + dispMod * 0.08);

    // ----- Iridescent mid-band —------------------------------------------
    // Bright, saturated color band driven by displacement height
    vec3 midColor  = hsl2rgb(
      coreHue + dispMod * 0.18 + bandMod * 0.08,
      0.88,
      0.25 + bandMod * 0.08
    );

    // ----- Rim: angle-dependent iridescent glow --------------------------
    vec3 rimColor  = hsl2rgb(rimHue, 0.95, 0.55 + fresnel * 0.12);

    // ----- Blend layers --------------------------------------------------
    // Start from obsidian core
    vec3 color = coreColor;
    // Blend mid-band by displacement height
    color = mix(color, midColor, dispMod * 0.75);
    // Add iridescent rim glow (Fresnel)
    color = mix(color, rimColor, fresnel * 0.72);

    // ----- Lighting: dual key lights (Blinn-Phong) -----------------------
    vec3 L1 = normalize(vec3(1.4, 1.8, 2.5));
    vec3 L2 = normalize(vec3(-1.8, -1.0, 1.2));

    float diff1 = max(dot(N, L1), 0.0);
    float diff2 = max(dot(N, L2), 0.0) * 0.4;

    vec3 H1 = normalize(L1 + V);
    vec3 H2 = normalize(L2 + V);
    float spec1 = pow(max(dot(N, H1), 0.0), 64.0);
    float spec2 = pow(max(dot(N, H2), 0.0), 28.0);

    // Key light diffuse influence (subtle — keeps dark obsidian mood)
    color += hsl2rgb(coreHue, 0.60, 0.15) * diff1 * 0.35;
    color += hsl2rgb(rimHue, 0.70, 0.18) * diff2 * 0.25;

    // Specular: white-violet gleam + cyan accent
    color += vec3(0.90, 0.85, 1.00) * spec1 * 0.70;
    color += vec3(0.15, 0.95, 1.00) * spec2 * 0.35;

    // ----- State-driven enhancements ------------------------------------
    if (uState < 0.5) {
      // Disconnected: near-black obsidian with faint grey fresnel
      color = mix(vec3(0.03, 0.03, 0.05), vec3(0.18, 0.18, 0.28), fresnel * 0.5);
    } else if (uState > 3.5 && uState < 4.5) {
      // Speaking: audio-reactive cyan/magenta pulse on rim
      float pulse = uAudio * (0.4 + fresnel * 0.5);
      color += hsl2rgb(0.52, 1.0, 0.65) * pulse * 0.60;  // cyan pulse
      color += hsl2rgb(0.87, 1.0, 0.65) * pulse * 0.30;  // magenta shimmer
    } else if (uState > 4.5) {
      // Interrupted: flash bright violet
      color += vec3(0.6, 0.2, 1.0) * 0.4 * (0.5 + fresnel * 0.5);
    }

    // Listening: gentle cyan shimmer on rim
    if (uState > 1.5 && uState < 2.5) {
      color += vec3(0.05, 0.75, 0.95) * fresnel * 0.25;
    }

    // Tone mapping: filmic (Reinhard-ish) to prevent blown-out bright areas
    color = color / (color + vec3(0.75));
    // Gamma correction
    color = pow(max(color, 0.0), vec3(1.0 / 2.2));

    gl_FragColor = vec4(color, 0.96);
  }
`;

/* ─── VoiceBlob class ───────────────────────────────────────────────────── */
export class VoiceBlob {
  constructor(containerElement) {
    this.container = containerElement;
    this.state     = "idle";
    this.audioLevel = 0.0;
    this.animationId = null;

    this._init();
  }

  _init() {
    if (!this.container) return;
    try {
      this.width  = this.container.clientWidth  || 400;
      this.height = this.container.clientHeight || 400;

      this.scene  = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(42, this.width / this.height, 0.1, 100);
      this.camera.position.z = 4.8;

      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
      this.renderer.setSize(this.width, this.height);
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2.0));
      this.renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
      this.container.replaceChildren(this.renderer.domElement);

      // High-resolution sphere for silky smooth morphing
      this.geometry = new THREE.SphereGeometry(1.75, 128, 128);

      this.uniforms = {
        uTime:      { value: 0.0 },
        uState:     { value: 1.0 },  // idle
        uAudio:     { value: 0.0 },
      };

      this.material = new THREE.ShaderMaterial({
        vertexShader:   VERTEX_SHADER,
        fragmentShader: FRAGMENT_SHADER,
        uniforms:       this.uniforms,
        transparent:    true,
        side: THREE.FrontSide,
      });

      this.mesh = new THREE.Mesh(this.geometry, this.material);
      this.scene.add(this.mesh);

      this.clock = new THREE.Clock();
      this._setupResize();
      this._animate();
    } catch (err) {
      console.warn("WebGL unavailable, falling back to 2D canvas:", err);
      this._init2D();
    }
  }

  _setupResize() {
    this._ro = new ResizeObserver(() => {
      if (!this.container || !this.renderer) return;
      this.width  = this.container.clientWidth;
      this.height = this.container.clientHeight;
      this.camera.aspect = this.width / this.height;
      this.camera.updateProjectionMatrix();
      this.renderer.setSize(this.width, this.height);
    });
    this._ro.observe(this.container);
  }

  _animate() {
    this.animationId = requestAnimationFrame(() => this._animate());

    const delta   = this.clock.getDelta();
    const elapsed = this.clock.getElapsedTime();

    if (this.uniforms) {
      this.uniforms.uTime.value  = elapsed;
      this.uniforms.uAudio.value = this.audioLevel;
    }

    // Slow, meditative rotation — faster during active states
    if (this.mesh) {
      const stateVal = this.uniforms?.uState.value ?? 1.0;
      const rotY = stateVal > 2.5 ? 0.55 : 0.18;
      const rotX = stateVal > 3.5 ? 0.22 : 0.06;
      this.mesh.rotation.y += delta * rotY;
      this.mesh.rotation.x += delta * rotX;
    }

    // Decay audio level
    this.audioLevel *= 0.88;
    this.renderer?.render(this.scene, this.camera);
  }

  setState(stateName) {
    this.state = stateName;
    const MAP = {
      disconnected: 0.0,
      idle:         1.0,
      listening:    2.0,
      processing:   3.0,
      speaking:     4.0,
      interrupted:  5.0,
    };
    if (this.uniforms) {
      this.uniforms.uState.value = MAP[stateName] ?? 1.0;
    }
  }

  setAudioLevel(level) {
    this.audioLevel = this.audioLevel * 0.30 + Math.min(Math.max(level, 0), 1) * 0.70;
  }

  // Legacy compat — not used but kept for safety
  setIntensity(level) {}

  _init2D() {
    this.container.innerHTML = "";
    const canvas = document.createElement("canvas");
    canvas.width  = this.container.clientWidth  || 380;
    canvas.height = this.container.clientHeight || 380;
    this.container.appendChild(canvas);
    const ctx = canvas.getContext("2d");

    let t = 0;
    const render = () => {
      t += 0.018;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const cx = canvas.width  / 2;
      const cy = canvas.height / 2;
      const r  = 90 + (this.state === "speaking" ? this.audioLevel * 42 : Math.sin(t) * 10);

      const hue1 = (260 + Math.sin(t * 0.4) * 20) | 0;
      const hue2 = (200 + Math.cos(t * 0.3) * 30) | 0;
      const grad = ctx.createRadialGradient(cx - 24, cy - 24, 12, cx, cy, r + 36);
      grad.addColorStop(0,   `hsl(${hue1}, 72%, 20%)`);
      grad.addColorStop(0.4, `hsl(${hue1}, 80%, 14%)`);
      grad.addColorStop(0.75,`hsl(${hue2}, 90%, 50%)`);
      grad.addColorStop(1,   "transparent");
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = grad;
      ctx.fill();
      requestAnimationFrame(render);
    };
    render();
  }

  destroy() {
    if (this.animationId) cancelAnimationFrame(this.animationId);
    if (this._ro)         this._ro.disconnect();
    this.renderer?.dispose();
    this.renderer?.domElement?.remove();
    this.geometry?.dispose();
    this.material?.dispose();
  }
}
