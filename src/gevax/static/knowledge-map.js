/**
 * GEVAX Live Knowledge Mapping — Interactive Progressive SVG Mind Map
 * Renders evidence-grounded nodes and animated connections incrementally.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

const TYPE_META = {
  central_topic: { tag: "Central Topic", accent: "#3B82F6" },
  cause: { tag: "Cause", accent: "#F59E0B" },
  symptom: { tag: "Symptom", accent: "#06B6D4" },
  procedure: { tag: "Procedure", accent: "#3B82F6" },
  recommendation: { tag: "Recommendation", accent: "#10B981" },
  warning: { tag: "Warning / Rule", accent: "#F59E0B" },
  supporting_evidence: { tag: "Evidence", accent: "#8B5CF6" },
  source_document: { tag: "Source Doc", accent: "#06B6D4" },
  concept: { tag: "Concept", accent: "#6366F1" },
};

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return el;
}

export class KnowledgeMap {
  constructor(mountEl, inspectorEl) {
    this.mountEl = mountEl;
    this.inspectorEl = inspectorEl;
    this.graph = null;
    this.positions = new Map();
    this.visibleNodes = new Set();
    this.visibleEdges = new Set();
    this.collapsedNodes = new Set();
    this.selectedNodeId = null;
    this.activeVoiceNodeId = null;
    this.searchTerm = "";
    this.pan = { x: 0, y: 0 };
    this.zoom = 1;
    this.timers = [];
    this.reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches || false;
    this._buildShell();
  }

  _buildShell() {
    if (!this.mountEl) return;
    this.mountEl.replaceChildren();

    this.toolbar = document.createElement("div");
    this.toolbar.className = "kmap-toolbar";
    this.toolbar.innerHTML = `
      <input type="search" class="form-input kmap-search" placeholder="Search concepts or sources..." aria-label="Search knowledge map nodes" />
      <div class="kmap-btn-group">
        <button type="button" class="btn secondary btn-sm" data-kmap-act="zoom-in" title="Zoom in">+</button>
        <button type="button" class="btn secondary btn-sm" data-kmap-act="zoom-out" title="Zoom out">−</button>
        <button type="button" class="btn secondary btn-sm" data-kmap-act="fit">Fit</button>
        <button type="button" class="btn secondary btn-sm" data-kmap-act="center">Center</button>
        <button type="button" class="btn secondary btn-sm" data-kmap-act="reset">Reset Layout</button>
      </div>
    `;
    this.mountEl.append(this.toolbar);

    this.canvasWrap = document.createElement("div");
    this.canvasWrap.className = "kmap-canvas-wrap";
    this.svg = svgEl("svg", { class: "kmap-svg", viewBox: "-520 -340 1040 680" });
    this.viewport = svgEl("g", { class: "kmap-viewport" });
    this.edgeLayer = svgEl("g", { class: "kmap-edges" });
    this.nodeLayer = svgEl("g", { class: "kmap-nodes" });
    this.viewport.append(this.edgeLayer, this.nodeLayer);
    this.svg.append(this.viewport);
    this.canvasWrap.append(this.svg);

    this.emptyState = document.createElement("div");
    this.emptyState.className = "kmap-empty";
    this.emptyState.textContent = "Ask a question in Voice Assistant or enter a topic above to generate a live knowledge map.";
    this.canvasWrap.append(this.emptyState);
    this.mountEl.append(this.canvasWrap);

    this._bindInteractions();
  }

  _bindInteractions() {
    const searchInput = this.toolbar.querySelector(".kmap-search");
    searchInput?.addEventListener("input", (e) => {
      this.searchTerm = e.target.value.trim().toLowerCase();
      this._render();
    });

    this.toolbar.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-kmap-act]");
      if (!btn) return;
      const act = btn.dataset.kmapAct;
      if (act === "zoom-in") this.zoom = Math.min(2.2, this.zoom * 1.18);
      if (act === "zoom-out") this.zoom = Math.max(0.45, this.zoom / 1.18);
      if (act === "center" || act === "fit") {
        this.pan = { x: 0, y: 0 };
        this.zoom = act === "fit" ? 0.92 : 1;
      }
      if (act === "reset" && this.graph) {
        this.positions.clear();
        this.collapsedNodes.clear();
        this._computeStableLayout(this.graph);
        this.pan = { x: 0, y: 0 };
        this.zoom = 1;
      }
      this._applyTransform();
      this._render();
    });

    this.svg.addEventListener("wheel", (e) => {
      e.preventDefault();
      const factor = e.deltaY < 0 ? 1.08 : 0.92;
      this.zoom = Math.max(0.45, Math.min(2.2, this.zoom * factor));
      this._applyTransform();
    }, { passive: false });

    let panning = false;
    let panStart = { x: 0, y: 0 };
    this.svg.addEventListener("pointerdown", (e) => {
      if (e.target === this.svg) {
        panning = true;
        panStart = { x: e.clientX - this.pan.x, y: e.clientY - this.pan.y };
      }
    });
    window.addEventListener("pointermove", (e) => {
      if (!panning) return;
      this.pan = { x: e.clientX - panStart.x, y: e.clientY - panStart.y };
      this._applyTransform();
    });
    window.addEventListener("pointerup", () => { panning = false; });
  }

  _applyTransform() {
    this.viewport.setAttribute("transform", `translate(${this.pan.x}, ${this.pan.y}) scale(${this.zoom})`);
  }

  _clearTimers() {
    for (const t of this.timers) clearTimeout(t);
    this.timers = [];
  }

  _computeStableLayout(graph) {
    const nodes = graph?.nodes || [];
    const central = nodes.find((n) => n.node_type === "central_topic") || nodes[0];
    if (central && !this.positions.has(central.id)) {
      this.positions.set(central.id, { x: 0, y: 0 });
    }

    const primaries = nodes.filter((n) => n.id !== central?.id && n.node_type !== "source_document" && (!n.parent_id || n.parent_id === central?.id));
    const secondaries = nodes.filter((n) => n.id !== central?.id && n.node_type !== "source_document" && n.parent_id && n.parent_id !== central?.id);
    const sources = nodes.filter((n) => n.node_type === "source_document");

    primaries.forEach((n, idx) => {
      if (this.positions.has(n.id)) return;
      const angle = (idx / Math.max(1, primaries.length)) * Math.PI * 2 - Math.PI / 2;
      this.positions.set(n.id, { x: Math.cos(angle) * 235, y: Math.sin(angle) * 165 });
    });

    secondaries.forEach((n, idx) => {
      if (this.positions.has(n.id)) return;
      const parentPos = this.positions.get(n.parent_id) || { x: 0, y: 0 };
      const baseAngle = Math.atan2(parentPos.y, parentPos.x) + ((idx % 3) - 1) * 0.34;
      this.positions.set(n.id, {
        x: parentPos.x + Math.cos(baseAngle) * 165,
        y: parentPos.y + Math.sin(baseAngle) * 120,
      });
    });

    sources.forEach((n, idx) => {
      if (this.positions.has(n.id)) return;
      const spread = (idx - (sources.length - 1) / 2) * 210;
      this.positions.set(n.id, { x: spread, y: 265 });
    });
  }

  setGraph(graph, { progressive = true } = {}) {
    this._clearTimers();
    this.graph = graph;
    this.selectedNodeId = graph?.nodes?.[0]?.id || null;
    this.activeVoiceNodeId = null;
    this.collapsedNodes.clear();
    this.positions.clear();
    if (!graph || !graph.nodes?.length) {
      this.visibleNodes.clear();
      this.visibleEdges.clear();
      if (this.emptyState) this.emptyState.hidden = false;
      this._render();
      this._renderInspector(null);
      return;
    }

    if (this.emptyState) this.emptyState.hidden = true;
    this._computeStableLayout(graph);
    this.visibleNodes.clear();
    this.visibleEdges.clear();

    if (!progressive || this.reducedMotion) {
      graph.nodes.forEach((n) => this.visibleNodes.add(n.id));
      graph.edges.forEach((e) => this.visibleEdges.add(e.id));
      this._render();
      this._renderInspector(graph.nodes[0]);
      return;
    }

    // Progressive staged reveal: central -> stage 1 -> stage 2 -> sources & edges
    const stages = [
      graph.nodes.filter((n) => (n.display_metadata?.stage ?? 0) === 0),
      graph.nodes.filter((n) => (n.display_metadata?.stage ?? 1) === 1),
      graph.nodes.filter((n) => (n.display_metadata?.stage ?? 1) === 2),
      graph.nodes.filter((n) => (n.display_metadata?.stage ?? 1) >= 3),
    ];

    stages.forEach((group, stageIdx) => {
      const delay = stageIdx * 420;
      const timer = setTimeout(() => {
        for (const node of group) this.visibleNodes.add(node.id);
        for (const edge of graph.edges) {
          if (this.visibleNodes.has(edge.source) && this.visibleNodes.has(edge.target)) {
            this.visibleEdges.add(edge.id);
          }
        }
        this._render({ animateNew: true });
        if (stageIdx === 0) this._renderInspector(graph.nodes[0]);
      }, delay);
      this.timers.push(timer);
    });
  }

  highlightFromTranscript(text) {
    if (!this.graph?.nodes?.length || !text) return;
    const words = String(text).toLowerCase().split(/\s+/).filter((w) => w.length >= 4);
    let bestId = null;
    let bestScore = 0;
    for (const node of this.graph.nodes) {
      if (!this.visibleNodes.has(node.id) || node.node_type === "source_document") continue;
      const hay = `${node.label} ${(node.display_metadata?.keywords || []).join(" ")}`.toLowerCase();
      let score = 0;
      for (const w of words) {
        if (hay.includes(w)) score += 1;
      }
      if (score > bestScore) {
        bestScore = score;
        bestId = node.id;
      }
    }
    if (bestId && bestId !== this.activeVoiceNodeId) {
      this.activeVoiceNodeId = bestId;
      this._render();
    }
  }

  clearVoiceHighlight() {
    if (!this.activeVoiceNodeId) return;
    this.activeVoiceNodeId = null;
    this._render();
  }

  _hiddenByCollapse(nodeId) {
    if (!this.graph) return false;
    let curr = this.graph.nodes.find((n) => n.id === nodeId);
    let guard = 0;
    while (curr?.parent_id && guard++ < 10) {
      if (this.collapsedNodes.has(curr.parent_id)) return true;
      curr = this.graph.nodes.find((n) => n.id === curr.parent_id);
    }
    return false;
  }

  _render({ animateNew = false } = {}) {
    this.edgeLayer.replaceChildren();
    this.nodeLayer.replaceChildren();
    if (!this.graph) return;

    const focusId = this.activeVoiceNodeId || this.selectedNodeId;
    const neighborSet = new Set();
    if (focusId) {
      neighborSet.add(focusId);
      for (const e of this.graph.edges) {
        if (e.source === focusId) neighborSet.add(e.target);
        if (e.target === focusId) neighborSet.add(e.source);
      }
    }

    for (const edge of this.graph.edges) {
      if (!this.visibleEdges.has(edge.id)) continue;
      if (this._hiddenByCollapse(edge.source) || this._hiddenByCollapse(edge.target)) continue;
      const p1 = this.positions.get(edge.source);
      const p2 = this.positions.get(edge.target);
      if (!p1 || !p2) continue;

      const highlighted = focusId && (edge.source === focusId || edge.target === focusId);
      const cls = [
        "kmap-edge",
        edge.validation_status === "unsupported" ? "unsupported" : "",
        highlighted ? "highlighted" : "",
        animateNew && !this.reducedMotion ? "kmap-edge-draw" : "",
      ].filter(Boolean).join(" ");

      const line = svgEl("line", {
        x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y,
        class: cls,
      });
      this.edgeLayer.append(line);

      const label = svgEl("text", {
        x: (p1.x + p2.x) / 2,
        y: (p1.y + p2.y) / 2 - 4,
        class: "kmap-edge-label",
      });
      label.textContent = edge.label;
      this.edgeLayer.append(label);
    }

    for (const node of this.graph.nodes) {
      if (!this.visibleNodes.has(node.id) || this._hiddenByCollapse(node.id)) continue;
      const pos = this.positions.get(node.id) || { x: 0, y: 0 };
      const meta = TYPE_META[node.node_type] || TYPE_META.concept;
      const isCentral = node.node_type === "central_topic";
      const w = isCentral ? 200 : 168;
      const h = isCentral ? 60 : 50;

      const matchesSearch = this.searchTerm && `${node.label} ${node.description}`.toLowerCase().includes(this.searchTerm);
      const isSelected = node.id === this.selectedNodeId;
      const isVoiceActive = node.id === this.activeVoiceNodeId;
      const dimmed = focusId && !neighborSet.has(node.id) && !matchesSearch;

      const g = svgEl("g", {
        class: [
          "kmap-node",
          `type-${node.node_type}`,
          isSelected ? "selected" : "",
          isVoiceActive ? "voice-active" : "",
          matchesSearch ? "search-hit" : "",
          dimmed ? "dimmed" : "",
        ].filter(Boolean).join(" "),
        transform: `translate(${pos.x - w / 2}, ${pos.y - h / 2})`,
      });

      const rect = svgEl("rect", {
        width: w, height: h, rx: 12,
        stroke: isVoiceActive ? "#06B6D4" : isSelected ? "#FFFFFF" : meta.accent,
        "stroke-opacity": isVoiceActive || isSelected ? "0.95" : "0.45",
      });
      const typeText = svgEl("text", { x: 12, y: 17, class: "kmap-node-tag", fill: meta.accent });
      typeText.textContent = meta.tag;

      const titleText = svgEl("text", { x: 12, y: 35, class: "kmap-node-title" });
      titleText.textContent = node.label.length > 23 ? `${node.label.slice(0, 22)}…` : node.label;

      g.append(rect, typeText, titleText);

      // Drag & select node
      let dragging = false;
      let moved = false;
      let start = { x: 0, y: 0 };
      g.addEventListener("pointerdown", (e) => {
        e.stopPropagation();
        dragging = true;
        moved = false;
        start = { x: e.clientX, y: e.clientY };
      });
      window.addEventListener("pointermove", (e) => {
        if (!dragging) return;
        const dx = (e.clientX - start.x) / this.zoom;
        const dy = (e.clientY - start.y) / this.zoom;
        if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
        start = { x: e.clientX, y: e.clientY };
        const cur = this.positions.get(node.id);
        if (cur) {
          cur.x += dx;
          cur.y += dy;
          this._render();
        }
      });
      window.addEventListener("pointerup", () => {
        if (!dragging) return;
        dragging = false;
        if (!moved) {
          this.selectedNodeId = node.id;
          this._render();
          this._renderInspector(node);
        }
      });

      this.nodeLayer.append(g);
    }
  }

  _renderInspector(node) {
    if (!this.inspectorEl) return;
    this.inspectorEl.replaceChildren();
    if (!node) {
      const p = document.createElement("p");
      p.className = "hint";
      p.textContent = "Select any concept or source node to inspect its description, citations, and relationships.";
      this.inspectorEl.append(p);
      return;
    }
    const meta = TYPE_META[node.node_type] || TYPE_META.concept;
    const head = document.createElement("div");
    head.className = "conversation-heading";
    const h4 = document.createElement("h4");
    h4.textContent = node.label;
    const badge = document.createElement("span");
    badge.className = `badge ${node.evidence_status === "verified" ? "configured" : "pending"}`;
    badge.textContent = node.evidence_status;
    head.append(h4, badge);

    const typeP = document.createElement("p");
    typeP.className = "hint";
    typeP.textContent = `Type: ${meta.tag}`;

    const descP = document.createElement("p");
    descP.style.margin = "8px 0";
    descP.style.fontSize = "0.84rem";
    descP.textContent = node.description;

    const refsTitle = document.createElement("div");
    refsTitle.className = "req-label";
    refsTitle.textContent = "Source Citations";
    const refsList = document.createElement("ul");
    refsList.className = "kmap-inspector-refs";
    if (node.source_references?.length) {
      for (const r of node.source_references) {
        const li = document.createElement("li");
        li.textContent = r;
        refsList.append(li);
      }
    } else {
      const li = document.createElement("li");
      li.className = "hint";
      li.textContent = "No direct workspace citation.";
      refsList.append(li);
    }

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "btn secondary btn-sm";
    toggleBtn.style.marginTop = "10px";
    const isCollapsed = this.collapsedNodes.has(node.id);
    toggleBtn.textContent = isCollapsed ? "Expand Branch" : "Collapse Branch";
    toggleBtn.addEventListener("click", () => {
      if (this.collapsedNodes.has(node.id)) this.collapsedNodes.delete(node.id);
      else this.collapsedNodes.add(node.id);
      this._render();
      this._renderInspector(node);
    });

    this.inspectorEl.append(head, typeP, descP, refsTitle, refsList, toggleBtn);
  }
}
