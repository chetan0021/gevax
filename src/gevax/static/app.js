import * as THREE from "/assets/vendor/three.module.js";
import { VoiceBlob } from "./voice-blob.js";
import { WorkspacePlanner } from "./workspace-planner.js";
import { WorkflowCanvas } from "./workflow-canvas.js";
import { KnowledgeMap } from "./knowledge-map.js";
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
const partialMessages = { user: null, assistant: null };
let workflowVoiceTranscriptAvailable = false;
let voiceBlob = null;
let workflowCanvas = null;
let workspacePlanner = null;
let knowledgeMap = null;
let latestKnowledgeMap = null;
let latestKnowledgeQuery = "";

function showError(message) {
  if (!errorLabel) return;
  errorLabel.textContent = message || "";
  errorLabel.hidden = !message;
}

function sanitizeValue(val) {
  if (val === null || val === undefined) return "";
  if (typeof val === "string") {
    if (/hooks\.slack\.com|discord\.com\/api\/webhooks|xoxb-|ghp_|AIza/i.test(val)) return "[REDACTED]";
    return val;
  }
  if (Array.isArray(val)) return val.map(sanitizeValue);
  if (typeof val === "object") {
    const out = {};
    for (const [k, v] of Object.entries(val)) {
      if (/token|secret|password|webhook_url|api_key|credential/i.test(k)) out[k] = "[REDACTED]";
      else out[k] = sanitizeValue(v);
    }
    return out;
  }
  return val;
}

function renderNodeInspector(node, step, provider) {
  const inspector = document.querySelector("#dag-node-inspector");
  if (!inspector) return;
  inspector.replaceChildren();
  const header = element("div", "conversation-heading");
  const titleWrap = element("div", "card-identity");
  const logo = document.createElement("span");
  logo.innerHTML = getLogo(provider || "gevax", 20);
  titleWrap.append(logo, element("h4", "", node.key));
  header.append(titleWrap);
  header.append(element("span", `badge ${step?.status || "not_configured"}`, step?.status || "unexecuted"));
  inspector.append(header);

  const meta = element("p", "hint", `Kind: ${node.kind || "action"} · Provider: ${provider || "internal"}`);
  meta.style.marginBottom = "10px";
  inspector.append(meta);

  const cfgLabel = element("div", "req-label", "Configured Inputs (Sanitized)");
  inspector.append(cfgLabel);
  const cfgPre = element("pre", "code-preview", JSON.stringify(sanitizeValue(node.config || {}), null, 2));
  inspector.append(cfgPre);

  if (step) {
    const timing = [
      step.started_at ? `Started: ${new Date(step.started_at).toLocaleString()}` : null,
      step.finished_at ? `Finished: ${new Date(step.finished_at).toLocaleString()}` : null,
    ].filter(Boolean).join(" · ");
    if (timing) inspector.append(element("p", "hint", timing));
    if (step.output) {
      inspector.append(element("div", "req-label", "Execution Output"));
      inspector.append(element("pre", "code-preview", JSON.stringify(sanitizeValue(step.output), null, 2)));
    }
    if (step.error) {
      const errBox = element("p", "alert error", step.error);
      inspector.append(errBox);
    }
  }
}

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
    onNodeClick: (node, step, provider) => {
      renderNodeInspector(node, step, provider);
    },
  });
}

// Initialize Workspace Planner
if (wsPlannerMount) {
  workspacePlanner = new WorkspacePlanner({
    container: wsPlannerMount,
    onWorkspaceCreated: async () => {
      await refreshAllWorkspaceViews();
      document.querySelector('.nav-link[data-view="dashboard"]')?.click();
    },
    onWorkspaceSwitched: async () => {
      await refreshAllWorkspaceViews();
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
    ? `${provider} · “${String(message.query || "").slice(0, 120)}” (${sources.length} sources — click to inspect)`
    : `${provider} returned no linkable sources for this question.`;
  for (const source of sources.slice(0, 6)) {
    const href = safeHttpUrl(source.url);
    if (!href) continue;
    const item = document.createElement("li");
    item.className = "source-pill-item";
    const details = document.createElement("details");
    details.className = "source-pill";
    const summary = document.createElement("summary");
    const titleSpan = document.createElement("span");
    titleSpan.textContent = String(source.title || href).slice(0, 90);
    const link = document.createElement("a");
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "↗";
    link.title = "Open source";
    link.addEventListener("click", (e) => e.stopPropagation());
    summary.append(titleSpan, link);
    details.append(summary);
    if (source.snippet) {
      const p = document.createElement("p");
      p.textContent = String(source.snippet).slice(0, 320);
      details.append(p);
    }
    item.append(details);
    webInfoSources.append(item);
  }
}

function renderKnowledgeSources(container, sources) {
  container.replaceChildren();
  for (const source of (Array.isArray(sources) ? sources : []).slice(0, 6)) {
    const item = element("li", "source-pill-item");
    const details = document.createElement("details");
    details.className = "source-pill";
    const summary = document.createElement("summary");
    const refText = String(source.reference || source.title || "Document source").slice(0, 90);
    summary.append(document.createTextNode(refText));
    const href = safeHttpUrl(source.source_uri);
    if (href) {
      const link = element("a", "", "↗");
      link.href = href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.addEventListener("click", (e) => e.stopPropagation());
      summary.append(link);
    }
    details.append(summary);
    if (source.excerpt || source.content) {
      details.append(element("p", "", String(source.excerpt || source.content).slice(0, 600)));
    }
    item.append(details);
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

  const rawStatus = connection?.status || (provider.implemented ? "not_configured" : "catalogue_only");
  const isVerified = rawStatus === "connected" && Boolean(connection?.last_tested_at);
  const badgeClass = isVerified ? "configured" : (rawStatus === "configured" ? "pending" : "not_configured");
  const badgeLabel = !provider.implemented
    ? "Catalogue only"
    : isVerified
      ? "Connection verified"
      : rawStatus === "configured"
        ? "Credentials configured"
        : rawStatus.replaceAll("_", " ");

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
  heading.append(element("span", `badge ${badgeClass}`, badgeLabel));
  card.append(heading);

  card.append(element("p", "card-desc", provider.description));

  const metaParts = [];
  if (provider.authentication_method) metaParts.push(`Auth: ${provider.authentication_method.replaceAll("_", " ")}`);
  if (connection?.last_tested_at) metaParts.push(`Last tested: ${new Date(connection.last_tested_at).toLocaleString()}`);
  if (metaParts.length) card.append(element("p", "hint", metaParts.join(" · ")));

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
        : (connection?.integration_id ? "Reconnect from env" : "Connect from env")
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
    test.disabled = !connection?.integration_id || rawStatus === "disconnected";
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
    disconnect.disabled = !connection?.integration_id || rawStatus === "disconnected";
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
      const statusBadge = String(doc.status || "unknown").toLowerCase();
      heading.append(element("span", `badge ${statusBadge === "ready" ? "configured" : statusBadge === "failed" ? "failed" : "pending"}`, String(doc.status).toUpperCase()));
      item.append(heading);
      const meta = [doc.source_filename, doc.page_count ? `${doc.page_count} pages` : null, doc.media_type]
        .filter(Boolean).join(" · ");
      if (meta) item.append(element("p", "hint", meta));
      if (doc.error_message) item.append(element("p", "alert error", doc.error_message));
      const actions = element("div", "toolbar-row");
      const reindexBtn = element("button", "btn secondary btn-sm", "Reindex");
      reindexBtn.type = "button";
      reindexBtn.addEventListener("click", async () => {
        reindexBtn.disabled = true;
        try {
          await requestIntegration(`/v1/knowledge/documents/${encodeURIComponent(doc.id)}/reindex`, { method: "POST" });
          await loadKnowledgeDocuments();
        } catch (err) { knowledgeStatus.textContent = err.message; }
      });
      const deleteBtn = element("button", "btn secondary btn-sm", "Delete");
      deleteBtn.type = "button";
      deleteBtn.addEventListener("click", async () => {
        if (!window.confirm(`Delete "${doc.title}" from this workspace?`)) return;
        try {
          await requestIntegration(`/v1/knowledge/documents/${encodeURIComponent(doc.id)}`, { method: "DELETE" });
          await loadKnowledgeDocuments();
        } catch (err) { knowledgeStatus.textContent = err.message; }
      });
      actions.append(reindexBtn, deleteBtn);
      item.append(actions);
      knowledgeDocuments.append(item);
    }
  } catch (error) {
    knowledgeStatus.textContent = error.message;
  }
}

async function loadDashboard() {
  try {
    const [readyRes, workspaces, connections, approvals, executions, docs, cases, tasks] = await Promise.all([
      fetch("/readyz").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("/v1/workspaces").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/integrations/connections").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/approvals").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/executions").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/knowledge/documents").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/cases").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/tasks").then((r) => (r.ok ? r.json() : [])).catch(() => []),
    ]);

    const svcEl = document.querySelector("#dash-service-status");
    const voiceEl = document.querySelector("#dash-voice-detail");
    if (svcEl) svcEl.textContent = readyRes?.status === "ready" ? "Operational" : "Degraded";
    if (voiceEl) voiceEl.textContent = socket?.readyState === WebSocket.OPEN ? "Voice session active" : "Voice assistant ready";

    const wsCount = document.querySelector("#dash-workspaces-count");
    const wsActive = document.querySelector("#dash-active-workspace");
    const currentWs = workspaces.find((w) => w.is_current) || workspaces[0];
    if (wsCount) wsCount.textContent = String(workspaces.length);
    if (wsActive) wsActive.textContent = currentWs ? `Active: ${currentWs.name}` : "No workspace";

    const verifiedConns = connections.filter((c) => c.status === "connected" && c.last_tested_at);
    const configuredConns = connections.filter((c) => c.status === "configured" || c.status === "connected");
    const intCount = document.querySelector("#dash-integrations-count");
    const intDetail = document.querySelector("#dash-integrations-detail");
    if (intCount) intCount.textContent = String(verifiedConns.length);
    if (intDetail) intDetail.textContent = `${configuredConns.length} configured · ${verifiedConns.length} verified`;

    const pendingApprovals = approvals.filter((a) => a.status === "pending");
    const appCount = document.querySelector("#dash-approvals-count");
    if (appCount) appCount.textContent = String(pendingApprovals.length);

    const succeeded = executions.filter((e) => e.status === "succeeded").length;
    const failed = executions.filter((e) => e.status === "failed").length;
    const execCount = document.querySelector("#dash-executions-count");
    const execDetail = document.querySelector("#dash-executions-detail");
    if (execCount) execCount.textContent = String(executions.length);
    if (execDetail) execDetail.textContent = `${succeeded} succeeded · ${failed} failed`;

    const readyDocs = docs.filter((d) => d.status === "ready").length;
    const kbCount = document.querySelector("#dash-kb-count");
    const kbDetail = document.querySelector("#dash-kb-detail");
    if (kbCount) kbCount.textContent = String(docs.length);
    if (kbDetail) kbDetail.textContent = `${readyDocs} ready for retrieval`;

    const dashIntList = document.querySelector("#dash-integrations-list");
    if (dashIntList) {
      dashIntList.replaceChildren();
      if (!configuredConns.length) {
        dashIntList.append(element("p", "hint", "No external integrations configured yet."));
      } else {
        for (const conn of configuredConns) {
          const row = element("div", "dash-row");
          const left = element("div", "card-identity");
          const logo = document.createElement("span");
          logo.innerHTML = getLogo(conn.provider_key, 20);
          left.append(logo, element("span", "", conn.display_name));
          const verified = conn.status === "connected" && conn.last_tested_at;
          row.append(left, element("span", `badge ${verified ? "configured" : "pending"}`, verified ? "Verified" : "Configured"));
          dashIntList.append(row);
        }
      }
    }

    const dashExecList = document.querySelector("#dash-executions-list");
    if (dashExecList) {
      dashExecList.replaceChildren();
      if (!executions.length) {
        dashExecList.append(element("p", "hint", "No workflow executions recorded in this workspace yet."));
      } else {
        for (const ex of executions.slice(0, 6)) {
          const row = element("div", "dash-row");
          row.append(
            element("span", "", ex.workflow_name || "Workflow"),
            element("span", `badge ${ex.status === "succeeded" ? "configured" : ex.status === "failed" ? "failed" : "pending"}`, ex.status)
          );
          dashExecList.append(row);
        }
      }
    }

    const dashAppList = document.querySelector("#dash-approvals-list");
    if (dashAppList) {
      dashAppList.replaceChildren();
      if (!pendingApprovals.length) {
        dashAppList.append(element("p", "hint", "No approvals pending operator review."));
      } else {
        for (const ap of pendingApprovals.slice(0, 5)) {
          const row = element("div", "dash-row");
          row.append(
            element("span", "", ap.comment || `Approval ${ap.id.slice(0, 8)}`),
            element("span", "badge pending", ap.status)
          );
          dashAppList.append(row);
        }
      }
    }

    const dashFrontlineList = document.querySelector("#dash-frontline-list");
    if (dashFrontlineList) {
      dashFrontlineList.replaceChildren();
      if (!cases.length && !tasks.length) {
        dashFrontlineList.append(element("p", "hint", "No frontline cases or tasks in this workspace yet."));
      } else {
        for (const c of cases.slice(0, 4)) {
          const row = element("div", "dash-row");
          row.append(
            element("span", "", `[${c.priority}] ${c.title}`),
            element("span", `badge ${c.status === "escalated" ? "pending" : "configured"}`, c.status)
          );
          dashFrontlineList.append(row);
        }
        if (!cases.length) {
          for (const t of tasks.slice(0, 4)) {
            const row = element("div", "dash-row");
            row.append(element("span", "", t.title), element("span", "badge configured", "task"));
            dashFrontlineList.append(row);
          }
        }
      }
    }
  } catch (err) {
    console.error("Dashboard load error:", err);
  }
}

async function loadExecutionHistory() {
  const container = document.querySelector("#workspace-executions-list");
  if (!container) return;
  try {
    const executions = await requestIntegration("/v1/executions");
    container.replaceChildren();
    if (!executions.length) {
      container.append(element("p", "hint", "No workflow executions recorded yet. Generate, approve, and run a workflow to trace execution steps here."));
      return;
    }
    for (const ex of executions) {
      const card = element("div", "card");
      const heading = element("div", "conversation-heading");
      heading.append(
        element("strong", "", ex.workflow_name || "Workflow Execution"),
        element("span", `badge ${ex.status === "succeeded" ? "configured" : ex.status === "failed" ? "failed" : "pending"}`, ex.status)
      );
      card.append(heading);
      const timing = [
        ex.started_at ? `Started: ${new Date(ex.started_at).toLocaleString()}` : null,
        ex.finished_at ? `Finished: ${new Date(ex.finished_at).toLocaleString()}` : null,
        `${(ex.steps || []).length} step${(ex.steps || []).length === 1 ? "" : "s"}`,
      ].filter(Boolean).join(" · ");
      card.append(element("p", "hint", timing));
      if (ex.error_summary) card.append(element("p", "alert error", ex.error_summary));

      const inspectBtn = element("button", "btn secondary btn-sm", "Inspect in DAG");
      inspectBtn.type = "button";
      inspectBtn.style.marginTop = "10px";
      inspectBtn.addEventListener("click", async () => {
        try {
          const wf = await requestIntegration(`/v1/workflows/${encodeURIComponent(ex.workflow_id)}`);
          document.querySelector('.nav-link[data-view="workflows"]')?.click();
          if (workflowCanvas) workflowCanvas.setDefinition(wf, ex);
        } catch (err) { console.error(err); }
      });
      card.append(inspectBtn);
      container.append(card);
    }
  } catch (err) {
    container.replaceChildren(element("p", "alert error", err.message));
  }
}

async function loadDiagnostics() {
  const healthEl = document.querySelector("#diag-health-status");
  const wsEl = document.querySelector("#diag-workspace-info");
  const monEl = document.querySelector("#diag-monitoring-summary");
  try {
    const [ready, workspaces, summary] = await Promise.all([
      fetch("/readyz").then((r) => (r.ok ? r.json() : null)).catch(() => null),
      fetch("/v1/workspaces").then((r) => (r.ok ? r.json() : [])).catch(() => []),
      fetch("/v1/monitoring/summary").then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]);
    if (healthEl) healthEl.textContent = ready?.status === "ready" ? "API and database services are healthy." : "Service readiness check unavailable.";
    const cur = workspaces.find((w) => w.is_current) || workspaces[0];
    if (wsEl) wsEl.textContent = cur ? `Active workspace: ${cur.name} (${workspaces.length} total)` : "No active workspace.";
    if (monEl && summary) {
      monEl.textContent = `Executions today: ${summary.executions?.total ?? 0} (${summary.executions?.succeeded ?? 0} succeeded, ${summary.executions?.failed ?? 0} failed) · ${(summary.integrations || []).length} active integration(s).`;
    }
  } catch (err) {
    if (healthEl) healthEl.textContent = err.message;
  }
}

async function refreshAllWorkspaceViews() {
  await Promise.all([
    loadWorkspaces(),
    loadIntegrationStatus(),
    loadKnowledgeDocuments(),
    refreshWorkspaceTasks(),
    loadExecutionHistory(),
    loadDashboard(),
    loadDiagnostics(),
  ]);
  if (workspacePlanner) await workspacePlanner.refreshWorkspaces();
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

function mergeTranscript(current, fragment) {
  const f = String(fragment || "").trim();
  if (!f) return current || "";
  if (!current) return f;
  if (f.startsWith(current)) return f;
  if (current.startsWith(f) || current.endsWith(f)) return current;
  return `${current} ${f}`;
}

function commitPartial(role) {
  const item = partialMessages[role];
  if (!item) return;
  item.classList.remove("partial");
  partialMessages[role] = null;
}

function setPartial(role, text, final) {
  if (!messageList) return;
  const key = role === "user" ? "user" : "assistant";
  const otherKey = key === "user" ? "assistant" : "user";
  commitPartial(otherKey);

  const clean = String(text || "").trim();
  if (!clean && !partialMessages[key]) return;

  let item = partialMessages[key];
  if (!item) {
    item = document.createElement("li");
    item.className = `message-item ${key} partial`;
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.textContent = clean;
    item.append(bubble);
    messageList.append(item);
    partialMessages[key] = item;
  } else if (clean) {
    const bubble = item.querySelector(".message-bubble");
    if (bubble) bubble.textContent = mergeTranscript(bubble.textContent, clean);
  }
  if (final) commitPartial(key);
  messageList.scrollTop = messageList.scrollHeight;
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
    analyserNode.smoothingTimeConstant = 0.82;
    analyserNode.connect(playbackContext.destination);
    if (voiceBlob) voiceBlob.setAnalyser(analyserNode);
  }

  const samples = new Int16Array(buffer);
  const audio = playbackContext.createBuffer(1, samples.length, 24000);
  const channel = audio.getChannelData(0);
  for (let index = 0; index < samples.length; index++) channel[index] = samples[index] / 32768;
  
  const source = playbackContext.createBufferSource();
  source.buffer = audio;
  source.connect(analyserNode);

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

  if (voiceBlob) {
    voiceBlob.setState("speaking");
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
      if (message.type === "web_sources") {
        showWebSources(message);
        voiceBlob?.triggerRipple();
      }
      if (message.type === "weather_result" && message.data) {
        const wCard = document.querySelector("#voice-weather-card");
        if (wCard) {
          const d = message.data;
          wCard.replaceChildren();
          const left = element("div", "weather-neu-left");
          left.append(element("span", "kpi-label", d.location || "Weather"), element("strong", "weather-neu-temp", `${d.temperature_c ?? "—"}°C`));
          const right = element("div", "weather-neu-right");
          right.append(element("span", "", d.condition || ""), element("span", "hint", `Humidity ${d.humidity_percent ?? "—"}% · Wind ${d.wind_speed_kmh ?? "—"} km/h`));
          wCard.append(left, right);
          wCard.hidden = false;
        }
        voiceBlob?.triggerRipple();
      }
      if (message.type === "knowledge_sources") {
        if (voiceKnowledgeStatus) voiceKnowledgeStatus.textContent = message.results?.length ? `Retrieved ${message.results.length} workspace passage(s) (click to inspect).` : "No relevant workspace document passages were found.";
        renderKnowledgeSources(voiceKnowledgeSources, message.results);
        voiceBlob?.triggerRipple();
      }
      if (message.type === "workspace_history") {
        const taskCount = message.tasks?.length || 0;
        const execCount = message.executions?.length || 0;
        if (voiceKnowledgeStatus) {
          voiceKnowledgeStatus.textContent = `Workspace history: ${taskCount} matching task(s), ${execCount} execution(s).`;
        }
        voiceBlob?.triggerRipple();
      }
      if (message.type === "knowledge_map" && message.map) {
        latestKnowledgeMap = message.map;
        latestKnowledgeQuery = message.map.query || "";
        const vizBtn = document.querySelector("#voice-visualize-knowledge");
        if (vizBtn) vizBtn.disabled = false;
        if (knowledgeMap) knowledgeMap.setGraph(message.map, { progressive: true });
        const statusEl = document.querySelector("#kmap-status");
        if (statusEl) statusEl.textContent = message.map.status === "ready" ? "Synced with Voice" : "Insufficient Evidence";
      }
      if (message.type === "workspace_created" && message.workspace) {
        voiceBlob?.triggerRipple();
        await loadWorkspaces();
        if (workspacePlanner) await workspacePlanner.refreshWorkspaces();
        await loadDashboard();
      }
      if (message.type === "transcript") {
        setPartial(message.role, message.text, message.final);
        if (message.role === "assistant" && message.text && knowledgeMap) {
          knowledgeMap.highlightFromTranscript(message.text);
        }
        if (workflowVoiceButton && sessionId) {
          workflowVoiceTranscriptAvailable = true;
          workflowVoiceButton.disabled = false;
        }
        const handoffBtn = document.querySelector("#voice-handoff-workflow");
        if (handoffBtn && sessionId) handoffBtn.disabled = false;
      }
      if (message.type === "interrupted") {
        clearPlayback();
        knowledgeMap?.clearVoiceHighlight();
        setStatus("Listening · GEVAX stopped", "live");
      }
      if (message.type === "turn_complete") {
        commitPartial("user");
        commitPartial("assistant");
        knowledgeMap?.clearVoiceHighlight();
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
        showError(msg);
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

function setWorkflowTab(tabName) {
  document.querySelectorAll("[data-workflow-tab]").forEach((btn) => {
    const active = btn.dataset.workflowTab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  const studio = document.querySelector("#workflows-tab-studio");
  const execs = document.querySelector("#workflows-tab-executions");
  if (studio) studio.hidden = tabName !== "studio";
  if (execs) execs.hidden = tabName !== "executions";
  if (tabName === "executions") void loadExecutionHistory();
}

function setFrontlineTab(tabName) {
  document.querySelectorAll("[data-frontline-tab]").forEach((btn) => {
    const active = btn.dataset.frontlineTab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  const casesTab = document.querySelector("#frontline-tab-cases");
  const tasksTab = document.querySelector("#frontline-tab-tasks");
  if (casesTab) casesTab.hidden = tabName !== "cases";
  if (tasksTab) tasksTab.hidden = tabName !== "tasks";
}

function navigateTo(rawView, { pushHash = true } = {}) {
  let view = rawView || "voice";
  let workflowSubtab = null;
  if (view === "overview") view = "dashboard";
  if (view === "frontline") view = "tasks";
  if (view === "executions") {
    view = "workflows";
    workflowSubtab = "executions";
  }

  const links = document.querySelectorAll(".nav-link[data-view], .nav-secondary-btn[data-view]");
  const titleEl = document.querySelector("#page-title");

  links.forEach((l) => l.classList.toggle("active", l.dataset.view === view));
  document.querySelectorAll(".view-section").forEach((sec) => sec.classList.remove("active"));
  const activeSec = document.querySelector(`#view-${view}`);
  if (activeSec) activeSec.classList.add("active");

  if (view === "workflows") setWorkflowTab(workflowSubtab || "studio");
  if (view === "tasks") {
    void loadFrontlineCases();
    void refreshWorkspaceTasks();
  }

  const titles = {
    voice: "Voice Assistant",
    dashboard: "Operational Overview",
    workspaces: "Workspaces & Intelligent Planning",
    workflows: workflowSubtab === "executions" ? "Workflows · Execution History" : "Workflows & DAG Studio",
    integrations: "Integrations",
    knowledge: "Knowledge Base",
    approvals: "Approval Centre",
    tasks: "Frontline Operations",
    settings: "Settings & Diagnostics",
  };
  if (titleEl) titleEl.textContent = titles[view] || "GEVAX";
  if (view === "dashboard") void loadDashboard();
  if (view === "settings") void loadDiagnostics();

  const sidebar = document.querySelector("#app-sidebar");
  const mobileBtn = document.querySelector("#mobile-nav-toggle");
  if (sidebar?.classList.contains("mobile-open")) {
    sidebar.classList.remove("mobile-open");
    mobileBtn?.setAttribute("aria-expanded", "false");
  }

  if (pushHash) {
    const hashTarget = workflowSubtab === "executions" ? "#executions" : view === "dashboard" ? "#overview" : view === "tasks" ? "#frontline" : `#${view}`;
    if (location.hash !== hashTarget) history.pushState(null, "", hashTarget);
  }
}

function initNavigation() {
  document.querySelectorAll(".nav-link[data-view], .nav-secondary-btn[data-view]").forEach((link) => {
    link.addEventListener("click", (e) => {
      e.preventDefault();
      navigateTo(link.dataset.view);
    });
  });
  document.querySelectorAll("[data-jump-view]").forEach((btn) => {
    btn.addEventListener("click", () => navigateTo(btn.dataset.jumpView));
  });
  document.querySelectorAll("[data-workflow-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setWorkflowTab(btn.dataset.workflowTab));
  });
function setKnowledgeTab(tabName) {
  document.querySelectorAll("[data-knowledge-tab]").forEach((btn) => {
    const active = btn.dataset.knowledgeTab === tabName;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  for (const name of ["documents", "search", "mindmaps", "sources"]) {
    const panel = document.querySelector(`#knowledge-tab-${name}`);
    if (panel) panel.hidden = name !== tabName;
  }
  if (tabName === "mindmaps") void loadSavedKnowledgeMaps();
}

async function loadSavedKnowledgeMaps() {
  const listEl = document.querySelector("#kmap-saved-list");
  if (!listEl) return;
  try {
    const maps = await requestIntegration("/v1/knowledge/maps");
    listEl.replaceChildren();
    if (!maps.length) {
      listEl.append(element("p", "hint", "No knowledge maps generated in this workspace yet."));
      return;
    }
    for (const m of maps) {
      const row = element("div", "dash-row");
      const left = document.createElement("div");
      const title = element("strong", "", m.title || m.central_topic || "Knowledge Map");
      const meta = element("p", "hint", `${m.sources?.length || 0} source(s) · ${m.nodes?.length || 0} nodes · ${m.created_at ? new Date(m.created_at).toLocaleString() : ""}`);
      left.append(title, meta);
      const openBtn = element("button", "btn secondary btn-sm", "Open");
      openBtn.type = "button";
      openBtn.addEventListener("click", () => {
        latestKnowledgeMap = m;
        if (knowledgeMap) knowledgeMap.setGraph(m, { progressive: true });
      });
      row.append(left, openBtn);
      listEl.append(row);
    }
  } catch (err) {
    listEl.replaceChildren(element("p", "hint", err.message));
  }
}

  document.querySelectorAll("[data-frontline-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setFrontlineTab(btn.dataset.frontlineTab));
  });
  document.querySelectorAll("[data-knowledge-tab]").forEach((btn) => {
    btn.addEventListener("click", () => setKnowledgeTab(btn.dataset.knowledgeTab));
  });

  const sidebar = document.querySelector("#app-sidebar");
  const collapseBtn = document.querySelector("#sidebar-collapse-btn");
  collapseBtn?.addEventListener("click", () => {
    const collapsed = sidebar.classList.toggle("collapsed");
    collapseBtn.setAttribute("aria-expanded", String(!collapsed));
    collapseBtn.title = collapsed ? "Expand sidebar" : "Collapse sidebar";
  });
  const mobileBtn = document.querySelector("#mobile-nav-toggle");
  mobileBtn?.addEventListener("click", () => {
    const open = sidebar.classList.toggle("mobile-open");
    mobileBtn.setAttribute("aria-expanded", String(open));
  });

  window.addEventListener("hashchange", () => {
    const hashView = location.hash.replace(/^#/, "");
    if (hashView) navigateTo(hashView, { pushHash: false });
  });
  const initial = location.hash.replace(/^#/, "");
  if (initial) navigateTo(initial, { pushHash: false });
}

function applyOnboardingPreferences(prefs) {
  const mode = prefs?.mode || "Assist";
  const purpose = prefs?.purpose || "Workflow Automation";
  const modeEl = document.querySelector("#active-mode-label");
  const topbarMode = document.querySelector("#topbar-mode-text");
  const settingsMode = document.querySelector("#settings-mode-summary");
  if (modeEl) modeEl.textContent = `${mode} Mode`;
  if (topbarMode) topbarMode.textContent = mode;
  if (settingsMode) settingsMode.textContent = `${mode} Mode · ${purpose}`;
}

function initOnboarding() {
  const modal = document.querySelector("#onboarding-modal");
  const savedRaw = localStorage.getItem("gevax:preferences");
  const saved = savedRaw ? JSON.parse(savedRaw) : null;
  applyOnboardingPreferences(saved);

  const openModal = () => {
    if (!modal) return;
    if (saved) {
      if (document.querySelector("#onb-purpose")) document.querySelector("#onb-purpose").value = saved.purpose || "Workflow Automation";
      if (document.querySelector("#onb-mode")) document.querySelector("#onb-mode").value = saved.mode || "Assist";
      if (document.querySelector("#onb-language")) document.querySelector("#onb-language").value = saved.language || "English / Hindi / Hinglish";
      if (document.querySelector("#onb-context")) document.querySelector("#onb-context").value = saved.context || "";
    }
    modal.hidden = false;
  };
  const closeModal = () => { if (modal) modal.hidden = true; };

  document.querySelector("#open-onboarding-btn")?.addEventListener("click", openModal);
  document.querySelector("#settings-open-onboarding")?.addEventListener("click", openModal);
  document.querySelector("#onboarding-close")?.addEventListener("click", closeModal);
  document.querySelector("#onboarding-skip")?.addEventListener("click", () => {
    if (!localStorage.getItem("gevax:preferences")) {
      localStorage.setItem("gevax:preferences", JSON.stringify({ mode: "Assist", purpose: "Workflow Automation", skipped: true }));
    }
    closeModal();
  });
  document.querySelector("#onboarding-save")?.addEventListener("click", () => {
    const prefs = {
      purpose: document.querySelector("#onb-purpose")?.value || "Workflow Automation",
      mode: document.querySelector("#onb-mode")?.value || "Assist",
      language: document.querySelector("#onb-language")?.value || "English / Hindi / Hinglish",
      context: document.querySelector("#onb-context")?.value?.trim() || "",
    };
    localStorage.setItem("gevax:preferences", JSON.stringify(prefs));
    applyOnboardingPreferences(prefs);
    closeModal();
  });
}

// Event Listeners
if (startButton) startButton.addEventListener("click", startSession);
if (stopButton) stopButton.addEventListener("click", stopSession);

document.querySelector("#voice-visualize-knowledge")?.addEventListener("click", async () => {
  navigateTo("knowledge");
  setKnowledgeTab("mindmaps");
  if (latestKnowledgeMap && knowledgeMap) {
    knowledgeMap.setGraph(latestKnowledgeMap, { progressive: true });
  } else if (latestKnowledgeQuery) {
    const qInput = document.querySelector("#kmap-query");
    if (qInput) qInput.value = latestKnowledgeQuery;
    document.querySelector("#kmap-generate")?.click();
  }
});

document.querySelector("#kmap-generate")?.addEventListener("click", async () => {
  const q = document.querySelector("#kmap-query")?.value?.trim();
  const statusEl = document.querySelector("#kmap-status");
  if (!q) {
    if (statusEl) statusEl.textContent = "Enter a topic or question first.";
    return;
  }
  if (statusEl) statusEl.textContent = "Generating…";
  try {
    const graph = await requestIntegration("/v1/knowledge/maps/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: q }),
    });
    latestKnowledgeMap = graph;
    if (knowledgeMap) knowledgeMap.setGraph(graph, { progressive: true });
    if (statusEl) statusEl.textContent = graph.status === "ready" ? "Ready" : "Insufficient Evidence";
    await loadSavedKnowledgeMaps();
  } catch (err) {
    if (statusEl) statusEl.textContent = err.message;
  }
});

document.querySelector("#kmap-refresh")?.addEventListener("click", () => loadSavedKnowledgeMaps());

document.querySelector("#voice-handoff-workflow")?.addEventListener("click", () => {
  navigateTo("workflows");
  setWorkflowTab("studio");
  if (sessionId) void generateWorkflowDraft({ fromVoice: true });
});

document.querySelector("#dash-open-marketplace")?.addEventListener("click", () => {
  navigateTo("integrations");
});
document.querySelector("#dash-open-executions")?.addEventListener("click", () => {
  navigateTo("executions");
});

document.querySelector("#ws-selector")?.addEventListener("change", async (e) => {
  const wsId = e.target.value;
  if (!wsId) return;
  try {
    await fetch(`/v1/workspaces/${encodeURIComponent(wsId)}/switch`, { method: "POST" });
    await refreshAllWorkspaceViews();
  } catch (err) {
    console.error("Workspace switch failed:", err);
  }
});

// Sync Visual DAG Canvas with workflow-editor.js events
window.addEventListener("gevax:workflow-updated", (e) => {
  if (workflowCanvas && e.detail?.definition) {
    workflowCanvas.setDefinition(e.detail.definition);
  }
});
window.addEventListener("gevax:execution-updated", (e) => {
  if (workflowCanvas && e.detail?.definition) {
    workflowCanvas.setDefinition(e.detail.definition, e.detail.execution);
  }
  void loadExecutionHistory();
  void loadDashboard();
});
window.addEventListener("gevax:tasks-updated", () => {
  void refreshWorkspaceTasks();
  void loadDashboard();
});

// Workflow Generation (text, voice transcript, and follow-up refine)
let workflowTurns = [];
let workflowVoiceSessionId = null;
let workflowDraftId = null;
let workflowDraftRevision = null;

async function generateWorkflowDraft({ mode = "generate", fromVoice = false } = {}) {
  const text = workflowInput?.value?.trim() || "";
  if (!fromVoice && !text) {
    if (workflowStatus) {
      workflowStatus.textContent = mode === "refine"
        ? "Enter your answer or follow-up details first."
        : "Enter a workflow request first.";
    }
    return;
  }
  if (fromVoice && !sessionId) {
    if (workflowStatus) workflowStatus.textContent = "Start a voice session first, then click Use latest voice conversation.";
    return;
  }

  if (mode === "refine") {
    workflowTurns.push({ role: "user", text });
  } else if (fromVoice) {
    workflowVoiceSessionId = sessionId;
    workflowDraftId = null;
    workflowDraftRevision = null;
    workflowTurns = text ? [{ role: "user", text }] : [];
  } else {
    workflowVoiceSessionId = null;
    workflowDraftId = null;
    workflowDraftRevision = null;
    workflowTurns = [{ role: "user", text }];
  }

  if (workflowStatus) workflowStatus.textContent = "Analyzing intent and generating DAG…";
  if (workflowQuestion) workflowQuestion.textContent = "";
  try {
    const body = { schema_version: "v1" };
    if (workflowVoiceSessionId) body.voice_session_id = workflowVoiceSessionId;
    if (workflowTurns.length) body.turns = workflowTurns;
    if (workflowDraftId && mode === "refine") {
      body.workflow_id = workflowDraftId;
      body.expected_revision = workflowDraftRevision;
    }
    const res = await fetch("/v1/workflows/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Generation failed.");

    const question = data.clarification_question || data.clarifying_question;
    if (question) {
      if (workflowStatus) workflowStatus.textContent = "Clarification needed — type your answer above and click Refine with follow-up.";
      if (workflowQuestion) workflowQuestion.textContent = question;
      workflowTurns.push({ role: "assistant", text: question });
      if (workflowRefineButton) workflowRefineButton.disabled = false;
      if (workflowInput) workflowInput.value = "";
    } else {
      if (workflowStatus) workflowStatus.textContent = data.workflow ? "Draft generated & validated" : "Draft response ready";
      if (workflowRefineButton) workflowRefineButton.disabled = !data.workflow;
    }

    if (workflowKnowledgeStatus && Array.isArray(data.knowledge_sources)) {
      workflowKnowledgeStatus.textContent = data.knowledge_sources.length
        ? `Grounded with ${data.knowledge_sources.length} workspace document passage(s).`
        : "";
      if (workflowKnowledgeSources) renderKnowledgeSources(workflowKnowledgeSources, data.knowledge_sources);
    }

    if (data.workflow) {
      workflowDraftId = data.workflow.id || null;
      workflowDraftRevision = data.workflow.revision ?? null;
      if (workflowCanvas) workflowCanvas.setDefinition(data.workflow);
      if (workflowResult) {
        workflowResult.textContent = JSON.stringify(sanitizeValue(data.workflow), null, 2);
        workflowResult.hidden = false;
      }
      window.dispatchEvent(new CustomEvent("gevax:workflow", { detail: data.workflow }));
    }
  } catch (err) {
    if (workflowStatus) workflowStatus.textContent = err.message;
  }
}

if (workflowGenerateButton) workflowGenerateButton.addEventListener("click", () => generateWorkflowDraft());
if (workflowVoiceButton) workflowVoiceButton.addEventListener("click", () => generateWorkflowDraft({ fromVoice: true }));
if (workflowRefineButton) workflowRefineButton.addEventListener("click", () => generateWorkflowDraft({ mode: "refine" }));

// Marketplace filters & refresh
function applyIntegrationFilters() {
  const query = (integrationSearch?.value || "").trim().toLowerCase();
  const cat = integrationCategory?.value || "all";
  document.querySelectorAll("#integrations-list .integration-card").forEach((card) => {
    const matchesCat = cat === "all" || card.dataset.category === cat;
    const matchesText = !query || card.textContent.toLowerCase().includes(query);
    card.style.display = matchesCat && matchesText ? "" : "none";
  });
}
integrationSearch?.addEventListener("input", applyIntegrationFilters);
integrationCategory?.addEventListener("change", applyIntegrationFilters);
document.querySelector("#integrations-refresh")?.addEventListener("click", () => loadIntegrationStatus());

// Knowledge Base upload, refresh & search
document.querySelector("#knowledge-refresh")?.addEventListener("click", () => loadKnowledgeDocuments());
document.querySelector("#knowledge-upload")?.addEventListener("click", async () => {
  const fileInput = document.querySelector("#knowledge-file");
  const titleInput = document.querySelector("#knowledge-title");
  const file = fileInput?.files?.[0];
  if (!file) {
    if (knowledgeStatus) knowledgeStatus.textContent = "Choose a .pdf, .docx, .txt, or .md file first.";
    return;
  }
  if (knowledgeStatus) knowledgeStatus.textContent = "Uploading and indexing document…";
  try {
    const headers = {
      "Content-Type": file.type || "application/octet-stream",
      "X-File-Name": encodeURIComponent(file.name),
    };
    if (titleInput?.value?.trim()) {
      headers["X-Document-Title"] = encodeURIComponent(titleInput.value.trim());
    }
    await requestIntegration("/v1/knowledge/documents/upload", {
      method: "POST",
      headers,
      body: file,
    });
    if (fileInput) fileInput.value = "";
    if (titleInput) titleInput.value = "";
    await loadKnowledgeDocuments();
    await loadDashboard();
  } catch (err) {
    if (knowledgeStatus) knowledgeStatus.textContent = err.message;
  }
});

document.querySelector("#knowledge-search")?.addEventListener("click", async () => {
  const q = document.querySelector("#knowledge-query")?.value?.trim();
  if (!q) return;
  if (knowledgeSearchStatus) knowledgeSearchStatus.textContent = "Searching workspace knowledge…";
  try {
    const data = await requestIntegration(`/v1/knowledge/search?q=${encodeURIComponent(q)}`);
    const results = data.results || [];
    if (knowledgeSearchStatus) {
      knowledgeSearchStatus.textContent = results.length
        ? `Found ${results.length} matching passage(s).`
        : "No matching passages found in this workspace.";
    }
    if (knowledgeSearchResults) renderKnowledgeSources(knowledgeSearchResults, results);
  } catch (err) {
    if (knowledgeSearchStatus) knowledgeSearchStatus.textContent = err.message;
  }
});

// Tasks, Frontline Cases & Executions refresh
async function loadFrontlineCases() {
  const listEl = document.querySelector("#cases-list");
  const statusEl = document.querySelector("#cases-status");
  if (!listEl) return;
  try {
    const cases = await requestIntegration("/v1/cases");
    listEl.innerHTML = "";
    if (!cases.length) {
      const li = document.createElement("li");
      li.className = "hint";
      li.textContent = "No frontline cases logged in this workspace yet.";
      listEl.appendChild(li);
      return;
    }
    cases.forEach((c) => {
      const li = document.createElement("li");
      li.className = "task-item";
      li.style.padding = "10px 0";
      li.style.borderBottom = "1px solid rgba(255,255,255,0.08)";
      const header = document.createElement("div");
      header.style.display = "flex";
      header.style.justifyContent = "space-between";
      header.style.alignItems = "center";
      header.style.gap = "8px";
      const title = document.createElement("strong");
      title.textContent = `[${c.priority}] ${c.title} (${c.customer_ref})`;
      const badge = document.createElement("span");
      badge.className = `status-badge ${c.status === "escalated" ? "warn" : "ok"}`;
      badge.textContent = c.status === "escalated"
        ? `escalated${c.notification_status ? ` · slack: ${c.notification_status}` : ""}`
        : "open";
      header.append(title, badge);
      const summary = document.createElement("p");
      summary.className = "hint";
      summary.style.margin = "4px 0 6px";
      summary.textContent = c.escalation_note ? `${c.summary} — Escalation: ${c.escalation_note}` : c.summary;
      li.append(header, summary);
      if (c.status !== "escalated") {
        const escBtn = document.createElement("button");
        escBtn.className = "btn secondary";
        escBtn.textContent = "Escalate to Supervisor";
        escBtn.addEventListener("click", async () => {
          escBtn.disabled = true;
          try {
            await requestIntegration(`/v1/cases/${encodeURIComponent(c.id)}/escalate`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ escalation_note: `Escalated from Frontline Queue: ${c.summary}`, notify_slack: false }),
            });
            await loadFrontlineCases();
          } catch (err) {
            if (statusEl) statusEl.textContent = err.message;
            escBtn.disabled = false;
          }
        });
        li.appendChild(escBtn);
      }
      listEl.appendChild(li);
    });
  } catch (err) {
    if (statusEl) statusEl.textContent = err.message;
  }
}

document.querySelector("#case-create")?.addEventListener("click", async () => {
  const customer = document.querySelector("#case-customer")?.value?.trim();
  const title = document.querySelector("#case-title")?.value?.trim();
  const priority = document.querySelector("#case-priority")?.value || "P2";
  const summary = document.querySelector("#case-summary")?.value?.trim();
  const statusEl = document.querySelector("#cases-status");
  if (!customer || !title || !summary) {
    if (statusEl) statusEl.textContent = "Enter customer/site, title, and summary.";
    return;
  }
  try {
    await requestIntegration("/v1/cases", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ customer_ref: customer, title, priority, summary, voice_session_id: sessionId || null }),
    });
    if (document.querySelector("#case-title")) document.querySelector("#case-title").value = "";
    if (document.querySelector("#case-summary")) document.querySelector("#case-summary").value = "";
    if (statusEl) statusEl.textContent = "Frontline case logged and linked to workspace task.";
    await Promise.all([loadFrontlineCases(), refreshWorkspaceTasks()]);
  } catch (err) {
    if (statusEl) statusEl.textContent = err.message;
  }
});

document.querySelector("#cases-refresh")?.addEventListener("click", () => loadFrontlineCases());
document.querySelector("#tasks-refresh")?.addEventListener("click", () => {
  void refreshWorkspaceTasks();
  void loadFrontlineCases();
});
document.querySelector("#workflow-history")?.addEventListener("click", () => loadExecutionHistory());

function initLanding() {
  const landing = document.querySelector("#gevax-landing");
  if (!landing) return;
  const logoMount = document.querySelector("#landing-logo");
  if (logoMount) logoMount.innerHTML = getLogo("gevax", 26);

  if (sessionStorage.getItem("gevax:entered") === "1" || location.hash) {
    landing.hidden = true;
    return;
  }

  // Lightweight 3D Obsidian Geometric Cube (Resend-inspired, stops on enter)
  let cubeRaf = null;
  let renderer = null;
  const cubeHost = document.querySelector("#landing-3d-cube");
  if (cubeHost && !window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) {
    try {
      const w = cubeHost.clientWidth || 380;
      const h = cubeHost.clientHeight || 340;
      const scene = new THREE.Scene();
      const camera = new THREE.PerspectiveCamera(36, w / h, 0.1, 100);
      camera.position.set(0, 0.3, 6.2);
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
      renderer.setSize(w, h);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      cubeHost.replaceChildren(renderer.domElement);

      const group = new THREE.Group();
      const geo = new THREE.BoxGeometry(0.68, 0.68, 0.68);
      const mat = new THREE.MeshStandardMaterial({
        color: 0x0b0b10,
        metalness: 0.88,
        roughness: 0.18,
      });
      const edgeMat = new THREE.LineBasicMaterial({ color: 0x3b82f6, transparent: true, opacity: 0.25 });
      const edgeGeo = new THREE.EdgesGeometry(geo);
      for (let x = -1; x <= 1; x++) {
        for (let y = -1; y <= 1; y++) {
          for (let z = -1; z <= 1; z++) {
            const cubie = new THREE.Mesh(geo, mat);
            cubie.position.set(x * 0.74, y * 0.74, z * 0.74);
            cubie.add(new THREE.LineSegments(edgeGeo, edgeMat));
            group.add(cubie);
          }
        }
      }
      group.rotation.set(0.42, -0.58, 0.14);
      scene.add(group);

      const key = new THREE.DirectionalLight(0xffffff, 2.8);
      key.position.set(4, 6, 5);
      const rimCyan = new THREE.PointLight(0x06b6d4, 5.5, 14);
      rimCyan.position.set(-4, 2, 3);
      const rimViolet = new THREE.PointLight(0x7c3aed, 4.5, 14);
      rimViolet.position.set(3, -3, 2);
      scene.add(key, rimCyan, rimViolet);

      const spin = () => {
        cubeRaf = requestAnimationFrame(spin);
        group.rotation.y += 0.0045;
        group.rotation.x += 0.0018;
        renderer.render(scene, camera);
      };
      spin();
    } catch { /* fallback cleanly if WebGL unavailable */ }
  }

  const enter = async (targetView) => {
    await ensureDemoSession();
    sessionStorage.setItem("gevax:entered", "1");
    if (cubeRaf) cancelAnimationFrame(cubeRaf);
    renderer?.dispose();
    landing.hidden = true;
    navigateTo(targetView || "voice");
  };

  document.querySelector("#landing-try-voice")?.addEventListener("click", () => enter("voice"));
  document.querySelector("#landing-cta-voice")?.addEventListener("click", () => enter("voice"));
  document.querySelector("#landing-enter-overview")?.addEventListener("click", () => enter("dashboard"));
  document.querySelector("#landing-cta-workflows")?.addEventListener("click", () => enter("workflows"));
  document.querySelector("#landing-nav-voice")?.addEventListener("click", () => enter("voice"));
  document.querySelector("#landing-nav-knowledge")?.addEventListener("click", () => enter("knowledge"));
  document.querySelector("#landing-nav-workflows")?.addEventListener("click", () => enter("workflows"));
  document.querySelector("#landing-nav-frontline")?.addEventListener("click", () => enter("tasks"));
}

async function ensureDemoSession() {
  try {
    await fetch("/v1/auth/demo-session", {
      method: "POST",
      credentials: "same-origin",
    });
  } catch { /* ignore network errors; local loopback still works without cookie */ }
}

// Startup Initialization
document.addEventListener("DOMContentLoaded", async () => {
  initLanding();
  initNavigation();
  initOnboarding();
  const kmapMount = document.querySelector("#kmap-mount");
  const kmapInspector = document.querySelector("#kmap-inspector");
  if (kmapMount) knowledgeMap = new KnowledgeMap(kmapMount, kmapInspector);
  await ensureDemoSession();
  await refreshAllWorkspaceViews();
  await loadFrontlineCases();
  initWorkflowEditor();
});
