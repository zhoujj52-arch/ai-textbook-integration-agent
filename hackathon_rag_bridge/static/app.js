const state = {
  files: [],
  graph: null,
  graphMode: "force",
  chart: null,
};

const i18n = {
  statusLoading: "\u6b63\u5728\u8bfb\u53d6\u7d22\u5f15\u72b6\u6001",
  notIndexed: "\u672a\u5efa\u7acb\u7d22\u5f15",
  noDocuments: "\u6682\u65e0\u6587\u6863",
  chooseFiles: "\u8bf7\u9009\u62e9\u6587\u4ef6",
  indexing: "\u7d22\u5f15\u4e2d",
  queued: "\u5df2\u542f\u52a8\u540e\u53f0\u7d22\u5f15\u4efb\u52a1",
  polling: "\u6b63\u5728\u8f6e\u8be2\u7d22\u5f15\u8fdb\u5ea6",
  pages: "\u9875",
  uploading: "\u4e0a\u4f20\u6587\u4ef6\u5e76\u542f\u52a8 RAGFlow \u89e3\u6790",
  parsing: "RAGFlow \u6b63\u5728\u89e3\u6790\u6559\u6750",
  indexed: "\u7d22\u5f15\u5b8c\u6210",
  chunks: "\u4e2a\u77e5\u8bc6\u5757",
  graphLoading: "\u56fe\u8c31\u5e93\u52a0\u8f7d\u4e2d",
  frequency: "\u9891\u6b21",
  page: "\u7b2c",
  pageSuffix: "\u9875",
  unknownChapter: "\u672a\u77e5\u7ae0\u8282",
  searching: "\u68c0\u7d22\u4e2d",
  validating: "\u5f15\u7528\u6821\u9a8c\u4e2d",
  citationOk: "\u5f15\u7528\u5408\u89c4",
  citationWarn: "\u5f15\u7528\u9700\u590d\u6838",
  queryFailed: "\u67e5\u8be2\u5931\u8d25",
  relevance: "\u76f8\u5173\u5ea6",
  sourceChunk: "\u539f\u6587 chunk",
  teacher: "\u6559\u5e08",
  system: "\u7cfb\u7edf",
  delete: "\u5220\u9664",
  deleting: "\u5220\u9664\u4e2d",
  deleteConfirm: "\u786e\u5b9a\u5220\u9664\u8be5\u6587\u6863\u5417\uff1f\u6b63\u5728\u89e3\u6790\u7684\u6587\u6863\u4f1a\u5148\u5c1d\u8bd5\u505c\u6b62\u89e3\u6790\u3002",
  remove: "\u79fb\u9664",
  clear: "\u6e05\u7a7a",
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const text = await response.text();
  let payload = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch {
    payload = { error: text };
  }
  if (!response.ok) {
    throw new Error(payload.error || `HTTP ${response.status}`);
  }
  return payload;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForJob(jobId, onTick) {
  while (true) {
    const job = await api(`/api/jobs/${jobId}`);
    if (onTick) onTick(job);
    if (job.status === "completed") return job.result || {};
    if (job.status === "failed") throw new Error(job.message || "Index job failed.");
    await sleep(3000);
  }
}

function fmtNumber(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function fmtPct(value) {
  return `${Math.round(Number(value || 0) * 100)}%`;
}

function updateIndexProgress(progress) {
  const wrap = $("#indexProgressWrap");
  const bar = $("#indexProgressBar");
  const label = $("#indexProgressLabel");
  const percentLabel = $("#indexProgressPercent");
  if (!wrap || !bar || !label || !percentLabel) return;
  if (!progress) {
    wrap.classList.remove("active");
    bar.style.width = "0%";
    label.textContent = `0 / ? ${i18n.pages}`;
    percentLabel.textContent = "0%";
    return;
  }
  wrap.classList.add("active");
  const percent = Math.max(0, Math.min(1, Number(progress.percent || 0)));
  const current = progress.current_pages ?? 0;
  const total = progress.total_pages ?? "?";
  bar.style.width = `${Math.round(percent * 100)}%`;
  const activeDoc = (progress.documents || []).find((doc) => doc.run && doc.run !== "DONE") || (progress.documents || [])[0];
  const docState = activeDoc?.run ? ` · ${activeDoc.run}` : "";
  label.textContent = `${current} / ${total} ${i18n.pages}${docState}`;
  percentLabel.textContent = fmtPct(percent);
}

function setBusy(element, busy, label) {
  if (!element) return;
  element.disabled = busy;
  if (label && !element.dataset.originalHtml) element.dataset.originalHtml = element.innerHTML;
  if (busy && label) element.textContent = label;
  if (!busy && element.dataset.originalHtml) element.innerHTML = element.dataset.originalHtml;
  if (!busy && window.lucide) lucide.createIcons();
}

function showView(name) {
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  $$(".nav button").forEach((button) => button.classList.toggle("active", button.dataset.view === name));
  if (name === "graph") loadGraph();
  if (name === "merge") loadIntegration();
  if (name === "report") loadReport();
}

function fileKey(file) {
  return `${file.name}:${file.size}:${file.lastModified}`;
}

function addFiles(files) {
  const existing = new Set(state.files.map(fileKey));
  Array.from(files || []).forEach((file) => {
    if (!existing.has(fileKey(file))) {
      state.files.push(file);
      existing.add(fileKey(file));
    }
  });
  renderFiles();
}

function removePendingFile(index) {
  state.files.splice(index, 1);
  renderFiles();
}

function renderFiles() {
  const list = $("#fileList");
  list.innerHTML = "";
  state.files.forEach((file, index) => {
    const row = document.createElement("div");
    row.className = "file-row";
    row.innerHTML = `
      <div><strong>${file.name}</strong><span>${fmtNumber(file.size)} bytes</span></div>
      <button class="icon-btn danger" title="${i18n.remove}" data-remove-file="${index}">
        <i data-lucide="x"></i>
      </button>
    `;
    list.appendChild(row);
  });
  $$("[data-remove-file]").forEach((button) => {
    button.addEventListener("click", () => removePendingFile(Number(button.dataset.removeFile)));
  });
  if (window.lucide) lucide.createIcons();
}

async function loadStatus() {
  try {
    const data = await api("/api/rag/status");
    $("#statusText").textContent = data.indexed ? `Dataset ${data.dataset_id}` : i18n.notIndexed;
    $("#docCount").textContent = fmtNumber(data.live?.document_count || data.state?.document_ids?.length || 0);
    $("#chunkCount").textContent = fmtNumber(data.live?.chunk_count || data.state?.chunk_count || 0);
    const docs = data.live?.documents || data.state?.documents || [];
    renderDocuments(docs);
  } catch (error) {
    $("#statusText").textContent = error.message;
  }
}

function renderDocuments(docs) {
  const tbody = $("#documentsTable");
  tbody.innerHTML = "";
  if (!docs.length) {
    tbody.innerHTML = `<tr><td colspan="6">${i18n.noDocuments}</td></tr>`;
    return;
  }
  docs.forEach((doc) => {
    const id = doc.id || "";
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${doc.name || doc.location || id || "-"}</td>
      <td>${doc.type || doc.suffix || "-"}</td>
      <td>${fmtNumber(doc.size)}</td>
      <td><span class="tag">${doc.run || doc.status || "-"}</span></td>
      <td>${fmtNumber(doc.chunk_count)}</td>
      <td>
        <button class="danger" data-delete-doc="${id}" ${id ? "" : "disabled"}>
          <i data-lucide="trash-2"></i><span>${i18n.delete}</span>
        </button>
      </td>
    `;
    tbody.appendChild(tr);
  });
  $$("[data-delete-doc]").forEach((button) => {
    button.addEventListener("click", () => deleteDocument(button.dataset.deleteDoc, button));
  });
  if (window.lucide) lucide.createIcons();
}

async function deleteDocument(documentId, button) {
  if (!documentId || !window.confirm(i18n.deleteConfirm)) return;
  setBusy(button, true, i18n.deleting);
  try {
    await api("/api/rag/documents", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_ids: [documentId] }),
    });
    state.graph = null;
    await loadStatus();
    await Promise.allSettled([loadGraph(true), loadCompression()]);
  } catch (error) {
    window.alert(error.message);
  } finally {
    setBusy(button, false);
  }
}

async function uploadAndIndex() {
  if (!state.files.length) {
    $("#indexLog").textContent = i18n.chooseFiles;
    return;
  }
  const button = $("#uploadIndexBtn");
  setBusy(button, true, i18n.indexing);
  updateIndexProgress({ percent: 0, current_pages: 0, total_pages: null });
  $("#indexLog").textContent = i18n.uploading;
  try {
    const form = new FormData();
    state.files.forEach((file) => form.append("files", file));
    const job = await api("/api/rag/upload-index-async", { method: "POST", body: form });
    $("#indexLog").textContent = `${i18n.queued}: ${job.job_id}\n${i18n.polling}`;
    const data = await waitForJob(job.job_id, (current) => {
      updateIndexProgress(current.progress);
      $("#indexLog").textContent = `${current.status}: ${current.message || ""}\nJob: ${current.job_id}`;
    });
    $("#indexLog").textContent = `${i18n.indexed}: ${data.chunk_count} ${i18n.chunks}`;
    state.files = [];
    renderFiles();
    await loadStatus();
    await loadGraph(true);
  } catch (error) {
    $("#indexLog").textContent = error.message;
  } finally {
    setBusy(button, false);
  }
}

async function indexByPath() {
  const files = $("#pathInput").value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
  if (!files.length) return;
  const button = $("#pathIndexBtn");
  setBusy(button, true, i18n.indexing);
  updateIndexProgress({ percent: 0, current_pages: 0, total_pages: null });
  $("#indexLog").textContent = i18n.parsing;
  try {
    const job = await api("/api/rag/index-async", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dataset_name: "hackathon_textbooks", files, reuse_dataset: true }),
    });
    $("#indexLog").textContent = `${i18n.queued}: ${job.job_id}\n${i18n.polling}`;
    const data = await waitForJob(job.job_id, (current) => {
      updateIndexProgress(current.progress);
      $("#indexLog").textContent = `${current.status}: ${current.message || ""}\nJob: ${current.job_id}`;
    });
    $("#indexLog").textContent = `${i18n.indexed}: ${data.chunk_count} ${i18n.chunks}`;
    await loadStatus();
    await loadGraph(true);
  } catch (error) {
    $("#indexLog").textContent = error.message;
  } finally {
    setBusy(button, false);
  }
}

async function loadGraph(force = false) {
  if (state.graph && !force) {
    renderGraph();
    return;
  }
  try {
    state.graph = await api("/api/graph");
    $("#nodeCount").textContent = fmtNumber(state.graph.stats?.node_count);
    renderGraph();
  } catch (error) {
    $("#graphCanvas").textContent = error.message;
  }
}

function renderGraph() {
  const container = $("#graphCanvas");
  const graph = state.graph || { nodes: [], edges: [] };
  if (!window.echarts) {
    container.textContent = i18n.graphLoading;
    return;
  }
  if (!state.chart) {
    state.chart = echarts.init(container);
    state.chart.on("click", (params) => {
      if (params.dataType === "node") renderNodeDetail(params.data.raw);
    });
  }
  const categories = Array.from(new Set(graph.nodes.map((node) => node.category))).map((name) => ({ name }));
  const option = state.graphMode === "tree" ? treeOption(graph) : forceOption(graph, categories);
  state.chart.setOption(option, true);
}

function forceOption(graph, categories) {
  return {
    tooltip: { formatter: (params) => params.data?.name || params.data?.description || "" },
    legend: [{ data: categories.map((item) => item.name), top: 8 }],
    series: [
      {
        type: "graph",
        layout: "force",
        roam: true,
        draggable: true,
        categories,
        force: { repulsion: 170, edgeLength: [60, 160] },
        label: { show: true, fontSize: 11 },
        data: graph.nodes.map((node) => ({
          id: node.id,
          name: node.name,
          category: categories.findIndex((item) => item.name === node.category),
          symbolSize: Math.min(56, 18 + Number(node.frequency || 1) * 3),
          raw: node,
        })),
        links: graph.edges.map((edge) => ({
          source: edge.source,
          target: edge.target,
          value: edge.weight,
          description: edge.description,
        })),
        lineStyle: { color: "source", opacity: 0.45 },
      },
    ],
  };
}

function treeOption(graph) {
  const byCategory = {};
  graph.nodes.forEach((node) => {
    byCategory[node.category] ||= [];
    byCategory[node.category].push({ name: node.name, raw: node });
  });
  return {
    tooltip: { trigger: "item" },
    series: [
      {
        type: "tree",
        roam: true,
        top: "4%",
        bottom: "4%",
        data: [{ name: "\u6559\u6750\u77e5\u8bc6", children: Object.entries(byCategory).map(([name, children]) => ({ name, children })) }],
        label: { position: "left", verticalAlign: "middle", align: "right" },
        leaves: { label: { position: "right", verticalAlign: "middle", align: "left" } },
        expandAndCollapse: true,
      },
    ],
  };
}

function renderNodeDetail(node) {
  $("#nodeDetail").innerHTML = `
    <div class="node-card">
      <h3>${node.name}</h3>
      <div class="tag-list">
        <span class="tag">${node.category}</span>
        <span class="tag">${i18n.frequency} ${node.frequency}</span>
        <span class="tag">${i18n.page}${node.page || "?"}${i18n.pageSuffix}</span>
      </div>
      <p>${node.definition || ""}</p>
      <strong>${node.chapter || i18n.unknownChapter}</strong>
      <div class="tag-list">${(node.textbooks || []).map((name) => `<span class="tag">${name}</span>`).join("")}</div>
    </div>
  `;
}

async function loadIntegration() {
  try {
    const data = await api("/api/integration");
    $("#beforeNodes").textContent = fmtNumber(data.stats.before_nodes);
    $("#afterNodes").textContent = fmtNumber(data.stats.after_nodes);
    $("#reductionRatio").textContent = fmtPct(data.stats.node_reduction_ratio);
    const tbody = $("#decisionTable");
    tbody.innerHTML = "";
    data.decisions.slice(0, 60).forEach((item) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `<td>${item.action}</td><td>${item.confidence}</td><td>${item.reason}</td>`;
      tbody.appendChild(tr);
    });
  } catch (error) {
    $("#decisionTable").innerHTML = `<tr><td colspan="3">${error.message}</td></tr>`;
  }
}

async function loadCompression() {
  try {
    const data = await api("/api/compression");
    $("#originalChars").textContent = fmtNumber(data.original_chars);
    $("#compressedChars").textContent = fmtNumber(data.compressed_chars);
    $("#actualRatio").textContent = fmtPct(data.actual_ratio);
    $("#compressionPreview").textContent = data.compressed_markdown || "";
  } catch (error) {
    $("#compressionPreview").textContent = error.message;
  }
}

async function askQuestion(event) {
  event.preventDefault();
  const question = $("#questionInput").value.trim();
  if (!question) return;
  $("#answerBox").textContent = i18n.searching;
  $("#citationBadge").textContent = i18n.validating;
  $("#citationBadge").className = "badge warn";
  try {
    const data = await api("/api/rag/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    $("#answerBox").textContent = data.answer || "";
    const ok = data.citation_validation?.has_required_citations && !(data.citation_validation?.ragflow_id_markers_remaining || []).length;
    $("#citationBadge").textContent = ok ? i18n.citationOk : i18n.citationWarn;
    $("#citationBadge").className = ok ? "badge" : "badge error";
    renderCitations(data.citations || [], data.source_chunks || []);
  } catch (error) {
    $("#answerBox").textContent = error.message;
    $("#citationBadge").textContent = i18n.queryFailed;
    $("#citationBadge").className = "badge error";
  }
}

function renderCitations(citations, chunks) {
  const container = $("#citations");
  container.innerHTML = "";
  citations.forEach((citation, index) => {
    const chunk = chunks[index] || {};
    const card = document.createElement("div");
    card.className = "citation-card";
    card.innerHTML = `
      <strong>${citation.citation}</strong>
      <div>${i18n.relevance}: ${Number(citation.relevance_score || 0).toFixed(3)}</div>
      <details>
        <summary>${i18n.sourceChunk}</summary>
        <p>${(chunk.content || "").slice(0, 520)}</p>
      </details>
    `;
    container.appendChild(card);
  });
}

async function sendTeacherFeedback(event) {
  event.preventDefault();
  const input = $("#teacherInput");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  const log = $("#teacherLog");
  log.textContent += `${i18n.teacher}: ${message}\n`;
  try {
    const data = await api("/api/integration/teacher", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    log.textContent += `${i18n.system}: ${data.reply}\n`;
  } catch (error) {
    log.textContent += `${i18n.system}: ${error.message}\n`;
  }
}

async function loadReport() {
  try {
    const [report, architecture] = await Promise.all([api("/api/report"), api("/api/architecture")]);
    $("#reportPreview").textContent = report.markdown || "";
    $("#architecturePreview").textContent = architecture.markdown || "";
  } catch (error) {
    $("#reportPreview").textContent = error.message;
  }
}

function setGraphMode(mode) {
  state.graphMode = mode;
  $$("[data-graph-mode]").forEach((button) => button.classList.toggle("active", button.dataset.graphMode === mode));
  renderGraph();
}

function initEvents() {
  $$(".nav button").forEach((button) => button.addEventListener("click", () => showView(button.dataset.view)));
  $("#refreshStatusBtn").addEventListener("click", loadStatus);
  $("#uploadIndexBtn").addEventListener("click", uploadAndIndex);
  $("#pathIndexBtn").addEventListener("click", indexByPath);
  $("#runIntegrationBtn").addEventListener("click", loadIntegration);
  $("#runCompressionBtn").addEventListener("click", loadCompression);
  $("#queryForm").addEventListener("submit", askQuestion);
  $("#teacherForm").addEventListener("submit", sendTeacherFeedback);
  $("#generateReportBtn").addEventListener("click", loadReport);
  $("[data-graph-mode='force']").addEventListener("click", () => setGraphMode("force"));
  $("[data-graph-mode='tree']").addEventListener("click", () => setGraphMode("tree"));

  const input = $("#fileInput");
  const dropZone = $("#dropZone");
  input.addEventListener("change", () => {
    addFiles(input.files);
    input.value = "";
  });
  ["dragenter", "dragover"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.add("dragging");
    });
  });
  ["dragleave", "drop"].forEach((eventName) => {
    dropZone.addEventListener(eventName, (event) => {
      event.preventDefault();
      dropZone.classList.remove("dragging");
    });
  });
  dropZone.addEventListener("drop", (event) => {
    addFiles(event.dataTransfer.files);
  });
  window.addEventListener("resize", () => state.chart?.resize());
}

async function boot() {
  $("#statusText").textContent = i18n.statusLoading;
  initEvents();
  if (window.lucide) lucide.createIcons();
  await loadStatus();
  await Promise.allSettled([loadGraph(), loadCompression()]);
}

boot();
