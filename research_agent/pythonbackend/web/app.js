const form = document.querySelector("#researchForm");
const questionInput = document.querySelector("#question");
const runButton = document.querySelector("#runButton");
const cancelButton = document.querySelector("#cancelButton");
const clearButton = document.querySelector("#clearButton");
const maxIterationsInput = document.querySelector("#maxIterations");
const plannerModelInput = document.querySelector("#plannerModel");
const evaluatorModelInput = document.querySelector("#evaluatorModel");
const writerModelInput = document.querySelector("#writerModel");
const logBox = document.querySelector("#logBox");
const answerBox = document.querySelector("#answer");
const answerStatus = document.querySelector("#answerStatus");
const runTitle = document.querySelector("#runTitle");
const timer = document.querySelector("#timer");
const fileLinks = document.querySelector("#fileLinks");
const runStateText = document.querySelector("#runStateText");
const llmStatus = document.querySelector("#llmStatus");
const searchStatus = document.querySelector("#searchStatus");
const loopStatus = document.querySelector("#loopStatus");
const sourceSummary = document.querySelector("#sourceSummary");
const factsSummary = document.querySelector("#factsSummary");
const failedSummary = document.querySelector("#failedSummary");
const sourceTableBody = document.querySelector("#sourceTableBody");
const failedPages = document.querySelector("#failedPages");
const visibleFactsSummary = document.querySelector("#visibleFactsSummary");
const factsList = document.querySelector("#factsList");
const sourcesBlock = document.querySelector("#sourcesBlock");
const failedPagesBlock = document.querySelector("#failedPagesBlock");
const factsBlock = document.querySelector("#factsBlock");
const cacheStatus = document.querySelector("#cacheStatus");
const cacheDetails = document.querySelector("#cacheDetails");
const historyList = document.querySelector("#historyList");
const refreshHistoryButton = document.querySelector("#refreshHistoryButton");
const clearCacheButton = document.querySelector("#clearCacheButton");
const canvas = document.querySelector("#agentCanvas");

let currentRunId = null;
let pollTimer = null;
let animationRunning = false;

function setPill(el, text, cls) {
  el.textContent = text;
  el.className = `pill ${cls || ""}`.trim();
}

function escapeHtml(value) {
  const text = String(value ?? "");
  return text.replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  }[char]));
}

function markdownToHtml(markdown) {
  const lines = markdown.split(/\r?\n/);
  const html = [];
  let inList = false;

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    if (!line.trim()) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      continue;
    }

    const heading = line.match(/^(#{1,3})\s+(.*)$/);
    if (heading) {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
      const level = heading[1].length + 1;
      html.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      continue;
    }

    const bullet = line.match(/^[-*]\s+(.*)$/);
    if (bullet) {
      if (!inList) {
        html.push("<ul>");
        inList = true;
      }
      html.push(`<li>${inlineMarkdown(bullet[1])}</li>`);
      continue;
    }

    if (inList) {
      html.push("</ul>");
      inList = false;
    }
    html.push(`<p>${inlineMarkdown(line)}</p>`);
  }

  if (inList) html.push("</ul>");
  return html.join("");
}

function inlineMarkdown(text) {
  let html = escapeHtml(text);
  html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return html;
}

function formatDate(seconds) {
  if (!seconds) return "Unknown time";
  return new Date(seconds * 1000).toLocaleString();
}

function renderCacheSummary(summary) {
  if (!summary) return;
  const total = (summary.search_entries || 0) + (summary.scrape_entries || 0) + (summary.llm_entries || 0);
  const label = `${summary.backend || "cache"}: ${total} entries, ${summary.run_history_entries || 0} runs`;
  if (cacheDetails) {
    cacheDetails.textContent = label;
    cacheDetails.className = "pill subtle";
  }
}

async function loadStatus() {
  try {
    const response = await fetch("/api/status");
    const status = await response.json();
    if (!status.ok) {
      setPill(llmStatus, "Config error", "bad");
      setPill(searchStatus, "Search", "warn");
      setPill(loopStatus, "Loop", "warn");
      return;
    }

    setPill(llmStatus, status.llm_ready ? `Planner ${status.planner_model} / Writer ${status.writer_model}` : "LLM not configured", status.llm_ready ? "good" : "bad");
    setPill(searchStatus, status.brave_ready ? `${status.search_provider} + Brave` : `${status.search_provider}`, status.search_provider ? "good" : "warn");
    setPill(loopStatus, `${status.max_iterations} rounds`, "good");
    if (cacheStatus) {
      const cacheOn = status.cache_enabled;
      const hits = status.cache_stats?.hits ?? 0;
      const label = cacheOn ? `Cache on (${hits} hits)` : "Cache off";
      setPill(cacheStatus, label, cacheOn ? "good" : "subtle");
    }
    renderCacheSummary(status.cache_summary);

    maxIterationsInput.max = status.max_ui_iterations || 5;
    maxIterationsInput.value = status.max_iterations || 2;
    plannerModelInput.value = status.planner_model || "";
    evaluatorModelInput.value = status.evaluator_model || "";
    writerModelInput.value = status.writer_model || "";
  } catch {
    setPill(llmStatus, "Server offline", "bad");
  }
}

async function loadHistory() {
  if (!historyList) return;
  try {
    const response = await fetch("/api/history");
    const payload = await response.json();
    const runs = payload.runs || [];
    if (!runs.length) {
      historyList.innerHTML = '<p class="muted">No saved runs yet.</p>';
      return;
    }
    historyList.innerHTML = runs.map((run) => {
      const files = run.files || {};
      const links = [
        files.markdown ? `<a href="${files.markdown}" target="_blank">Markdown</a>` : "",
        files.debug ? `<a href="${files.debug}" target="_blank">Debug</a>` : "",
        files.log ? `<a href="${files.log}" target="_blank">Log</a>` : "",
      ].filter(Boolean).join("");
      const preview = run.answer_preview || run.error || "Run saved without a preview.";
      const iterations = run.run_config?.max_iterations ? `${run.run_config.max_iterations} rounds` : "default rounds";
      return `
        <article class="history-item">
          <div class="history-meta">
            <span>${escapeHtml(run.status || "unknown")}</span>
            <span>${escapeHtml(formatDate(run.created_at))}</span>
            <span>${escapeHtml(iterations)}</span>
          </div>
          <h3>${escapeHtml(run.question || "Untitled run")}</h3>
          <p>${escapeHtml(preview)}</p>
          <div class="history-links">${links}</div>
        </article>
      `;
    }).join("");
  } catch {
    historyList.innerHTML = '<p class="muted">Could not load run history.</p>';
  }
}

async function loadCache() {
  try {
    const response = await fetch("/api/cache");
    const summary = await response.json();
    renderCacheSummary(summary);
  } catch {
    if (cacheDetails) cacheDetails.textContent = "Cache unavailable";
  }
}

function updateStage(logs, status) {
  const text = logs.join("\n").toLowerCase();
  const stages = [
    ["planning", "planning research"],
    ["search", "search round"],
    ["scrape", "scraped"],
    ["evaluate", "evaluating coverage"],
    ["write", "writing final answer"],
  ];

  let activeIndex = -1;
  stages.forEach(([key, marker], index) => {
    if (text.includes(marker)) activeIndex = index;
    const el = document.querySelector(`.step[data-step="${key}"]`);
    el.classList.toggle("active", index === activeIndex && status === "running");
    el.classList.toggle("done", index < activeIndex || status === "completed");
  });
}

function renderLogs(logs) {
  if (!logs.length) {
    logBox.innerHTML = '<p class="muted">Logs will appear here.</p>';
    return;
  }
  logBox.innerHTML = logs.map((line) => {
    const lower = line.toLowerCase();
    const cls = lower.includes("error") || lower.includes("failed") ? "error" : lower.includes("warning") ? "warn" : "";
    return `<div class="log-line ${cls}">${escapeHtml(line)}</div>`;
  }).join("");
  logBox.scrollTop = logBox.scrollHeight;
}

function renderFiles(files) {
  const links = [];
  if (files?.markdown) links.push(`<a href="${files.markdown}" target="_blank">Markdown</a>`);
  if (files?.debug) links.push(`<a href="${files.debug}" target="_blank">Debug JSON</a>`);
  if (files?.log) links.push(`<a href="${files.log}" target="_blank">Run Log</a>`);
  fileLinks.innerHTML = links.join("");
}

function qualityClass(label) {
  if (label === "high") return "quality-high";
  if (label === "medium") return "quality-medium";
  if (label === "low") return "quality-low";
  return "quality-poor";
}

function sourceUrl(url) {
  return /^https?:\/\//i.test(url || "") ? escapeHtml(url) : "#";
}

function setCollapsibleOpen(block, open) {
  if (!block) return;
  if (open) {
    block.setAttribute("open", "");
  } else {
    block.removeAttribute("open");
  }
}

function renderEvidence(evidence) {
  const sources = evidence?.sources || [];
  const facts = evidence?.facts || [];
  const failed = evidence?.failed_pages || [];
  const factsCount = evidence?.facts_count || 0;

  sourceSummary.textContent = sources.length ? `${sources.length} sources scored` : "No sources yet";
  sourceSummary.className = sources.length ? "pill good" : "pill subtle";
  factsSummary.textContent = `${factsCount} ${factsCount === 1 ? "fact" : "facts"}`;
  failedSummary.textContent = `${failed.length} failed`;

  if (!sources.length) {
    sourceTableBody.innerHTML = '<tr><td colspan="5" class="empty-cell">Run research to inspect sources.</td></tr>';
  } else {
    sourceTableBody.innerHTML = sources.map((source) => {
      const reasons = Array.isArray(source.quality_reasons) ? source.quality_reasons : [];
      const reasonText = reasons.length ? `<span class="source-reasons">${escapeHtml(reasons.join(", "))}</span>` : "";
      const status = source.scraped ? "Scraped" : "Failed";
      const statusClass = source.scraped ? "status-good" : "status-bad";
      return `
        <tr>
          <td>
            <span class="score-badge ${qualityClass(source.quality_label)}">${escapeHtml(source.score)}</span>
            <span class="quality-label">${escapeHtml(source.quality_label)}</span>
          </td>
          <td>
            <a href="${sourceUrl(source.url)}" target="_blank" rel="noreferrer">${escapeHtml(source.id)} ${escapeHtml(source.title)}</a>
            <span class="source-query">${escapeHtml(source.query)}</span>
          </td>
          <td>${escapeHtml(source.domain || "-")}</td>
          <td>${escapeHtml(source.facts_count || 0)}</td>
          <td>
            <span class="status-chip ${statusClass}">${status}</span>
            ${reasonText}
          </td>
        </tr>
      `;
    }).join("");
  }

  if (!failed.length) {
    failedPages.innerHTML = '<p class="muted">No failed pages recorded.</p>';
  } else {
    failedPages.innerHTML = failed.map((page) => {
      const meta = [page.status_code, page.content_type].filter(Boolean).join(" | ");
      return `
        <div class="failed-page">
          <a href="${sourceUrl(page.url)}" target="_blank" rel="noreferrer">${escapeHtml(page.title || page.url)}</a>
          <p>${escapeHtml(page.error || "Unknown scrape error")}</p>
          ${meta ? `<span>${escapeHtml(meta)}</span>` : ""}
        </div>
      `;
    }).join("");
  }

  visibleFactsSummary.textContent = facts.length ? `${facts.length} shown` : "0 shown";
  if (!facts.length) {
    factsList.innerHTML = '<p class="muted">Extracted facts will appear here after a run completes.</p>';
    return;
  }

  factsList.innerHTML = facts.map((fact) => `
    <div class="fact-item">
      <div class="fact-meta">${escapeHtml(fact.id)}<br />${escapeHtml(fact.source_id)}</div>
      <p class="fact-text">
        ${escapeHtml(fact.text)}
        <span class="fact-source">${escapeHtml(fact.source_title)}</span>
      </p>
    </div>
  `).join("");
}

function setRunState(status) {
  document.body.classList.remove("running", "cancelling", "cancelled", "completed", "failed");
  document.body.classList.add(status || "idle");
  runStateText.textContent = status ? status[0].toUpperCase() + status.slice(1) : "Idle";
}

function runOptions() {
  return {
    max_iterations: Number(maxIterationsInput.value || 1),
    planner_model: plannerModelInput.value.trim(),
    evaluator_model: evaluatorModelInput.value.trim(),
    writer_model: writerModelInput.value.trim(),
  };
}

function setControlsRunning(isRunning) {
  runButton.disabled = isRunning;
  cancelButton.disabled = !isRunning;
  maxIterationsInput.disabled = isRunning;
  plannerModelInput.disabled = isRunning;
  evaluatorModelInput.disabled = isRunning;
  writerModelInput.disabled = isRunning;
}

async function pollRun() {
  if (!currentRunId) return;
  const response = await fetch(`/api/runs/${currentRunId}`);
  const run = await response.json();

  runTitle.textContent = run.status === "running" ? "Research in progress" : `Run ${run.status}`;
  timer.textContent = `${run.elapsed_seconds || 0}s`;
  renderLogs(run.logs || []);
  renderFiles(run.files || {});
  renderEvidence(run.evidence);
  updateStage(run.logs || [], run.status);
  setRunState(run.status);

  if (run.error) {
    answerStatus.textContent = "Failed";
    answerStatus.className = "pill bad";
    answerBox.innerHTML = `<p>${escapeHtml(run.error)}</p>`;
  }

  if (run.answer) {
    answerStatus.textContent = "Complete";
    answerStatus.className = "pill good";
    answerBox.innerHTML = markdownToHtml(run.answer);
  }

  if (run.status === "cancelling") {
    answerStatus.textContent = "Cancelling";
    answerStatus.className = "pill warn";
  }

  if (run.status === "cancelled") {
    answerStatus.textContent = "Cancelled";
    answerStatus.className = "pill warn";
    answerBox.innerHTML = '<p class="muted">Run cancelled.</p>';
  }

  if (run.status === "completed" || run.status === "failed" || run.status === "cancelled") {
    setControlsRunning(false);
    clearInterval(pollTimer);
    pollTimer = null;
    loadStatus();
    loadHistory();
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = questionInput.value.trim();
  if (!question) return;

  setControlsRunning(true);
  answerStatus.textContent = "Running";
  answerStatus.className = "pill warn";
  answerBox.innerHTML = '<p class="muted">Waiting for evidence.</p>';
  logBox.innerHTML = '<p class="muted">Starting run.</p>';
  fileLinks.innerHTML = "";
  renderEvidence(null);
  setRunState("running");

  const response = await fetch("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, options: runOptions() }),
  });
  const run = await response.json();

  if (!response.ok) {
    setControlsRunning(false);
    setRunState("failed");
    answerBox.innerHTML = `<p>${escapeHtml(run.error || "Could not start run.")}</p>`;
    return;
  }

  currentRunId = run.id;
  runTitle.textContent = "Research in progress";
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(pollRun, 800);
  pollRun();
});

refreshHistoryButton?.addEventListener("click", () => {
  loadStatus();
  loadCache();
  loadHistory();
});

clearCacheButton?.addEventListener("click", async () => {
  clearCacheButton.disabled = true;
  try {
    await fetch("/api/cache/clear", { method: "POST" });
    await loadStatus();
    await loadCache();
  } finally {
    clearCacheButton.disabled = false;
  }
});

cancelButton.addEventListener("click", async () => {
  if (!currentRunId) return;
  cancelButton.disabled = true;
  answerStatus.textContent = "Cancelling";
  answerStatus.className = "pill warn";
  setRunState("cancelling");
  await fetch(`/api/runs/${currentRunId}/cancel`, { method: "POST" });
  pollRun();
});

clearButton.addEventListener("click", () => {
  currentRunId = null;
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
  setControlsRunning(false);
  runTitle.textContent = "No active run";
  timer.textContent = "0.0s";
  logBox.innerHTML = '<p class="muted">Logs will appear here.</p>';
  answerBox.innerHTML = '<p class="muted">The final answer will render here when the run completes.</p>';
  answerStatus.textContent = "Waiting";
  answerStatus.className = "pill subtle";
  fileLinks.innerHTML = "";
  setCollapsibleOpen(sourcesBlock, false);
  setCollapsibleOpen(failedPagesBlock, false);
  setCollapsibleOpen(factsBlock, false);
  renderEvidence(null);
  setRunState("idle");
  document.querySelectorAll(".step").forEach((step) => step.classList.remove("active", "done"));
});

function drawCanvas() {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.floor(rect.width * dpr);
  canvas.height = Math.floor(rect.height * dpr);
  ctx.scale(dpr, dpr);

  const nodes = Array.from({ length: 24 }, (_, i) => ({
    x: (i * 53) % rect.width,
    y: 34 + ((i * 79) % Math.max(80, rect.height - 68)),
    r: 2 + (i % 4),
    speed: 0.25 + (i % 5) * 0.08,
  }));

  function frame(time) {
    ctx.clearRect(0, 0, rect.width, rect.height);
    ctx.fillStyle = "rgba(255,255,255,0.02)";
    ctx.fillRect(0, 0, rect.width, rect.height);

    nodes.forEach((node, i) => {
      const x = (node.x + time * 0.012 * node.speed) % rect.width;
      const y = node.y + Math.sin(time * 0.001 + i) * 14;

      for (let j = i + 1; j < nodes.length; j += 1) {
        const other = nodes[j];
        const ox = (other.x + time * 0.012 * other.speed) % rect.width;
        const oy = other.y + Math.sin(time * 0.001 + j) * 14;
        const distance = Math.hypot(x - ox, y - oy);
        if (distance < 122) {
          ctx.strokeStyle = `rgba(255,255,255,${0.18 - distance / 760})`;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(x, y);
          ctx.lineTo(ox, oy);
          ctx.stroke();
        }
      }

      ctx.fillStyle = i % 3 === 0 ? "#d98e04" : i % 3 === 1 ? "#0f8b8d" : "#f7f4ee";
      ctx.beginPath();
      ctx.arc(x, y, node.r, 0, Math.PI * 2);
      ctx.fill();
    });

    if (animationRunning) requestAnimationFrame(frame);
  }

  animationRunning = true;
  requestAnimationFrame(frame);
}

window.addEventListener("resize", () => {
  animationRunning = false;
  setTimeout(drawCanvas, 80);
});

loadStatus();
loadCache();
loadHistory();
drawCanvas();
