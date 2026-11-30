/**
 * GEVAX Signature 3D Fluid Voice Blob
 * High-impact deep magnetic jelly waves (Fomosphere-inspired)
 * with vivid, dark-depth Gemini iridescent colors on pitch-black.
 */

import * as THREE from "/assets/vendor/three.module.js";

const VERTEX_SHADER = /* glsl */ `
  uniform float uTime;
  uniform float uState;   // 0:disconnected 1:idle 2:listening 3:processing 4:speaking 5:interrupted
  uniform float uAudio;   // 0..1 audio level

  varying vec3 vNormal;
  varying vec3 vViewDir;
  varying float vDisp;
  varying vec3 vLocalPos;

  vec4 permute(vec4 x) { return mod(((x * 34.0) + 1.0) * x, 289.0); }
  vec4 taylorInvSqrt(vec4 r) { return 1.79284291400159 - 0.85373472095314 * r; }

  float snoise(vec3 v) {
    const vec2 C = vec2(1.0 / 6.0, 1.0 / 3.0);
    const vec4 D = vec4(0.0, 0.5, 1.0, 2.0);
    vec3 i  = floor(v + dot(v, C.yyy));
    vec3 x0 = v - i + dot(i, C.xxx);
    vec3 g  = step(x0.yzx, x0.xyz);
    vec3 l  = 1.0 - g;
    vec3 i1 = min(g.xyz, l.zxy);
    vec3 i2 = max(g.xyz, l.zxy);
    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + 2.0 * C.xxx;
    vec3 x3 = x0 - D.yyy;
    i = mod(i, 289.0);
    vec4 p = permute(permute(permute(
      i.z + vec4(0.0, i1.z, i2.z, 1.0))
      + i.y + vec4(0.0, i1.y, i2.y, 1.0))
      + i.x + vec4(0.0, i1.x, i2.x, 1.0));
    float n_ = 0.142857142857;
    vec3 ns = n_ * D.wyz - D.xzx;
    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);
    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_);
    vec4 x = x_ * ns.x + ns.yyyy;
    vec4 y = y_ * ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);
    vec4 b0 = vec4(x.xy, y.xy);
    vec4 b1 = vec4(x.zw, y.zw);
    vec4 s0 = floor(b0) * 2.0 + 1.0;
    vec4 s1 = floor(b1) * 2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));
    vec4 a0 = b0.xzyw + s0.xzyw * sh.xxyy;
    vec4 a1 = b1.xzyw + s1.xzyw * sh.zzww;
    vec3 p0 = vec3(a0.xy, h.x);
    vec3 p1 = vec3(a0.zw, h.y);
    vec3 p2 = vec3(a1.xy, h.z);
    vec3 p3 = vec3(a1.zw, h.w);
    vec4 norm = taylorInvSqrt(vec4(dot(p0, p0), dot(p1, p1), dot(p2, p2), dot(p3, p3)));
    p0 *= norm.x; p1 *= norm.y; p2 *= norm.z; p3 *= norm.w;
    vec4 m = max(0.6 - vec4(dot(x0, x0), dot(x1, x1), dot(x2, x2), dot(x3, x3)), 0.0);
    m = m * m;
    return 42.0 * dot(m * m, vec4(dot(p0, x0), dot(p1, x1), dot(p2, x2), dot(p3, x3)));
  }

  // Deep sculptural magnetic jelly folds (Fomosphere-style)
  float getDisplacement(vec3 p) {
    float speed =
      uState < 0.5 ? 0.14 :   // disconnected
      uState < 1.5 ? 0.36 :   // idle: fluid jelly motion
      uState < 2.5 ? 0.58 :   // listening: responsive
      uState < 3.5 ? 0.92 :   // processing: energetic morph
      uState < 4.5 ? 0.72 :   // speaking: reactive jelly
                     0.85;    // interrupted

    float t = uTime * speed;

    // Domain warp creates sweeping, twisting magnetic ribbons/folds
    float warp1 = snoise(p * 0.65 + vec3(t * 0.32, -t * 0.24, t * 0.28));
    float warp2 = snoise(p * 0.80 - vec3(t * 0.22, t * 0.30, -t * 0.18));

    // Deep sculptural ridges & valleys
    float fold1 = sin(p.x * 2.1 + p.y * 2.4 + warp1 * 2.6 + t * 0.75);
    float fold2 = cos(p.z * 2.0 - p.y * 1.8 + warp2 * 2.2 - t * 0.55);
    float raw = fold1 * 0.58 + fold2 * 0.42;

    // High-impact magnetic wave amplitude
    float amp =
      uState < 0.5 ? 0.08 :
      uState < 1.5 ? 0.24 :
      uState < 2.5 ? 0.30 :
      uState < 3.5 ? 0.35 :
      uState < 4.5 ? (0.26 + min(uAudio, 1.0) * 0.36) :
                     0.32;

    return raw * amp;
  }

  void main() {
    float disp = getDisplacement(position);
    vDisp = disp;
    vLocalPos = position;

    // Central finite-difference normal recalculation projected onto tangent plane
    float eps = 0.014;
    float dX = (getDisplacement(position + vec3(eps, 0.0, 0.0)) - getDisplacement(position - vec3(eps, 0.0, 0.0))) / (2.0 * eps);
    float dY = (getDisplacement(position + vec3(0.0, eps, 0.0)) - getDisplacement(position - vec3(0.0, eps, 0.0))) / (2.0 * eps);
    float dZ = (getDisplacement(position + vec3(0.0, 0.0, eps)) - getDisplacement(position - vec3(0.0, 0.0, eps))) / (2.0 * eps);

    vec3 grad = vec3(dX, dY, dZ);
    vec3 tangentGrad = grad - normal * dot(grad, normal);
    vec3 dispNormal = normalize(normal - tangentGrad);
    vNormal = normalize(normalMatrix * dispNormal);

    vec3 newPos = position + normal * disp;
    vec4 mvPos = modelViewMatrix * vec4(newPos, 1.0);
    vViewDir = normalize(-mvPos.xyz);

    gl_Position = projectionMatrix * mvPos;
  }
`;

const FRAGMENT_SHADER = /* glsl */ `
  precision highp float;

  uniform float uTime;
  uniform float uState;
  uniform float uAudio;

  varying vec3 vNormal;
  varying vec3 vViewDir;
  varying float vDisp;
  varying vec3 vLocalPos;

  void main() {
    vec3 N = normalize(vNormal);
    vec3 V = normalize(vViewDir);

    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.2);

    // Depth factor from displacement: deep valleys = 0.0 (pitch dark), high ridges = 1.0 (vivid)
    float ridge = smoothstep(-0.28, 0.28, vDisp);

    // Vivid Gemini Star Colors (saturated jewel tones — no milky grey wash-out)
    vec3 cPitchBlack  = vec3(0.012, 0.010, 0.030);
    vec3 cGeminiBlue  = vec3(0.140, 0.440, 1.000); // #2470FF
    vec3 cGeminiViolet= vec3(0.480, 0.140, 0.960); // #7A24F5
    vec3 cGeminiRed   = vec3(0.950, 0.200, 0.300); // #F2334D
    vec3 cGeminiGold  = vec3(1.000, 0.720, 0.120); // #FFB81F
    vec3 cGeminiTeal  = vec3(0.050, 0.850, 0.680); // #0DD9AD

    // Flowing iridescent phase across normal + position + time
    float t = uTime * 0.55;
    float phase = atan(N.y, N.x) + vLocalPos.z * 1.1 + t;

    // Smooth 4-quadrant Gemini color blend driven by surface normal + jelly motion
    float wBlue   = pow(0.5 + 0.5 * cos(phase), 1.6);
    float wRed    = pow(0.5 + 0.5 * cos(phase - 1.5708), 1.6);
    float wGold   = pow(0.5 + 0.5 * cos(phase - 3.1416), 1.6);
    float wTeal   = pow(0.5 + 0.5 * cos(phase - 4.7124), 1.6);

    vec3 geminiColor =
      cGeminiBlue   * wBlue +
      cGeminiRed    * wRed  +
      cGeminiGold   * wGold +
      cGeminiTeal   * wTeal;

    // Normalize & blend with deep Gemini Violet for cohesive richness
    float wSum = max(wBlue + wRed + wGold + wTeal, 0.001);
    geminiColor = mix(geminiColor / wSum, cGeminiViolet, 0.28 + 0.18 * sin(t + N.y * 2.0));

    // Deep pitch-black / obsidian valleys -> luminous Gemini jelly on ridges
    vec3 base = mix(cPitchBlack, geminiColor * 0.88, 0.18 + 0.82 * ridge);

    // Jelly subsurface glow / flash pulse
    float flash = 0.88 + 0.22 * sin(uTime * 2.2 + vDisp * 6.0);
    if (uState > 3.5 && uState < 4.5) {
      flash += min(uAudio, 1.0) * 0.65;
    } else if (uState > 1.5 && uState < 2.5) {
      flash += 0.15 * sin(uTime * 3.2);
    }

    // Key lights for glossy wet-jelly highlights (tinted, not grey)
    vec3 L1 = normalize(vec3(-0.5, 0.7, 0.8));
    vec3 H1 = normalize(L1 + V);
    float diff1 = max(dot(N, L1), 0.0);
    float spec1 = pow(max(dot(N, H1), 0.0), 64.0);

    vec3 L2 = normalize(vec3(0.6, -0.5, 0.5));
    vec3 H2 = normalize(L2 + V);
    float spec2 = pow(max(dot(N, H2), 0.0), 40.0);

    vec3 color = base * (0.45 + 0.75 * diff1) * flash;

    // Sharp wet-jelly specular gleams (tinted with Gemini hues + crisp white core)
    color += mix(geminiColor, vec3(1.0), 0.55) * spec1 * 0.75;
    color += mix(cGeminiTeal, cGeminiBlue, 0.5) * spec2 * 0.42;

    // Bright iridescent Fresnel rim
    color += geminiColor * fresnel * (0.85 + 0.35 * ridge);

    // Disconnected state: dark obsidian with faint violet rim
    if (uState < 0.5) {
      color = mix(cPitchBlack, vec3(0.18, 0.12, 0.35), fresnel * 0.65) + vec3(0.25) * spec1 * 0.35;
    }

    // Preserve saturation with soft highlight roll-off (no grey washout)
    color = color / (color + vec3(0.45));
    color = pow(max(color, 0.0), vec3(0.92));

    gl_FragColor = vec4(color, 0.98);
  }
`;

export class VoiceBlob {
  constructor(containerElement) {
    this.container = containerElement;
    this.state = "idle";
    this.audioLevel = 0.0;
    this.animationId = null;

    this._init();
  }

  _init() {
    if (!this.container) return;
    try {
      this.width = this.container.clientWidth || 250;
      this.height = this.container.clientHeight || 250;

      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(40, this.width / this.height, 0.1, 100);
      this.camera.position.z = 5.2;

      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
      this.renderer.setSize(this.width, this.height);
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2.0));
      this.renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
      this.container.replaceChildren(this.renderer.domElement);

      this.geometry = new THREE.SphereGeometry(1.22, 128, 128);

      this.uniforms = {
        uTime: { value: 0.0 },
        uState: { value: 1.0 },
        uAudio: { value: 0.0 },
      };

      this.material = new THREE.ShaderMaterial({
        vertexShader: VERTEX_SHADER,
        fragmentShader: FRAGMENT_SHADER,
        uniforms: this.uniforms,
        transparent: true,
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
      this.width = this.container.clientWidth || 250;
      this.height = this.container.clientHeight || 250;
      this.camera.aspect = this.width / this.height;
      this.camera.updateProjectionMatrix();
      this.renderer.setSize(this.width, this.height);
    });
    this._ro.observe(this.container);
  }

  _animate() {
    this.animationId = requestAnimationFrame(() => this._animate());

    const delta = this.clock.getDelta();
    const elapsed = this.clock.getElapsedTime();

    if (this.uniforms) {
      this.uniforms.uTime.value = elapsed;
      this.uniforms.uAudio.value = this.audioLevel;
    }

    if (this.mesh) {
      const stateVal = this.uniforms?.uState.value ?? 1.0;
      const rotY = stateVal > 2.5 ? 0.42 : 0.18;
      const rotX = stateVal > 3.5 ? 0.18 : 0.07;
      this.mesh.rotation.y += delta * rotY;
      this.mesh.rotation.x += delta * rotX;
    }

    this.audioLevel *= 0.88;
    this.renderer?.render(this.scene, this.camera);
  }

  setState(stateName) {
    this.state = stateName;
    const MAP = {
      disconnected: 0.0,
      idle: 1.0,
      listening: 2.0,
      processing: 3.0,
      speaking: 4.0,
      interrupted: 5.0,
    };
    if (this.uniforms) {
      this.uniforms.uState.value = MAP[stateName] ?? 1.0;
    }
  }

  setAudioLevel(level) {
    this.audioLevel = this.audioLevel * 0.3 + Math.min(Math.max(level, 0), 1) * 0.7;
  }

  setIntensity() {}

  _init2D() {
    this.container.innerHTML = "";
    const canvas = document.createElement("canvas");
    canvas.width = this.container.clientWidth || 250;
    canvas.height = this.container.clientHeight || 250;
    this.container.appendChild(canvas);
    const ctx = canvas.getContext("2d");

    let t = 0;
    const render = () => {
      t += 0.018;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const cx = canvas.width / 2;
      const cy = canvas.height / 2;
      const r = 64 + (this.state === "speaking" ? this.audioLevel * 28 : Math.sin(t) * 6);

      const grad = ctx.createRadialGradient(cx - 18, cy - 18, 10, cx, cy, r + 24);
      grad.addColorStop(0, "rgba(66, 133, 244, 0.9)");
      grad.addColorStop(0.45, "rgba(124, 58, 237, 0.85)");
      grad.addColorStop(0.8, "rgba(234, 67, 53, 0.7)");
      grad.addColorStop(1, "transparent");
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
    if (this._ro) this._ro.disconnect();
    this.renderer?.dispose();
    this.renderer?.domElement?.remove();
    this.geometry?.dispose();
    this.material?.dispose();
  }
}
