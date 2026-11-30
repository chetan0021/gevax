import { initWorkflowEditor } from "./workflow-editor.js";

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
const webInfoStatus = document.querySelector("#web-info-status");
const webInfoSources = document.querySelector("#web-info-sources");
let lookupEpoch = 0;

function safeHttpUrl(value) {
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) && url.hostname && !url.username && !url.password ? url.href : null;
  } catch { return null; }
}

function showWebSources(message) {
  webInfoSources.replaceChildren();
  const sources = Array.isArray(message.sources) ? message.sources : [];
  webInfoStatus.textContent = sources.length
    ? `Current web information · Search: “${String(message.query || "").slice(0, 180)}”. Verify details at the sources below.`
    : "The live search returned no linkable sources for this question.";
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

async function requestIntegration(path, options = {}) {
  const response = await fetch(path, options);
  const data = response.status === 204 ? null : await response.json();
  if (!response.ok) throw new Error(data?.detail || data?.error?.message || `Request failed (HTTP ${response.status}).`);
  return data;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

async function renderIntegration(provider, connection) {
  const card = element("article", "integration-card");
  const heading = element("div", "integration-card-heading");
  heading.append(element("h3", "", provider.display_name));
  const status = connection?.status || (provider.implemented ? (provider.connection_required ? "not_configured" : "available") : "planned");
  heading.append(element("span", `integration-state state-${status}`, status.replaceAll("_", " ")));
  card.append(heading);
  card.append(element("p", "hint", provider.description));
  card.append(element("p", "hint", `Category: ${provider.category} · Authentication: ${provider.authentication_method}`));

  if (provider.capabilities.length) {
    const capabilityList = element("ul", "integration-capabilities");
    for (const capability of provider.capabilities) {
      capabilityList.append(element("li", "", `${capability.key} · ${capability.risk.replaceAll("_", " ")}`));
    }
    card.append(capabilityList);
  } else {
    card.append(element("p", "hint", provider.implemented ? "No executable capabilities are registered." : "Planned · not implemented; no account connection is available yet."));
  }

  if (provider.configure_endpoint) {
    const label = element("label", "", "Slack destination label");
    const input = element("input");
    input.maxLength = 100;
    input.placeholder = "For example, #gevax-demo";
    input.value = connection?.channel_label || "";
    label.append(input);
    card.append(label);
    card.append(element("p", "hint", "The webhook URL stays in your local backend environment. Configure saves only the label and a one-way credential fingerprint; Slack chooses the real destination."));

    const controls = element("div", "controls");
    const configure = element("button", "secondary", connection?.integration_id ? "Save configuration" : "Configure local Slack");
    configure.type = "button";
    configure.addEventListener("click", async () => {
      if (!input.value.trim()) { integrationStatus.textContent = "Enter the Slack destination label first."; return; }
      try {
        await requestIntegration(provider.configure_endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ schema_version: "v1", channel_label: input.value.trim() }),
        });
        integrationStatus.textContent = "Slack is configured. Send a test message; it will be marked connected only after successful delivery.";
        await loadIntegrationStatus();
      } catch (error) { integrationStatus.textContent = error.message; }
    });
    controls.append(configure);

    const test = element("button", "secondary", "Send test message");
    test.type = "button";
    test.disabled = !connection?.integration_id || status === "disconnected";
    test.addEventListener("click", async () => {
      if (!window.confirm("This sends a real test message to the configured Slack channel. Continue?")) return;
      try {
        const result = await requestIntegration(provider.test_endpoint, { method: "POST" });
        integrationStatus.textContent = `Slack test message sent (HTTP ${result.http_status}, ${result.duration_ms} ms).`;
        await loadIntegrationStatus();
      } catch (error) { integrationStatus.textContent = error.message; await loadIntegrationStatus(); }
    });
    controls.append(test);

    const disconnect = element("button", "secondary", "Disconnect");
    disconnect.type = "button";
    disconnect.disabled = !connection?.integration_id || status === "disconnected";
    disconnect.addEventListener("click", async () => {
      if (!window.confirm("Disconnect Slack in GEVAX? This does not revoke the webhook in Slack.")) return;
      try {
        await requestIntegration(provider.disconnect_endpoint, { method: "DELETE" });
        integrationStatus.textContent = "Slack disconnected in GEVAX. Revoke the webhook separately in Slack if you no longer need it.";
        await loadIntegrationStatus();
      } catch (error) { integrationStatus.textContent = error.message; }
    });
    controls.append(disconnect);
    card.append(controls);
  }

  if (connection?.integration_id) {
    try {
      const activity = await requestIntegration(`/v1/integrations/${encodeURIComponent(connection.integration_id)}/activity`);
      const section = element("div", "integration-activity");
      section.append(element("strong", "", "Recent activity"));
      if (!activity.length) section.append(element("p", "hint", "No integration activity recorded yet."));
      for (const item of activity.slice(0, 4)) {
        section.append(element("p", "hint", `${item.action} · ${new Date(item.created_at).toLocaleString()}`));
      }
      card.append(section);
    } catch { /* Activity is supplemental; status and actions remain usable. */ }
  }
  return card;
}

async function loadIntegrationStatus() {
  try {
    const [catalog, connections, metricsResponse] = await Promise.all([
      requestIntegration("/v1/integrations/catalog"),
      requestIntegration("/v1/integrations/connections"),
      fetch("/v1/monitoring/summary"),
    ]);
    const cards = await Promise.all(catalog.map((provider) => renderIntegration(
      provider,
      connections.find((item) => item.provider_key === provider.provider_key),
    )));
    document.querySelector("#integrations-list").replaceChildren(...cards);
    integrationStatus.textContent = "Implemented capabilities are listed from the backend registry. Planned providers are not connectable.";
    if (metricsResponse.ok) {
      const summary = await metricsResponse.json();
      document.querySelector("#monitoring-summary").textContent = `Today's executions: ${summary.executions.total} total, ${summary.executions.succeeded} succeeded, ${summary.executions.failed} failed.`;
    }
  } catch (error) { integrationStatus.textContent = error.message; }
}

document.querySelector("#integrations-refresh").addEventListener("click", loadIntegrationStatus);
loadIntegrationStatus();

let sessionId = localStorage.getItem("gevaxVoiceSession");
let socket = null;
let stream = null;
let captureContext = null;
let playbackContext = null;
let captureNode = null;
let sourceNode = null;
let mutedOutput = null;
let reconnectTimer = null;
let reconnectCount = 0;
let workflowTurns = [];
let workflowMode = "generate";
let savedWorkflow = null;
let workflowVoiceSessionId = null;
let workflowVoiceTranscriptAvailable = false;
let shouldReconnect = false;
let nextPlaybackTime = 0;
let playbackSources = new Set();
let firstAudioAt = 0;
let partialMessage = null;

function setStatus(label, kind = "") {
  statusLabel.textContent = label;
  statusDot.className = `status-dot ${kind}`.trim();
}

function showError(message) {
  errorLabel.hidden = !message;
  errorLabel.textContent = message || "";
}

async function refreshWorkspaceTasks() {
  taskStatus.textContent = "Loading tasks…";
  try {
    const response = await fetch("/v1/tasks");
    if (!response.ok) throw new Error(`Could not load workspace tasks (HTTP ${response.status}).`);
    const tasks = await response.json();
    taskList.replaceChildren();
    if (!tasks.length) {
      taskStatus.textContent = "No workspace tasks have been created yet.";
      return;
    }
    taskStatus.textContent = `${tasks.length} workspace task${tasks.length === 1 ? "" : "s"}`;
    for (const task of tasks) {
      const item = document.createElement("li");
      item.className = "task-item";
      const title = document.createElement("strong");
      title.textContent = task.title;
      item.append(title);
      if (task.description) {
        const description = document.createElement("p");
        description.textContent = task.description;
        item.append(description);
      }
      taskList.append(item);
    }
  } catch (error) {
    taskStatus.textContent = error.message;
  }
}

function appendMessage(role, text) {
  if (!text?.trim()) return;
  const item = document.createElement("li");
  item.className = `message ${role === "user" ? "user" : "assistant"}`;
  const speaker = document.createElement("span");
  speaker.className = "speaker";
  speaker.textContent = role === "user" ? "You" : "GEVAX";
  const body = document.createElement("span");
  body.textContent = text;
  item.append(speaker, body);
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
  if (!text) return;
  const item = document.createElement("li");
  item.className = `message partial ${role === "user" ? "user" : "assistant"}`;
  item.textContent = text;
  messageList.append(item);
  partialMessage = item;
}

function clearPlayback() {
  for (const source of playbackSources) {
    try { source.stop(); } catch { /* The source may already have ended. */ }
  }
  playbackSources.clear();
  nextPlaybackTime = 0;
}

async function playPCM(buffer) {
  if (!playbackContext) playbackContext = new AudioContext({ sampleRate: 24000 });
  if (playbackContext.state === "suspended") await playbackContext.resume();
  const samples = new Int16Array(buffer);
  const audio = playbackContext.createBuffer(1, samples.length, 24000);
  const channel = audio.getChannelData(0);
  for (let index = 0; index < samples.length; index++) channel[index] = samples[index] / 32768;
  const source = playbackContext.createBufferSource();
  source.buffer = audio;
  source.connect(playbackContext.destination);
  const startAt = Math.max(playbackContext.currentTime + 0.025, nextPlaybackTime);
  source.start(startAt);
  nextPlaybackTime = startAt + audio.duration;
  playbackSources.add(source);
  source.onended = () => playbackSources.delete(source);
  if (!firstAudioAt) {
    firstAudioAt = performance.now();
    if (window.turnStartedAt) {
      latencyLabel.textContent = `First audio ${Math.round(firstAudioAt - window.turnStartedAt)} ms`;
    }
  }
  setStatus("GEVAX is speaking · you can interrupt", "busy");
}

async function loadPreviousTranscript() {
  if (!sessionId) return;
  try {
    const response = await fetch(`/v1/voice-sessions/${sessionId}/messages`);
    if (!response.ok) {
      localStorage.removeItem("gevaxVoiceSession");
      sessionId = null;
      return;
    }
    const messages = await response.json();
    for (const message of messages) appendMessage(message.role, message.text);
    sessionLabel.textContent = `Saved session ${sessionId.slice(0, 8)} · resume on start`;
  } catch {
    // History can be loaded after the server becomes available.
  }
}

async function createSession() {
  const response = await fetch("/v1/voice-sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ schema_version: "v1", locale: navigator.language || "en" }),
  });
  if (!response.ok) throw new Error(`Could not start a voice session (HTTP ${response.status}).`);
  const data = await response.json();
  sessionId = data.id;
  localStorage.setItem("gevaxVoiceSession", sessionId);
  localStorage.setItem("gevaxLastVoiceSession", sessionId);
  workflowVoiceTranscriptAvailable = false;
  workflowVoiceButton.disabled = true;
  sessionLabel.textContent = `Session ${sessionId.slice(0, 8)}`;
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
      if (["lookup_status", "web_sources", "weather_result", "interrupted"].includes(message.type)
          && Number.isInteger(message.epoch)) {
        if (message.epoch < lookupEpoch) return;
        lookupEpoch = message.epoch;
      }
      if (message.type === "session") {
        lookupEpoch = 0;
        setStatus("Listening · speak naturally", "live");
        webInfoStatus.textContent = `${message.search_enabled ? "Live web search available (free quota applies)" : "Live web search unavailable; ordinary conversation still works"} · ${message.weather_enabled ? "Weather via Open-Meteo" : "Weather lookup disabled"}.`;
      }
      if (message.type === "lookup_status") {
        if (message.status === "cleared") {
          webInfoSources.replaceChildren();
          webInfoStatus.textContent = "Looking up information only when needed. Speak to interrupt or ask something new.";
        } else {
          const label = message.lookup === "web_search" ? "Live web search" : message.lookup === "get_weather" ? "Weather lookup" : "Lookup";
          webInfoStatus.textContent = message.status === "searching" || message.status === "loading"
            ? `${label} in progress…` : `${label} unavailable${message.message ? `: ${message.message}` : "."}`;
        }
      }
      if (message.type === "web_sources") showWebSources(message);
      if (message.type === "weather_result") {
        const data = message.data || {};
        webInfoStatus.textContent = `Weather data for ${String(data.location || "the requested place")} from ${String(data.source || "Open-Meteo")}. Current values were provided to the voice response.`;
        webInfoSources.replaceChildren();
        const item = document.createElement("li");
        const href = safeHttpUrl(data.source_url);
        if (href) {
          const link = document.createElement("a"); link.href = href; link.target = "_blank"; link.rel = "noopener noreferrer";
          link.textContent = "Open-Meteo weather source and attribution"; item.append(link); webInfoSources.append(item);
        }
      }
      if (message.type === "transcript") {
        setPartial(message.role, message.text, message.final);
        if (message.role === "user" && message.final && message.text?.trim()) {
          workflowVoiceTranscriptAvailable = true;
          workflowVoiceButton.disabled = false;
        }
      }
      if (message.type === "interrupted") {
        clearPlayback();
        webInfoSources.replaceChildren();
        webInfoStatus.textContent = "Previous lookup cleared after interruption.";
        setStatus("Listening · GEVAX stopped so you can continue", "live");
      }
      if (message.type === "turn_complete") {
        firstAudioAt = 0;
        window.turnStartedAt = 0;
        setStatus("Listening · speak naturally", "live");
        if (sessionId) void refreshWorkflowVoiceAvailability(sessionId, true);
      }
      if (message.type === "error") {
        shouldReconnect = false;
        showError(message.message);
        setStatus("Voice connection needs attention");
      }
    };
    candidate.onerror = () => {
      if (!settled) { settled = true; reject(new Error("Could not connect to the voice service.")); }
    };
    candidate.onclose = () => {
      if (socket === candidate) socket = null;
      if (!shouldReconnect) return;
      if (reconnectCount >= 5) {
        setStatus("Connection lost");
        showError("The voice session could not reconnect. Start a new session and try again.");
        return;
      }
      reconnectCount++;
      setStatus(`Reconnecting (${reconnectCount}/5)…`, "busy");
      reconnectTimer = setTimeout(() => openSocket().catch(scheduleReconnect), Math.min(500 * (2 ** (reconnectCount - 1)), 8000));
    };
  });
}

function scheduleReconnect(error) {
  if (!shouldReconnect) return;
  if (reconnectCount >= 5) {
    showError(error.message);
    setStatus("Connection lost");
    return;
  }
  reconnectCount++;
  reconnectTimer = setTimeout(() => openSocket().catch(scheduleReconnect), Math.min(500 * (2 ** (reconnectCount - 1)), 8000));
}

async function startMicrophone() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("Microphone access requires a supported browser on localhost or HTTPS.");
  stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  captureContext = new AudioContext({ sampleRate: 16000 });
  if (captureContext.sampleRate !== 16000) throw new Error("This browser could not prepare 16 kHz microphone audio.");
  await captureContext.audioWorklet.addModule("/assets/pcm-capture.js");
  sourceNode = captureContext.createMediaStreamSource(stream);
  captureNode = new AudioWorkletNode(captureContext, "pcm16-capture", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
  mutedOutput = captureContext.createGain();
  mutedOutput.gain.value = 0;
  sourceNode.connect(captureNode).connect(mutedOutput).connect(captureContext.destination);
  captureNode.port.onmessage = ({ data }) => {
    if (data instanceof ArrayBuffer) {
      if (socket?.readyState === WebSocket.OPEN) socket.send(data);
      return;
    }
    if (data.type === "speech_start") {
      window.turnStartedAt = performance.now();
      latencyLabel.textContent = "";
      webInfoSources.replaceChildren();
      lookupEpoch++;
      webInfoStatus.textContent = "New voice turn started. Previous live sources were cleared.";
      if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "speech_start" }));
      setStatus("You are speaking…", "live");
    } else if (data.type === "speech_end" && socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "audio_stream_end" }));
      setStatus("GEVAX is thinking…", "busy");
    }
  };
}

async function begin() {
  showError("");
  if (!sessionId) {
    messageList.replaceChildren();
    latencyLabel.textContent = "";
    partialMessage = null;
  }
  startButton.disabled = true;
  setStatus("Requesting microphone permission…", "busy");
  try {
    await startMicrophone();
    if (!sessionId) await createSession();
    shouldReconnect = true;
    await openSocket();
    stopButton.disabled = false;
  } catch (error) {
    shouldReconnect = false;
    await releaseAudio();
    setStatus("Ready to connect");
    showError(error?.name === "NotAllowedError" ? "Microphone permission was denied. Allow microphone access in your browser and try again." : error.message);
    startButton.disabled = false;
  }
}

async function releaseAudio() {
  captureNode?.disconnect();
  sourceNode?.disconnect();
  mutedOutput?.disconnect();
  stream?.getTracks().forEach((track) => track.stop());
  if (captureContext && captureContext.state !== "closed") await captureContext.close();
  captureNode = sourceNode = mutedOutput = stream = captureContext = null;
}

async function stop() {
  shouldReconnect = false;
  clearTimeout(reconnectTimer);
  clearPlayback();
  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: "stop" }));
    socket.close(1000, "User stopped voice session");
  }
  socket = null;
  await releaseAudio();
  if (playbackContext && playbackContext.state !== "closed") await playbackContext.close();
  playbackContext = null;
  firstAudioAt = 0;
  window.turnStartedAt = 0;
  if (sessionId) {
    try { await fetch(`/v1/voice-sessions/${sessionId}/end`, { method: "POST" }); } catch { /* The websocket already stops upstream audio. */ }
    localStorage.setItem("gevaxLastVoiceSession", sessionId);
  }
  sessionId = null;
  localStorage.removeItem("gevaxVoiceSession");
  sessionLabel.textContent = "No active session";
  startButton.disabled = false;
  stopButton.disabled = true;
  setStatus("Session stopped");
}

startButton.addEventListener("click", begin);
stopButton.addEventListener("click", stop);
const initialVoiceSessionId = localStorage.getItem("gevaxLastVoiceSession") || sessionId;
if (initialVoiceSessionId) localStorage.setItem("gevaxLastVoiceSession", initialVoiceSessionId);
workflowVoiceButton.disabled = true;

async function refreshWorkflowVoiceAvailability(voiceId = initialVoiceSessionId, renderMessages = false) {
  workflowVoiceTranscriptAvailable = false;
  workflowVoiceButton.disabled = true;
  if (!voiceId) return;
  try {
    const response = await fetch(`/v1/voice-sessions/${voiceId}/messages`);
    if (!response.ok) return;
    const messages = await response.json();
    workflowVoiceTranscriptAvailable = messages.some(
      (message) => message.role === "user" && message.text?.trim(),
    );
    workflowVoiceButton.disabled = !workflowVoiceTranscriptAvailable;
    if (renderMessages && voiceId === sessionId) {
      messageList.replaceChildren();
      partialMessage = null;
      for (const message of messages) appendMessage(message.role, message.text);
    }
  } catch {
    // The button stays disabled until transcript history can be verified.
  }
}

function showWorkflowResponse(data) {
  workflowStatus.textContent = data.status === "ready" ? "Validated draft saved" : "Needs clarification";
  workflowQuestion.textContent = data.clarification_question || "";
  if (data.workflow) {
    savedWorkflow = data.workflow;
    workflowRefineButton.disabled = false;
    workflowResult.textContent = JSON.stringify(data.workflow, null, 2);
    workflowResult.hidden = false;
    workflowMode = "generate";
    workflowTurns = [];
    workflowVoiceSessionId = null;
    window.dispatchEvent(new CustomEvent("gevax:workflow", { detail: data.workflow }));
  } else {
    workflowResult.textContent = JSON.stringify(data.analysis, null, 2);
    workflowResult.hidden = false;
    if (data.clarification_question) workflowTurns.push({ role: "assistant", text: data.clarification_question });
  }
}

async function generateOrRefineWorkflow(mode, voiceSessionId = null) {
  const text = workflowInput.value.trim();
  if (text) {
    workflowTurns.push({ role: "user", text });
    workflowInput.value = "";
  }
  if (!workflowTurns.length && !voiceSessionId) {
    workflowQuestion.textContent = "Describe the task or answer the clarification question first.";
    return;
  }
  workflowMode = mode;
  workflowGenerateButton.disabled = true;
  workflowVoiceButton.disabled = true;
  workflowRefineButton.disabled = true;
  workflowStatus.textContent = "Understanding your request…";
  workflowQuestion.textContent = "";
  try {
    const body = { schema_version: "v1", turns: workflowTurns };
    if (voiceSessionId) workflowVoiceSessionId = voiceSessionId;
    if (workflowVoiceSessionId) body.voice_session_id = workflowVoiceSessionId;
    if (mode === "refine" && savedWorkflow) {
      body.workflow_id = savedWorkflow.id;
      body.expected_revision = savedWorkflow.revision;
    }
    const response = await fetch("/v1/workflows/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `Workflow request failed (HTTP ${response.status}).`);
    showWorkflowResponse(data);
  } catch (error) {
    workflowStatus.textContent = "Could not generate a draft";
    workflowQuestion.textContent = error.message;
  } finally {
    workflowGenerateButton.disabled = false;
    workflowVoiceButton.disabled = !workflowVoiceTranscriptAvailable;
    workflowRefineButton.disabled = !savedWorkflow;
  }
}

workflowGenerateButton.addEventListener("click", () => {
  if (workflowMode !== "generate") {
    workflowTurns = [];
    workflowVoiceSessionId = null;
  }
  generateOrRefineWorkflow("generate");
});
document.querySelector("#tasks-refresh").addEventListener("click", refreshWorkspaceTasks);
window.addEventListener("gevax:tasks-updated", refreshWorkspaceTasks);
workflowVoiceButton.addEventListener("click", async () => {
  const voiceId = localStorage.getItem("gevaxLastVoiceSession");
  if (!voiceId) return;
  workflowVoiceButton.disabled = true;
  try {
    const historyResponse = await fetch(`/v1/voice-sessions/${voiceId}/messages`);
    if (!historyResponse.ok) throw new Error("Could not load that voice session’s transcript.");
    const messages = await historyResponse.json();
    if (!messages.some((message) => message.role === "user" && message.text?.trim())) {
      workflowVoiceTranscriptAvailable = false;
      workflowQuestion.textContent =
        "No saved speech transcript in that session yet. Speak a complete turn, wait for the transcript, then try again.";
      return;
    }
    workflowVoiceTranscriptAvailable = true;
  } catch (error) {
    workflowQuestion.textContent = error.message;
    return;
  } finally {
    workflowVoiceButton.disabled = !workflowVoiceTranscriptAvailable;
  }
  workflowTurns = [];
  workflowVoiceSessionId = voiceId;
  generateOrRefineWorkflow("generate", voiceId);
});
workflowRefineButton.addEventListener("click", () => generateOrRefineWorkflow("refine"));
window.addEventListener("beforeunload", () => {
  shouldReconnect = false;
  if (socket?.readyState === WebSocket.OPEN) socket.close(1000, "Page closing; session may resume");
  stream?.getTracks().forEach((track) => track.stop());
});

loadPreviousTranscript();
refreshWorkflowVoiceAvailability();
initWorkflowEditor();
refreshWorkspaceTasks();
