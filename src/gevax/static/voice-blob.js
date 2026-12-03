/**
 * GEVAX Signature 3D Fluid Voice Blob
 * Real-time 60fps WebAudio AnalyserNode music visualizer (Bass / Mid / Treble)
 * with smooth phase-accumulated magnetic jelly waves and dark glossy Gemini colors.
 */

import * as THREE from "/assets/vendor/three.module.js";

const VERTEX_SHADER = /* glsl */ `
  uniform float uPhase;   // smoothly accumulated wave phase (prevents jitter/vibration)
  uniform float uState;   // 0:disconnected 1:idle 2:listening 3:processing 4:speaking 5:interrupted
  uniform float uBass;    // 0..1 smoothed low-frequency energy
  uniform float uMid;     // 0..1 smoothed vocal-mid energy
  uniform float uTreble;  // 0..1 smoothed high-frequency energy
  uniform float uRipple;  // 0..1 water-drop concentric wave intensity
  uniform vec3 uRippleOrigin; // surface drop origin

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

  float getDisplacement(vec3 p) {
    float t = uPhase;

    // Smooth domain-warped magnetic jelly folds driven by music bands
    float warp1 = snoise(p * 0.62 + vec3(t * 0.28, -t * 0.20, t * 0.24));
    float warp2 = snoise(p * 0.78 - vec3(t * 0.18, t * 0.26, -t * 0.15));

    // Low-frequency sculptural ridges + pitch-reactive harmonic ripples
    float fold1 = sin(p.x * 2.0 + p.y * 2.3 + warp1 * 2.4 + t * 0.65);
    float fold2 = cos(p.z * 1.9 - p.y * 1.7 + warp2 * 2.0 - t * 0.50);
    float trebleRipple = snoise(p * 1.45 + vec3(0.0, t * 0.6, 0.0)) * (0.12 + uTreble * 0.35);

    // Water-drop concentric rings (stone dropped on water) during processing/state transitions
    float dropDist = distance(normalize(p), normalize(uRippleOrigin));
    float ringSpeed = t * 5.4;
    float waterWave = sin(dropDist * 16.0 - ringSpeed) * exp(-dropDist * 1.35);
    float processingRipple = (uState > 2.5 && uState < 3.5) ? 0.42 : 0.0;
    float rippleAmp = max(uRipple, processingRipple);

    float raw = fold1 * (0.55 + uBass * 0.25) + fold2 * (0.45 + uMid * 0.25) + trebleRipple;

    float baseAmp =
      uState < 0.5 ? 0.08 :
      uState < 1.5 ? 0.20 :
      uState < 2.5 ? 0.24 :
      uState < 3.5 ? 0.26 :
      uState < 4.5 ? (0.24 + uBass * 0.16 + uMid * 0.14) :
                     0.26;

    return raw * baseAmp + waterWave * rippleAmp * 0.22;
  }

  void main() {
    float disp = getDisplacement(position);
    vDisp = disp;
    vLocalPos = position;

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

  uniform float uPhase;
  uniform float uState;
  uniform float uBass;
  uniform float uMid;
  uniform float uTreble;

  varying vec3 vNormal;
  varying vec3 vViewDir;
  varying float vDisp;
  varying vec3 vLocalPos;

  void main() {
    vec3 N = normalize(vNormal);
    vec3 V = normalize(vViewDir);

    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.5);

    // Deep valley shadows -> vivid jewel ridges
    float ridge = smoothstep(-0.26, 0.26, vDisp);

    // Deep, dark obsidian base + saturated Gemini jewel palette
    vec3 cPitchBlack   = vec3(0.002, 0.002, 0.006);
    vec3 cGeminiBlue   = vec3(0.060, 0.260, 0.920);
    vec3 cGeminiViolet = vec3(0.320, 0.060, 0.780);
    vec3 cGeminiRed    = vec3(0.780, 0.090, 0.220);
    vec3 cGeminiGold   = vec3(0.850, 0.480, 0.040);
    vec3 cGeminiTeal   = vec3(0.020, 0.560, 0.480);

    // Phase shifts smoothly with voice pitch & movement
    float t = uPhase * 0.48;
    float phase = atan(N.y, N.x) + vLocalPos.z * 1.15 + t;

    float wBlue = pow(0.5 + 0.5 * cos(phase), 1.8);
    float wRed  = pow(0.5 + 0.5 * cos(phase - 1.5708), 1.8);
    float wGold = pow(0.5 + 0.5 * cos(phase - 3.1416), 1.8);
    float wTeal = pow(0.5 + 0.5 * cos(phase - 4.7124), 1.8);

    vec3 geminiColor =
      cGeminiBlue * wBlue +
      cGeminiRed  * wRed  +
      cGeminiGold * wGold +
      cGeminiTeal * wTeal;

    float wSum = max(wBlue + wRed + wGold + wTeal, 0.001);
    geminiColor = mix(geminiColor / wSum, cGeminiViolet, 0.32 + 0.16 * sin(t + N.y * 2.0));

    // Pitch-black obsidian valleys -> deep glowing Gemini jelly on ridges
    vec3 base = mix(cPitchBlack, geminiColor * 0.62, 0.06 + 0.78 * ridge);

    // Subtle music-visualizer energy glow (no harsh flashing)
    float voiceEnergy = clamp(uBass * 0.45 + uMid * 0.45 + uTreble * 0.30, 0.0, 1.0);
    float glow = 0.80 + voiceEnergy * 0.50;

    // Dark moody lighting + crisp liquid-glass glossy shine
    vec3 L1 = normalize(vec3(-0.55, 0.78, 0.75));
    vec3 H1 = normalize(L1 + V);
    float diff1 = max(dot(N, L1), 0.0);
    float spec1 = pow(max(dot(N, H1), 0.0), 140.0);   // razor-sharp wet clearcoat
    float rimSpec = pow(max(dot(N, H1), 0.0), 36.0);

    vec3 L2 = normalize(vec3(0.68, -0.45, 0.50));
    vec3 H2 = normalize(L2 + V);
    float spec2 = pow(max(dot(N, H2), 0.0), 84.0);

    vec3 L3 = normalize(vec3(0.0, 0.92, 0.38));
    vec3 H3 = normalize(L3 + V);
    float spec3 = pow(max(dot(N, H3), 0.0), 96.0);

    vec3 color = base * (0.16 + 0.68 * diff1) * glow;

    // Tinted jewel specular + pinpoint glossy gleam
    color += geminiColor * rimSpec * 0.36;
    color += mix(geminiColor, vec3(1.0), 0.80) * spec1 * 1.45;
    color += mix(cGeminiTeal, cGeminiViolet, 0.5) * spec2 * 0.68;
    color += vec3(0.75, 0.88, 1.0) * spec3 * 0.55;

    // Iridescent Fresnel rim glow
    color += geminiColor * fresnel * (0.88 + voiceEnergy * 0.60);

    if (uState < 0.5) {
      color = mix(cPitchBlack, vec3(0.12, 0.08, 0.28), fresnel * 0.65) + vec3(0.3) * spec1 * 0.4;
    }

    // Contrast-preserving roll-off so dark colors stay deep & saturated
    color = color / (color + vec3(0.38));
    color = pow(max(color, 0.0), vec3(1.08));

    gl_FragColor = vec4(color, 0.98);
  }
`;

export class VoiceBlob {
  constructor(containerElement) {
    this.container = containerElement;
    this.state = "idle";
    this.analyser = null;
    this.freqData = null;
    this.bass = 0.0;
    this.mid = 0.0;
    this.treble = 0.0;
    this.wavePhase = 0.0;
    this.rippleEnergy = 0.0;
    this.animationId = null;

    this._init();
  }

  setAnalyser(analyserNode) {
    this.analyser = analyserNode;
    if (analyserNode && !this.freqData) {
      this.freqData = new Uint8Array(analyserNode.frequencyBinCount);
    }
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
        uPhase: { value: 0.0 },
        uState: { value: 1.0 },
        uBass: { value: 0.0 },
        uMid: { value: 0.0 },
        uTreble: { value: 0.0 },
        uRipple: { value: 0.0 },
        uRippleOrigin: { value: new THREE.Vector3(0.0, 0.65, 0.76) },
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

  _sampleAudioBands() {
    let targetBass = 0.0;
    let targetMid = 0.0;
    let targetTreble = 0.0;

    if (this.analyser && this.freqData && this.state === "speaking") {
      this.analyser.getByteFrequencyData(this.freqData);
      const len = this.freqData.length; // 128 bins at fftSize=256 (0..12kHz)
      // Bass: bins 1..6 (~90-550Hz), Mid: bins 7..28 (~650-2.6kHz), Treble: bins 29..70 (~2.7-6.5kHz)
      let bSum = 0, mSum = 0, tSum = 0;
      for (let i = 1; i <= 6 && i < len; i++) bSum += this.freqData[i];
      for (let i = 7; i <= 28 && i < len; i++) mSum += this.freqData[i];
      for (let i = 29; i <= 70 && i < len; i++) tSum += this.freqData[i];

      targetBass = Math.min((bSum / (6 * 255)) * 1.6, 1.0);
      targetMid = Math.min((mSum / (22 * 255)) * 1.9, 1.0);
      targetTreble = Math.min((tSum / (42 * 255)) * 2.4, 1.0);
    }

    // Smooth exponential interpolation (silky 60fps, zero jitter)
    const smooth = 0.14;
    this.bass += (targetBass - this.bass) * smooth;
    this.mid += (targetMid - this.mid) * smooth;
    this.treble += (targetTreble - this.treble) * smooth;
  }

  _animate() {
    this.animationId = requestAnimationFrame(() => this._animate());

    const delta = Math.min(this.clock.getDelta(), 0.05);
    this._sampleAudioBands();

    // Accumulate phase smoothly — speed responds to state and vocal energy without reversing/jittering
    const baseSpeed =
      this.state === "disconnected" ? 0.14 :
      this.state === "idle" ? 0.36 :
      this.state === "listening" ? 0.56 :
      this.state === "processing" ? 0.90 :
      this.state === "speaking" ? (0.62 + this.mid * 0.75 + this.treble * 0.45) :
      0.75;

    this.wavePhase += delta * baseSpeed;
    this.rippleEnergy = Math.max(0.0, this.rippleEnergy - delta * 0.45);

    if (this.uniforms) {
      this.uniforms.uPhase.value = this.wavePhase;
      this.uniforms.uBass.value = this.bass;
      this.uniforms.uMid.value = this.mid;
      this.uniforms.uTreble.value = this.treble;
      this.uniforms.uRipple.value = this.rippleEnergy;
    }

    if (this.mesh) {
      const rotY = this.state === "speaking" ? (0.22 + this.bass * 0.25) : 0.16;
      const rotX = this.state === "speaking" ? (0.09 + this.treble * 0.12) : 0.06;
      this.mesh.rotation.y += delta * rotY;
      this.mesh.rotation.x += delta * rotX;
    }

    this.renderer?.render(this.scene, this.camera);
  }

  triggerRipple() {
    this.rippleEnergy = 1.0;
    if (this.uniforms?.uRippleOrigin) {
      const theta = Math.random() * Math.PI * 2;
      this.uniforms.uRippleOrigin.value.set(Math.cos(theta) * 0.6, 0.55, Math.sin(theta) * 0.6);
    }
  }

  setState(stateName) {
    const prev = this.state;
    this.state = stateName;
    if (prev !== stateName && (stateName === "processing" || stateName === "listening")) {
      this.triggerRipple();
    }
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

  setAudioLevel() {}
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
      const r = 64 + (this.state === "speaking" ? this.mid * 24 : Math.sin(t) * 6);

      const grad = ctx.createRadialGradient(cx - 18, cy - 18, 10, cx, cy, r + 24);
      grad.addColorStop(0, "rgba(36, 112, 255, 0.9)");
      grad.addColorStop(0.5, "rgba(122, 36, 245, 0.85)");
      grad.addColorStop(0.85, "rgba(242, 51, 77, 0.7)");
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
