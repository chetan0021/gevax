/**
 * GEVAX Workspace Management & Intelligent Planning
 * Truthful workspace overview + capability-aware planning + real DB verification.
 */

import { getLogo } from "/assets/logos.js";

export class WorkspacePlanner {
  constructor({ container, onWorkspaceCreated, onWorkspaceSwitched }) {
    this.container = container;
    this.onWorkspaceCreated = onWorkspaceCreated;
    this.onWorkspaceSwitched = onWorkspaceSwitched;
    this.planData = null;
    this.workspaces = [];
    this.isExecuting = false;

    this.renderShell();
    this.refreshWorkspaces();
  }

  escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async refreshWorkspaces() {
    try {
      const res = await fetch("/v1/workspaces");
      if (!res.ok) return;
      this.workspaces = await res.json();
      this.renderWorkspaceOverview();
    } catch (err) {
      console.error("Failed to load workspaces:", err);
    }
  }

  renderShell() {
    this.container.innerHTML = `
      <div class="ws-overview-section card" id="ws-overview-card">
        <div class="conversation-heading">
          <h3>Active Workspace Overview</h3>
          <span class="badge configured" id="ws-active-badge">Active</span>
        </div>
        <div id="ws-overview-body" class="ws-overview-body">
          <p class="hint">Loading workspaces…</p>
        </div>
      </div>

      <div class="ws-planner-shell card">
        <div class="ws-planner-header">
          <div class="ws-planner-badge">Intelligent Setup</div>
          <h3>Create an Enterprise Workspace</h3>
          <p class="lede">Describe the operational purpose of this workspace. GEVAX checks actually connected capabilities, builds a setup plan, and verifies database persistence.</p>
        </div>

        <form id="ws-plan-form" class="ws-plan-form">
          <label for="ws-plan-input" class="sr-only">Workspace Request</label>
          <div class="ws-input-row">
            <input
              id="ws-plan-input"
              type="text"
              maxlength="160"
              placeholder="e.g. Create a workspace for customer support operations"
              value="Customer Support Operations"
              required
            />
            <button id="ws-plan-submit" type="submit" class="btn primary">
              Plan Setup
            </button>
          </div>
          <div class="ws-quick-presets">
            <span class="hint">Presets:</span>
            <button type="button" class="preset-btn" data-req="Customer Support Operations">Customer Support</button>
            <button type="button" class="preset-btn" data-req="Incident Response & Reliability">Incident Response</button>
            <button type="button" class="preset-btn" data-req="Executive Workflow Automation">Executive Automation</button>
          </div>
        </form>

        <div id="ws-plan-stage" class="ws-plan-stage" hidden></div>
      </div>
    `;

    const form = this.container.querySelector("#ws-plan-form");
    const input = this.container.querySelector("#ws-plan-input");

    this.container.querySelectorAll(".preset-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        input.value = btn.dataset.req;
        form.requestSubmit();
      });
    });

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const prompt = input.value.trim();
      if (!prompt) return;
      await this.startPlanning(prompt);
    });
  }

  renderWorkspaceOverview() {
    const body = this.container.querySelector("#ws-overview-body");
    if (!body) return;
    if (!this.workspaces.length) {
      body.innerHTML = `<p class="hint">No workspaces found.</p>`;
      return;
    }

    const current = this.workspaces.find((w) => w.is_current) || this.workspaces[0];
    body.innerHTML = `
      <div class="ws-current-meta">
        <div>
          <div class="ws-current-name">${this.escapeHtml(current.name)}</div>
          <div class="hint">Created ${new Date(current.created_at).toLocaleString()} · Tenant-isolated workspace</div>
        </div>
        <span class="badge configured">Current</span>
      </div>
      <div class="ws-list-grid">
        ${this.workspaces
          .map(
            (ws) => `
          <div class="ws-list-item ${ws.is_current ? "current" : ""}">
            <div>
              <strong>${this.escapeHtml(ws.name)}</strong>
              <div class="hint">${new Date(ws.created_at).toLocaleDateString()}</div>
            </div>
            ${
              ws.is_current
                ? `<span class="badge configured">Open</span>`
                : `<button type="button" class="btn secondary ws-switch-btn" data-ws-id="${this.escapeHtml(ws.id)}">Switch</button>`
            }
          </div>
        `
          )
          .join("")}
      </div>
    `;

    body.querySelectorAll(".ws-switch-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        btn.textContent = "Switching…";
        try {
          const res = await fetch(`/v1/workspaces/${encodeURIComponent(btn.dataset.wsId)}/switch`, { method: "POST" });
          if (res.ok) {
            await this.refreshWorkspaces();
            if (this.onWorkspaceSwitched) await this.onWorkspaceSwitched(btn.dataset.wsId);
          }
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  async startPlanning(requestText) {
    const stageContainer = this.container.querySelector("#ws-plan-stage");
    stageContainer.hidden = false;
    stageContainer.innerHTML = `
      <div class="ws-loading-state">
        <div class="spinner"></div>
        <p>Checking available capabilities and preparing workspace plan…</p>
      </div>
    `;

    try {
      const res = await fetch("/v1/workspaces/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request: requestText }),
      });
      if (!res.ok) throw new Error("Could not formulate workspace setup plan.");
      this.planData = await res.json();
      this.renderPlanOverview(this.planData);
    } catch (err) {
      stageContainer.innerHTML = `<div class="alert error">${this.escapeHtml(err.message)}</div>`;
    }
  }

  renderPlanOverview(data) {
    const stageContainer = this.container.querySelector("#ws-plan-stage");
    const unavailable = Array.isArray(data.unavailable_capabilities) ? data.unavailable_capabilities : [];

    stageContainer.innerHTML = `
      <div class="ws-plan-overview">
        <div class="ws-overview-card">
          <div class="ws-overview-meta">
            <span class="eyebrow">Proposed Workspace Plan</span>
            <h4>${this.escapeHtml(data.workspace_name)}</h4>
            <p class="hint">${this.escapeHtml(data.stated_purpose)}</p>
          </div>

          <div class="ws-requirements-grid">
            <div class="req-box">
              <span class="req-label">Requirements</span>
              <ul>
                ${data.identified_requirements.map((r) => `<li><span class="bullet"></span>${this.escapeHtml(r)}</li>`).join("")}
              </ul>
            </div>
            <div class="req-box">
              <span class="req-label">Usable Capabilities (Verified)</span>
              <ul>
                ${data.selected_capabilities
                  .map(
                    (c) => `
                  <li class="ws-cap-row">
                    <span class="ws-cap-logo">${getLogo(c.provider, 16)}</span>
                    <span>${this.escapeHtml(c.display_name)}</span>
                    <span class="badge configured">${this.escapeHtml(c.status || "available")}</span>
                  </li>
                `
                  )
                  .join("")}
              </ul>
            </div>
          </div>

          ${
            unavailable.length
              ? `
            <div class="req-box ws-unavailable-box">
              <span class="req-label">Unavailable / Not Configured (Excluded from Plan)</span>
              <div class="ws-unavailable-chips">
                ${unavailable
                  .map(
                    (u) => `
                  <span class="ws-unavail-chip" title="${this.escapeHtml(u.reason)}">
                    ${getLogo(u.provider, 14)}
                    <span>${this.escapeHtml(u.display_name)}</span>
                    <span class="hint">(${this.escapeHtml(u.status.replaceAll("_", " "))})</span>
                  </span>
                `
                  )
                  .join("")}
              </div>
            </div>
          `
              : ""
          }
        </div>

        <div class="ws-flow-header">
          <h5>Provisioning Pipeline</h5>
          <span class="hint">Driven by actual backend creation and database verification</span>
        </div>

        <div class="ws-flow-diagram" id="ws-flow-diagram">
          ${data.stages
            .map((stage, idx) => {
              const isDone = stage.status === "completed";
              return `
            <div class="ws-flow-node ${isDone ? "completed" : ""}" id="flow-node-${stage.id}" data-idx="${idx}">
              <div class="node-icon">
                <span class="node-num ${isDone ? "hidden" : ""}">${idx + 1}</span>
                <span class="node-spinner hidden"></span>
                <span class="node-check ${isDone ? "" : "hidden"}">✓</span>
              </div>
              <div class="node-content">
                <span class="node-title">${this.escapeHtml(stage.label)}</span>
                <span class="node-status-text">${isDone ? "Completed" : "Pending"}</span>
              </div>
            </div>
            ${idx < data.stages.length - 1 ? `<div class="ws-flow-edge ${isDone ? "completed" : ""}" id="flow-edge-${idx}"></div>` : ""}
          `;
            })
            .join("")}
        </div>

        <div class="ws-action-bar">
          <button id="ws-execute-btn" class="btn primary">
            Create & Verify Workspace
          </button>
        </div>
      </div>
    `;

    stageContainer.querySelector("#ws-execute-btn").addEventListener("click", () => {
      this.executePlan();
    });
  }

  setStageState(stageId, state, statusText) {
    const nodeEl = this.container.querySelector(`#flow-node-${stageId}`);
    if (!nodeEl) return;
    nodeEl.classList.remove("active", "completed", "failed");
    if (state) nodeEl.classList.add(state);
    const num = nodeEl.querySelector(".node-num");
    const spin = nodeEl.querySelector(".node-spinner");
    const chk = nodeEl.querySelector(".node-check");
    if (num) num.classList.toggle("hidden", state === "active" || state === "completed");
    if (spin) spin.classList.toggle("hidden", state !== "active");
    if (chk) chk.classList.toggle("hidden", state !== "completed");
    const textEl = nodeEl.querySelector(".node-status-text");
    if (textEl) textEl.textContent = statusText;
  }

  async executePlan() {
    if (this.isExecuting) return;
    this.isExecuting = true;

    const btn = this.container.querySelector("#ws-execute-btn");
    btn.disabled = true;
    btn.textContent = "Creating Workspace…";

    try {
      // Step 1: Real backend POST /v1/workspaces
      this.setStageState("create_ws", "active", "Persisting to database…");
      const createRes = await fetch("/v1/workspaces", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: this.planData.workspace_name,
          purpose: this.planData.stated_purpose,
        }),
      });
      if (!createRes.ok) {
        const errBody = await createRes.json().catch(() => ({}));
        throw new Error(errBody.detail || "Database failed to create workspace.");
      }
      this.createdWorkspace = await createRes.json();
      this.setStageState(
        "create_ws",
        "completed",
        this.createdWorkspace.already_existed ? "Existing record reused (idempotent)" : "Created in PostgreSQL"
      );
      const edge1 = this.container.querySelector("#flow-edge-1");
      if (edge1) edge1.classList.add("completed");

      // Step 2: Real backend GET /v1/workspaces verification
      this.setStageState("verify_db", "active", "Verifying persisted record…");
      const checkRes = await fetch("/v1/workspaces");
      if (!checkRes.ok) throw new Error("Failed to verify workspace persistence.");
      const list = await checkRes.json();
      const found = list.find((w) => w.id === this.createdWorkspace.id || w.name === this.planData.workspace_name);
      if (!found) throw new Error("Workspace record could not be verified.");
      this.setStageState("verify_db", "completed", "Verified in database");
      const edge2 = this.container.querySelector("#flow-edge-2");
      if (edge2) edge2.classList.add("completed");

      // Step 3: Ready
      this.setStageState("ready", "completed", "Ready to open");
      await this.refreshWorkspaces();
      this.renderCompletedState();
    } catch (err) {
      this.setStageState("create_ws", "failed", err.message);
      btn.disabled = false;
      btn.textContent = "Retry Setup";
    } finally {
      this.isExecuting = false;
    }
  }

  renderCompletedState() {
    const stageContainer = this.container.querySelector("#ws-plan-stage");
    const ws = this.createdWorkspace;

    stageContainer.innerHTML = `
      <div class="ws-complete-card">
        <div class="ws-complete-badge">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#10B981" stroke-width="2.5"><polyline points="20 6 9 17 4 12"/></svg>
        </div>
        <h4>${ws.already_existed ? "Workspace Already Exists" : "Workspace Provisioned & Verified"}</h4>
        <p class="lede"><strong>${this.escapeHtml(ws.name)}</strong> is persisted in the database with isolated boundaries.</p>

        <div class="ws-complete-details">
          <div class="detail-item"><span class="label">Status:</span> <span class="badge configured">Active</span></div>
          <div class="detail-item"><span class="label">Created:</span> <span>${new Date(ws.created_at).toLocaleString()}</span></div>
        </div>

        <div class="ws-complete-actions">
          <button id="ws-open-new-btn" class="btn primary">
            Open ${this.escapeHtml(ws.name)}
          </button>
          <button id="ws-reset-btn" class="btn secondary">
            Create Another
          </button>
        </div>
      </div>
    `;

    stageContainer.querySelector("#ws-open-new-btn").addEventListener("click", async () => {
      try {
        await fetch(`/v1/workspaces/${encodeURIComponent(ws.id)}/switch`, { method: "POST" });
        await this.refreshWorkspaces();
        if (this.onWorkspaceCreated) await this.onWorkspaceCreated(ws);
      } catch (err) {
        console.error("Failed to switch workspace:", err);
      }
    });

    stageContainer.querySelector("#ws-reset-btn").addEventListener("click", () => {
      stageContainer.hidden = true;
      stageContainer.innerHTML = "";
    });
  }
}
