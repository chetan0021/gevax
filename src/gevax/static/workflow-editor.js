const editor = document.querySelector("#workflow-editor");
const picker = document.querySelector("#workflow-picker");
const nodeList = document.querySelector("#editor-nodes");
const inputList = document.querySelector("#editor-inputs");
const edgeList = document.querySelector("#editor-edges");
const approvalPicker = document.querySelector("#workflow-approval-picker");
const editorStatus = document.querySelector("#editor-status");
const review = document.querySelector("#workflow-review");

let workflow = null;
let workflows = [];
let versions = [];
let approvals = [];
let dirty = false;
let lastValidation = null;
let registeredActions = [];

async function loadRegisteredActions() {
  try {
    registeredActions = await api("/v1/tools");
    if (workflow) renderNodes();
  } catch (error) {
    status(`Could not load registered workflow actions: ${error.message}`, true);
  }
}

const $ = (selector) => editor?.querySelector(selector) || document.querySelector(selector);
const make = (tag, attrs = {}, text = "") => {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "className") element.className = value;
    else if (key.startsWith("data-")) element.setAttribute(key, value);
    else if (key in element) element[key] = value;
    else element.setAttribute(key, value);
  }
  if (text) element.textContent = text;
  return element;
};

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    throw new Error(data?.detail || data?.error?.message || `Request failed (HTTP ${response.status})`);
  }
  return data;
}

function status(message, isError = false) {
  editorStatus.textContent = message;
  editorStatus.classList.toggle("failed", isError);
}

function setDirty() {
  dirty = true;
  lastValidation = null;
  status("Unsaved changes · save creates a new immutable version");
  setButtons();
}

function setButtons() {
  const setDisabled = (sel, val) => { const el = $(sel); if (el) el.disabled = val; };
  setDisabled("#workflow-save", !workflow || !dirty);
  setDisabled("#workflow-validate", !workflow);
  setDisabled("#workflow-request-approval", !workflow?.id || dirty || !lastValidation?.valid);
  const selected = approvals.find((item) => item.id === approvalPicker?.value);
  setDisabled("#workflow-approve", dirty || selected?.status !== "pending");
  setDisabled("#workflow-deny", dirty || selected?.status !== "pending");
  setDisabled("#workflow-run", dirty || selected?.status !== "approved");
  setDisabled("#workflow-history", !workflow?.id);
  setDisabled("#workflow-restore", !workflow?.id || !$("#workflow-versions")?.value);
}

function normalize(row) {
  return {
    id: row.id || null,
    revision: row.revision || 1,
    status: row.status || "draft",
    name: row.name || "Untitled workflow",
    description: row.description || "",
    trigger: row.trigger || { type: "manual", description: "Started by the user", details: {} },
    inputs: structuredClone(row.inputs || []),
    conditions: [...(row.conditions || [])],
    dependencies: [...(row.dependencies || [])],
    expected_outputs: [...(row.expected_outputs || [])],
    failure_handling: row.failure_handling || "Stop after a failed step and keep the execution record.",
    required_integrations: [...(row.required_integrations || [])],
    execution_requirements: [...(row.execution_requirements || [])],
    nodes: structuredClone(row.nodes || []),
    connections: structuredClone(row.connections || []),
  };
}

function renderLines(selector, values) {
  $(selector).value = (values || []).join("\n");
}

function options(select, values, selected) {
  select.replaceChildren();
  for (const [value, label] of values) {
    const option = make("option", { value }, label);
    option.selected = value === selected;
    select.append(option);
  }
}

function actionFor(kind) {
  return registeredActions.find((action) => action.tool_key === kind) || null;
}

function emptyActionConfig(kind) {
  const schema = actionFor(kind)?.input_schema || {};
  const properties = schema.properties || {};
  const required = new Set(schema.required || []);
  return Object.fromEntries(Object.entries(properties).map(([name, property]) => {
    if (Object.hasOwn(property, "default")) return [name, structuredClone(property.default)];
    if (property.type === "boolean") return [name, false];
    if (property.type === "object") return [name, {}];
    if (property.type === "array") return [name, []];
    return [name, required.has(name) || property.type === "string" ? "" : null];
  }));
}

function renderActionInputs(card, kind, config) {
  const schema = actionFor(kind)?.input_schema || {};
  const properties = schema.properties || {};
  const required = new Set(schema.required || []);
  const fields = Object.entries(properties);
  if (!fields.length) {
    card.append(make("p", { className: "editor-hint" }, "This action has no editable input schema."));
    return;
  }
  for (const [name, property] of fields) {
    const type = property.type || "string";
    const label = make("label", {}, `${property.title || name}${required.has(name) ? " · required" : ""}`);
    let control;
    const value = config[name];
    if (type === "boolean") {
      control = make("input", { type: "checkbox", checked: Boolean(value), "aria-label": property.title || name });
    } else if (type === "object" || type === "array") {
      control = make("textarea", { rows: "3", "aria-label": property.title || name, value: value == null ? "" : JSON.stringify(value, null, 2) });
    } else if (type === "string" && (property.maxLength > 500 || property.description?.length > 100)) {
      control = make("textarea", { rows: "3", maxlength: property.maxLength ? String(property.maxLength) : "", "aria-label": property.title || name, value: value ?? "" });
    } else {
      control = make("input", { type: type === "integer" || type === "number" ? "number" : "text", maxlength: property.maxLength ? String(property.maxLength) : "", "aria-label": property.title || name, value: value == null ? "" : String(value) });
      if (type === "integer") control.step = "1";
      if (type === "number") control.step = "any";
    }
    control.dataset.actionProperty = name;
    label.append(control);
    card.append(label);
    control.addEventListener("input", setDirty);
    control.addEventListener("change", setDirty);
  }
}

function renderInputs() {
  inputList.replaceChildren();
  workflow.inputs.forEach((input, index) => {
    const card = make("div", { className: "editor-card input-card", "data-index": String(index) });
    const heading = make("div", { className: "editor-card-title" }, `Input ${index + 1}`);
    const remove = make("button", { className: "remove", type: "button" }, "Remove");
    remove.addEventListener("click", () => {
      workflow.inputs.splice(index, 1);
      renderEditor();
      setDirty();
    });
    heading.append(remove);
    const row = make("div", { className: "editor-row" });
    const name = make("input", { value: input.name || "", maxlength: "100", "aria-label": "Input name" });
    const type = make("select", { "aria-label": "Input type" });
    options(type, ["string", "number", "integer", "boolean", "date", "object"].map((value) => [value, value]), input.data_type || "string");
    const value = make("input", { value: input.value === undefined || input.value === null ? "" : typeof input.value === "string" ? input.value : JSON.stringify(input.value), "aria-label": "Input value" });
    const requiredWrap = make("label", {});
    const required = make("input", { type: "checkbox", checked: Boolean(input.required), "aria-label": "Required input" });
    requiredWrap.append(required, document.createTextNode(" Required at execution"));
    for (const [labelText, control] of [["Name", name], ["Type", type], ["Value", value]]) {
      const label = make("label", {}, labelText);
      label.append(control);
      row.append(label);
    }
    row.append(requiredWrap);
    card.append(heading, row);
    for (const [control, key] of [[name, "name"], [type, "data_type"], [value, "value"], [required, "required"]]) {
      control.addEventListener("input", setDirty);
      control.addEventListener("change", setDirty);
      control.dataset.field = key;
    }
    inputList.append(card);
  });
}

function renderWorkflowMap(definition = workflow) {
  const container = $("#workflow-map");
  if (!container || !definition) return;
  container.replaceChildren();

  const nodes = Array.isArray(definition.nodes) ? definition.nodes : [];
  const connections = Array.isArray(definition.connections) ? definition.connections : [];
  const width = Math.max(320, 36 + nodes.length * 252);
  const height = 168;
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  svg.setAttribute("class", "workflow-map-svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("width", String(width));
  svg.setAttribute("height", String(height));
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-labelledby", "workflow-map-title");

  const title = document.createElementNS(namespace, "title");
  title.setAttribute("id", "workflow-map-title");
  title.textContent = `${definition.name || "Workflow"}: ${nodes.length} nodes and ${connections.length} connections`;
  svg.append(title);

  const defs = document.createElementNS(namespace, "defs");
  const marker = document.createElementNS(namespace, "marker");
  marker.setAttribute("id", "workflow-arrow");
  marker.setAttribute("viewBox", "0 0 10 10");
  marker.setAttribute("refX", "8");
  marker.setAttribute("refY", "5");
  marker.setAttribute("markerWidth", "6");
  marker.setAttribute("markerHeight", "6");
  marker.setAttribute("orient", "auto-start-reverse");
  const arrow = document.createElementNS(namespace, "path");
  arrow.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
  arrow.setAttribute("fill", "context-stroke");
  marker.append(arrow);
  defs.append(marker);
  svg.append(defs);

  const indexByKey = new Map(nodes.map((node, index) => [node.key, index]));
  const centerY = 80;
  connections.forEach((edge) => {
    const from = indexByKey.get(edge.source);
    const to = indexByKey.get(edge.target);
    if (from === undefined || to === undefined) return;
    const startX = 18 + from * 252 + 204;
    const endX = 18 + to * 252;
    const bend = Math.max(28, Math.abs(endX - startX) * 0.42);
    const path = document.createElementNS(namespace, "path");
    path.setAttribute("d", `M ${startX} ${centerY} C ${startX + bend} ${centerY}, ${endX - bend} ${centerY}, ${endX} ${centerY}`);
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", edge.when === "true" ? "#72e0c1" : edge.when === "false" ? "#f0bd6b" : "#7188a8");
    path.setAttribute("stroke-width", "2");
    path.setAttribute("marker-end", "url(#workflow-arrow)");
    svg.append(path);
    if (edge.when) {
      const branch = document.createElementNS(namespace, "text");
      branch.setAttribute("x", String((startX + endX) / 2));
      branch.setAttribute("y", String(centerY - 13));
      branch.setAttribute("text-anchor", "middle");
      branch.setAttribute("class", `workflow-map-branch branch-${edge.when}`);
      branch.textContent = edge.when === "true" ? "YES" : "NO";
      svg.append(branch);
    }
  });

  nodes.forEach((node, index) => {
    const x = 18 + index * 252;
    const condition = node.kind === "workflow.condition";
    const group = document.createElementNS(namespace, "g");
    group.setAttribute("class", `workflow-map-node${condition ? " condition" : ""}`);
    const rect = document.createElementNS(namespace, "rect");
    rect.setAttribute("x", String(x));
    rect.setAttribute("y", "42");
    rect.setAttribute("width", "204");
    rect.setAttribute("height", "76");
    rect.setAttribute("rx", "13");
    group.append(rect);
    const step = document.createElementNS(namespace, "text");
    step.setAttribute("x", String(x + 14));
    step.setAttribute("y", "62");
    step.setAttribute("class", "workflow-map-step");
    step.textContent = `${condition ? "CONDITION" : "ACTION"} · ${String(index + 1).padStart(2, "0")}`;
    group.append(step);
    const keyText = document.createElementNS(namespace, "text");
    keyText.setAttribute("x", String(x + 14));
    keyText.setAttribute("y", "88");
    keyText.setAttribute("class", "workflow-map-key");
    keyText.textContent = String(node.key || "Untitled node").slice(0, 24);
    group.append(keyText);
    const kind = document.createElementNS(namespace, "text");
    kind.setAttribute("x", String(x + 14));
    kind.setAttribute("y", "104");
    kind.setAttribute("class", "workflow-map-kind");
    kind.textContent = String(node.kind || "unknown action").slice(0, 30);
    group.append(kind);
    svg.append(group);
  });

  if (!nodes.length) {
    const empty = document.createElementNS(namespace, "text");
    empty.setAttribute("x", "18");
    empty.setAttribute("y", "86");
    empty.setAttribute("class", "workflow-map-empty");
    empty.textContent = "Add a node to preview the workflow.";
    svg.append(empty);
  }
  container.append(svg);
  $("#workflow-map-summary").textContent = nodes.length
    ? `${nodes.length} workflow nodes: ${nodes.map((node, index) => `${index + 1}, ${node.key || "unnamed"}, ${node.kind}`).join("; ")}. ${connections.length} explicit connections.`
    : "This workflow has no nodes yet.";
  window.dispatchEvent(new CustomEvent("gevax:workflow-updated", { detail: { definition } }));
}

function renderNodes() {
  nodeList.replaceChildren();
  workflow.nodes.forEach((node, index) => {
    const card = make("div", { className: "editor-card node-card", "data-index": String(index) });
    const heading = make("div", { className: "editor-card-title" }, `Node ${node.key || index + 1}`);
    const remove = make("button", { className: "remove", type: "button" }, "Remove node");
    remove.addEventListener("click", () => {
      const key = workflow.nodes[index].key;
      workflow.nodes.splice(index, 1);
      workflow.connections = workflow.connections.filter((edge) => edge.source !== key && edge.target !== key);
      renderEditor();
      setDirty();
    });
    heading.append(remove);
    const row = make("div", { className: "editor-row" });
    const key = make("input", { value: node.key || "", maxlength: "80", "aria-label": "Node key" });
    const kind = make("select", { "aria-label": "Node type" });
    const actionOptions = registeredActions.map((action) => [action.tool_key, action.display_name]);
    if (!actionOptions.some(([key]) => key === node.kind) && node.kind !== "workflow.condition") {
      actionOptions.push([node.kind, `${node.kind} · no longer registered`]);
    }
    options(kind, [...actionOptions, ["workflow.condition", "Check condition"]], node.kind);
    const keyLabel = make("label", {}, "Node key"); keyLabel.append(key);
    const kindLabel = make("label", {}, "Node type"); kindLabel.append(kind);
    row.append(keyLabel, kindLabel);
    card.append(heading, row);
    const config = node.config || {};
    if (node.kind === "workflow.condition") {
      const conditionRow = make("div", { className: "editor-row" });
      const inputSelect = make("select", { "aria-label": "Condition input" });
      const currentInputs = [...inputList.querySelectorAll(".input-card")].map((inputCard) => ({
        name: inputCard.querySelector('[data-field="name"]').value.trim(),
        data_type: inputCard.querySelector('[data-field="data_type"]').value,
      })).filter((item) => item.name);
      options(inputSelect, currentInputs.map((item) => [item.name, `${item.name} (${item.data_type})`]), config.input || "");
      const op = make("select", { "aria-label": "Condition operator" });
      options(op, [["equals", "equals"], ["not_equals", "does not equal"], ["contains", "contains"], ["greater_than", "is greater than"], ["less_than", "is less than"], ["is_empty", "is empty"], ["is_not_empty", "is not empty"]], config.operator || "equals");
      const compare = make("input", { value: config.value === undefined ? "" : typeof config.value === "string" ? config.value : JSON.stringify(config.value), "aria-label": "Condition comparison value" });
      const inputLabel = make("label", {}, "Input"); inputLabel.append(inputSelect);
      const opLabel = make("label", {}, "Comparison"); opLabel.append(op);
      const valueLabel = make("label", {}, "Compare with"); valueLabel.append(compare);
      conditionRow.append(inputLabel, opLabel);
      card.append(conditionRow, valueLabel);
      inputSelect.dataset.field = "condition-input";
      op.dataset.field = "condition-operator";
      compare.dataset.field = "condition-value";
      compare.disabled = ["is_empty", "is_not_empty"].includes(op.value);
      op.addEventListener("change", () => { compare.disabled = ["is_empty", "is_not_empty"].includes(op.value); setDirty(); });
      inputSelect.addEventListener("change", setDirty);
      compare.addEventListener("input", setDirty);
    } else {
      renderActionInputs(card, node.kind, config);
    }
    key.dataset.field = "node-key";
    kind.dataset.field = "node-kind";
    key.addEventListener("input", setDirty);
    kind.addEventListener("change", () => {
      workflow.nodes[index].kind = kind.value;
      const selectedAction = registeredActions.find((action) => action.tool_key === kind.value);
      workflow.nodes[index].capability_version = selectedAction?.capability_version || null;
      workflow.nodes[index].config = kind.value === "workflow.condition" ? { input: workflow.inputs[0]?.name || "", operator: "equals", value: "" } : emptyActionConfig(kind.value);
      renderEditor();
      setDirty();
    });
    nodeList.append(card);
  });
}

function renderEdges() {
  edgeList.replaceChildren();
  workflow.connections.forEach((edge, index) => {
    const card = make("div", { className: "editor-card edge-card", "data-index": String(index) });
    const row = make("div", { className: "editor-row" });
    const keys = workflow.nodes.map((item) => [item.key, item.key]);
    const source = make("select", { "aria-label": "Connection source" });
    const target = make("select", { "aria-label": "Connection target" });
    options(source, keys, edge.source);
    options(target, keys, edge.target);
    const branch = make("select", { "aria-label": "Condition branch" });
    options(branch, [["", "Always"], ["true", "When condition is true"], ["false", "When condition is false"]], edge.when || "");
    for (const [labelText, control] of [["From", source], ["To", target], ["Branch", branch]]) {
      const label = make("label", {}, labelText); label.append(control); row.append(label);
    }
    const remove = make("button", { className: "remove", type: "button" }, "Remove connection");
    remove.addEventListener("click", () => { workflow.connections.splice(index, 1); renderEdges(); setDirty(); });
    card.append(row, remove);
    source.dataset.field = "edge-source"; target.dataset.field = "edge-target"; branch.dataset.field = "edge-when";
    for (const field of [source, target, branch]) field.addEventListener("change", setDirty);
    edgeList.append(card);
  });
}

function renderEditor() {
  if (!workflow) return;
  $("#editor-name").value = workflow.name;
  $("#editor-description").value = workflow.description;
  $("#editor-change-note").value = workflow.change_note || "";
  $("#editor-trigger-type").value = workflow.trigger?.type || "manual";
  $("#editor-trigger-description").value = workflow.trigger?.description || "";
  renderLines("#editor-conditions", workflow.conditions);
  renderLines("#editor-outputs", workflow.expected_outputs);
  $("#editor-failure").value = workflow.failure_handling;
  renderInputs(); renderNodes(); renderEdges(); renderWorkflowMap();
  editor.hidden = false;
  setButtons();
}

function readDefinition() {
  const inputs = [...inputList.querySelectorAll(".input-card")].map((card) => {
    const get = (field) => card.querySelector(`[data-field="${field}"]`);
    const name = get("name").value.trim();
    const type = get("data_type").value;
    const raw = get("value").value.trim();
    const item = { name, data_type: type, description: "", required: get("required").checked };
    if (raw) item.value = type === "string" || type === "date" ? raw : JSON.parse(raw);
    return item;
  });
  const nodes = [...nodeList.querySelectorAll(".node-card")].map((card) => {
    const get = (field) => card.querySelector(`[data-field="${field}"]`);
    const key = get("node-key").value.trim();
    const kind = get("node-kind").value;
    if (kind === "workflow.condition") {
      const operator = get("condition-operator").value;
      const selectedInput = inputs.find((item) => item.name === get("condition-input").value);
      const raw = get("condition-value").value.trim();
      const config = { input: get("condition-input").value, operator };
      if (raw && !["is_empty", "is_not_empty"].includes(operator)) {
        config.value = selectedInput?.data_type === "string" || selectedInput?.data_type === "date" ? raw : JSON.parse(raw);
      }
      return { key, kind, capability_version: workflow.nodes.find((node) => node.key === key)?.capability_version || null, config };
    }
    const capabilityVersion = workflow.nodes.find((node) => node.key === key)?.capability_version || actionFor(kind)?.capability_version || null;
    const config = {};
    const schema = actionFor(kind)?.input_schema || {};
    for (const control of card.querySelectorAll("[data-action-property]")) {
      const name = control.dataset.actionProperty;
      const type = schema.properties?.[name]?.type || "string";
      const raw = control.value.trim();
      if (type === "boolean") config[name] = control.checked;
      else if (!raw) {
        if ((schema.required || []).includes(name)) config[name] = "";
      } else if (type === "integer") config[name] = Number.parseInt(raw, 10);
      else if (type === "number") config[name] = Number(raw);
      else if (type === "object" || type === "array") config[name] = JSON.parse(raw);
      else config[name] = raw;
    }
    return { key, kind, capability_version: capabilityVersion, config };
  });
  const connections = [...edgeList.querySelectorAll(".edge-card")].map((card) => {
    const get = (field) => card.querySelector(`[data-field="${field}"]`);
    const edge = { source: get("edge-source").value, target: get("edge-target").value };
    if (get("edge-when").value) edge.when = get("edge-when").value;
    return edge;
  });
  return {
    schema_version: "v1",
    name: $("#editor-name").value.trim(),
    description: $("#editor-description").value.trim(),
    change_note: $("#editor-change-note").value.trim(),
    trigger: { type: $("#editor-trigger-type").value, description: $("#editor-trigger-description").value.trim(), details: workflow.trigger?.details || {} },
    inputs,
    conditions: $("#editor-conditions").value.split("\n").map((line) => line.trim()).filter(Boolean),
    dependencies: workflow.dependencies || [],
    expected_outputs: $("#editor-outputs").value.split("\n").map((line) => line.trim()).filter(Boolean),
    failure_handling: $("#editor-failure").value.trim(),
    required_integrations: [...new Set(nodes.filter((node) => node.kind !== "workflow.condition").map((node) => actionFor(node.kind)?.integration_key).filter(Boolean))],
    execution_requirements: workflow.execution_requirements || [],
    nodes,
    connections,
  };
}

function reviewSummary(definition, revision, slackLabel = "not connected") {
  const actions = definition.nodes.filter((node) => node.kind !== "workflow.condition");
  const externalActions = actions.filter((node) => actionFor(node.kind)?.provider_key !== "gevax.workspace").map((node) => node.kind);
  const externalRequirements = (definition.required_integrations || []).filter((tool) => tool !== "workspace.task.create");
  const lines = [
    `${definition.name} · version ${revision}`,
    `Trigger: ${definition.trigger?.type || "manual"} — ${definition.trigger?.description || ""}`,
    "Actions:",
    ...actions.map((node, index) => `${index + 1}. ${actionFor(node.kind)?.display_name || node.kind}: ${JSON.stringify(node.config)}${node.kind === "slack.message.send" ? ` → ${slackLabel || "not connected"}` : ""}`),
    `External systems called: ${externalActions.length ? externalActions.map((tool) => actionFor(tool)?.provider_key || tool).join(", ") : "None; the registered action writes only to this GEVAX workspace"}`,
    `External integration requirements: ${externalRequirements.length ? externalRequirements.join(", ") : "None"}`,
    `Inputs and targets: ${JSON.stringify(definition.inputs || [])}`,
    `Expected result: ${(definition.expected_outputs || []).join("; ") || "Persistent workspace tasks as listed above"}`,
    "Consequence: task records are persistent. This workflow has no automatic undo.",
  ];
  return lines.join("\n");
}

async function slackReviewLabel(definition) {
  if (!definition.nodes?.some((node) => node.kind === "slack.message.send")) return "";
  const integrations = await api("/v1/integrations");
  return integrations.find((item) => item.tool_key === "slack.webhook")?.channel_label || "not connected";
}

async function refreshWorkflowPicker() {
  workflows = await api("/v1/workflows");
  const currentId = workflow?.id || picker.value;
  picker.replaceChildren(make("option", { value: "" }, "Choose a saved workflow"));
  for (const item of workflows) {
    const option = make("option", { value: item.id }, `${item.name} · v${item.revision} · ${item.status}`);
    option.selected = item.id === currentId;
    picker.append(option);
  }
}

async function loadWorkflow(id) {
  workflow = normalize(await api(`/v1/workflows/${id}`));
  dirty = false;
  lastValidation = null;
  renderEditor();
  status(`Loaded ${workflow.name} · version ${workflow.revision} · ${workflow.status}`);
  await refreshVersions();
  await Promise.all([refreshApprovals(), refreshHistory()]);
}

async function refreshVersions() {
  if (!workflow?.id) return;
  versions = await api(`/v1/workflows/${workflow.id}/versions`);
  const versionPicker = $("#workflow-versions");
  versionPicker.replaceChildren(make("option", { value: "" }, "Choose a version"));
  for (const version of versions) {
    const note = version.changes?.change_note || version.changes?.kind || "snapshot";
    const author = version.created_by ? ` · by ${version.created_by.slice(0, 8)}` : "";
    const option = make("option", { value: version.id }, `v${version.revision} · ${note}${author} · ${version.created_at} · validation ${version.validation?.valid ? "passed" : "needs fixes"}`);
    versionPicker.append(option);
  }
  setButtons();
}

async function refreshApprovals() {
  if (!workflow?.id) return;
  approvals = (await api("/v1/approvals")).filter((item) => item.workflow_id === workflow.id);
  const selectedId = approvalPicker.value;
  approvalPicker.replaceChildren(make("option", { value: "" }, "Choose an approval request"));
  for (const item of approvals) {
    const version = versions.find((candidate) => candidate.id === item.workflow_version_id);
    const option = make("option", { value: item.id }, `${item.status} · v${version?.revision ?? "?"} · ${item.id.slice(0, 8)}`);
    option.selected = item.id === selectedId;
    approvalPicker.append(option);
  }
  if (!approvalPicker.value) {
    const latest = approvals.find((item) => ["pending", "approved"].includes(item.status));
    if (latest) approvalPicker.value = latest.id;
  }
  const active = approvals.find((item) => item.id === approvalPicker.value);
  if (active) {
    const version = versions.find((candidate) => candidate.id === active.workflow_version_id);
    const snapshot = version?.definition;
    review.textContent = snapshot ? `Approval ${active.status} · exact version ${version.revision}\n${reviewSummary(snapshot, version.revision, await slackReviewLabel(snapshot))}` : `Approval ${active.status} · version snapshot unavailable`;
  } else {
    review.textContent = "No approval selected.";
  }
  setButtons();
}

async function refreshHistory() {
  if (!workflow?.id) return;
  const history = $("#workflow-executions");
  history.replaceChildren();
  for (const execution of await api(`/v1/workflows/${workflow.id}/executions`)) {
    const item = make("div", { className: `editor-status-line${execution.status === "failed" ? " failed" : execution.status === "outcome_uncertain" ? " uncertain" : ""}` });
    item.textContent = `Execution ${execution.status} · version ${versions.find((v) => v.id === execution.workflow_version_id)?.revision ?? "?"} · started ${execution.started_at || "unknown"} · finished ${execution.finished_at || "running"}${execution.error_summary ? ` · ${execution.error_summary}` : ""}\n${execution.steps.map((step) => `${step.sequence ?? ""}${step.sequence ? "." : ""} ${step.node_key}: ${step.status}${step.output?.task_id ? ` (task ${step.output.task_id})` : ""}${step.error ? ` — ${step.error}` : ""}`).join("\n")}`;
    history.append(item);
  }
  setButtons();
}

async function saveWorkflow() {
  try {
    const definition = readDefinition();
    const payload = workflow.id ? { ...definition, expected_revision: workflow.revision } : definition;
    const saved = workflow.id
      ? await api(`/v1/workflows/${workflow.id}`, { method: "PATCH", body: JSON.stringify(payload) })
      : await api("/v1/workflows", { method: "POST", body: JSON.stringify(payload) });
    workflow = normalize(saved);
    dirty = false;
    lastValidation = null;
    renderEditor();
    status(`Saved immutable version ${workflow.revision}. Any previous approval is now invalid.`);
    await refreshWorkflowPicker();
    await Promise.all([refreshVersions(), refreshApprovals(), refreshHistory()]);
  } catch (error) { status(error.message, true); }
}

async function validateWorkflow() {
  try {
    const result = await api("/v1/workflows/validate", { method: "POST", body: JSON.stringify(readDefinition()) });
    lastValidation = result;
    review.textContent = result.valid
      ? `Validation passed. Execution order: ${result.execution_order.join(" → ")}`
      : `Validation failed:\n${result.issues.map((issue) => `${issue.code}: ${issue.message}${issue.node_key ? ` [${issue.node_key}]` : ""}`).join("\n")}`;
    status(result.valid ? "Validation passed for the edited definition." : "Fix validation issues before requesting approval.", !result.valid);
    setButtons();
  } catch (error) { status(error.message, true); }
}

async function requestApproval() {
  try {
    const snapshot = await api(`/v1/workflows/${workflow.id}`);
    if (snapshot.revision !== workflow.revision || dirty) throw new Error("Save or reload changes before requesting approval.");
    const versionsNow = await api(`/v1/workflows/${workflow.id}/versions`);
    const version = versionsNow.find((item) => item.revision === workflow.revision);
    if (!version?.validation?.valid) throw new Error("This saved version has not passed validation.");
    const summary = reviewSummary(version.definition, version.revision, await slackReviewLabel(version.definition));
    if (!window.confirm(`Review this exact workflow version before requesting approval:\n\n${summary}\n\nContinue?`)) return;
    const approval = await api(`/v1/workflows/${workflow.id}/approvals`, { method: "POST", body: JSON.stringify({ schema_version: "v1", comment: "Requested from visual editor" }) });
    status(`Approval request created for version ${version.revision}. Review it below.`);
    await refreshVersions();
    await refreshApprovals();
    approvalPicker.value = approval.id;
    await refreshApprovals();
  } catch (error) { status(error.message, true); }
}

async function decideApproval(decision) {
  try {
    const selected = approvals.find((item) => item.id === approvalPicker.value);
    if (!selected || selected.status !== "pending") throw new Error("Choose a pending approval request first.");
    const version = versions.find((item) => item.id === selected.workflow_version_id);
    if (!version) throw new Error("The exact version reviewed by this request is unavailable.");
    const summary = reviewSummary(version.definition, version.revision, await slackReviewLabel(version.definition));
    if (!window.confirm(`${decision === "approve" ? "Approve" : "Deny"} workflow version ${version.revision}?\n\n${summary}\n\n${decision === "approve" ? "Approval allows a separate explicit run action." : "This version will not be executable."}`)) return;
    await api(`/v1/approvals/${selected.id}/decision`, { method: "POST", body: JSON.stringify({ schema_version: "v1", decision, comment: `Reviewed version ${version.revision} in GEVAX` }) });
    status(`Version ${version.revision} ${decision === "approve" ? "approved" : "denied"}.`);
    await refreshApprovals();
  } catch (error) { status(error.message, true); }
}

async function runApproved() {
  try {
    if (dirty) throw new Error("Save or discard edits before execution; edits invalidate approvals.");
    const selected = approvals.find((item) => item.id === approvalPicker.value);
    if (!selected || selected.status !== "approved") throw new Error("Choose an approved version first.");
    const version = versions.find((item) => item.id === selected.workflow_version_id);
    if (!version || version.revision !== workflow.revision) throw new Error("This approval does not match the current version. Request a new review.");
    const summary = reviewSummary(version.definition, version.revision, await slackReviewLabel(version.definition));
    if (!window.confirm(`Run the approved workflow now? This creates the persistent workspace tasks shown here.\n\n${summary}\n\nEach approval can be executed once; there is no automatic retry or undo.`)) return;
    status("Running the approved version…");
    const execution = await api(`/v1/workflows/${workflow.id}/executions?approval_id=${selected.id}`, { method: "POST" });
    const resultMessage = execution.status === "succeeded"
      ? "Execution completed successfully."
      : execution.status === "outcome_uncertain"
        ? `Outcome uncertain. Check the provider before creating a new approval. ${execution.error_summary || "The provider may have accepted the action."}`
        : `Execution ${execution.status}: ${execution.error_summary || "A step failed; see the execution record."}`;
    status(resultMessage, execution.status !== "succeeded");
    await refreshHistory();
    window.dispatchEvent(new CustomEvent("gevax:execution-updated", { detail: { execution, definition: workflow } }));
    window.dispatchEvent(new Event("gevax:tasks-updated"));
  } catch (error) { status(error.message, true); }
}

function addInput() {
  workflow.inputs.push({ name: `input_${workflow.inputs.length + 1}`, data_type: "string", description: "", required: true, value: "" });
  renderEditor(); setDirty();
}

function addNode(kind) {
  if (kind === "workflow.condition" && !workflow.inputs.length) {
    workflow.inputs.push({ name: "condition_input", data_type: "string", description: "", required: true, value: "" });
  }
  const key = `${kind === "workflow.condition" ? "condition" : kind.split(".").at(-1)}_${Date.now().toString(36)}`;
  const capabilityVersion = actionFor(kind)?.capability_version || null;
  workflow.nodes.push({ key, kind, capability_version: capabilityVersion, config: kind === "workflow.condition" ? { input: workflow.inputs[0].name, operator: "equals", value: "" } : emptyActionConfig(kind) });
  renderEditor(); setDirty();
}

function addEdge() {
  if (workflow.nodes.length < 2) return status("Add at least two nodes before connecting them.", true);
  const source = workflow.nodes[0];
  workflow.connections.push({ source: source.key, target: workflow.nodes[1].key, ...(source.kind === "workflow.condition" ? { when: "true" } : {}) });
  renderEditor(); setDirty();
}

async function restoreVersion() {
  try {
    const version = versions.find((item) => item.id === $("#workflow-versions").value);
    if (!version) throw new Error("Choose a version to restore.");
    workflow = normalize({ ...version.definition, id: workflow.id, revision: workflow.revision, status: workflow.status });
    dirty = true;
    lastValidation = null;
    renderEditor();
    status(`Loaded version ${version.revision} into the editor. Save to create a new version; history remains intact.`);
  } catch (error) { status(error.message, true); }
}

export function initWorkflowEditor() {
  loadRegisteredActions();
  document.querySelector("#workflow-editor-open").addEventListener("click", () => {
    editor.hidden = false;
    editor.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  $("#workflow-editor-close").addEventListener("click", () => { editor.hidden = true; });
  editor.addEventListener("input", (event) => {
    if (event.target.closest("#editor-nodes,#editor-edges")) {
      try { renderWorkflowMap(readDefinition()); } catch { /* wait for a valid control value */ }
    }
    if (event.target.matches("#editor-name,#editor-description,#editor-change-note,#editor-trigger-description,#editor-conditions,#editor-outputs,#editor-failure")) setDirty();
  });
  editor.addEventListener("change", (event) => {
    if (event.target.closest("#editor-nodes,#editor-edges")) {
      try { renderWorkflowMap(readDefinition()); } catch { /* wait for a valid control value */ }
    }
    if (event.target.matches("#editor-trigger-type")) setDirty();
    if (event.target.matches("#workflow-approval-picker")) refreshApprovals().catch((error) => status(error.message, true));
    if (event.target.matches("#workflow-versions")) setButtons();
  });
  $("#workflow-new")?.addEventListener("click", () => {
    workflow = normalize({ name: "New workspace task workflow", description: "", trigger: { type: "manual", description: "Started by the user" }, expected_outputs: ["A persistent task in this workspace"], nodes: [{ key: "create_task", kind: "workspace.task.create", config: { title: "", description: "" } }], connections: [] });
    dirty = true; lastValidation = null; versions = []; approvals = []; renderEditor();
    status("New visual draft. Add a specific task title, then validate and save it.");
  });
  $("#workflow-load")?.addEventListener("click", () => picker?.value && loadWorkflow(picker.value).catch((error) => status(error.message, true)));
  $("#workflow-save")?.addEventListener("click", saveWorkflow);
  $("#workflow-validate")?.addEventListener("click", validateWorkflow);
  $("#workflow-request-approval")?.addEventListener("click", requestApproval);
  $("#workflow-approve")?.addEventListener("click", () => decideApproval("approve"));
  $("#workflow-deny")?.addEventListener("click", () => decideApproval("deny"));
  $("#workflow-run")?.addEventListener("click", runApproved);
  $("#workflow-history")?.addEventListener("click", () => refreshHistory().catch((error) => status(error.message, true)));
  $("#workflow-restore")?.addEventListener("click", restoreVersion);
  $("#editor-add-input")?.addEventListener("click", addInput);
  $("#editor-add-task")?.addEventListener("click", () => addNode("workspace.task.create"));
  $("#editor-add-slack")?.addEventListener("click", () => addNode("slack.message.send"));
  $("#editor-add-condition")?.addEventListener("click", () => addNode("workflow.condition"));
  $("#editor-add-edge")?.addEventListener("click", addEdge);
  window.addEventListener("gevax:workflow", (event) => {
    workflow = normalize(event.detail);
    dirty = false; lastValidation = { valid: true, issues: [], execution_order: [] };
    renderEditor();
    status(`Generated version ${workflow.revision}. Inspect the visual nodes, validate, and save before approval.`);
    refreshWorkflowPicker().then(async () => {
      await refreshVersions();
      await Promise.all([refreshApprovals(), refreshHistory()]);
    }).catch((error) => status(error.message, true));
  });
  refreshWorkflowPicker().catch((error) => status(error.message, true));
  setButtons();
}
