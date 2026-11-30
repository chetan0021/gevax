/**
 * GEVAX Intelligent Workspace Creation Planner
 * Interactive animated graph showing the setup plan and actual database execution.
 */

export class WorkspacePlanner {
  constructor({ container, onWorkspaceCreated }) {
    this.container = container;
    this.onWorkspaceCreated = onWorkspaceCreated;
    this.planData = null;
    this.currentStageIndex = 0;
    this.isExecuting = false;

    this.renderInitial();
  }

  renderInitial() {
    this.container.innerHTML = `
      <div class="ws-planner-shell">
        <div class="ws-planner-header">
          <div class="ws-planner-badge">Intelligent Setup</div>
          <h3>Create an Enterprise Workspace</h3>
          <p class="lede">Describe the operational purpose of this workspace. GEVAX will structure requirements, isolate data, and provision capabilities.</p>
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
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M5 12h14M12 5l7 7-7 7"/></svg>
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

  async startPlanning(requestText) {
    const stageContainer = this.container.querySelector("#ws-plan-stage");
    stageContainer.hidden = false;
    stageContainer.innerHTML = `
      <div class="ws-loading-state">
        <div class="spinner"></div>
        <p>Analyzing requirements and preparing workspace architecture...</p>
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
      stageContainer.innerHTML = `<div class="alert error">${err.message}</div>`;
    }
  }

  renderPlanOverview(data) {
    const stageContainer = this.container.querySelector("#ws-plan-stage");
    stageContainer.innerHTML = `
      <div class="ws-plan-overview">
        <div class="ws-overview-card">
          <div class="ws-overview-meta">
            <span class="eyebrow">Planned Workspace</span>
            <h4>${data.workspace_name}</h4>
            <p class="hint">${data.stated_purpose}</p>
          </div>

          <div class="ws-requirements-grid">
            <div class="req-box">
              <span class="req-label">Requirements</span>
              <ul>
                ${data.identified_requirements.map((r) => `<li><span class="bullet"></span>${r}</li>`).join("")}
              </ul>
            </div>
            <div class="req-box">
              <span class="req-label">Provisioned Capabilities</span>
              <ul>
                ${data.selected_capabilities.map((c) => `<li><span class="tag-pill">${c.provider}</span>${c.display_name}</li>`).join("")}
              </ul>
            </div>
          </div>
        </div>

        <div class="ws-flow-header">
          <h5>Execution Pipeline</h5>
          <span class="hint">Real-time database and policy provisioning</span>
        </div>

        <div class="ws-flow-diagram" id="ws-flow-diagram">
          ${data.stages.map((stage, idx) => `
            <div class="ws-flow-node" id="flow-node-${stage.id}" data-idx="${idx}">
              <div class="node-icon">
                <span class="node-num">${idx + 1}</span>
                <span class="node-spinner hidden"></span>
                <span class="node-check hidden">✓</span>
              </div>
              <div class="node-content">
                <span class="node-title">${stage.label}</span>
                <span class="node-status-text">Pending</span>
              </div>
            </div>
            ${idx < data.stages.length - 1 ? `<div class="ws-flow-edge" id="flow-edge-${idx}"></div>` : ""}
          `).join("")}
        </div>

        <div class="ws-action-bar">
          <button id="ws-execute-btn" class="btn primary">
            Execute Provisioning Plan
          </button>
        </div>
      </div>
    `;

    stageContainer.querySelector("#ws-execute-btn").addEventListener("click", () => {
      this.executePlan();
    });
  }

  async executePlan() {
    if (this.isExecuting) return;
    this.isExecuting = true;

    const btn = this.container.querySelector("#ws-execute-btn");
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner-sm"></span> Provisioning...`;

    const stages = this.planData.stages;

    for (let i = 0; i < stages.length; i++) {
      const stage = stages[i];
      const nodeEl = this.container.querySelector(`#flow-node-${stage.id}`);
      const edgeEl = this.container.querySelector(`#flow-edge-${i - 1}`);

      if (edgeEl) edgeEl.classList.add("completed");
      nodeEl.classList.add("active");
      nodeEl.querySelector(".node-num").classList.add("hidden");
      nodeEl.querySelector(".node-spinner").classList.remove("hidden");
      nodeEl.querySelector(".node-status-text").textContent = "Executing...";

      // Actual backend operations on specific stages
      if (stage.id === "create_ws") {
        try {
          const createRes = await fetch("/v1/workspaces", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              name: this.planData.workspace_name,
              purpose: this.planData.stated_purpose,
            }),
          });
          if (!createRes.ok) throw new Error("Database failed to provision workspace.");
          this.createdWorkspace = await createRes.json();
        } catch (err) {
          nodeEl.classList.remove("active");
          nodeEl.classList.add("failed");
          nodeEl.querySelector(".node-spinner").classList.add("hidden");
          nodeEl.querySelector(".node-status-text").textContent = "Failed: " + err.message;
          btn.disabled = false;
          btn.textContent = "Retry Setup";
          this.isExecuting = false;
          return;
        }
      } else if (stage.id === "verify_db") {
        // Query database to ensure record exists
        const checkRes = await fetch("/v1/workspaces");
        const list = await checkRes.json();
        const found = list.some((w) => w.name === this.planData.workspace_name);
        if (!found) throw new Error("Workspace record verification failed.");
      } else {
        // Smooth visual pacing for operational steps
        await new Promise((r) => setTimeout(r, 450));
      }

      // Mark stage completed
      nodeEl.classList.remove("active");
      nodeEl.classList.add("completed");
      nodeEl.querySelector(".node-spinner").classList.add("hidden");
      nodeEl.querySelector(".node-check").classList.remove("hidden");
      nodeEl.querySelector(".node-status-text").textContent = "Completed";
    }

    const lastEdge = this.container.querySelector(`#flow-edge-${stages.length - 2}`);
    if (lastEdge) lastEdge.classList.add("completed");

    this.renderCompletedState();
  }

  renderCompletedState() {
    const stageContainer = this.container.querySelector("#ws-plan-stage");
    const ws = this.createdWorkspace;

    stageContainer.innerHTML = `
      <div class="ws-complete-card">
        <div class="ws-complete-badge">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#10B981" stroke-width="2.5"><polyline points="20 6 9 17 4 12"/></svg>
        </div>
        <h4>Workspace Provisioned Successfully</h4>
        <p class="lede"><strong>${ws.name}</strong> is live with dedicated tenant boundaries, audit trails, and capability connectors.</p>
        
        <div class="ws-complete-details">
          <div class="detail-item"><span class="label">Workspace ID:</span> <code>${ws.id}</code></div>
          <div class="detail-item"><span class="label">Status:</span> <span class="badge configured">Active</span></div>
          <div class="detail-item"><span class="label">Created At:</span> <span>${new Date(ws.created_at).toLocaleString()}</span></div>
        </div>

        <div class="ws-complete-actions">
          <button id="ws-open-new-btn" class="btn primary">
            Open ${ws.name}
          </button>
          <button id="ws-reset-btn" class="btn secondary">
            Create Another
          </button>
        </div>
      </div>
    `;

    stageContainer.querySelector("#ws-open-new-btn").addEventListener("click", async () => {
      try {
        await fetch(`/v1/workspaces/${ws.id}/switch`, { method: "POST" });
        if (this.onWorkspaceCreated) this.onWorkspaceCreated(ws);
      } catch (err) {
        console.error("Failed to switch workspace:", err);
      }
    });

    stageContainer.querySelector("#ws-reset-btn").addEventListener("click", () => {
      this.renderInitial();
    });
  }
}
