/**
 * GEVAX Interactive Visual Workflow Graph & DAG Canvas
 * Renders executable DAG workflows with authentic application badges, animated pulse edges, and live execution tracing.
 */

import { getLogo } from "/assets/logos.js";

export class WorkflowCanvas {
  constructor(containerElement, options = {}) {
    this.container = containerElement;
    this.options = options;
    this.definition = null;
    this.activeStepKey = null;
    this.stepResults = {};
    this.onNodeClick = options.onNodeClick || null;
  }

  setDefinition(definition, executionState = null) {
    this.definition = definition;
    if (executionState) {
      this.stepResults = executionState.stepResults || {};
      this.activeStepKey = executionState.activeStepKey || null;
    }
    this.render();
  }

  render() {
    if (!this.container) return;
    this.container.innerHTML = "";

    if (!this.definition || !this.definition.nodes || !this.definition.nodes.length) {
      this.container.innerHTML = `
        <div class="canvas-empty-state">
          <p class="hint">No workflow nodes to display. Generate a draft or add an action node.</p>
        </div>
      `;
      return;
    }

    const nodes = this.definition.nodes;
    const connections = this.definition.connections || [];

    // Layout calculation: DAG layer assignment
    const layers = this.computeLayers(nodes, connections);

    const canvasWrapper = document.createElement("div");
    canvasWrapper.className = "dag-canvas-wrapper";

    // SVG layer for connections
    const svgEl = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svgEl.setAttribute("class", "dag-svg-layer");
    canvasWrapper.appendChild(svgEl);

    // HTML layer for interactive nodes
    const nodesLayer = document.createElement("div");
    nodesLayer.className = "dag-nodes-layer";
    canvasWrapper.appendChild(nodesLayer);

    this.container.appendChild(canvasWrapper);

    // Render nodes in grid columns
    const nodeElements = new Map();
    const nodeCoords = new Map();

    const colWidth = 240;
    const rowHeight = 120;
    const startX = 40;
    const startY = 40;

    let maxX = 0;
    let maxY = 0;

    layers.forEach((layerNodes, colIdx) => {
      layerNodes.forEach((node, rowIdx) => {
        const x = startX + colIdx * colWidth;
        const y = startY + rowIdx * rowHeight;
        nodeCoords.set(node.key, { x: x + 90, y: y + 36, left: x, top: y });

        if (x + colWidth > maxX) maxX = x + colWidth;
        if (y + rowHeight > maxY) maxY = y + rowHeight;

        const nodeEl = this.createNodeElement(node, x, y);
        nodesLayer.appendChild(nodeEl);
        nodeElements.set(node.key, nodeEl);
      });
    });

    svgEl.setAttribute("width", `${Math.max(maxX + 60, this.container.clientWidth || 600)}`);
    svgEl.setAttribute("height", `${Math.max(maxY + 60, 320)}`);

    // Render connecting edges
    connections.forEach((conn, idx) => {
      const from = nodeCoords.get(conn.from_node);
      const to = nodeCoords.get(conn.to_node);
      if (from && to) {
        this.renderEdge(svgEl, from, to, idx, conn);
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
      if (adj.has(c.from_node) && inDegree.has(c.to_node)) {
        adj.get(c.from_node).push(c.to_node);
        inDegree.set(c.to_node, inDegree.get(c.to_node) + 1);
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
            if (targetNode && !nextLayer.includes(targetNode)) {
              nextLayer.push(targetNode);
            }
          }
        });
      });
      currentLayer = nextLayer;
    }

    // Include any unconnected nodes in final layer
    const remaining = nodes.filter((n) => !visited.has(n.key));
    if (remaining.length > 0) layers.push(remaining);

    return layers;
  }

  createNodeElement(node, x, y) {
    const el = document.createElement("div");
    el.className = "dag-node";
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.dataset.nodeKey = node.key;

    const result = this.stepResults[node.key];
    const isRunning = this.activeStepKey === node.key;

    if (isRunning) el.classList.add("node-running");
    if (result && result.status === "succeeded") el.classList.add("node-succeeded");
    if (result && result.status === "failed") el.classList.add("node-failed");

    const iconHtml = getLogo(node.kind, 22);

    el.innerHTML = `
      <div class="dag-node-header">
        <span class="dag-node-icon">${iconHtml}</span>
        <div class="dag-node-info">
          <span class="dag-node-key">${this.escapeHtml(node.key)}</span>
          <span class="dag-node-kind">${this.escapeHtml(node.kind || "action")}</span>
        </div>
      </div>
      <div class="dag-node-body">
        <span class="dag-node-desc">${this.escapeHtml(node.description || node.title || "Executable action")}</span>
      </div>
      ${result ? `<div class="dag-node-status"><span class="badge ${result.status}">${result.status} (${result.duration_ms || 0}ms)</span></div>` : ""}
    `;

    el.addEventListener("click", () => {
      if (this.onNodeClick) this.onNodeClick(node, result);
    });

    return el;
  }

  renderEdge(svg, from, to, idx, conn) {
    const dx = to.left - (from.left + 180);
    const cp1x = from.left + 180 + dx * 0.5;
    const cp1y = from.top + 36;
    const cp2x = from.left + 180 + dx * 0.5;
    const cp2y = to.top + 36;

    const pathData = `M ${from.left + 180} ${from.top + 36} C ${cp1x} ${cp1y}, ${cp2x} ${cp2y}, ${to.left} ${to.top + 36}`;

    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", pathData);
    path.setAttribute("class", "dag-edge");
    svg.appendChild(path);

    // Pulse animation particle on edge
    const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    circle.setAttribute("r", "3");
    circle.setAttribute("class", "dag-edge-particle");
    circle.innerHTML = `
      <animateMotion dur="${2.5 + (idx % 3) * 0.5}s" repeatCount="indefinite" path="${pathData}" />
    `;
    svg.appendChild(circle);
  }

  escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
}
