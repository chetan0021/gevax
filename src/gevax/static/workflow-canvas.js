/**
 * GEVAX Interactive Visual Workflow Graph & DAG Canvas
 * Renders genuine workflow definitions and real execution step records.
 */

import { getLogo } from "/assets/logos.js";

function providerFromKind(kind) {
  const value = String(kind || "").toLowerCase();
  if (value.startsWith("slack")) return "slack";
  if (value.startsWith("discord")) return "discord";
  if (value.startsWith("telegram")) return "telegram";
  if (value.startsWith("github")) return "github";
  if (value.startsWith("google.sheets")) return "google.sheets";
  if (value.startsWith("notion")) return "notion";
  if (value.startsWith("workspace")) return "gevax.workspace";
  return "gevax";
}

export class WorkflowCanvas {
  constructor(containerElement, options = {}) {
    this.container = containerElement;
    this.options = options;
    this.definition = null;
    this.execution = null;
    this.selectedKey = null;
    this.onNodeClick = options.onNodeClick || null;
    this.render();
  }

  setDefinition(definition, execution = null) {
    this.definition = definition || null;
    this.execution = execution || null;
    this.selectedKey = null;
    this.render();
  }

  render() {
    if (!this.container) return;
    this.container.innerHTML = "";

    const nodes = Array.isArray(this.definition?.nodes) ? this.definition.nodes : [];
    const connections = Array.isArray(this.definition?.connections) ? this.definition.connections : [];

    if (!nodes.length) {
      this.container.innerHTML = `
        <div class="canvas-empty-state">
          <p><strong>No workflow loaded</strong></p>
          <p class="hint">Describe a workflow above and click <em>Generate Draft</em>, use your latest voice conversation, or click <em>New Workflow</em> to build one.</p>
        </div>
      `;
      return;
    }

    const stepMap = new Map();
    if (Array.isArray(this.execution?.steps)) {
      for (const step of this.execution.steps) {
        stepMap.set(step.node_key, step);
      }
    }

    const layers = this.computeLayers(nodes, connections);
    const canvasWrapper = document.createElement("div");
    canvasWrapper.className = "dag-canvas-wrapper";

    const svgEl = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svgEl.setAttribute("class", "dag-svg-layer");
    canvasWrapper.appendChild(svgEl);

    const nodesLayer = document.createElement("div");
    nodesLayer.className = "dag-nodes-layer";
    canvasWrapper.appendChild(nodesLayer);

    this.container.appendChild(canvasWrapper);

    const nodeCoords = new Map();
    const colWidth = 250;
    const rowHeight = 132;
    const startX = 28;
    const startY = 28;

    let maxX = 0;
    let maxY = 0;

    layers.forEach((layerNodes, colIdx) => {
      layerNodes.forEach((node, rowIdx) => {
        const x = startX + colIdx * colWidth;
        const y = startY + rowIdx * rowHeight;
        nodeCoords.set(node.key, { left: x, top: y });

        if (x + colWidth > maxX) maxX = x + colWidth;
        if (y + rowHeight > maxY) maxY = y + rowHeight;

        const step = stepMap.get(node.key) || null;
        const nodeEl = this.createNodeElement(node, step, x, y);
        nodesLayer.appendChild(nodeEl);
      });
    });

    const width = Math.max(maxX + 40, this.container.clientWidth || 640);
    const height = Math.max(maxY + 40, 300);
    svgEl.setAttribute("width", `${width}`);
    svgEl.setAttribute("height", `${height}`);
    canvasWrapper.style.minWidth = `${width}px`;
    canvasWrapper.style.minHeight = `${height}px`;

    connections.forEach((conn, idx) => {
      const fromKey = conn.source || conn.from_node;
      const toKey = conn.target || conn.to_node;
      const from = nodeCoords.get(fromKey);
      const to = nodeCoords.get(toKey);
      if (from && to) {
        const isActive = this.execution?.status === "running";
        this.renderEdge(svgEl, from, to, idx, conn, isActive);
      }
    });
  }

  computeLayers(nodes, connections) {
    const adj = new Map();
    const inDegree = new Map();

    nodes.forEach((n) => {
      adj.set(n.key, []);
      inDegree.set(n.key, 0);
    });

    connections.forEach((c) => {
      const fromKey = c.source || c.from_node;
      const toKey = c.target || c.to_node;
      if (adj.has(fromKey) && inDegree.has(toKey)) {
        adj.get(fromKey).push(toKey);
        inDegree.set(toKey, inDegree.get(toKey) + 1);
      }
    });

    const layers = [];
    let currentLayer = nodes.filter((n) => inDegree.get(n.key) === 0);
    const visited = new Set();

    while (currentLayer.length > 0) {
      layers.push(currentLayer);
      currentLayer.forEach((n) => visited.add(n.key));
      const nextLayer = [];
      currentLayer.forEach((n) => {
        (adj.get(n.key) || []).forEach((targetKey) => {
          if (!visited.has(targetKey)) {
            const targetNode = nodes.find((node) => node.key === targetKey);
            if (targetNode && !nextLayer.includes(targetNode)) nextLayer.push(targetNode);
          }
        });
      });
      currentLayer = nextLayer;
    }

    const remaining = nodes.filter((n) => !visited.has(n.key));
    if (remaining.length > 0) layers.push(remaining);
    return layers;
  }

  createNodeElement(node, step, x, y) {
    const el = document.createElement("div");
    el.className = "dag-node";
    if (this.selectedKey === node.key) el.classList.add("selected");
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.dataset.nodeKey = node.key;

    const status = step?.status || null;
    if (status) el.classList.add(`node-${status}`);

    const provider = providerFromKind(node.kind);
    const iconHtml = getLogo(provider, 20);
    const summary =
      node.config?.title ||
      node.config?.message ||
      node.config?.text ||
      node.config?.expression ||
      node.description ||
      "Configured action";

    el.innerHTML = `
      <div class="dag-node-header">
        <span class="dag-node-icon">${iconHtml}</span>
        <div class="dag-node-info">
          <span class="dag-node-key">${this.escapeHtml(node.key)}</span>
          <span class="dag-node-kind">${this.escapeHtml(node.kind || "action")}</span>
        </div>
      </div>
      <div class="dag-node-body">
        <span class="dag-node-desc">${this.escapeHtml(String(summary).slice(0, 72))}</span>
      </div>
      ${
        status
          ? `<div class="dag-node-status"><span class="badge ${this.escapeHtml(status)}">${this.escapeHtml(status)}</span></div>`
          : `<div class="dag-node-status"><span class="badge not_configured">unexecuted</span></div>`
      }
    `;

    el.addEventListener("click", () => {
      this.selectedKey = node.key;
      this.container.querySelectorAll(".dag-node").forEach((n) => n.classList.remove("selected"));
      el.classList.add("selected");
      if (this.onNodeClick) this.onNodeClick(node, step, provider);
    });

    return el;
  }

  renderEdge(svg, from, to, idx, conn, animate) {
    const x1 = from.left + 206;
    const y1 = from.top + 46;
    const x2 = to.left;
    const y2 = to.top + 46;
    const dx = Math.max(40, (x2 - x1) * 0.5);
    const pathData = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;

    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", pathData);
    path.setAttribute("class", "dag-edge");
    svg.appendChild(path);

    if (conn.when) {
      const label = document.createElementNS("http://www.w3.org/2000/svg", "text");
      label.setAttribute("x", `${(x1 + x2) / 2}`);
      label.setAttribute("y", `${(y1 + y2) / 2 - 6}`);
      label.setAttribute("class", "dag-edge-label");
      label.textContent = conn.when;
      svg.appendChild(label);
    }

    if (animate) {
      const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      circle.setAttribute("r", "3");
      circle.setAttribute("class", "dag-edge-particle");
      circle.innerHTML = `<animateMotion dur="${2.2 + (idx % 3) * 0.4}s" repeatCount="indefinite" path="${pathData}" />`;
      svg.appendChild(circle);
    }
  }

  escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
}
