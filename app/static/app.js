// PulseWatch dashboard: a small vanilla-JS client for the JSON API.
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const TOKEN_KEY = "pulsewatch.token";
  let authMode = "login";
  let currentMonitorId = null;
  let refreshTimer = null;

  // ---------- helpers ----------

  const esc = (s) =>
    String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const pct = (v) => (v == null ? "—" : `${Number(v).toFixed(2)}%`);
  const ms = (v) => (v == null ? "—" : `${Math.round(v)} ms`);

  // API timestamps are naive UTC.
  const asDate = (iso) => new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  const when = (iso) => (iso ? asDate(iso).toLocaleString() : "—");
  function ago(iso) {
    if (!iso) return "never";
    const s = Math.max(0, Math.round((Date.now() - asDate(iso)) / 1000));
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.round(s / 60)}m ago`;
    return `${Math.round(s / 3600)}h ago`;
  }
  function duration(sec) {
    if (sec == null) return "ongoing";
    sec = Math.round(sec);
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h ? `${h}h ${m}m` : m ? `${m}m ${s}s` : `${s}s`;
  }
  const stateOf = (m) => (m.is_paused ? "paused" : m.status);

  async function api(path, { method = "GET", body } = {}) {
    const headers = { "Content-Type": "application/json" };
    const token = localStorage.getItem(TOKEN_KEY);
    if (token) headers.Authorization = `Bearer ${token}`;
    const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    if (res.status === 401 && token) {
      logout();
      throw new Error("Your session expired. Please sign in again.");
    }
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(formatError(data.detail) || `Request failed (${res.status})`);
    return data;
  }

  function formatError(detail) {
    if (!detail) return "";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map((d) => `${(d.loc || []).slice(1).join(".") || "input"}: ${d.msg}`).join("; ");
    }
    return JSON.stringify(detail);
  }

  function formData(form) {
    const out = {};
    for (const [k, v] of new FormData(form).entries()) out[k] = v;
    return out;
  }

  async function withButton(form, errorEl, fn) {
    const btn = form.querySelector("button[type=submit]");
    errorEl.textContent = "";
    btn.disabled = true;
    try {
      await fn();
    } catch (err) {
      errorEl.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  }

  // ---------- auth ----------

  function showAuth() {
    $("#auth-view").classList.remove("hidden");
    $("#app-view").classList.add("hidden");
    clearInterval(refreshTimer);
  }

  function logout() {
    localStorage.removeItem(TOKEN_KEY);
    showAuth();
  }

  document.querySelectorAll("#auth-view .tabs button").forEach((btn) =>
    btn.addEventListener("click", () => {
      authMode = btn.dataset.mode;
      document.querySelectorAll("#auth-view .tabs button").forEach((b) => b.classList.toggle("active", b === btn));
      $("#auth-form button[type=submit]").textContent = authMode === "login" ? "Sign in" : "Create account";
      $("#auth-error").textContent = "";
    })
  );

  $("#auth-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    withButton(form, $("#auth-error"), async () => {
      const { access_token } = await api(`/api/auth/${authMode}`, { method: "POST", body: formData(form) });
      localStorage.setItem(TOKEN_KEY, access_token);
      form.reset();
      await startApp();
    });
  });

  $("#logout").addEventListener("click", logout);

  // ---------- list view ----------

  async function loadMe() {
    const me = await api("/api/me");
    $("#me-email").textContent = me.email;
    $("#status-link").href = `/status/${me.status_slug}`;
    const pf = $("#page-form");
    pf.title.value = me.status_title;
    pf.slug.value = me.status_slug;
  }

  async function loadMonitors() {
    const monitors = await api("/api/monitors");
    $("#empty-hint").classList.toggle("hidden", monitors.length > 0);
    $("#monitor-rows").innerHTML = monitors
      .map((m) => {
        const st = stateOf(m);
        return `<tr class="clickable" data-id="${m.id}">
          <td><span class="dot ${st}"></span><b>${esc(m.name)}</b><div class="muted small">${esc(m.url)}</div></td>
          <td><span class="pill ${st}">${st}</span></td>
          <td>${pct(m.uptime_24h)}</td>
          <td class="hide-sm">${ms(m.last_latency_ms)}</td>
          <td class="muted small hide-sm">${ago(m.last_checked_at)}</td>
        </tr>`;
      })
      .join("");
    document.querySelectorAll("#monitor-rows tr").forEach((tr) =>
      tr.addEventListener("click", () => openMonitor(Number(tr.dataset.id)))
    );
  }

  async function loadChannels() {
    const channels = await api("/api/alert-channels");
    $("#channel-rows").innerHTML =
      channels
        .map(
          (c) => `<tr>
          <td>${esc(c.name)}</td>
          <td>${c.kind === "slack" ? "Slack" : "Webhook"}</td>
          <td class="muted small">${esc(c.target_url.replace(/(https?:\/\/[^/]+\/).{6,}/, "$1…"))}</td>
          <td class="actions">
            <button type="button" data-test="${c.id}">Send test</button>
            <button type="button" class="danger" data-del="${c.id}">Remove</button>
          </td></tr>`
        )
        .join("") || `<tr><td colspan="4" class="muted small">No channels yet. Add a Slack or webhook URL to get alerts.</td></tr>`;
    document.querySelectorAll("[data-test]").forEach((b) =>
      b.addEventListener("click", async () => {
        b.disabled = true;
        try {
          await api(`/api/alert-channels/${b.dataset.test}/test`, { method: "POST" });
          b.textContent = "Sent ✓";
        } catch (err) {
          $("#channel-error").textContent = err.message;
        } finally {
          b.disabled = false;
        }
      })
    );
    document.querySelectorAll("[data-del]").forEach((b) =>
      b.addEventListener("click", async () => {
        if (!confirm("Remove this alert channel?")) return;
        await api(`/api/alert-channels/${b.dataset.del}`, { method: "DELETE" });
        loadChannels();
      })
    );
  }

  $("#monitor-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    withButton(form, $("#monitor-error"), async () => {
      const body = formData(form);
      body.interval_seconds = Number(body.interval_seconds);
      body.failure_threshold = Number(body.failure_threshold);
      if (!body.keyword) delete body.keyword;
      const monitor = await api("/api/monitors", { method: "POST", body });
      form.reset();
      // Give the user a first result straight away instead of waiting a tick.
      await api(`/api/monitors/${monitor.id}/check`, { method: "POST" }).catch(() => {});
      await loadMonitors();
    });
  });

  $("#channel-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    withButton(form, $("#channel-error"), async () => {
      await api("/api/alert-channels", { method: "POST", body: formData(form) });
      form.reset();
      await loadChannels();
    });
  });

  $("#page-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    withButton(form, $("#page-error"), async () => {
      await api("/api/me/status-page", { method: "PATCH", body: formData(form) });
      await loadMe();
    });
  });

  // ---------- detail view ----------

  function barClass(p) {
    if (p == null) return "";
    if (p >= 99.5) return "good";
    if (p >= 95) return "warn";
    return "bad";
  }

  async function openMonitor(id) {
    currentMonitorId = id;
    $("#list-view").classList.add("hidden");
    $("#detail-view").classList.remove("hidden");
    await loadDetail();
  }

  async function loadDetail() {
    const id = currentMonitorId;
    const [m, stats, incidents, checks] = await Promise.all([
      api(`/api/monitors/${id}`),
      api(`/api/monitors/${id}/stats?days=30`),
      api(`/api/monitors/${id}/incidents`),
      api(`/api/monitors/${id}/checks?limit=25`),
    ]);
    const st = stateOf(m);
    $("#d-name").innerHTML = `<span class="dot ${st}"></span>${esc(m.name)}`;
    $("#d-url").textContent = `${m.method} ${m.url} · every ${m.interval_seconds}s · expects ${m.expected_status_codes}${m.keyword ? ` · must contain "${m.keyword}"` : ""}`;
    $("#d-status").innerHTML = `<span class="pill ${st}">${st}</span>`;
    $("#d-up24").textContent = pct(stats.last_24h.uptime_pct);
    $("#d-up30").textContent = pct(stats.last_30d.uptime_pct);
    $("#d-lat").textContent = ms(stats.last_24h.avg_latency_ms);
    $("#d-pause").textContent = m.is_paused ? "Resume" : "Pause";
    $("#d-bars").innerHTML = stats.daily
      .map((d) => `<span class="${barClass(d.uptime_pct)}" title="${d.date}: ${d.uptime_pct == null ? "no data" : d.uptime_pct + "%"}"></span>`)
      .join("");
    $("#d-incidents").innerHTML =
      incidents
        .map((i) => `<tr><td>${when(i.started_at)}</td><td>${duration(i.duration_seconds)}</td><td>${esc(i.cause)}</td></tr>`)
        .join("") || `<tr><td colspan="3" class="muted small">No incidents. 🎉</td></tr>`;
    $("#d-checks").innerHTML =
      checks
        .map(
          (c) => `<tr>
          <td class="small">${when(c.checked_at)}</td>
          <td><span class="pill ${c.is_up ? "up" : "down"}">${c.is_up ? "up" : "down"}</span></td>
          <td>${c.status_code ?? "—"}</td><td>${ms(c.latency_ms)}</td>
          <td class="small muted">${esc(c.error || "")}</td></tr>`
        )
        .join("") || `<tr><td colspan="5" class="muted small">No checks yet.</td></tr>`;
  }

  $("#back").addEventListener("click", (e) => {
    e.preventDefault();
    currentMonitorId = null;
    $("#detail-view").classList.add("hidden");
    $("#list-view").classList.remove("hidden");
    loadMonitors();
  });

  $("#d-check").addEventListener("click", async (e) => {
    const btn = e.currentTarget; // currentTarget is null once the handler awaits
    btn.disabled = true;
    try {
      await api(`/api/monitors/${currentMonitorId}/check`, { method: "POST" });
      await loadDetail();
    } finally {
      btn.disabled = false;
    }
  });

  $("#d-pause").addEventListener("click", async () => {
    const action = $("#d-pause").textContent === "Pause" ? "pause" : "resume";
    await api(`/api/monitors/${currentMonitorId}/${action}`, { method: "POST" });
    await loadDetail();
  });

  $("#d-delete").addEventListener("click", async () => {
    if (!confirm("Delete this monitor and all of its history?")) return;
    await api(`/api/monitors/${currentMonitorId}`, { method: "DELETE" });
    $("#back").click();
  });

  // ---------- boot ----------

  async function refresh() {
    try {
      if (currentMonitorId) await loadDetail();
      else await loadMonitors();
    } catch (err) {
      console.warn(err);
    }
  }

  async function startApp() {
    $("#auth-view").classList.add("hidden");
    $("#app-view").classList.remove("hidden");
    await Promise.all([loadMe(), loadMonitors(), loadChannels()]);
    clearInterval(refreshTimer);
    refreshTimer = setInterval(refresh, 15000);
  }

  if (localStorage.getItem(TOKEN_KEY)) startApp().catch(showAuth);
  else showAuth();
})();
