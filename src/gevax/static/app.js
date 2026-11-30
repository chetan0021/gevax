import { VoiceBlob } from "./voice-blob.js";
import { WorkspacePlanner } from "./workspace-planner.js";
import { WorkflowCanvas } from "./workflow-canvas.js";
import { getLogo } from "./logos.js";
import { initWorkflowEditor } from "./workflow-editor.js";

// DOM References
const startButton = document.querySelector("#start");
const stopButton = document.querySelector("#stop");
const statusLabel = document.querySelector("#status");
const statusDot = document.querySelector("#status-dot");
const latencyLabel = document.querySelector("#latency");
const workflowInput = document.querySelector("#workflow-request");
const workflowStatus = document.querySelector("#workflow-status");
const workflowQuestion = document.querySelector("#workflow-question");
const workflowResult = document.querySelector("#workflow-result");
const workflowGenerateButton = document.querySelector("#workflow-generate");
const workflowVoiceButton = document.querySelector("#workflow-from-voice");
const workflowRefineButton = document.querySelector("#workflow-refine");
const sessionLabel = document.querySelector("#session-label");
const messageList = document.querySelector("#messages");
const errorLabel = document.querySelector("#error");
const taskList = document.querySelector("#tasks-list");
const taskStatus = document.querySelector("#tasks-status");
const integrationStatus = document.querySelector("#integration-status");
const integrationSearch = document.querySelector("#integration-search");
const integrationCategory = document.querySelector("#integration-category");
const webInfoStatus = document.querySelector("#web-info-status");
const webInfoSources = document.querySelector("#web-info-sources");
const voiceKnowledgeStatus = document.querySelector("#voice-knowledge-status");
const voiceKnowledgeSources = document.querySelector("#voice-knowledge-sources");
const knowledgeStatus = document.querySelector("#knowledge-status");
const knowledgeDocuments = document.querySelector("#knowledge-documents");
const knowledgeSearchStatus = document.querySelector("#knowledge-search-status");
const knowledgeSearchResults = document.querySelector("#knowledge-search-results");
const workflowKnowledgeStatus = document.querySelector("#workflow-knowledge-status");
const workflowKnowledgeSources = document.querySelector("#workflow-knowledge-sources");
const brandLogoContainer = document.querySelector("#brand-logo-container");
const voiceBlobMount = document.querySelector("#voice-blob-container");
const dagCanvasMount = document.querySelector("#dag-canvas-mount");
const wsPlannerMount = document.querySelector("#ws-planner-mount");

let lookupEpoch = 0;
let sessionId = null;
let socket = null;
let recorder = null;
let playbackContext = null;
let analyserNode = null;
const playbackSources = new Set();
let nextPlaybackTime = 0;
let shouldReconnect = false;
let reconnectCount = 0;
let reconnectTimer = null;
let firstAudioAt = 0;
let partialMessage = null;
let workflowVoiceTranscriptAvailable = false;
let voiceBlob = null;
let workflowCanvas = null;

// Initialize Brand Logo
if (brandLogoContainer) {
  brandLogoContainer.innerHTML = getLogo("gevax", 28);
}

// Initialize 3D Fluid Voice Blob
if (voiceBlobMount) {
  voiceBlob = new VoiceBlob(voiceBlobMount);
}

// Initialize Visual Workflow DAG Canvas
if (dagCanvasMount) {
  workflowCanvas = new WorkflowCanvas(dagCanvasMount, {
    onNodeClick: (node, result) => {
      console.log("Clicked node:", node, result);
    },
  });
}

// Initialize Workspace Planner
if (wsPlannerMount) {
  new WorkspacePlanner({
    container: wsPlannerMount,
    onWorkspaceCreated: async (ws) => {
      await loadWorkspaces();
      await refreshWorkspaceTasks();
      await loadKnowledgeDocuments();
      await loadIntegrationStatus();
      document.querySelector('.nav-link[data-view="dashboard"]')?.click();
    },
  });
}

function safeHttpUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && url.hostname && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

function element(tagName, className, textContent) {
  const el = document.createElement(tagName);
  if (className) el.className = className;
  if (textContent !== undefined) el.textContent = textContent;
  return el;
}

function showWebSources(message) {
  webInfoSources.replaceChildren();
  const sources = Array.isArray(message.sources) ? message.sources : [];
  const provider = message.provider === "google_search_grounding"
    ? "Google Search grounding"
    : "Live web search";
  webInfoStatus.textContent = sources.length
    ? `${provider} · Search: “${String(message.query || "").slice(0, 180)}”. Verify details below.`
    : `${provider} returned no linkable sources for this question.`;
  for (const source of sources) {
    const href = safeHttpUrl(source.url);
    if (!href) continue;
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = String(source.title || href).slice(0, 240);
    item.append(link);
    if (source.snippet) item.append(document.createTextNode(` — ${String(source.snippet).slice(0, 360)}`));
    webInfoSources.append(item);
  }
}

function renderKnowledgeSources(container, sources) {
  container.replaceChildren();
  for (const source of (Array.isArray(sources) ? sources : []).slice(0, 10)) {
    const item = element("li", "knowledge-source");
    const heading = element("strong", "", String(source.reference || source.title || "Document source").slice(0, 300));
    item.append(heading);
    if (source.title && source.reference !== source.title) {
      item.append(document.createTextNode(` · ${String(source.title).slice(0, 240)}`));
    }
    const href = safeHttpUrl(source.source_uri);
    if (href) {
      const link = element("a", "", " Open source");
      link.href = href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(link);
    }
    if (source.excerpt || source.content) {
      item.append(element("p", "", String(source.excerpt || source.content).slice(0, 1800)));
    }
    container.append(item);
  }
}

async function requestIntegration(url, options = {}) {
  const response = await fetch(url, options);
  let payload = {};
  try { payload = await response.json(); } catch { /* Ignore non-JSON bodies */ }
  if (!response.ok) {
    const message = payload.detail || payload.message || `Request failed with status ${response.status}`;
    throw new Error(message);
  }
  return payload;
}

function providerEndpoint(template, provider, connection) {
  if (!template) return null;
  return template
    .replaceAll("{provider_key}", encodeURIComponent(provider.provider_key))
    .replaceAll("{connection_id}", encodeURIComponent(connection?.integration_id || ""));
}

async function renderMarketplaceCard(provider, connection) {
  const card = element("div", "integration-card");
  card.dataset.providerKey = provider.provider_key;
  card.dataset.category = provider.category;

  const status = connection?.status || (provider.implemented ? "not_configured" : "planned");

  const heading = element("div", "card-top");
  const identity = element("div", "card-identity");
  
  const logoWrapper = element("div", "card-logo-wrap");
  logoWrapper.innerHTML = getLogo(provider.provider_key, 28);
  identity.append(logoWrapper);

  const titleMeta = element("div");
  titleMeta.append(element("h4", "", provider.display_name));
  titleMeta.append(element("p", "", provider.category));
  identity.append(titleMeta);

  heading.append(identity);
  heading.append(element("span", `badge ${status}`, status.replaceAll("_", " ")));
  card.append(heading);

  card.append(element("p", "card-desc", provider.description));

  if (provider.capabilities.length) {
    const capabilityList = element("div", "capabilities-list");
    for (const capability of provider.capabilities) {
      const chip = element("span", "capability-chip", capability.display_name);
      chip.title = `${capability.key} (${capability.risk})`;
      capabilityList.append(chip);
    }
    card.append(capabilityList);
  }

  if (provider.configure_endpoint && provider.implemented) {
    const controls = element("div", "card-actions");
    const connect = element(
      "button", 
      "btn secondary", 
      provider.provider_key === "slack" 
        ? "Save Slack configuration" 
        : (connection?.integration_id ? "Reconnect from .env" : "Connect from local .env")
    );
    connect.type = "button";
    connect.addEventListener("click", async () => {
      try {
        const endpoint = provider.provider_key === "slack"
          ? provider.configure_endpoint
          : providerEndpoint(provider.configure_endpoint, provider, connection);
        const request = provider.provider_key === "slack"
          ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ schema_version: "v1", channel_label: "Slack configured in local environment" }) }
          : { method: "POST" };
        await requestIntegration(endpoint, request);
        integrationStatus.textContent = `${provider.display_name} configuration saved.`;
        await loadIntegrationStatus();
      } catch (error) { integrationStatus.textContent = error.message; }
    });
    controls.append(connect);

    const test = element("button", "btn secondary", provider.provider_key === "slack" ? "Send test message" : "Test connection");
    test.type = "button";
    test.disabled = !connection?.integration_id || status === "disconnected";
    test.addEventListener("click", async () => {
      if (provider.provider_key === "slack" && !window.confirm("This sends a real test message to the configured Slack channel. Continue?")) return;
      try {
        const endpoint = provider.provider_key === "slack"
          ? provider.test_endpoint
          : providerEndpoint(provider.test_endpoint, provider, connection);
        const result = await requestIntegration(endpoint, { method: "POST" });
        integrationStatus.textContent = `${provider.display_name} test passed (HTTP ${result.http_status}, ${result.duration_ms} ms).`;
        await loadIntegrationStatus();
      } catch (error) { integrationStatus.textContent = error.message; await loadIntegrationStatus(); }
    });
    controls.append(test);

    const disconnect = element("button", "btn secondary", "Disconnect");
    disconnect.type = "button";
    disconnect.disabled = !connection?.integration_id || status === "disconnected";
    disconnect.addEventListener("click", async () => {
      if (!window.confirm(`Disconnect ${provider.display_name} in GEVAX?`)) return;
      try {
        const endpoint = provider.provider_key === "slack"
          ? provider.disconnect_endpoint
          : providerEndpoint(provider.disconnect_endpoint, provider, connection);
        await requestIntegration(endpoint, { method: "DELETE" });
        integrationStatus.textContent = `${provider.display_name} disconnected.`;
        await loadIntegrationStatus();
      } catch (error) { integrationStatus.textContent = error.message; }
    });
    controls.append(disconnect);
    card.append(controls);
  }

  return card;
}

async function loadIntegrationStatus() {
  if (!integrationStatus) return;
  integrationStatus.textContent = "Loading integration catalog…";
  try {
    const [catalog, connections] = await Promise.all([
      requestIntegration("/v1/integrations/catalog"),
      requestIntegration("/v1/integrations/connections"),
    ]);
    const connectionMap = new Map(connections.map((c) => [c.provider_key, c]));
    const list = document.querySelector("#integrations-list");
    list.replaceChildren();

    const categories = new Set(["all"]);
    for (const provider of catalog) {
      if (provider.category) categories.add(provider.category);
      const connection = connectionMap.get(provider.provider_key);
      const card = await renderMarketplaceCard(provider, connection);
      list.append(card);
    }

    // Populate Workspace Apps in Sidebar
    const sidebarAppsList = document.querySelector("#sidebar-apps-list");
    const sidebarAppsCount = document.querySelector("#sidebar-apps-count");
    if (sidebarAppsList) {
      sidebarAppsList.replaceChildren();
      let configuredCount = 0;
      for (const provider of catalog) {
        const connection = connectionMap.get(provider.provider_key);
        const isConfigured = connection?.status === "configured" || connection?.status === "connected";
        if (isConfigured) configuredCount++;

        const pill = element("div", `app-icon-pill ${isConfigured ? "configured" : ""}`);
        pill.title = `${provider.display_name} (${isConfigured ? "Configured" : "Available"})`;
        pill.innerHTML = getLogo(provider.provider_key, 18);
        pill.addEventListener("click", () => {
          document.querySelector('.nav-link[data-view="integrations"]')?.click();
        });
        sidebarAppsList.append(pill);
      }
      if (sidebarAppsCount) {
        sidebarAppsCount.textContent = `${configuredCount} active`;
      }
    }

    if (integrationCategory) {
      integrationCategory.replaceChildren();
      for (const cat of categories) {
        const opt = document.createElement("option");
        opt.value = cat;
        opt.textContent = cat === "all" ? "All Categories" : cat;
        integrationCategory.append(opt);
      }
    }
    integrationStatus.textContent = `${catalog.length} integrations available in catalog.`;
  } catch (error) {
    integrationStatus.textContent = error.message;
  }
}

async function loadKnowledgeDocuments() {
  if (!knowledgeDocuments) return;
  try {
    const documents = await requestIntegration("/v1/knowledge/documents");
    knowledgeDocuments.replaceChildren();
    if (!documents.length) {
      knowledgeStatus.textContent = "No workspace documents have been uploaded.";
      return;
    }
    knowledgeStatus.textContent = `${documents.length} document${documents.length === 1 ? "" : "s"} in this workspace.`;
    for (const doc of documents) {
      const item = element("li", "card");
      const heading = element("div", "conversation-heading");
      heading.append(element("strong", "", doc.title));
      heading.append(element("span", `badge ${doc.status === "ready" ? "configured" : "pending"}`, String(doc.status).toUpperCase()));
      item.append(heading);
      const meta = [doc.source_filename, doc.page_count ? `${doc.page_count} pages` : null, doc.media_type]
        .filter(Boolean).join(" · ");
      if (meta) item.append(element("p", "hint", meta));
      knowledgeDocuments.append(item);
    }
  } catch (error) {
    knowledgeStatus.textContent = error.message;
  }
}

async function refreshWorkspaceTasks() {
  if (!taskList) return;
  taskStatus.textContent = "Loading tasks…";
  try {
    const response = await fetch("/v1/tasks");
    if (!response.ok) throw new Error(`Could not load tasks (HTTP ${response.status}).`);
    const tasks = await response.json();
    taskList.replaceChildren();
    if (!tasks.length) {
      taskStatus.textContent = "No workspace tasks recorded.";
      return;
    }
    taskStatus.textContent = `${tasks.length} active workspace task${tasks.length === 1 ? "" : "s"}`;
    for (const task of tasks) {
      const item = element("li", "card");
      item.append(element("strong", "", task.title));
      if (task.description) item.append(element("p", "hint", task.description));
      taskList.append(item);
    }
  } catch (error) {
    taskStatus.textContent = error.message;
  }
}

async function loadWorkspaces() {
  const selector = document.querySelector("#ws-selector");
  if (!selector) return;
  try {
    const res = await fetch("/v1/workspaces");
    if (!res.ok) return;
    const list = await res.json();
    selector.innerHTML = "";
    list.forEach(ws => {
      const opt = document.createElement("option");
      opt.value = ws.id;
      opt.textContent = ws.name;
      if (ws.is_current) opt.selected = true;
      selector.appendChild(opt);
    });
  } catch (err) {
    console.error("Failed to load workspaces:", err);
  }
}

function appendMessage(role, text) {
  if (!text?.trim() || !messageList) return;
  const item = document.createElement("li");
  item.className = `message-item ${role === "user" ? "user" : "assistant"}`;
  
  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = text;
  
  item.append(bubble);
  messageList.append(item);
  messageList.scrollTop = messageList.scrollHeight;
}

function setPartial(role, text, final) {
  if (partialMessage) {
    partialMessage.remove();
    partialMessage = null;
  }
  if (final) {
    appendMessage(role, text);
    return;
  }
  if (!text || !messageList) return;
  const item = document.createElement("li");
  item.className = `message-item ${role === "user" ? "user" : "assistant"} partial`;
  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = text;
  item.append(bubble);
  messageList.append(item);
  partialMessage = item;
}

function clearPlayback() {
  for (const source of playbackSources) {
    try { source.stop(); } catch { /* ignore */ }
  }
  playbackSources.clear();
  nextPlaybackTime = 0;
  if (voiceBlob) voiceBlob.setState("idle");
}

async function playPCM(buffer) {
  if (!playbackContext) playbackContext = new AudioContext({ sampleRate: 24000 });
  if (playbackContext.state === "suspended") await playbackContext.resume();
  
  if (!analyserNode) {
    analyserNode = playbackContext.createAnalyser();
    analyserNode.fftSize = 256;
  }

  const samples = new Int16Array(buffer);
  const audio = playbackContext.createBuffer(1, samples.length, 24000);
  const channel = audio.getChannelData(0);
  for (let index = 0; index < samples.length; index++) channel[index] = samples[index] / 32768;
  
  const source = playbackContext.createBufferSource();
  source.buffer = audio;
  source.connect(analyserNode);
  analyserNode.connect(playbackContext.destination);

  const startAt = Math.max(playbackContext.currentTime + 0.025, nextPlaybackTime);
  source.start(startAt);
  nextPlaybackTime = startAt + audio.duration;
  playbackSources.add(source);
  
  source.onended = () => {
    playbackSources.delete(source);
    if (playbackSources.size === 0 && voiceBlob) {
      voiceBlob.setState("listening");
    }
  };

  // Audio-reactive fluid deformation
  if (voiceBlob) {
    voiceBlob.setState("speaking");
    let sum = 0;
    const len = Math.min(samples.length, 512);
    for (let i = 0; i < len; i++) sum += Math.abs(channel[i]);
    voiceBlob.setAudioLevel((sum / len) * 4.5);
  }

  if (!firstAudioAt) {
    firstAudioAt = performance.now();
    if (window.turnStartedAt && latencyLabel) {
      latencyLabel.textContent = `Latency: ${Math.round(firstAudioAt - window.turnStartedAt)} ms`;
    }
  }
  setStatus("GEVAX is speaking · speak to interrupt", "busy");
}

function setStatus(text, tone = "idle") {
  if (statusLabel) statusLabel.textContent = text;
  if (statusDot) {
    statusDot.className = "status-dot";
    if (tone === "live") {
      statusDot.classList.add("listening");
      if (voiceBlob) voiceBlob.setState("listening");
    } else if (tone === "busy") {
      statusDot.classList.add("connected");
      if (voiceBlob) voiceBlob.setState("speaking");
    } else {
      if (voiceBlob) voiceBlob.setState("idle");
    }
  }
}

let micStream = null;
let captureContext = null;
let sourceNode = null;
let workletNode = null;
let mutedOutput = null;

function scheduleReconnect(error) {
  if (!shouldReconnect) return;
  if (reconnectCount >= 5) {
    setStatus("Connection lost", "idle");
    if (voiceBlob) voiceBlob.setState("disconnected");
    if (errorLabel) errorLabel.textContent = error?.message || "The voice session could not reconnect. Start a new session and try again.";
    return;
  }
  reconnectCount++;
  setStatus(`Reconnecting (${reconnectCount}/5)…`, "busy");
  if (voiceBlob) voiceBlob.setState("processing");
  clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(() => {
    openSocket().catch(scheduleReconnect);
  }, Math.min(500 * (2 ** (reconnectCount - 1)), 8000));
}

function openSocket() {
  return new Promise((resolve, reject) => {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const candidate = new WebSocket(`${scheme}//${location.host}/v1/voice-sessions/${sessionId}/live`);
    candidate.binaryType = "arraybuffer";
    let settled = false;

    candidate.onopen = () => {
      socket = candidate;
      reconnectCount = 0;
      if (!settled) { settled = true; resolve(); }
    };

    candidate.onmessage = async (event) => {
      if (typeof event.data !== "string") {
        await playPCM(event.data);
        return;
      }
      const message = JSON.parse(event.data);
      if (message.type === "session") {
        lookupEpoch = 0;
        setStatus("Listening · speak naturally", "live");
      }
      if (message.type === "web_sources") showWebSources(message);
      if (message.type === "knowledge_sources") {
        renderKnowledgeSources(voiceKnowledgeSources, message.results);
      }
      if (message.type === "transcript") {
        setPartial(message.role, message.text, message.final);
      }
      if (message.type === "interrupted") {
        clearPlayback();
        setStatus("Listening · GEVAX stopped", "live");
      }
      if (message.type === "turn_complete") {
        firstAudioAt = 0;
        window.turnStartedAt = 0;
        setStatus("Listening · speak naturally", "live");
      }
      if (message.type === "error") {
        const msg = message.message || "Voice connection error";
        console.error("GEVAX voice error:", message.code, msg);
        shouldReconnect = false;
        setStatus("Voice connection needs attention", "idle");
        if (voiceBlob) voiceBlob.setState("disconnected");
        if (errorLabel) errorLabel.textContent = msg;
      }
    };

    candidate.onerror = (ev) => {
      console.error("WebSocket error:", ev);
      if (!settled) { settled = true; reject(new Error("Could not connect to the voice service.")); }
    };
    candidate.onclose = () => {
      if (socket === candidate) socket = null;
      if (!shouldReconnect) return;
      scheduleReconnect(new Error("The voice session could not reconnect. Start a new session and try again."));
    };
  });
}

async function startMicrophone() {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("Microphone access requires a supported browser on localhost or HTTPS.");
  }
  micStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    },
  });
  captureContext = new AudioContext({ sampleRate: 16000 });
  if (captureContext.state === "suspended") {
    await captureContext.resume();
  }
  await captureContext.audioWorklet.addModule("/assets/pcm-capture.js");
  sourceNode = captureContext.createMediaStreamSource(micStream);
  workletNode = new AudioWorkletNode(captureContext, "pcm16-capture", {
    numberOfInputs: 1,
    numberOfOutputs: 1,
    outputChannelCount: [1],
  });
  mutedOutput = captureContext.createGain();
  mutedOutput.gain.value = 0;

  workletNode.port.onmessage = (event) => {
    if (event.data instanceof ArrayBuffer) {
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(event.data);
      }
      return;
    }
    if (event.data?.type === "speech_start") {
      window.turnStartedAt = performance.now();
      firstAudioAt = 0;
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "speech_start" }));
      }
      setStatus("You are speaking…", "live");
      clearPlayback();
    } else if (event.data?.type === "speech_end") {
      if (socket?.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "audio_stream_end" }));
      }
      setStatus("GEVAX is thinking…", "busy");
      if (voiceBlob) voiceBlob.setState("processing");
    }
  };
  sourceNode.connect(workletNode).connect(mutedOutput).connect(captureContext.destination);
}

function stopMicrophone() {
  if (mutedOutput) {
    try { mutedOutput.disconnect(); } catch {}
    mutedOutput = null;
  }
  if (workletNode) {
    try { workletNode.disconnect(); } catch {}
    workletNode = null;
  }
  if (sourceNode) {
    try { sourceNode.disconnect(); } catch {}
    sourceNode = null;
  }
  if (micStream) {
    try { micStream.getTracks().forEach((track) => track.stop()); } catch {}
    micStream = null;
  }
  if (captureContext) {
    try { captureContext.close(); } catch {}
    captureContext = null;
  }
}

async function startSession() {
  clearPlayback();
  if (errorLabel) errorLabel.textContent = "";
  setStatus("Connecting voice pipeline…", "busy");
  if (voiceBlob) voiceBlob.setState("processing");

  try {
    await startMicrophone();
    const res = await fetch("/v1/voice-sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ locale: "en-US" }),
    });
    if (!res.ok) throw new Error("Could not initialize voice session.");
    const data = await res.json();
    sessionId = data.id;
    if (sessionLabel) sessionLabel.textContent = `Session ${sessionId.slice(0, 8)}`;

    shouldReconnect = true;
    await openSocket();

    startButton.disabled = true;
    stopButton.disabled = false;
    setStatus("Listening · speak naturally", "live");
    if (voiceBlob) voiceBlob.setState("listening");
  } catch (err) {
    shouldReconnect = false;
    setStatus("Ready to connect", "idle");
    if (voiceBlob) voiceBlob.setState("disconnected");
    console.error("Start voice session error:", err);
    if (errorLabel) errorLabel.textContent = err?.name === "NotAllowedError"
      ? "Microphone permission was denied. Allow microphone access in your browser and try again."
      : (err.message || "Microphone or connection error");
    await stopSession();
  }
}

async function stopSession() {
  shouldReconnect = false;
  clearTimeout(reconnectTimer);
  stopMicrophone();
  if (socket) {
    try {
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "stop" }));
        socket.close(1000, "User stopped voice session");
      } else {
        socket.close();
      }
    } catch {}
    socket = null;
  }
  clearPlayback();
  startButton.disabled = false;
  stopButton.disabled = true;
  setStatus("Ready to connect", "idle");
  if (voiceBlob) voiceBlob.setState("idle");
}

function initNavigation() {
  const links = document.querySelectorAll(".nav-link[data-view]");
  const titleEl = document.querySelector("#page-title");

  links.forEach(link => {
    link.addEventListener("click", (e) => {
      e.preventDefault();
      const view = link.dataset.view;

      links.forEach(l => l.classList.remove("active"));
      link.classList.add("active");

      document.querySelectorAll(".view-section").forEach(sec => {
        sec.classList.remove("active");
      });
      const activeSec = document.querySelector(`#view-${view}`);
      if (activeSec) activeSec.classList.add("active");

      const titles = {
        voice: "Voice Assistant",
        dashboard: "Operational Overview",
        workspaces: "Workspaces & Intelligent Planning",
        workflows: "Workflow Graph & DAG Automation",
        integrations: "Integration Marketplace",
        knowledge: "Workspace Knowledge Base",
        approvals: "Approval Centre",
        tasks: "Workspace Tasks",
        executions: "Execution Telemetry",
      };
      if (titleEl) titleEl.textContent = titles[view] || "GEVAX";
    });
  });
}

// Event Listeners
if (startButton) startButton.addEventListener("click", startSession);
if (stopButton) stopButton.addEventListener("click", stopSession);

document.querySelector("#ws-selector")?.addEventListener("change", async (e) => {
  const wsId = e.target.value;
  if (!wsId) return;
  try {
    await fetch(`/v1/workspaces/${wsId}/switch`, { method: "POST" });
    await refreshWorkspaceTasks();
    await loadKnowledgeDocuments();
  } catch (err) {
    console.error("Workspace switch failed:", err);
  }
});

// Draft Generation with DAG Canvas Binding
if (workflowGenerateButton) {
  workflowGenerateButton.addEventListener("click", async () => {
    const text = workflowInput?.value?.trim();
    if (!text) return;
    workflowStatus.textContent = "Analyzing intent and generating DAG...";
    try {
      const res = await fetch("/v1/workflows/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ schema_version: "v1", source_text: text }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Generation failed.");
      workflowStatus.textContent = "Draft generated & validated.";
      if (data.workflow && workflowCanvas) {
        workflowCanvas.setDefinition(data.workflow);
      }
    } catch (err) {
      workflowStatus.textContent = err.message;
    }
  });
}

// Startup Initialization
document.addEventListener("DOMContentLoaded", async () => {
  initNavigation();
  await loadWorkspaces();
  await loadIntegrationStatus();
  await loadKnowledgeDocuments();
  await refreshWorkspaceTasks();
  initWorkflowEditor();
});
