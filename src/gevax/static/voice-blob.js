/**
 * GEVAX Signature 3D Fluid Voice Blob
 * Smooth low-frequency Simplex displacement + procedural studio MatCap shading.
 * Inspired by 14islands Blobmixer (Fomosphere / Genesys / T-1000) with dark Gemini aesthetics.
 */

import * as THREE from "/assets/vendor/three.module.js";

const VERTEX_SHADER = /* glsl */ `
  uniform float uTime;
  uniform float uState;   // 0:disconnected 1:idle 2:listening 3:processing 4:speaking 5:interrupted
  uniform float uAudio;   // 0..1 audio level

  varying vec3 vNormal;
  varying vec3 vViewDir;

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

  // Smooth, low-frequency organic displacement (no jagged/rocky high-freq bumps)
  float getDisplacement(vec3 p) {
    float speed =
      uState < 0.5 ? 0.10 :   // disconnected
      uState < 1.5 ? 0.24 :   // idle
      uState < 2.5 ? 0.42 :   // listening
      uState < 3.5 ? 0.72 :   // processing
      uState < 4.5 ? 0.52 :   // speaking
                     0.60;    // interrupted

    float t = uTime * speed;

    // Two gentle low-frequency waves for silky sculptural lobes
    float wave1 = snoise(p * 0.62 + vec3(t * 0.35, t * 0.22, -t * 0.28));
    float wave2 = snoise(p * 0.95 - vec3(t * 0.20, -t * 0.30, t * 0.18)) * 0.28;
    float combined = clamp(wave1 + wave2, -1.1, 1.1);

    float amp =
      uState < 0.5 ? 0.04 :
      uState < 1.5 ? 0.15 :
      uState < 2.5 ? 0.20 :
      uState < 3.5 ? 0.25 :
      uState < 4.5 ? (0.17 + min(uAudio, 1.0) * 0.28) :
                     0.24;

    return combined * amp;
  }

  void main() {
    float disp = getDisplacement(position);

    // Central finite-difference normal recalculation for silky smooth shading
    float eps = 0.015;
    float dX = (getDisplacement(position + vec3(eps, 0.0, 0.0)) - getDisplacement(position - vec3(eps, 0.0, 0.0))) / (2.0 * eps);
    float dY = (getDisplacement(position + vec3(0.0, eps, 0.0)) - getDisplacement(position - vec3(0.0, eps, 0.0))) / (2.0 * eps);
    float dZ = (getDisplacement(position + vec3(0.0, 0.0, eps)) - getDisplacement(position - vec3(0.0, 0.0, eps))) / (2.0 * eps);

    vec3 grad = vec3(dX, dY, dZ);
    // Project gradient onto tangent plane so normal stays accurate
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

  void main() {
    vec3 N = normalize(vNormal);
    vec3 V = normalize(vViewDir);

    // Fresnel for dark glassy depth & rim iridescence
    float NdotV = max(dot(N, V), 0.0);
    float fresnel = pow(1.0 - NdotV, 2.6);

    // Procedural Studio MatCap coordinates from view-space normal
    vec2 mUV = N.xy;
    float drift = uTime * 0.22;

    // Dark Gemini Iridescent Chrome palette:
    // Deep obsidian base + Gemini Blue, Royal Violet, Ruby/Coral, Amber Gold & Emerald Teal sheen
    vec3 cObsidian    = vec3(0.025, 0.024, 0.050);
    vec3 cMidnight    = vec3(0.055, 0.065, 0.175);
    vec3 cGeminiBlue  = vec3(0.220, 0.480, 0.960);
    vec3 cRoyalViolet = vec3(0.450, 0.200, 0.850);
    vec3 cGeminiRed   = vec3(0.880, 0.240, 0.280);
    vec3 cGeminiGold  = vec3(0.950, 0.680, 0.180);
    vec3 cGeminiTeal  = vec3(0.120, 0.780, 0.620);

    // Smooth MatCap directional gradient (silky pearl/chrome transitions)
    float angle = atan(mUV.y, mUV.x) + sin(drift) * 0.35;
    float radial = length(mUV);

    // Quadrant-like smooth Gemini color sweep across the curved surface
    float wBlue   = smoothstep(-0.2, 0.85,  mUV.x * 0.8 + mUV.y * 0.3);
    float wRed    = smoothstep(-0.1, 0.85,  mUV.y * 0.85 - mUV.x * 0.35);
    float wGold   = smoothstep(-0.1, 0.85, -mUV.x * 0.85 + mUV.y * 0.15);
    float wGreen  = smoothstep(-0.1, 0.85, -mUV.y * 0.85 - mUV.x * 0.25);

    vec3 geminiSheen =
      cGeminiBlue  * wBlue  * 0.55 +
      cGeminiRed   * wRed   * 0.38 +
      cGeminiGold  * wGold  * 0.28 +
      cGeminiTeal  * wGreen * 0.36 +
      cRoyalViolet * (1.0 - radial * 0.5) * 0.32;

    // Dark obsidian core with smooth Gemini chrome sheen
    vec3 base = mix(cObsidian, cMidnight, smoothstep(-0.6, 0.8, mUV.y));
    base = mix(base, geminiSheen, 0.42 + 0.28 * radial);

    // Studio key softbox reflection (upper-left) for liquid pearl/chrome shine
    vec3 L1 = normalize(vec3(-0.45, 0.65, 0.78));
    vec3 H1 = normalize(L1 + V);
    float softLobe1 = pow(max(dot(N, L1), 0.0), 3.0);
    float spec1     = pow(max(dot(N, H1), 0.0), 38.0);
    float sharpSpec = pow(max(dot(N, H1), 0.0), 130.0);

    // Secondary rim/fill studio light (lower-right)
    vec3 L2 = normalize(vec3(0.65, -0.45, 0.50));
    vec3 H2 = normalize(L2 + V);
    float softLobe2 = pow(max(dot(N, L2), 0.0), 2.5);
    float spec2     = pow(max(dot(N, H2), 0.0), 26.0);

    vec3 color = base;
    color += mix(cGeminiBlue, cGeminiTeal, 0.45) * softLobe1 * 0.32;
    color += mix(cGeminiRed, cRoyalViolet, 0.5) * softLobe2 * 0.28;

    // Glossy iridescent liquid-chrome specular highlights
    color += vec3(0.85, 0.90, 1.00) * spec1 * 0.50;
    color += vec3(1.00, 0.98, 0.95) * sharpSpec * 0.62;
    color += mix(cGeminiTeal, cGeminiGold, 0.35) * spec2 * 0.24;

    // Iridescent Fresnel rim cycling subtly through Gemini hues
    vec3 rimTint = mix(
      mix(cGeminiBlue, cRoyalViolet, 0.5 + 0.5 * sin(angle + drift)),
      mix(cGeminiTeal, cGeminiRed, 0.5 + 0.5 * cos(angle - drift)),
      0.5 + 0.5 * sin(mUV.x * 2.0 + drift)
    );
    color += rimTint * fresnel * 0.72;

    // State-specific subtle feedback
    if (uState < 0.5) {
      // Disconnected: muted dark obsidian
      color = mix(vec3(0.03, 0.03, 0.05), vec3(0.14, 0.14, 0.22), fresnel * 0.5) + vec3(0.22) * spec1 * 0.3;
    } else if (uState > 1.5 && uState < 2.5) {
      // Listening: cool Gemini blue/teal rim lift
      color += mix(cGeminiBlue, cGeminiTeal, 0.5) * fresnel * 0.30;
    } else if (uState > 2.5 && uState < 3.5) {
      // Processing: royal violet/blue shimmer
      color += mix(cRoyalViolet, cGeminiBlue, 0.5) * fresnel * 0.38;
    } else if (uState > 3.5 && uState < 4.5) {
      // Speaking: audio-reactive Gemini iridescent pulse
      color += mix(cGeminiTeal, cGeminiRed, 0.4) * (0.2 + fresnel * 0.65) * min(uAudio, 1.0) * 0.75;
    }

    // Soft filmic tone-map
    color = color / (color + vec3(0.85));
    color = pow(max(color, 0.0), vec3(1.0 / 2.2));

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
      this.width = this.container.clientWidth || 260;
      this.height = this.container.clientHeight || 260;

      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(40, this.width / this.height, 0.1, 100);
      this.camera.position.z = 5.0;

      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
      this.renderer.setSize(this.width, this.height);
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2.0));
      this.renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
      this.container.replaceChildren(this.renderer.domElement);

      this.geometry = new THREE.SphereGeometry(1.38, 128, 128);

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
      this.width = this.container.clientWidth || 260;
      this.height = this.container.clientHeight || 260;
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
      const rotY = stateVal > 2.5 ? 0.35 : 0.14;
      const rotX = stateVal > 3.5 ? 0.14 : 0.05;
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
    canvas.width = this.container.clientWidth || 260;
    canvas.height = this.container.clientHeight || 260;
    this.container.appendChild(canvas);
    const ctx = canvas.getContext("2d");

    let t = 0;
    const render = () => {
      t += 0.018;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      const cx = canvas.width / 2;
      const cy = canvas.height / 2;
      const r = 68 + (this.state === "speaking" ? this.audioLevel * 28 : Math.sin(t) * 6);

      const grad = ctx.createRadialGradient(cx - 18, cy - 18, 10, cx, cy, r + 24);
      grad.addColorStop(0, "rgba(124, 58, 237, 0.85)");
      grad.addColorStop(0.55, "rgba(30, 58, 138, 0.7)");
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
