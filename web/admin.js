(() => {
  'use strict';
  const root = document.getElementById('admin-root');
  const NAV = [
    ['overview', 'Overview', '◫', 'platform.dashboard'],
    ['businesses', 'Businesses', '▤', 'platform.businesses.read'],
    ['users', 'Users', '◎', 'platform.users.read'],
    ['employees', 'AI Employees', '✧', 'platform.employees.read'],
    ['calls', 'Call Operations', '◉', 'platform.telephony.read'],
    ['campaigns', 'Campaigns', '↗', 'platform.telephony.read'],
    ['providers', 'Providers', '⇄', 'platform.telephony.read'],
    ['features', 'Feature Management', '◈', 'platform.features.read'],
    ['plans', 'Plans', '▤', 'platform.finance.read'],
    ['subscriptions', 'Subscriptions', '◎', 'platform.finance.read'],
    ['wallets', 'Wallets', '₹', 'platform.finance.read'],
    ['usage', 'Usage', '↗', 'platform.finance.read'],
    ['transactions', 'Transactions', '☷', 'platform.finance.read'],
    ['finance', 'Finance', '◇', 'platform.finance.read'],
    ['health', 'System Health', '✚', 'platform.health.read'],
    ['operations', 'Operations', '◩', 'platform.access'],
    ['audit', 'Audit Logs', '☷', 'platform.audit.read'],
    ['security', 'Security', '⛨', 'platform.access'],
    ['settings', 'Settings', '⚙', 'platform.settings.read'],
  ];
  const state = {
    admin: null, collapsed: false, mobileOpen: false, notice: '', error: '',
    theme: localStorage.getItem('admin.theme') || 'light', q: '', status: '', industry: '', page: 0,
  };
  document.documentElement.setAttribute('data-theme', state.theme);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const dt = v => { if (!v) return '—'; const d = new Date(v); return Number.isNaN(d.valueOf()) ? esc(v) : d.toLocaleString([], {dateStyle:'medium', timeStyle:'short'}); };
  const route = () => {
    const parts = location.pathname.split('/').filter(Boolean).slice(1);
    return parts.length ? parts : ['overview'];
  };
  const hasPerm = p => (state.admin?.permissions || []).includes(p);
  async function api(url, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body !== undefined) headers.set('Content-Type', 'application/json');
    if (options.method && options.method !== 'GET') headers.set('X-Workspace-Request', '1');
    const res = await fetch(url, {...options, headers, credentials: 'same-origin'});
    const ct = res.headers.get('content-type') || '';
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try { const body = ct.includes('json') ? await res.json() : await res.text(); msg = body.detail || msg; } catch {}
      throw new Error(msg);
    }
    return ct.includes('json') ? res.json() : res;
  }
  const j = (method, body) => ({method, body: JSON.stringify(body)});
  const msg = (text = '', isErr = false) => { state.notice = isErr ? '' : text; state.error = isErr ? text : ''; };
  const providerPill = p => {
    const s = p?.telephony || 'not_configured';
    if (s === 'mock') return '<span class="pill warn">Mock</span>';
    if (s === 'live') return '<span class="pill ok">Live</span>';
    if (s === 'sandbox') return '<span class="pill">Sandbox</span>';
    if (s === 'unavailable') return '<span class="pill danger">Unavailable</span>';
    return '<span class="pill">Not configured</span>';
  };

  async function boot() {
    try {
      state.admin = await api('/api/platform/v1/auth/me');
      render();
    } catch {
      state.admin = null;
      renderLogin();
    }
  }

  function renderLogin(err = '') {
    root.innerHTML = `<main class="auth-screen">
      <section class="auth-card">
        <div class="eyebrow">Platform Administration</div>
        <h1>Administrator Sign In</h1>
        <p class="sub">Dedicated platform staff session. Workspace Owner accounts do not grant platform access.</p>
        ${err ? `<div class="error" style="margin-top:14px">${esc(err)}</div>` : ''}
        <form class="auth-form" id="admin-login">
          <label>Email<input name="email" type="email" autocomplete="username" required maxlength="320"></label>
          <label>Password<input name="password" type="password" autocomplete="current-password" required minlength="12" maxlength="256"></label>
          <button class="btn" type="submit">Sign in</button>
        </form>
        <p class="sub" style="margin-top:14px"><a href="/app" style="text-decoration:underline">Business User Panel →</a></p>
      </section>
    </main>`;
    root.querySelector('#admin-login').onsubmit = async ev => {
      ev.preventDefault();
      const fd = new FormData(ev.currentTarget);
      try {
        state.admin = await api('/api/platform/v1/auth/login', j('POST', {email: fd.get('email'), password: fd.get('password')}));
        msg('');
        history.pushState({}, '', '/admin/overview');
        render();
      } catch (e) {
        renderLogin(e.message);
      }
    };
  }

  function shell(title, content) {
    const cur = route()[0];
    root.innerHTML = `<div class="layout ${state.collapsed ? 'collapsed' : ''}">
      <aside class="sidebar ${state.mobileOpen ? 'open' : ''}" id="admin-sidebar">
        <div class="brand">
          <span class="brand-mark">P</span>
          <div class="brand-text"><strong>Platform Admin</strong><small>${esc(state.admin.role)}</small></div>
        </div>
        <nav class="nav" aria-label="Platform navigation">
          ${NAV.filter(n => hasPerm(n[3])).map(([key, label, ico]) =>
            `<a href="/admin/${key}" class="${cur === key ? 'active' : ''}" data-nav><span class="ico">${ico}</span><span class="nav-text">${esc(label)}</span></a>`
          ).join('')}
        </nav>
        <div class="sidebar-foot">
          ${esc(state.admin.email)}<br>
          <a href="/app" style="text-decoration:underline">Open Business Panel</a>
        </div>
      </aside>
      <div class="shade ${state.mobileOpen ? 'show' : ''}" id="admin-shade"></div>
      <main class="main">
        <header class="topbar">
          <div class="top-left">
            <button type="button" class="btn secondary mobile-menu" id="mob-btn" aria-label="Open menu">☰</button>
            <button type="button" class="btn ghost" id="collapse-btn" aria-label="Toggle sidebar">⇄</button>
            <div class="crumb">Platform / <strong>${esc(title)}</strong></div>
          </div>
          <div class="top-right">
            <button type="button" class="btn secondary" id="theme-btn">${state.theme === 'dark' ? 'Light' : 'Dark'}</button>
            <button type="button" class="btn secondary" id="logout-btn">Sign out</button>
          </div>
        </header>
        <section class="page">
          ${state.error ? `<div class="error" role="alert">${esc(state.error)}</div>` : ''}
          ${state.notice ? `<div class="success" role="status">${esc(state.notice)}</div>` : ''}
          ${content}
        </section>
      </main>
    </div>`;
    root.querySelector('#mob-btn').onclick = () => { state.mobileOpen = true; renderShellOnly(); };
    root.querySelector('#admin-shade').onclick = () => { state.mobileOpen = false; renderShellOnly(); };
    root.querySelector('#collapse-btn').onclick = () => { state.collapsed = !state.collapsed; root.querySelector('.layout').classList.toggle('collapsed', state.collapsed); };
    root.querySelector('#theme-btn').onclick = () => {
      state.theme = state.theme === 'dark' ? 'light' : 'dark';
      localStorage.setItem('admin.theme', state.theme);
      document.documentElement.setAttribute('data-theme', state.theme);
      root.querySelector('#theme-btn').textContent = state.theme === 'dark' ? 'Light' : 'Dark';
    };
    root.querySelector('#logout-btn').onclick = async () => {
      try { await api('/api/platform/v1/auth/logout', j('POST', {})); } finally { state.admin = null; renderLogin(); }
    };
    root.querySelectorAll('a[data-nav]').forEach(a => a.onclick = ev => {
      ev.preventDefault(); state.mobileOpen = false; state.page = 0; state.q = ''; state.status = ''; msg('');
      history.pushState({}, '', a.href); render();
    });
    bindActions();
  }
  function renderShellOnly() {
    root.querySelector('#admin-sidebar')?.classList.toggle('open', state.mobileOpen);
    root.querySelector('#admin-shade')?.classList.toggle('show', state.mobileOpen);
  }
  function head(kicker, title, sub, extra = '') {
    return `<div class="page-head"><div><div class="eyebrow">${esc(kicker)}</div><h1>${esc(title)}</h1><p class="sub">${esc(sub)}</p></div><div class="actions">${extra}</div></div>`;
  }

  async function render() {
    if (!state.admin) return renderLogin();
    const parts = route();
    const sec = parts[0];
    try {
      if (sec === 'overview') return shell('Overview', await viewOverview());
      if (sec === 'businesses') return shell('Businesses', parts[1] ? await viewBusinessDetail(parts[1]) : await viewBusinesses());
      if (sec === 'users') return shell('Users', await viewUsers());
      if (sec === 'employees') return shell('AI Employees', await viewEmployees());
      if (sec === 'calls' || sec === 'campaigns' || sec === 'providers') return shell(sec[0].toUpperCase()+sec.slice(1), await viewTelephony(sec));
      if (sec === 'features') return shell('Feature Management', await viewFeatures());
      if (['plans', 'subscriptions', 'wallets', 'usage', 'transactions', 'finance'].includes(sec)) return shell(sec[0].toUpperCase()+sec.slice(1), await viewFinance(sec));
      if (sec === 'health') return shell('System Health', await viewHealth());
      if (sec === 'operations' && window.part5CommercialOps) {
        return shell('Operations', await window.part5CommercialOps.renderAdminOperations({ api, head }, parts[1] || 'overview'));
      }
      if (sec === 'audit') return shell('Audit Logs', await viewAudit());
      if (sec === 'security' && window.part4Security) {
        const html = await window.part4Security.renderAdminSecurity({ api, json: (m, b) => ({ method: m, body: JSON.stringify(b) }), head, setNotice: msg, render }, parts[1] || 'sessions');
        shell('Security', html);
        root.querySelector('#p24-admin-pol')?.addEventListener('submit', async ev => {
          ev.preventDefault(); const f = ev.currentTarget;
          try {
            await api('/api/platform/v1/security/policies', { method: 'PUT', body: JSON.stringify({
              max_failed_attempts: Number(f.max_failed_attempts.value),
              lockout_seconds: Number(f.lockout_seconds.value),
              session_ttl_minutes: Number(f.session_ttl_minutes.value),
              idle_timeout_minutes: Number(f.idle_timeout_minutes.value),
              max_active_sessions: Number(f.max_active_sessions.value),
              reauth_window_minutes: Number(f.reauth_window_minutes.value),
              recovery_ttl_minutes: Number(f.recovery_ttl_minutes.value),
              verify_ttl_minutes: Number(f.verify_ttl_minutes.value),
              resend_cooldown_seconds: Number(f.resend_cooldown_seconds.value),
              require_platform_mfa: f.require_platform_mfa.checked,
            })});
            msg('Global auth policy saved.'); render();
          } catch (e) { msg(e.message, true); render(); }
        });
        root.querySelectorAll('[data-sa-act]').forEach(b => b.onclick = async () => {
          try {
            await api(`/api/platform/v1/security/support-access/${encodeURIComponent(b.dataset.id)}/transition`, { method: 'POST', body: JSON.stringify({ action: b.dataset.saAct }) });
            msg(`Support access ${b.dataset.saAct} completed.`); render();
          } catch (e) { msg(e.message, true); render(); }
        });
        root.querySelectorAll('[data-ps-revoke]').forEach(b => b.onclick = async () => {
          if (!confirm('Revoke this platform session?')) return;
          try {
            await api(`/api/platform/v1/security/sessions/${encodeURIComponent(b.dataset.psRevoke)}/revoke`, { method: 'POST', body: '{}' });
            msg('Platform session revoked.'); render();
          } catch (e) { msg(e.message, true); render(); }
        });
        return;
      }
      if (sec === 'settings') return shell('Settings', await viewSettings());
      return shell('Overview', await viewOverview());
    } catch (e) {
      msg(e.message, true);
      return shell('Error', `<div class="card empty"><strong>Unable to load section</strong>${esc(e.message)}</div>`);
    }
  }

  async function viewOverview() {
    const d = await api('/api/platform/v1/dashboard');
    const cards = [
      ['Total businesses', d.businesses.total, `${d.businesses.active} active · ${d.businesses.suspended} suspended`],
      ['Registered users', d.users.registered, 'Global accounts'],
      ['AI employees', d.ai_employees.total, `${d.ai_employees.published} published`],
      ['CRM contacts', d.crm_contacts, 'Active across businesses'],
      ['Employee calls', d.calls.employee_calls, `${d.calls.failed_employee_calls} failed`],
      ['Mock call attempts', d.calls.telephony_mock_attempts, `${d.calls.telephony_real_attempts} real (none live)`],
      ['Campaigns', d.campaigns.total, `${d.calls.queued_attempts} queued · ${d.calls.failed_attempts} failed`],
      ['Pending handoffs', d.calls.pending_handoffs, 'No handoff provider'],
    ];
    return `${head('Platform Overview', 'Super Admin Dashboard', 'Live persisted database aggregates. Unavailable metrics are shown honestly.', providerPill(d.provider))}
      <div class="grid stats">${cards.map(([l,v,n]) => `<div class="card"><div class="stat-label">${esc(l)}</div><div class="stat-value">${esc(v)}</div><div class="stat-note">${esc(n)}</div></div>`).join('')}</div>
      <div class="grid two-col">
        <div class="card"><h2 class="section-title">System status</h2>
          <dl class="kv"><dt>Database health</dt><dd><span class="pill ok">${esc(d.database_health)}</span></dd></dl>
          <dl class="kv"><dt>Telephony provider</dt><dd>${providerPill(d.provider)}</dd></dl>
          <dl class="kv"><dt>Revenue</dt><dd>Unavailable (no billing ledger)</dd></dl>
          <dl class="kv"><dt>Failed attempts</dt><dd>${esc(d.error_summary.failed_telephony_attempts)} telephony · ${esc(d.error_summary.failed_employee_calls)} employee calls</dd></dl>
        </div>
        <div class="card"><h2 class="section-title">Recent administrative activity</h2>
          ${d.recent_audit.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Event</th><th>Reason</th></tr></thead><tbody>${d.recent_audit.map(a => `<tr><td>${dt(a.occurred_at)}</td><td><code>${esc(a.event)}</code></td><td>${esc(a.reason || '—')}</td></tr>`).join('')}</tbody></table></div>` : `<div class="empty">No administrative events yet.</div>`}
        </div>
      </div>`;
  }

  async function viewBusinesses() {
    const qs = new URLSearchParams({q: state.q, status: state.status, industry: state.industry, limit: '50', offset: String(state.page * 50)});
    const d = await api(`/api/platform/v1/businesses?${qs}`);
    return `${head('Tenants', 'Businesses', `${d.total} registered businesses`)}
      <form class="toolbar" data-form="biz-filter">
        <input name="q" value="${esc(state.q)}" placeholder="Search business name">
        <select name="status"><option value="">All statuses</option><option value="active" ${state.status==='active'?'selected':''}>Active</option><option value="suspended" ${state.status==='suspended'?'selected':''}>Suspended</option></select>
        <input name="industry" value="${esc(state.industry)}" placeholder="Industry filter">
        <button class="btn secondary">Filter</button>
      </form>
      <div class="table-wrap"><table class="table"><thead><tr><th>Business</th><th>Industry</th><th>Status</th><th>Owners</th><th>Branches</th><th>Members</th><th>Employees</th><th></th></tr></thead><tbody>
        ${d.items.map(b => `<tr><td><strong>${esc(b.name)}</strong></td><td>${esc(b.industry)}</td><td><span class="pill ${b.active?'ok':'danger'}">${esc(b.status)}</span></td><td>${esc(b.owners.join(', ') || '—')}</td><td>${b.branches}</td><td>${b.members}</td><td>${b.ai_employees}</td><td><a class="btn secondary" href="/admin/businesses/${esc(b.id)}" data-nav>Manage</a></td></tr>`).join('') || '<tr><td colspan="8" class="empty">No matching businesses.</td></tr>'}
      </tbody></table></div>`;
  }

  async function viewBusinessDetail(id) {
    const b = await api(`/api/platform/v1/businesses/${encodeURIComponent(id)}`);
    const canManage = hasPerm('platform.businesses.manage');
    return `${head('Business Detail', b.name, `ID: ${b.id}`, `<a class="btn secondary" href="/admin/businesses" data-nav>← Back</a>`)}
      <div class="grid two-col">
        <div class="card"><h2 class="section-title">Overview</h2>
          <dl class="kv"><dt>Status</dt><dd><span class="pill ${b.active?'ok':'danger'}">${esc(b.status)}</span></dd></dl>
          <dl class="kv"><dt>Industry</dt><dd>${esc(b.industry)}</dd></dl>
          <dl class="kv"><dt>Owners</dt><dd>${esc(b.owners.join(', ') || '—')}</dd></dl>
          <dl class="kv"><dt>Branches / Members</dt><dd>${b.counts.branches} branches · ${b.counts.members} members</dd></dl>
          <dl class="kv"><dt>AI employees / Contacts</dt><dd>${b.counts.ai_employees} employees · ${b.counts.contacts} contacts</dd></dl>
          <dl class="kv"><dt>Employee calls</dt><dd>${b.counts.employee_calls}</dd></dl>
          <dl class="kv"><dt>Revenue / Cost</dt><dd>Unavailable (no billing ledger)</dd></dl>
          ${b.suspension_reason ? `<dl class="kv"><dt>Suspension reason</dt><dd>${esc(b.suspension_reason)}</dd></dl>` : ''}
        </div>
        <div class="card"><h2 class="section-title">Lifecycle & notes</h2>
          ${canManage ? `<form data-form="biz-status" data-id="${esc(b.id)}" class="auth-form">
            <label>Action<select name="status"><option value="suspended" ${b.active?'selected':''}>Suspend business</option><option value="active" ${!b.active?'selected':''}>Activate / Reactivate</option></select></label>
            <label>Reason<input name="reason" maxlength="500" placeholder="Required when suspending"></label>
            <button class="btn ${b.active?'danger':''}">Apply status change</button>
          </form>
          <form data-form="biz-notes" data-id="${esc(b.id)}" class="auth-form" style="margin-top:16px">
            <label>Administrative notes<textarea name="notes" rows="3">${esc(b.admin_notes || '')}</textarea></label>
            <button class="btn secondary">Save notes</button>
          </form>` : `<p class="sub">Read-only access to business lifecycle.</p>`}
        </div>
      </div>
      <div class="card"><h2 class="section-title">Business audit history</h2>
        ${b.history.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Event</th><th>Reason</th></tr></thead><tbody>${b.history.map(h => `<tr><td>${dt(h.occurred_at)}</td><td><code>${esc(h.event)}</code></td><td>${esc(h.reason || '—')}</td></tr>`).join('')}</tbody></table></div>` : `<div class="empty">No administrative history for this business.</div>`}
      </div>`;
  }

  async function viewUsers() {
    const d = await api(`/api/platform/v1/users?q=${encodeURIComponent(state.q)}`);
    const canManage = hasPerm('platform.users.manage');
    return `${head('Accounts', 'Platform Users', `${d.total} registered accounts. Passwords, tokens, and conversations are never exposed.`)}
      <form class="toolbar" data-form="user-filter"><input name="q" value="${esc(state.q)}" placeholder="Search email"><button class="btn secondary">Search</button></form>
      <div class="table-wrap"><table class="table"><thead><tr><th>Email</th><th>Status</th><th>Platform role</th><th>Memberships</th><th>Actions</th></tr></thead><tbody>
        ${d.items.map(u => `<tr><td>${esc(u.email)}</td><td><span class="pill ${u.active?'ok':'danger'}">${u.active?'active':'disabled'}</span></td><td>${esc(u.platform_role || '—')}</td><td>${u.memberships.length}</td><td>${canManage ? `<div class="actions"><button type="button" class="btn secondary" data-btn="toggle-user" data-id="${esc(u.id)}" data-active="${!u.active}">${u.active?'Disable':'Enable'}</button><button type="button" class="btn danger" data-btn="revoke-sessions" data-id="${esc(u.id)}">Revoke sessions</button></div>` : '—'}</td></tr>`).join('')}
      </tbody></table></div>`;
  }

  async function viewEmployees() {
    const d = await api('/api/platform/v1/employees');
    const canManage = hasPerm('platform.employees.manage');
    return `${head('AI Operations', 'AI Employees', 'Operational metadata only. Prompts and knowledge remain business-owned.')}
      <div class="table-wrap"><table class="table"><thead><tr><th>Employee</th><th>Business</th><th>Status</th><th>Version</th><th>Voice</th><th>Languages</th><th>Calls</th><th>Failures</th><th></th></tr></thead><tbody>
        ${d.items.map(e => `<tr><td><strong>${esc(e.name)}</strong></td><td>${esc(e.workspace_name)}</td><td><span class="pill">${esc(e.status)}</span></td><td>${e.published_version ?? '—'}</td><td><code>${esc(e.voice_id || '—')}</code></td><td>${esc((e.languages||[]).join(', '))}</td><td>${e.call_volume}</td><td>${e.failures}</td><td>${canManage && e.status !== 'paused' ? `<button type="button" class="btn danger" data-btn="suspend-emp" data-wid="${esc(e.workspace_id)}" data-id="${esc(e.id)}">Suspend</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="9" class="empty">No AI employees found.</td></tr>'}
      </tbody></table></div>`;
  }

  async function viewTelephony(mode) {
    const d = await api('/api/platform/v1/telephony');
    if (mode === 'providers') {
      return `${head('Telephony', 'Providers', 'Current provider connectivity. Real phone calling is not enabled.')}
        <div class="notice">No real telephony carrier or authorised sandbox is configured.</div>
        <div class="card"><dl class="kv"><dt>Active provider status</dt><dd>${providerPill(d.provider)}</dd></dl><dl class="kv"><dt>Live calling enabled</dt><dd>No</dd></dl><dl class="kv"><dt>Default voice</dt><dd><code>te-in-csagent-5</code></dd></dl></div>
        <div class="card" style="margin-top:14px"><h2 class="section-title">Business phone numbers</h2>
          <div class="table-wrap"><table class="table"><thead><tr><th>Number</th><th>Provider</th><th>Verification</th><th>Enabled</th></tr></thead><tbody>${d.numbers.map(n => `<tr><td>${esc(n.e164)}</td><td>${esc(n.provider)}</td><td>${esc(n.verification_status)}</td><td>${n.enabled?'yes':'no'}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No business phone numbers registered.</td></tr>'}</tbody></table></div>
        </div>`;
    }
    if (mode === 'campaigns') {
      return `${head('Telephony', 'Campaigns', 'Platform-wide outbound campaign queue visibility.')}
        <div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>State</th><th>Max attempts</th><th>Created</th></tr></thead><tbody>${d.campaigns.map(c => `<tr><td>${esc(c.name)}</td><td><span class="pill">${esc(c.state)}</span></td><td>${c.max_attempts}</td><td>${dt(c.created_at)}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No campaigns created.</td></tr>'}</tbody></table></div>`;
    }
    return `${head('Telephony', 'Call Operations', 'Mock attempts are clearly distinguished from real calls.')}
      <div class="notice">Telephony provider status: ${providerPill(d.provider)}. Mock calls never dial or connect media.</div>
      <div class="card" style="margin-bottom:14px"><h2 class="section-title">Call attempts</h2>
        <div class="table-wrap"><table class="table"><thead><tr><th>Requested</th><th>Direction</th><th>Status</th><th>Provider</th><th>Error</th></tr></thead><tbody>${d.call_attempts.map(a => `<tr><td>${dt(a.requested_at)}</td><td>${esc(a.direction)}</td><td>${esc(a.status)} ${a.mock ? '<span class="pill warn">Mock</span>' : ''}</td><td>${esc(a.provider)}</td><td>${esc(a.error_category || '—')}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No call attempts recorded.</td></tr>'}</tbody></table></div>
      </div>
      <div class="card"><h2 class="section-title">Human handoff requests</h2>
        <div class="table-wrap"><table class="table"><thead><tr><th>Call</th><th>Status</th><th>Requested</th></tr></thead><tbody>${d.handoffs.map(h => `<tr><td><code>${esc(h.call_id)}</code></td><td>${esc(h.status)}</td><td>${dt(h.requested_at)}</td></tr>`).join('') || '<tr><td colspan="3" class="empty">No pending handoff requests.</td></tr>'}</tbody></table></div>
      </div>`;
  }

  async function viewFeatures() {
    const d = await api('/api/platform/v1/features');
    const canManage = hasPerm('platform.features.manage');
    return `${head('Governance', 'Feature Management', 'Global defaults and per-workspace entitlements enforced server-side.')}
      <div class="card"><h2 class="section-title">Global defaults</h2>
        <div class="table-wrap"><table class="table"><thead><tr><th>Feature</th><th>Description</th><th>Default</th><th>Action</th></tr></thead><tbody>
          ${d.defaults.map(f => `<tr><td><code>${esc(f.feature_key)}</code></td><td>${esc(f.description)}</td><td><span class="pill ${f.enabled?'ok':'danger'}">${f.enabled?'enabled':'disabled'}</span></td><td>${canManage && f.feature_key !== 'future_integrations' ? `<button type="button" class="btn secondary" data-btn="toggle-feature" data-key="${esc(f.feature_key)}" data-enabled="${!f.enabled}">${f.enabled?'Disable':'Enable'}</button>` : '<span class="sub">Restricted</span>'}</td></tr>`).join('')}
        </tbody></table></div>
      </div>
      <div class="card" style="margin-top:14px"><h2 class="section-title">Workspace overrides</h2>
        ${d.overrides.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Workspace</th><th>Feature</th><th>Enabled</th><th>Updated</th></tr></thead><tbody>${d.overrides.map(o => `<tr><td><code>${esc(o.workspace_id)}</code></td><td><code>${esc(o.feature_key)}</code></td><td>${o.enabled?'enabled':'disabled'}</td><td>${dt(o.updated_at)}</td></tr>`).join('')}</tbody></table></div>` : `<div class="empty">No workspace-specific overrides configured.</div>`}
      </div>`;
  }

  async function viewFinance(sec) {
    const canManage = hasPerm('platform.finance.manage');
    if (sec === 'plans') {
      const d = await api('/api/platform/v1/finance/plans');
      return `${head('Finance', 'Subscription Plans', 'Versioned configurable plans. No hardcoded commercial prices.')}
        ${canManage ? `<div class="card" style="margin-bottom:14px"><h2 class="section-title">Create plan or new version</h2><form data-form="fin-plan" class="toolbar"><input name="plan_key" required placeholder="starter" pattern="[a-z][a-z0-9_-]*"><input name="name" required placeholder="Starter Plan"><select name="category"><option>free</option><option>starter</option><option>growth</option><option>professional</option><option>enterprise</option><option>custom</option></select><input name="currency" value="INR" maxlength="3" style="width:72px"><input name="monthly_price_minor" type="number" min="0" value="0" placeholder="Monthly minor"><input name="annual_price_minor" type="number" min="0" value="0" placeholder="Annual minor"><input name="included_credits" value="0" placeholder="Credits" style="width:100px"><input name="trial_days" type="number" min="0" value="0" style="width:80px"><button class="btn">Save version</button></form></div>` : ''}
        <div class="table-wrap"><table class="table"><thead><tr><th>Key</th><th>Version</th><th>Name</th><th>Category</th><th>Monthly (minor)</th><th>Annual (minor)</th><th>Credits</th><th>Status</th></tr></thead><tbody>${d.items.map(p => `<tr><td><code>${esc(p.plan_key)}</code></td><td>v${p.version}</td><td>${esc(p.name)}</td><td>${esc(p.category)}</td><td>${p.monthly_price_minor} ${esc(p.currency)}</td><td>${p.annual_price_minor} ${esc(p.currency)}</td><td>${esc(p.included_credits)}</td><td>${p.archived ? 'archived' : 'active'}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">No plans configured yet.</td></tr>'}</tbody></table></div>`;
    }
    if (sec === 'subscriptions') {
      const [d, plans, biz] = await Promise.all([api('/api/platform/v1/finance/subscriptions'), api('/api/platform/v1/finance/plans'), api('/api/platform/v1/businesses?limit=100')]);
      return `${head('Finance', 'Workspace Subscriptions', 'Assign plans and manage subscription states.')}
        ${canManage && plans.items.length ? `<div class="card" style="margin-bottom:14px"><form data-form="fin-sub" class="toolbar"><select name="workspace_id">${biz.items.map(b => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('')}</select><select name="plan_id">${plans.items.map(p => `<option value="${esc(p.id)}">${esc(p.name)} v${p.version}</option>`).join('')}</select><select name="status"><option>TRIAL</option><option selected>ACTIVE</option><option>PAST_DUE</option><option>GRACE_PERIOD</option><option>SUSPENDED</option><option>CANCELLED</option><option>EXPIRED</option></select><select name="billing_cycle"><option>monthly</option><option>annual</option></select><input name="reason" placeholder="Reason" value="Admin assignment"><button class="btn">Assign</button></form></div>` : ''}
        <div class="table-wrap"><table class="table"><thead><tr><th>Business</th><th>Plan</th><th>Status</th><th>Cycle</th><th>Agreed price</th><th>Period end</th></tr></thead><tbody>${d.items.map(s => `<tr><td>${esc(s.workspace_name)}</td><td>${esc(s.plan_name)} v${s.plan_version}</td><td><span class="pill">${esc(s.status)}</span></td><td>${esc(s.billing_cycle)}</td><td>${s.agreed_price_minor} ${esc(s.currency)}</td><td>${dt(s.current_period_end)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No workspace subscriptions yet.</td></tr>'}</tbody></table></div>`;
    }
    if (sec === 'wallets') {
      const [d, biz] = await Promise.all([api('/api/platform/v1/finance/wallets'), api('/api/platform/v1/businesses?limit=100')]);
      return `${head('Finance', 'Wallets & Credit Grants', 'Granted test/promo credits are never counted as revenue.')}
        ${canManage ? `<div class="card" style="margin-bottom:14px"><form data-form="fin-grant" class="toolbar"><select name="workspace_id">${biz.items.map(b => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('')}</select><select name="entry_type"><option value="promo_credit">Promo credit</option><option value="credit_grant">Credit grant</option><option value="adjustment">Adjustment</option><option value="refund">Refund</option></select><input name="amount" required placeholder="100.0000" style="width:120px"><input name="reason" required placeholder="Mandatory reason"><button class="btn">Apply ledger entry</button></form></div>` : ''}
        <div class="table-wrap"><table class="table"><thead><tr><th>Business</th><th>Available</th><th>Reserved</th><th>Total added</th><th>Promo</th><th>Consumed</th></tr></thead><tbody>${d.items.map(w => `<tr><td>${esc(w.workspace_name)}</td><td>${esc(w.available_credits)} ${esc(w.currency)}</td><td>${esc(w.reserved_credits)}</td><td>${esc(w.total_added)}</td><td>${esc(w.promo_credits)}</td><td>${esc(w.total_consumed)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No wallets created yet.</td></tr>'}</tbody></table></div>`;
    }
    if (sec === 'usage') {
      const d = await api('/api/platform/v1/finance/usage');
      return `${head('Finance', 'Usage Metering', 'Mock usage is strictly non-billable.')}
        <div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Workspace</th><th>Metric</th><th>Qty</th><th>Unit</th><th>Source</th><th>Billable</th></tr></thead><tbody>${d.items.map(u => `<tr><td>${dt(u.measured_at)}</td><td><code>${esc(u.workspace_id)}</code></td><td><code>${esc(u.metric_key)}</code></td><td>${esc(u.quantity)}</td><td>${esc(u.unit)}</td><td><span class="pill ${u.source==='mock'?'warn':''}">${esc(u.source)}</span></td><td>${u.billable?'yes':'no'}</td></tr>`).join('') || '<tr><td colspan="7" class="empty">No usage events recorded.</td></tr>'}</tbody></table></div>`;
    }
    if (sec === 'transactions') {
      const d = await api('/api/platform/v1/finance/transactions');
      return `${head('Finance', 'Immutable Ledger Transactions', 'Append-only wallet ledger across all businesses.')}
        <div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Workspace</th><th>Type</th><th>Amount</th><th>Reason</th><th>Billable</th></tr></thead><tbody>${d.items.map(t => `<tr><td>${dt(t.occurred_at)}</td><td><code>${esc(t.workspace_id)}</code></td><td><code>${esc(t.entry_type)}</code></td><td>${esc(t.amount)} ${esc(t.currency)}</td><td>${esc(t.reason)}</td><td>${t.billable?'yes':'no'}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No ledger transactions recorded.</td></tr>'}</tbody></table></div>`;
    }
    const r = await api('/api/platform/v1/finance/reconciliation');
    return `${head('Finance', 'Finance Reconciliation', 'Strict separation of granted credits, adjustments, and real revenue.')}
      <div class="notice">Payment gateway is unavailable. Recognized revenue remains <strong>unavailable</strong> until a real payment provider settles transactions.</div>
      <div class="card"><dl class="kv"><dt>Recognized revenue</dt><dd>Unavailable (no payment gateway)</dd></dl><dl class="kv"><dt>Settled payments</dt><dd>Unavailable</dd></dl><dl class="kv"><dt>Promo credits granted</dt><dd>${esc(r.promo_credits_granted)}</dd></dl><dl class="kv"><dt>Admin credits granted</dt><dd>${esc(r.admin_credits_granted)}</dd></dl><dl class="kv"><dt>Manual adjustments (net)</dt><dd>${esc(r.manual_adjustments_net)}</dd></dl></div>`;
  }

  async function viewHealth() {
    const [d, ops] = await Promise.all([api('/api/platform/v1/health'), api('/api/platform/v1/operations/summary').catch(() => null)]);
    return `${head('Operations', 'System Health', 'Genuine runtime health. No secrets or stack traces exposed.')}
      <div class="card">
        <dl class="kv"><dt>Application status</dt><dd><span class="pill ok">${esc(d.app_status)}</span></dd></dl>
        <dl class="kv"><dt>Application version</dt><dd><code>${esc(d.app_version)}</code></dd></dl>
        <dl class="kv"><dt>Database connectivity</dt><dd><span class="pill ok">${esc(d.database_connectivity)}</span></dd></dl>
        <dl class="kv"><dt>Migration revision</dt><dd><code>${esc(d.migration_revision)}</code></dd></dl>
        <dl class="kv"><dt>Background worker heartbeat</dt><dd><span class="pill warn">${esc(d.worker_heartbeat)}</span></dd></dl>
        <dl class="kv"><dt>Pending / Failed jobs</dt><dd>${d.pending_jobs} pending · ${d.failed_jobs} failed</dd></dl>
        <dl class="kv"><dt>Employee media storage</dt><dd>${d.storage_bytes !== null ? `${d.storage_bytes} bytes` : 'Unavailable'}</dd></dl>
        <dl class="kv"><dt>Telephony provider</dt><dd>${providerPill(d.provider)}</dd></dl>
        ${ops ? `<dl class="kv"><dt>Knowledge storage</dt><dd>${ops.knowledge_storage_bytes} bytes · ${ops.knowledge_processing_issues} issue(s)</dd></dl>
        <dl class="kv"><dt>Catalog / Resources</dt><dd>${ops.catalog_items} items · ${ops.resources} resources</dd></dl>
        <dl class="kv"><dt>Appointments (total / failed)</dt><dd>${ops.appointments_total} total · ${ops.appointments_failed_or_expired} failed/expired</dd></dl>
        <dl class="kv"><dt>Voice profiles configured</dt><dd>${ops.voice_profiles_configured ?? 0}</dd></dl>
        <dl class="kv"><dt>Workflows / Runs / Blocked</dt><dd>${ops.workflows_total ?? 0} workflows · ${ops.workflow_runs_total ?? 0} runs · ${ops.workflow_runs_provider_blocked ?? 0} provider-blocked</dd></dl>
        <dl class="kv"><dt>Omnichannel (ch / conv / msg)</dt><dd>${ops.comm_channels ?? 0} ch · ${ops.comm_conversations ?? 0} conv · ${ops.comm_messages_total ?? 0} msg (${ops.comm_messages_failed ?? 0} failed/blocked)</dd></dl>
        <dl class="kv"><dt>Integrations (conn / hook / sync)</dt><dd>${ops.integration_connections ?? 0} conn · ${ops.integration_webhooks ?? 0} hooks · ${ops.integration_sync_jobs ?? 0} sync jobs</dd></dl>
        <dl class="kv"><dt>Telephony (leases / transfers)</dt><dd>${ops.telephony_active_leases ?? 0} active leases · ${ops.telephony_active_transfers ?? 0} active transfers</dd></dl>
        <dl class="kv"><dt>BI & Intelligence</dt><dd>${ops.bi_saved_reports ?? 0} reports · ${ops.intel_analyses ?? 0} analyses · ${ops.intel_knowledge_gaps ?? 0} open gaps · ${ops.intel_experiments ?? 0} experiments</dd></dl>` : ''}
      </div>`;
  }

  async function viewAudit() {
    const d = await api(`/api/platform/v1/audit?event=${encodeURIComponent(state.q)}`);
    return `${head('Governance', 'Audit Logs', `${d.total} immutable administrative audit entries`)}
      <form class="toolbar" data-form="audit-filter"><input name="q" value="${esc(state.q)}" placeholder="Filter by event name"><button class="btn secondary">Filter</button></form>
      <div class="table-wrap"><table class="table"><thead><tr><th>Time</th><th>Event</th><th>Actor</th><th>Workspace</th><th>Reason</th></tr></thead><tbody>
        ${d.items.map(a => `<tr><td>${dt(a.occurred_at)}</td><td><code>${esc(a.event)}</code></td><td><code>${esc(a.actor_id || '—')}</code></td><td><code>${esc(a.workspace_id || '—')}</code></td><td>${esc(a.reason || '—')}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No audit events matched.</td></tr>'}
      </tbody></table></div>`;
  }

  async function viewSettings() {
    const d = await api('/api/platform/v1/settings');
    return `${head('Configuration', 'Platform Settings', 'Read-only runtime summary and platform role matrix.')}
      <div class="card" style="margin-bottom:14px">
        <dl class="kv"><dt>Environment</dt><dd><code>${esc(d.app_env)}</code></dd></dl>
        <dl class="kv"><dt>Database mode</dt><dd><code>${esc(d.database_mode)}</code></dd></dl>
        <dl class="kv"><dt>Default voice</dt><dd><code>${esc(d.default_voice)}</code></dd></dl>
        <dl class="kv"><dt>Telephony provider</dt><dd>${providerPill(d.provider)}</dd></dl>
      </div>
      <div class="card"><h2 class="section-title">Platform role permissions</h2>
        <div class="table-wrap"><table class="table"><thead><tr><th>Role</th><th>Permissions</th></tr></thead><tbody>${Object.entries(d.roles).map(([r,p]) => `<tr><td><strong>${esc(r)}</strong></td><td>${esc(p.join(', '))}</td></tr>`).join('')}</tbody></table></div>
      </div>`;
  }

  function bindActions() {
    root.querySelectorAll('form[data-form]').forEach(form => {
      form.onsubmit = async ev => {
        ev.preventDefault();
        const kind = form.dataset.form;
        const fd = new FormData(form);
        try {
          if (kind === 'biz-filter') { state.q = fd.get('q'); state.status = fd.get('status'); state.industry = fd.get('industry'); state.page = 0; }
          else if (kind === 'user-filter' || kind === 'audit-filter') { state.q = fd.get('q'); state.page = 0; }
          else if (kind === 'biz-status') {
            if (!confirm(`Confirm status change to ${fd.get('status')}?`)) return;
            await api(`/api/platform/v1/businesses/${form.dataset.id}/status`, j('PATCH', {status: fd.get('status'), reason: fd.get('reason')}));
            msg('Business status updated.');
          } else if (kind === 'biz-notes') {
            await api(`/api/platform/v1/businesses/${form.dataset.id}/notes`, j('PATCH', {notes: fd.get('notes')}));
            msg('Administrative notes saved.');
          } else if (kind === 'fin-plan') {
            await api('/api/platform/v1/finance/plans', j('POST', {
              plan_key: fd.get('plan_key'), name: fd.get('name'), category: fd.get('category'),
              currency: fd.get('currency'), monthly_price_minor: Number(fd.get('monthly_price_minor')||0),
              annual_price_minor: Number(fd.get('annual_price_minor')||0),
              included_credits: fd.get('included_credits')||'0', trial_days: Number(fd.get('trial_days')||0),
            }));
            msg('Subscription plan version saved.');
          } else if (kind === 'fin-sub') {
            await api(`/api/platform/v1/finance/subscriptions/${fd.get('workspace_id')}`, j('PUT', {
              plan_id: fd.get('plan_id'), status: fd.get('status'),
              billing_cycle: fd.get('billing_cycle'), reason: fd.get('reason')||'Admin assignment',
            }));
            msg('Workspace subscription updated.');
          } else if (kind === 'fin-grant') {
            await api(`/api/platform/v1/finance/wallets/${fd.get('workspace_id')}/grant`, j('POST', {
              entry_type: fd.get('entry_type'), amount: fd.get('amount'),
              reason: fd.get('reason'), idempotency_key: `admin-${crypto.randomUUID()}`,
            }));
            msg('Ledger entry applied (not counted as revenue).');
          }
          render();
        } catch (e) { msg(e.message, true); render(); }
      };
    });
    root.querySelectorAll('button[data-btn]').forEach(btn => {
      btn.onclick = async () => {
        const k = btn.dataset.btn;
        try {
          if (k === 'toggle-user') {
            if (!confirm(`${btn.dataset.active === 'true' ? 'Enable' : 'Disable'} this user account?`)) return;
            await api(`/api/platform/v1/users/${btn.dataset.id}/status`, j('PATCH', {active: btn.dataset.active === 'true', reason: 'Admin panel action'}));
            msg('User status updated.');
          } else if (k === 'revoke-sessions') {
            if (!confirm('Revoke all active sessions for this user?')) return;
            const out = await api(`/api/platform/v1/users/${btn.dataset.id}/revoke-sessions`, j('POST', {}));
            msg(`Revoked ${out.business_sessions} business and ${out.platform_sessions} platform sessions.`);
          } else if (k === 'suspend-emp') {
            const reason = prompt('Reason for suspending this AI employee?');
            if (!reason) return;
            await api(`/api/platform/v1/employees/${btn.dataset.wid}/${btn.dataset.id}/suspend`, j('PATCH', {reason}));
            msg('AI employee paused.');
          } else if (k === 'toggle-feature') {
            await api(`/api/platform/v1/features/defaults/${btn.dataset.key}`, j('PATCH', {enabled: btn.dataset.enabled === 'true', reason: 'Admin toggle'}));
            msg('Global feature default updated.');
          }
          render();
        } catch (e) { msg(e.message, true); render(); }
      };
    });
  }

  window.addEventListener('popstate', () => render());
  boot();
})();
