(() => {
  const SAMPLE_TICKETS = [
    {
      ticket_id: "TKT-10482",
      subject: "Duplicate monthly charge",
      body: "Hi, I was charged twice for my April subscription on my card. Please review this duplicate billing issue as soon as possible."
    },
    {
      ticket_id: "TKT-10491",
      subject: "Account hacked and unauthorized order",
      body: "Someone changed my account email without permission and placed unauthorized purchases I did not make! Please lock my account immediately."
    },
    {
      ticket_id: "TKT-10504",
      subject: "Checkout page crashes on submit",
      body: "Every time I click Pay on the checkout screen, the page throws an unhandled error and freezes."
    },
    {
      ticket_id: "TKT-10519",
      subject: "Dark mode suggestion",
      body: "Love the product! Could you add customizable keyboard shortcuts and dark theme presets? Super urgent for our designer's aesthetic!"
    }
  ];

  const VIEW_TITLES = {
    triage: "AI Ticket Triage",
    history: "Ticket History",
    analytics: "Analytics",
    evaluation: "Evaluation & Accuracy",
    status: "Settings & API Status"
  };

  let sampleIdx = 0;
  let charts = {};
  let activeModalTicket = null;
  let searchTimer = null;
  let toastTimer = null;

  const $ = (id) => document.getElementById(id);

  function esc(val) {
    return String(val ?? "").replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  function priorityTagClass(priority) {
    if (priority.startsWith("P1")) return "tag-p1";
    if (priority.startsWith("P2")) return "tag-p2";
    if (priority.startsWith("P3")) return "tag-p3";
    return "tag-p4";
  }

  function showToast(message, type = "success") {
    const el = $("toast");
    if (!el) return;
    const icon = type === "error"
      ? `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/></svg>`
      : `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#10B981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>`;
    el.innerHTML = `${icon}<span>${esc(message)}</span>`;
    el.className = `toast ${type}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function setAlert(id, message, type = "info") {
    const el = $(id);
    if (!el) return;
    if (!message) {
      el.className = "alert hidden";
      el.textContent = "";
      return;
    }
    el.className = `alert ${type}`;
    el.textContent = message;
  }

  function setButtonLoading(button, isLoading, text) {
    if (!button.dataset.idleHtml) {
      button.dataset.idleHtml = button.innerHTML;
    }
    button.disabled = isLoading;
    if (isLoading) {
      button.innerHTML = `<span class="spinner"></span><span>${esc(text)}</span>`;
    } else {
      button.innerHTML = button.dataset.idleHtml;
    }
  }

  function setInputMode(mode) {
    const isSingle = mode === "single";
    $("modeSingleBtn").classList.toggle("active", isSingle);
    $("modeCsvBtn").classList.toggle("active", !isSingle);
    $("modeSingleBtn").setAttribute("aria-selected", String(isSingle));
    $("modeCsvBtn").setAttribute("aria-selected", String(!isSingle));
    $("paneSingle").classList.toggle("hidden", !isSingle);
    $("paneCsv").classList.toggle("hidden", isSingle);
  }

  function applyPreset(idx) {
    const s = SAMPLE_TICKETS[idx % SAMPLE_TICKETS.length];
    $("ticketId").value = s.ticket_id;
    $("ticketSubject").value = s.subject;
    $("ticketBody").value = s.body;
    $("charCount").textContent = `${s.body.length} / 10000`;
    setAlert("triageAlert", "");
    document.querySelectorAll(".preset-chip").forEach((pill) => {
      pill.classList.toggle("active", Number(pill.dataset.preset) === (idx % SAMPLE_TICKETS.length));
    });
  }

  function switchView(viewName) {
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    document.querySelectorAll(".view").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    $("topbarTitle").textContent = VIEW_TITLES[viewName] || "AI Ticket Triage";
    if (isMobileViewport()) closeSidebar();

    if (viewName === "history") loadHistory();
    if (viewName === "analytics") loadAnalytics();
    if (viewName === "evaluation") loadEvaluation();
    if (viewName === "status") loadHealthStatus();
  }

  function isMobileViewport() {
    return window.matchMedia("(max-width: 780px)").matches;
  }

  function closeSidebar() {
    if (isMobileViewport()) {
      $("sidebar").classList.remove("open");
      $("sidebarBackdrop").classList.add("hidden");
    } else {
      document.querySelector(".app-shell").classList.add("sidebar-collapsed");
    }
  }

  function toggleSidebar() {
    if (isMobileViewport()) {
      const opening = !$("sidebar").classList.contains("open");
      $("sidebar").classList.toggle("open", opening);
      $("sidebarBackdrop").classList.toggle("hidden", !opening);
    } else {
      document.querySelector(".app-shell").classList.toggle("sidebar-collapsed");
    }
  }

  async function copyText(text, btn) {
    try {
      await navigator.clipboard.writeText(text);
      const original = btn.innerHTML;
      btn.textContent = "Copied";
      showToast("Suggested reply copied to clipboard.");
      setTimeout(() => { btn.innerHTML = original; }, 1400);
    } catch {
      showToast("Could not access clipboard.", "error");
    }
  }

  function setInspectorLoading(isLoading) {
    $("resultsSkeleton").classList.toggle("hidden", !isLoading);
    if (isLoading) {
      $("resultsEmpty").classList.add("hidden");
      $("resultsContainer").classList.add("hidden");
      $("batchSummaryBar").classList.add("hidden");
      $("resultSourceChip").classList.add("hidden");
    }
  }

  function renderResults(items, source) {
    const empty = $("resultsEmpty");
    const container = $("resultsContainer");
    const sourceChip = $("resultSourceChip");
    const batchBar = $("batchSummaryBar");

    $("resultsSkeleton").classList.add("hidden");

    if (!items || !items.length) {
      empty.classList.remove("hidden");
      container.classList.add("hidden");
      sourceChip.classList.add("hidden");
      batchBar.classList.add("hidden");
      return;
    }

    empty.classList.add("hidden");
    container.classList.remove("hidden");
    sourceChip.classList.remove("hidden");
    sourceChip.textContent = source;

    if (items.length > 1) {
      const p1p2 = items.filter((i) => i.priority.startsWith("P1") || i.priority.startsWith("P2")).length;
      const review = items.filter((i) => i.needs_review).length;
      batchBar.classList.remove("hidden");
      batchBar.innerHTML = `
        <span><strong>${items.length}</strong> tickets processed</span>
        <span><strong>${p1p2}</strong> P1/P2 urgent · <strong>${review}</strong> flagged for review</span>
      `;
    } else {
      batchBar.classList.add("hidden");
    }

    container.innerHTML = items.map((item, index) => {
      const confidencePct = Math.round((item.confidence ?? 0) * 100);
      const isFallback = item.source !== "llm+rules";
      const notesHtml = (item.rule_notes && item.rule_notes.length)
        ? `<ul class="rule-notes">${item.rule_notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`
        : "";
      const alertFlags = (item.needs_review || item.prompt_injection_detected)
        ? `<div class="alert-flags">
            ${item.needs_review ? '<span class="tag tag-review">Needs Human Review</span>' : ""}
            ${item.prompt_injection_detected ? '<span class="tag tag-injection">Prompt Injection Flagged</span>' : ""}
          </div>`
        : "";

      return `
        <article class="result-card">
          <div class="result-top">
            <span class="result-id">${esc(item.ticket_id)}</span>
            <span class="source-tag ${isFallback ? "is-fallback" : ""}">${esc(item.source)}</span>
          </div>

          <div class="prop-grid">
            <div class="prop-item">
              <span class="prop-label">Category</span>
              <div class="prop-value"><span class="tag tag-accent">${esc(item.category)}</span></div>
            </div>
            <div class="prop-item">
              <span class="prop-label">Priority</span>
              <div class="prop-value"><span class="tag ${priorityTagClass(item.priority)}">${esc(item.priority)}</span></div>
            </div>
            <div class="prop-item">
              <span class="prop-label">Sentiment</span>
              <div class="prop-value"><span class="tag">${esc(item.sentiment)}</span></div>
            </div>
            <div class="prop-item">
              <span class="prop-label">Assigned Team</span>
              <div class="prop-value">${esc(item.team)}</div>
            </div>
            <div class="prop-item">
              <span class="prop-label">Confidence</span>
              <div class="prop-value">
                <span class="mono-text">${confidencePct}%</span>
                <span class="muted-text">${item.needs_review ? "Review advised" : "Auto-confident"}</span>
              </div>
              <div class="confidence-bar"><div class="confidence-fill" style="width:${confidencePct}%"></div></div>
            </div>
            <div class="prop-item">
              <span class="prop-label">Classification Mode</span>
              <div class="prop-value mono-text">${esc(item.source)}</div>
            </div>
          </div>

          ${alertFlags}
          <div class="explanation-box"><strong>Reasoning:</strong> ${esc(item.explanation)}</div>
          ${notesHtml}

          <div class="reply-box">
            <div class="reply-header">
              <span>Suggested First Reply</span>
              <button class="btn btn-ghost btn-xs copy-reply-btn" data-index="${index}" type="button">Copy Reply</button>
            </div>
            <div class="reply-text">${esc(item.reply)}</div>
          </div>
        </article>
      `;
    }).join("");

    container.querySelectorAll(".copy-reply-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.index);
        copyText(items[idx].reply, btn);
      });
    });
  }

  async function handleTicketSubmit(e) {
    e.preventDefault();
    const body = $("ticketBody").value.trim();
    if (body.length < 3) {
      setAlert("triageAlert", "Please enter a customer ticket message (at least 3 characters).", "error");
      return;
    }

    const btn = $("triageBtn");
    setButtonLoading(btn, true, "Classifying...");
    setAlert("triageAlert", "");
    setInspectorLoading(true);

    try {
      const res = await fetch("/api/triage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ticket_id: $("ticketId").value.trim(),
          subject: $("ticketSubject").value.trim(),
          body
        })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to classify ticket.");
      renderResults(data.results, data.source);
      showToast(`Ticket classified (${data.source}) and saved.`);
      loadHealthStatus();
    } catch (err) {
      setInspectorLoading(false);
      $("resultsEmpty").classList.remove("hidden");
      setAlert("triageAlert", err.message || "Request failed.", "error");
      showToast(err.message || "Classification failed.", "error");
    } finally {
      setButtonLoading(btn, false, "Triage Ticket");
    }
  }

  async function handleCsvUpload() {
    const fileInput = $("csvFile");
    const file = fileInput.files[0];
    if (!file) {
      setAlert("csvAlert", "Please select a .csv file to upload.", "error");
      return;
    }

    const btn = $("uploadCsvBtn");
    setButtonLoading(btn, true, "Processing CSV...");
    setAlert("csvAlert", "");
    setInspectorLoading(true);

    try {
      const formData = new FormData();
      formData.append("file", file);
      const res = await fetch("/api/triage/csv", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "CSV upload failed.");
      renderResults(data.results, data.source);
      showToast(`Processed ${data.results.length} tickets (${data.source}).`);
      fileInput.value = "";
      updateSelectedCsvLabel(null);
    } catch (err) {
      setInspectorLoading(false);
      $("resultsEmpty").classList.remove("hidden");
      setAlert("csvAlert", err.message || "CSV upload failed.", "error");
      showToast(err.message || "CSV upload failed.", "error");
    } finally {
      setButtonLoading(btn, false, "Process CSV Batch");
    }
  }

  // History
  async function loadHistory() {
    const params = new URLSearchParams();
    const q = $("searchInput").value.trim();
    const category = $("filterCategory").value;
    const priority = $("filterPriority").value;
    const sentiment = $("filterSentiment").value;
    const needsReview = $("filterReview").value;

    if (q) params.set("q", q);
    if (category) params.set("category", category);
    if (priority) params.set("priority", priority);
    if (sentiment) params.set("sentiment", sentiment);
    if (needsReview) params.set("needs_review", needsReview);

    $("historySkeleton").classList.remove("hidden");
    $("historyTableWrap").classList.add("hidden");
    $("historyEmpty").classList.add("hidden");

    try {
      const res = await fetch("/api/tickets?" + params.toString());
      const rows = await res.json();
      const tbody = $("historyTableBody");

      $("historySkeleton").classList.add("hidden");

      if (!rows.length) {
        tbody.innerHTML = "";
        $("historyEmpty").classList.remove("hidden");
        return;
      }

      $("historyTableWrap").classList.remove("hidden");
      tbody.innerHTML = rows.map((row) => `
        <tr data-id="${row.id}">
          <td>
            <span class="mono-text">${esc(row.ticket_id)}</span>
            ${row.subject ? `<div class="muted-text">${esc(row.subject.slice(0, 42))}</div>` : ""}
          </td>
          <td><span class="tag tag-accent">${esc(row.category)}</span></td>
          <td><span class="tag ${priorityTagClass(row.priority)}">${esc(row.priority)}</span></td>
          <td>${esc(row.sentiment)}</td>
          <td>${esc(row.team)}</td>
          <td class="mono-text">${Math.round((row.confidence ?? 0) * 100)}%${row.needs_review ? " · Review" : ""}</td>
          <td><span class="source-tag ${row.source !== "llm+rules" ? "is-fallback" : ""}">${esc(row.source)}</span></td>
          <td class="muted-text">${esc(row.created_at)}</td>
          <td><span class="row-inspect">Inspect &rarr;</span></td>
        </tr>
      `).join("");

      tbody.querySelectorAll("tr").forEach((tr) => {
        tr.addEventListener("click", () => openTicketModal(tr.dataset.id));
      });
    } catch (err) {
      $("historySkeleton").classList.add("hidden");
      console.error("Failed to load history", err);
    }
  }

  async function openTicketModal(id) {
    try {
      const res = await fetch(`/api/tickets/${encodeURIComponent(id)}`);
      if (!res.ok) return;
      const t = await res.json();
      activeModalTicket = t;
      $("modalTitle").textContent = `${t.ticket_id}${t.subject ? " — " + t.subject : ""}`;
      $("modalSub").textContent = `Record #${t.id} · ${t.created_at} · ${t.source}`;

      const notes = (t.rule_notes && t.rule_notes.length)
        ? `<ul class="rule-notes">${t.rule_notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>`
        : "";

      $("modalBody").innerHTML = `
        <div class="alert-flags">
          <span class="tag tag-accent">${esc(t.category)}</span>
          <span class="tag ${priorityTagClass(t.priority)}">${esc(t.priority)}</span>
          <span class="tag">${esc(t.sentiment)}</span>
          <span class="tag">${esc(t.team)}</span>
          ${t.needs_review ? '<span class="tag tag-review">Needs Review</span>' : ""}
          ${t.prompt_injection_detected ? '<span class="tag tag-injection">Prompt Injection Flagged</span>' : ""}
        </div>
        <div class="reply-box">
          <div class="reply-header"><span>Customer Message</span></div>
          <div class="reply-text">${esc(t.body)}</div>
        </div>
        <div class="explanation-box">
          <strong>Reasoning (${Math.round((t.confidence ?? 0) * 100)}% confidence):</strong> ${esc(t.explanation)}
        </div>
        ${notes}
        <div class="reply-box">
          <div class="reply-header"><span>Suggested First Reply</span></div>
          <div class="reply-text">${esc(t.reply)}</div>
        </div>
      `;
      $("ticketModal").classList.remove("hidden");
    } catch (err) {
      console.error("Could not load ticket details", err);
    }
  }

  function closeModal() {
    $("ticketModal").classList.add("hidden");
    activeModalTicket = null;
  }

  // Analytics
  function renderChart(key, canvasId, type, labels, values, horizontal = false) {
    if (charts[key]) charts[key].destroy();
    const palette = ["#7C5CFF", "#38BDF8", "#10B981", "#F59E0B", "#EF4444", "#A855F7", "#64748B", "#EC4899"];
    const ctx = $(canvasId);
    charts[key] = new Chart(ctx, {
      type,
      data: {
        labels,
        datasets: [{
          label: "Tickets",
          data: values,
          backgroundColor: type === "doughnut" ? palette.slice(0, labels.length) : "rgba(124, 92, 255, 0.82)",
          borderColor: type === "doughnut" ? "#151518" : "#9F87FF",
          borderWidth: type === "doughnut" ? 2 : 1,
          borderRadius: type === "bar" ? 4 : 0
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: horizontal ? "y" : "x",
        plugins: {
          tooltip: {
            backgroundColor: "#1B1B20",
            borderColor: "rgba(255,255,255,0.12)",
            borderWidth: 1,
            titleColor: "#FAFAFA",
            bodyColor: "#D4D4D8",
            padding: 10
          },
          legend: {
            display: type === "doughnut",
            position: "bottom",
            labels: { color: "#A1A1AA", boxWidth: 10, font: { size: 11 } }
          }
        },
        scales: type === "doughnut" ? {} : {
          x: {
            beginAtZero: true,
            ticks: { color: "#A1A1AA", precision: 0 },
            grid: { color: "rgba(255,255,255,0.05)" }
          },
          y: {
            beginAtZero: true,
            ticks: { color: "#A1A1AA", precision: 0 },
            grid: { color: "rgba(255,255,255,0.05)" }
          }
        }
      }
    });
  }

  async function loadAnalytics() {
    try {
      const [statsRes, healthRes] = await Promise.all([
        fetch("/api/stats"),
        fetch("/health")
      ]);
      const data = await statsRes.json();
      const health = await healthRes.json();

      $("kpiTotal").textContent = data.total ?? 0;
      $("kpiUrgent").textContent = data.urgent_priority_count ?? 0;
      $("kpiReview").textContent = data.needs_review_count ?? 0;
      $("kpiMode").textContent = health.ai?.configured ? health.ai.model : "rules-fallback";

      const hasData = (data.total ?? 0) > 0;
      $("analyticsEmpty").classList.toggle("hidden", hasData);
      $("analyticsChartsWrap").classList.toggle("hidden", !hasData);

      if (hasData) {
        renderChart("cat", "chartCategory", "bar", data.categories.map((x) => x.label), data.categories.map((x) => x.value), true);
        renderChart("pri", "chartPriority", "bar", data.priorities.map((x) => x.label.split(" - ")[0]), data.priorities.map((x) => x.value));
        renderChart("sent", "chartSentiment", "doughnut", data.sentiments.map((x) => x.label), data.sentiments.map((x) => x.value));
        renderChart("team", "chartTeam", "bar", data.teams.map((x) => x.label), data.teams.map((x) => x.value), true);
      }

      const activityEl = $("recentActivityList");
      if (!data.recent_activity || !data.recent_activity.length) {
        activityEl.innerHTML = `<div class="muted-text">No recent ticket activity recorded.</div>`;
      } else {
        activityEl.innerHTML = data.recent_activity.map((t) => `
          <div class="activity-item">
            <div class="activity-main">
              <div class="activity-title"><span class="mono-text">${esc(t.ticket_id)}</span> · ${esc(t.subject || t.body.slice(0, 60))}</div>
              <div class="activity-sub">${esc(t.team)} · ${esc(t.source)} · ${esc(t.created_at)}</div>
            </div>
            <div class="inline-actions">
              <span class="tag tag-accent">${esc(t.category)}</span>
              <span class="tag ${priorityTagClass(t.priority)}">${esc(t.priority.split(" - ")[0])}</span>
            </div>
          </div>
        `).join("");
      }
    } catch (err) {
      console.error("Failed to load analytics", err);
    }
  }

  // Evaluation
  async function loadEvaluation() {
    try {
      const res = await fetch("/api/evaluation");
      const data = await res.json();
      const banner = $("evalBanner");
      const wrap = $("evalMetricsWrap");

      $("evalDatasetInfo").textContent =
        `${data.datasets.evaluation_ticket_count} evaluation tickets · ${data.datasets.synthetic_sample_count} synthetic sample tickets`;

      if (!data.has_measured_results || !data.measured_results) {
        wrap.classList.add("hidden");
        banner.innerHTML = `
          <strong>No measured evaluation run saved yet.</strong>
          Run <code>python evaluate.py</code> from the project root to evaluate
          <code>${esc(data.datasets.evaluation_file)}</code> and save real measured metrics.
        `;
      } else {
        const m = data.measured_results;
        wrap.classList.remove("hidden");
        banner.innerHTML = `
          <strong>Actual Measured Evaluation Results</strong> — Dataset <code>${esc(m.dataset_version)}</code>
          (${m.sample_count} tickets) evaluated via <code>${esc(m.mode)}</code>
          (model: <code>${esc(m.model)}</code>, recorded ${esc(m.evaluated_at)}).
        `;

        $("evalCatAcc").textContent = `${m.metrics.category_accuracy.toFixed(1)}%`;
        $("evalPriAcc").textContent = `${m.metrics.priority_accuracy.toFixed(1)}%`;
        $("evalSentAcc").textContent = `${m.metrics.sentiment_accuracy.toFixed(1)}%`;
        $("evalTeamAcc").textContent = `${m.metrics.team_accuracy.toFixed(1)}%`;
        $("evalExactAcc").textContent = `${m.metrics.exact_match_accuracy.toFixed(1)}%`;

        $("evalMetadataGrid").innerHTML = `
          <div class="kv-row"><span class="kv-key">Evaluation Dataset</span><span class="kv-val">${esc(m.dataset_file)} (${m.sample_count} tickets)</span></div>
          <div class="kv-row"><span class="kv-key">Dataset Version</span><span class="kv-val mono-text">${esc(m.dataset_version)}</span></div>
          <div class="kv-row"><span class="kv-key">Model</span><span class="kv-val mono-text">${esc(m.model)}</span></div>
          <div class="kv-row"><span class="kv-key">Evaluated Timestamp</span><span class="kv-val">${esc(m.evaluated_at)}</span></div>
        `;

        $("evalSourceBreakdown").innerHTML = Object.entries(m.source_counts || {}).map(([k, v]) => `
          <div class="kv-row">
            <span class="kv-key mono-text">${esc(k)}</span>
            <span class="kv-val">${v} / ${m.sample_count} tickets</span>
          </div>
        `).join("");

        const cm = m.category_confusion_matrix;
        if (cm && cm.labels && cm.matrix) {
          const headerCols = cm.labels.map((lbl) => `<th>${esc(lbl)}</th>`).join("");
          const bodyRows = cm.labels.map((actualLbl, i) => {
            const cells = cm.matrix[i].map((val, j) => {
              const cls = i === j ? "cm-diag" : (val > 0 ? "cm-nonzero" : "muted-text");
              return `<td class="${cls}">${val}</td>`;
            }).join("");
            return `<tr><th>${esc(actualLbl)}</th>${cells}</tr>`;
          }).join("");
          $("confusionMatrixWrap").innerHTML = `
            <table>
              <thead><tr><th>Actual \\ Predicted</th>${headerCols}</tr></thead>
              <tbody>${bodyRows}</tbody>
            </table>
          `;
        }
      }

      $("evalPreviewBody").innerHTML = (data.preview_examples || []).map((row) => `
        <tr>
          <td><span class="mono-text">${esc(row.ticket_id)}</span></td>
          <td>${esc(row.subject)}</td>
          <td><span class="tag tag-accent">${esc(row.expected_category)}</span></td>
          <td><span class="tag ${priorityTagClass(row.expected_priority)}">${esc(row.expected_priority)}</span></td>
          <td>${esc(row.expected_sentiment)}</td>
          <td>${esc(row.expected_team)}</td>
          <td class="muted-text">${esc(row.notes)}</td>
        </tr>
      `).join("");
    } catch (err) {
      console.error("Failed to load evaluation", err);
    }
  }

  // Health & Settings
  async function loadHealthStatus() {
    try {
      const res = await fetch("/health");
      const data = await res.json();
      const ai = data.ai || {};
      const configured = Boolean(ai.configured);

      $("sidebarDot").className = `status-dot ${configured ? "online" : "fallback"}`;
      $("topbarDot").className = `status-dot ${configured ? "online" : "fallback"}`;

      $("sidebarModeTitle").textContent = configured ? "Gemini Connected" : "Rules Fallback";
      $("sidebarModeSub").textContent = configured ? ai.model : "API key not configured";
      $("headerModelLabel").textContent = configured ? ai.model : "rules-fallback";

      const diagBanner = $("apiDiagnosticBanner");
      if (diagBanner) {
        if (configured) {
          diagBanner.classList.add("hidden");
        } else {
          diagBanner.className = "notice-banner warn-banner";
          diagBanner.innerHTML = `
            <strong>Fallback mode is active:</strong> ${esc(ai.reason || "GEMINI_API_KEY is not configured.")}
            Set a valid <code>GEMINI_API_KEY</code> in your root <code>.env</code> file to enable <code>llm+rules</code>.
          `;
        }
      }

      $("runtimeStatusList").innerHTML = `
        <div class="kv-row"><span class="kv-key">Service Status</span><span class="kv-val">${esc(data.status)}</span></div>
        <div class="kv-row"><span class="kv-key">AI Provider</span><span class="kv-val">${esc(ai.provider)}</span></div>
        <div class="kv-row"><span class="kv-key">API Key Configured</span><span class="kv-val">${configured ? "Yes (via environment)" : "No — " + esc(ai.reason || "fallback active")}</span></div>
        <div class="kv-row"><span class="kv-key">Model</span><span class="kv-val mono-text">${esc(ai.model)}</span></div>
        <div class="kv-row"><span class="kv-key">Endpoint Host</span><span class="kv-val mono-text">${esc(ai.endpoint_host)}</span></div>
        <div class="kv-row"><span class="kv-key">Active Mode</span><span class="kv-val mono-text">${esc(ai.mode)}</span></div>
        <div class="kv-row"><span class="kv-key">Timeout / Retries</span><span class="kv-val">${ai.timeout_seconds}s / ${ai.max_retries} retries</span></div>
      `;

      const lim = data.limits || {};
      $("securityStatusList").innerHTML = `
        <div class="kv-row"><span class="kv-key">SQLite Storage</span><span class="kv-val mono-text">${esc(data.database_path)}</span></div>
        <div class="kv-row"><span class="kv-key">Max Ticket Length</span><span class="kv-val">${lim.max_ticket_body_chars} chars</span></div>
        <div class="kv-row"><span class="kv-key">Max CSV Size</span><span class="kv-val">${Math.round((lim.max_csv_bytes || 0) / 1000000)} MB</span></div>
        <div class="kv-row"><span class="kv-key">Max CSV Rows</span><span class="kv-val">${lim.max_csv_rows} rows</span></div>
        <div class="kv-row"><span class="kv-key">SQL Queries</span><span class="kv-val">Parameterized</span></div>
        <div class="kv-row"><span class="kv-key">Prompt Injection Defense</span><span class="kv-val">Untrusted XML isolation + detector</span></div>
        <div class="kv-row"><span class="kv-key">Secrets Exposure</span><span class="kv-val">Env-only (never sent to client)</span></div>
      `;

      const routing = data.routing_table || {};
      $("routingTableWrap").innerHTML = Object.entries(routing).map(([cat, team]) => `
        <div class="routing-card">
          <span>${esc(cat)}</span>
          <span class="muted-text">&rarr; <strong>${esc(team)}</strong></span>
        </div>
      `).join("");
    } catch (err) {
      console.error("Failed to fetch health", err);
    }
  }

  // Event wiring
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  $("sidebarStatusBtn").addEventListener("click", () => switchView("status"));
  $("modeSingleBtn").addEventListener("click", () => setInputMode("single"));
  $("modeCsvBtn").addEventListener("click", () => setInputMode("csv"));

  $("menuToggle").addEventListener("click", toggleSidebar);
  $("sidebarCloseBtn").addEventListener("click", closeSidebar);
  $("sidebarBackdrop").addEventListener("click", closeSidebar);

  $("ticketBody").addEventListener("input", (e) => {
    $("charCount").textContent = `${e.target.value.length} / 10000`;
  });

  $("ticketForm").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      $("triageBtn").click();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeModal();
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    const views = ["triage", "history", "analytics", "evaluation", "status"];
    const num = Number(e.key);
    if (num >= 1 && num <= 5) switchView(views[num - 1]);
  });

  document.querySelectorAll(".preset-chip").forEach((pill) => {
    pill.addEventListener("click", () => {
      const idx = Number(pill.dataset.preset);
      sampleIdx = idx + 1;
      applyPreset(idx);
    });
  });

  $("sampleBtn").addEventListener("click", () => {
    applyPreset(sampleIdx);
    sampleIdx += 1;
  });

  $("clearFormBtn").addEventListener("click", () => {
    $("ticketForm").reset();
    $("charCount").textContent = "0 / 10000";
    document.querySelectorAll(".preset-chip").forEach((p) => p.classList.remove("active"));
    setAlert("triageAlert", "");
  });

  function updateSelectedCsvLabel(file) {
    const lbl = $("csvFileName");
    const box = $("fileDropLabel");
    if (!lbl || !box) return;
    if (file) {
      const kb = Math.max(1, Math.round(file.size / 1024));
      lbl.textContent = `${file.name} (${kb} KB)`;
      box.classList.add("has-file");
    } else {
      lbl.textContent = "Drop a .csv file here or click to browse";
      box.classList.remove("has-file");
    }
  }

  $("csvFile").addEventListener("change", (e) => {
    updateSelectedCsvLabel(e.target.files[0] || null);
  });

  const dropLabel = $("fileDropLabel");
  if (dropLabel) {
    ["dragenter", "dragover"].forEach((evt) => {
      dropLabel.addEventListener(evt, (e) => {
        e.preventDefault();
        dropLabel.classList.add("dragover");
      });
    });
    ["dragleave", "drop"].forEach((evt) => {
      dropLabel.addEventListener(evt, (e) => {
        e.preventDefault();
        dropLabel.classList.remove("dragover");
      });
    });
    dropLabel.addEventListener("drop", (e) => {
      const file = e.dataTransfer?.files?.[0];
      if (!file) return;
      const dt = new DataTransfer();
      dt.items.add(file);
      $("csvFile").files = dt.files;
      updateSelectedCsvLabel(file);
    });
  }

  $("ticketForm").addEventListener("submit", handleTicketSubmit);
  $("uploadCsvBtn").addEventListener("click", handleCsvUpload);

  $("refreshHistoryBtn").addEventListener("click", loadHistory);
  $("clearHistoryBtn").addEventListener("click", async () => {
    if (!confirm("Delete all stored tickets from the local SQLite database?")) return;
    await fetch("/api/tickets", { method: "DELETE" });
    showToast("All stored tickets cleared.");
    loadHistory();
  });

  ["filterCategory", "filterPriority", "filterSentiment", "filterReview"].forEach((id) => {
    $(id).addEventListener("change", loadHistory);
  });
  $("searchInput").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(loadHistory, 220);
  });

  $("refreshAnalyticsBtn").addEventListener("click", loadAnalytics);
  $("refreshEvalBtn").addEventListener("click", loadEvaluation);
  $("refreshStatusBtn").addEventListener("click", loadHealthStatus);

  $("modalCloseBtn").addEventListener("click", closeModal);
  $("modalBackdrop").addEventListener("click", closeModal);
  $("modalCopyBtn").addEventListener("click", () => {
    if (activeModalTicket) copyText(activeModalTicket.reply, $("modalCopyBtn"));
  });
  $("modalDeleteBtn").addEventListener("click", async () => {
    if (!activeModalTicket) return;
    await fetch(`/api/tickets/${encodeURIComponent(activeModalTicket.id)}`, { method: "DELETE" });
    closeModal();
    showToast("Ticket deleted.");
    loadHistory();
  });

  // Initial load
  loadHealthStatus();
})();
