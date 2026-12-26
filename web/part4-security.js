/* Phase 24 — Security, Sessions, MFA, Custom Roles, Privacy Centre & Admin Security UI. */
(function () {
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const dt = v => (v ? new Date(v).toLocaleString() : '—');
  const pill = (text, cls = '') => `<span class="pill ${esc(cls)}">${esc(text)}</span>`;
  const tabBar = items => `<div class="actions" style="margin-bottom:14px;flex-wrap:wrap">${items.map(([label, href, active]) => `<a class="btn ${active ? '' : 'secondary'}" data-route href="${esc(href)}">${esc(label)}</a>`).join('')}</div>`;

  // =========================================================================
  // BUSINESS USER PANEL: /app/settings/security|sessions|roles|permissions
  // =========================================================================
  async function renderSettingsSecurity(ctx, sub) {
    const { api, widBase, head, json, setMessage, render, actions } = ctx;
    const tabs = tabBar([
      ['General', '/app/settings', !sub || sub === 'general'],
      ['Security & MFA', '/app/settings/security', sub === 'security'],
      ['Active Sessions', '/app/settings/sessions', sub === 'sessions'],
      ['Custom Roles', '/app/settings/roles', sub === 'roles'],
      ['Permissions', '/app/settings/permissions', sub === 'permissions'],
    ]);

    if (sub === 'sessions') {
      const data = await api('/api/v1/auth/sessions');
      const rows = data.sessions || [];
      actions.p24RevokeSession = async btn => {
        if (!confirm('Revoke this session?')) return;
        try {
          await api(`/api/v1/auth/sessions/${encodeURIComponent(btn.dataset.id)}/revoke`, json('POST', {}));
          setMessage('Session revoked.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      actions.p24RevokeOthers = async () => {
        if (!confirm('Sign out all other devices?')) return;
        try {
          await api('/api/v1/auth/sessions/revoke-others', json('POST', {}));
          setMessage('All other business sessions revoked.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      actions.p24RevokeAll = async () => {
        if (!confirm('Sign out ALL devices including this one?')) return;
        try {
          await api('/api/v1/auth/sessions/revoke-all', json('POST', {}));
          location.reload();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Account Security', 'Active sessions', 'Manage devices signed in to your business account. Platform admin sessions are separate.', `<button class="btn secondary" type="button" data-action-btn="p24RevokeOthers">Logout other devices</button> <button class="btn danger" type="button" data-action-btn="p24RevokeAll">Logout all</button>`)}${tabs}
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Device</th><th>Status</th><th>Last Active</th><th>Expires</th><th>Action</th></tr></thead><tbody>
        ${rows.map(s => `<tr>
          <td><strong>${esc(s.device_label)}</strong> ${s.is_current ? pill('Current', 'ok') : ''}<br><small class="muted">${esc(s.user_agent || '')}</small></td>
          <td>${pill(s.status, s.status === 'active' ? 'ok' : 'warn')}${s.revoked_reason ? `<br><small class="muted">${esc(s.revoked_reason)}</small>` : ''}</td>
          <td>${esc(dt(s.last_active_at))}</td>
          <td>${esc(dt(s.expires_at))}</td>
          <td>${s.status === 'active' ? `<button class="btn secondary" type="button" data-action-btn="p24RevokeSession" data-id="${esc(s.id)}">Revoke</button>` : '—'}</td>
        </tr>`).join('') || '<tr><td colspan="5">No sessions found.</td></tr>'}
        </tbody></table></div></div>`;
    }

    if (sub === 'roles') {
      const data = await api(`${widBase()}/roles/custom`);
      const groups = data.permission_groups || {};
      const roles = data.roles || [];
      actions.p24CreateRole = async form => {
        const perms = [...form.querySelectorAll('input[name=perm]:checked')].map(i => i.value);
        try {
          await api(`${widBase()}/roles/custom`, json('POST', { name: form.name.value, description: form.description.value, permissions: perms, branch_scoped: form.branch_scoped.checked }));
          setMessage('Custom role created.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      actions.p24DupRole = async btn => {
        try { await api(`${widBase()}/roles/custom/${btn.dataset.id}/duplicate`, json('POST', {})); setMessage('Role duplicated.'); render(); }
        catch (err) { setMessage(err.message, true); render(); }
      };
      actions.p24ArchiveRole = async btn => {
        if (!confirm('Archive this custom role?')) return;
        try { await api(`${widBase()}/roles/custom/${btn.dataset.id}/archive`, json('POST', {})); setMessage('Role archived.'); render(); }
        catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Workspace Access', 'Custom roles', 'Create workspace-specific roles with grouped permissions and optional branch scoping.')}${tabs}
        <div class="grid two">
          <div class="card"><h3>Create custom role</h3>
            <form data-action="p24CreateRole" class="form-grid" style="margin-top:10px">
              <label class="form-item">Name<input name="name" required minlength="2" maxlength="80" placeholder="e.g. Support Supervisor"></label>
              <label class="form-item">Description<input name="description" maxlength="500" placeholder="Optional description"></label>
              <label class="form-item wide"><input type="checkbox" name="branch_scoped"> Branch scoped</label>
              <div class="form-item wide"><strong>Permissions</strong><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px;margin-top:6px">
                ${Object.entries(groups).map(([g, list]) => `<div style="border:1px solid var(--line);border-radius:8px;padding:8px"><strong style="font-size:12px">${esc(g)}</strong>${list.map(p => `<label style="display:block;font-size:12px;margin-top:4px"><input type="checkbox" name="perm" value="${esc(p)}"> ${esc(p)}</label>`).join('')}</div>`).join('')}
              </div></div>
              <div class="actions form-item wide"><button class="btn">Create role</button></div>
            </form>
          </div>
          <div class="card"><h3>Existing custom roles</h3>
            ${roles.length ? roles.map(r => `<div style="border-top:1px solid var(--line);padding:10px 0">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                <div><strong>${esc(r.name)}</strong> ${r.archived ? pill('Archived', 'warn') : pill('Active', 'ok')} ${r.branch_scoped ? pill('Branch scoped') : ''}</div>
                <div>${!r.archived ? `<button class="btn secondary" type="button" data-action-btn="p24DupRole" data-id="${esc(r.id)}">Duplicate</button> <button class="btn danger" type="button" data-action-btn="p24ArchiveRole" data-id="${esc(r.id)}">Archive</button>` : ''}</div>
              </div>
              <small class="muted">${esc(r.description || '')}</small>
              <div style="margin-top:4px;font-size:12px">${(r.permissions || []).map(p => `<code>${esc(p)}</code>`).join(' ') || '<span class="muted">No permissions</span>'}</div>
            </div>`).join('') : '<div class="empty"><strong>No custom roles yet</strong>Create your first role on the left.</div>'}
          </div>
        </div>`;
    }

    if (sub === 'permissions') {
      const data = await api(`${widBase()}/roles/permissions`);
      return `${head('Workspace Access', 'Effective permissions', 'Preview permissions resolved from your built-in role and assigned custom roles.')}${tabs}
        <div class="card">
          <div class="kv"><dt>Built-in role</dt><dd>${pill(data.built_in_role, 'ok')}</dd></div>
          <div class="kv"><dt>Custom roles</dt><dd>${(data.custom_roles || []).length ? data.custom_roles.map(r => pill(r)).join(' ') : 'None'}</dd></div>
          <h3 style="margin-top:14px">Effective permissions (${(data.effective_permissions || []).length})</h3>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px">${(data.effective_permissions || []).map(p => `<code>${esc(p)}</code>`).join('')}</div>
        </div>`;
    }

    // Default: Security & MFA overview
    const [me, mfa, policy] = await Promise.all([
      api('/api/v1/auth/security/status'),
      api('/api/v1/auth/mfa/status'),
      api(`${widBase()}/security/policy`),
    ]);

    actions.p24ChangePassword = async form => {
      try {
        await api('/api/v1/auth/password/change', json('POST', { current_password: form.current_password.value, new_password: form.new_password.value }));
        form.reset();
        setMessage('Password updated. Other business sessions were revoked.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    actions.p24ReqVerify = async () => {
      try {
        const res = await api('/api/v1/auth/email/verify/request', json('POST', {}));
        setMessage(`Verification requested (${res.delivery_mode}).`); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    actions.p24ConfirmVerify = async form => {
      try {
        await api('/api/v1/auth/email/verify/confirm', json('POST', { token: form.token.value.trim() }));
        setMessage('Email verified.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    function showOneTimeModal(title, subtitle, contentText) {
      document.getElementById('p24-secret-modal')?.remove();
      document.body.insertAdjacentHTML('beforeend', `<div class="modal-backdrop" id="p24-secret-modal"><section class="modal" role="dialog" aria-modal="true"><div class="modal-head"><div><h2>${esc(title)}</h2><p class="sub">${esc(subtitle)}</p></div><button class="btn ghost" type="button" id="p24-sm-x" aria-label="Close">✕</button></div><pre id="p24-sm-val" style="white-space:pre-wrap;word-break:break-all;padding:10px;border:1px solid var(--line);border-radius:8px">${esc(contentText)}</pre><div class="actions" style="margin-top:12px"><button class="btn" type="button" id="p24-sm-copy">Copy</button><button class="btn secondary" type="button" id="p24-sm-done">I have saved this</button></div><small id="p24-sm-msg" class="muted" style="display:block;margin-top:6px"></small></section></div>`);
      const modal = document.getElementById('p24-secret-modal');
      const close = () => { const pre = document.getElementById('p24-sm-val'); if (pre) pre.textContent = ''; contentText = ''; modal?.remove(); };
      modal.querySelector('#p24-sm-x').onclick = close;
      modal.querySelector('#p24-sm-done').onclick = close;
      modal.querySelector('#p24-sm-copy').onclick = async () => {
        try { await navigator.clipboard.writeText(contentText); modal.querySelector('#p24-sm-msg').textContent = 'Copied to clipboard.'; }
        catch { modal.querySelector('#p24-sm-msg').textContent = 'Select and copy manually.'; }
      };
    }
    actions.p24MfaEnroll = async form => {
      try {
        const res = await api('/api/v1/auth/mfa/enroll', json('POST', { current_password: form.current_password.value }));
        form.reset();
        showOneTimeModal('MFA enrollment started', 'Save this manual setup key in your authenticator app (shown once).', `Manual key: ${res.manual_secret}\n\nURI: ${res.otpauth_uri}`);
        render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    actions.p24MfaVerify = async form => {
      try {
        const res = await api('/api/v1/auth/mfa/verify', json('POST', { code: form.code.value.trim() }));
        showOneTimeModal('MFA enabled — recovery codes', 'Store these single-use recovery codes securely. They will NOT be shown again.', (res.recovery_codes || []).join('\n'));
        render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    actions.p24MfaDisable = async form => {
      try {
        await api('/api/v1/auth/mfa/disable', json('POST', { current_password: form.current_password.value }));
        setMessage('MFA disabled.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    actions.p24SavePolicy = async form => {
      try {
        await api(`${widBase()}/security/policy`, json('PUT', {
          require_mfa: form.require_mfa.checked,
          session_ttl_minutes: Number(form.session_ttl_minutes.value),
          idle_timeout_minutes: Number(form.idle_timeout_minutes.value),
          max_active_sessions: Number(form.max_active_sessions.value),
          reauth_window_minutes: Number(form.reauth_window_minutes.value),
        }));
        setMessage('Workspace security policy saved.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };

    return `${head('Account Security', 'Security & MFA', 'Password, email verification, authenticator MFA, and workspace security policies.')}${tabs}
      <div class="grid two">
        <div class="card"><h3>Change password</h3>
          <form data-action="p24ChangePassword" class="form-grid" style="margin-top:10px">
            <label class="form-item wide">Current password<input type="password" name="current_password" required autocomplete="current-password"></label>
            <label class="form-item wide">New password (12–256 chars)<input type="password" name="new_password" required minlength="12" maxlength="256" autocomplete="new-password"></label>
            <div class="actions form-item wide"><button class="btn">Update password</button></div>
          </form>
        </div>
        <div class="card"><h3>Email verification</h3>
          <p>Status: ${me.email_verified ? pill('Verified', 'ok') : pill('Unverified', 'warn')}</p>
          ${me.email_verified ? '' : `<div class="actions" style="margin:10px 0"><button class="btn secondary" type="button" data-action-btn="p24ReqVerify">Request verification token</button></div>
          <form data-action="p24ConfirmVerify" class="form-grid"><label class="form-item wide">Verification token<input name="token" required placeholder="Paste token from dev simulator"></label><div class="actions form-item wide"><button class="btn">Confirm email</button></div></form>`}
        </div>
        <div class="card"><h3>Multi-Factor Authentication (TOTP)</h3>
          <p>Status: ${pill(mfa.status, mfa.status === 'enabled' ? 'ok' : 'warn')} · Remaining recovery codes: <strong>${esc(mfa.remaining_recovery_codes ?? 0)}</strong></p>
          ${mfa.status === 'disabled' || mfa.status === 'expired' ? `<form data-action="p24MfaEnroll" class="form-grid" style="margin-top:10px"><label class="form-item wide">Confirm current password to start setup<input type="password" name="current_password" required></label><div class="actions form-item wide"><button class="btn">Start MFA setup</button></div></form>` : ''}
          ${mfa.status === 'pending' ? `<form data-action="p24MfaVerify" class="form-grid" style="margin-top:10px"><label class="form-item wide">6-digit authenticator code<input name="code" required pattern="\\d{6}" placeholder="123456"></label><div class="actions form-item wide"><button class="btn">Verify & enable MFA</button></div></form>` : ''}
          ${mfa.status === 'enabled' ? `<form data-action="p24MfaDisable" class="form-grid" style="margin-top:10px"><label class="form-item wide">Current password to disable MFA<input type="password" name="current_password" required></label><div class="actions form-item wide"><button class="btn danger">Disable MFA</button></div></form>` : ''}
        </div>
        <div class="card"><h3>Workspace security policy</h3>
          <form data-action="p24SavePolicy" class="form-grid" style="margin-top:10px">
            <label class="form-item wide"><input type="checkbox" name="require_mfa" ${policy.require_mfa ? 'checked' : ''}> Require MFA for workspace staff</label>
            <label class="form-item">Session TTL (min)<input type="number" name="session_ttl_minutes" min="15" max="10080" value="${esc(policy.session_ttl_minutes)}"></label>
            <label class="form-item">Idle timeout (min)<input type="number" name="idle_timeout_minutes" min="5" max="1440" value="${esc(policy.idle_timeout_minutes)}"></label>
            <label class="form-item">Max active sessions<input type="number" name="max_active_sessions" min="1" max="50" value="${esc(policy.max_active_sessions)}"></label>
            <label class="form-item">Reauth window (min)<input type="number" name="reauth_window_minutes" min="5" max="120" value="${esc(policy.reauth_window_minutes)}"></label>
            <div class="actions form-item wide"><button class="btn">Save policy</button></div>
          </form>
        </div>
      </div>`;
  }

  // =========================================================================
  // BUSINESS USER PANEL: /app/privacy/*
  // =========================================================================
  async function renderPrivacy(ctx, sub) {
    const { api, widBase, head, json, setMessage, render, actions } = ctx;
    const tabs = tabBar([
      ['Overview', '/app/privacy/overview', !sub || sub === 'overview'],
      ['Consents', '/app/privacy/consents', sub === 'consents'],
      ['Requests', '/app/privacy/requests', sub === 'requests'],
      ['Retention', '/app/privacy/retention', sub === 'retention'],
      ['Encrypted Storage', '/app/privacy/storage', sub === 'storage'],
    ]);

    if (sub === 'consents') {
      const data = await api(`${widBase()}/privacy/consents`);
      actions.p24RecordConsent = async form => {
        try {
          await api(`${widBase()}/privacy/consents`, json('POST', {
            purpose: form.purpose.value, state: form.state.value,
            call_id: form.call_id.value.trim() || null, source: form.source.value.trim() || 'staff',
            evidence: { note: form.note.value.trim() },
          }));
          setMessage('Consent event recorded.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Privacy Centre', 'Customer consents', 'Centralized purpose-level consent ledger including mid-call recording withdrawals.')}${tabs}
        <div class="card" style="margin-bottom:14px"><h3>Record consent</h3>
          <form data-action="p24RecordConsent" class="form-grid" style="margin-top:8px">
            <label class="form-item">Purpose<select name="purpose">${(data.purposes || []).map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('')}</select></label>
            <label class="form-item">State<select name="state">${(data.states || []).map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('')}</select></label>
            <label class="form-item">Call ID (optional)<input name="call_id"></label>
            <label class="form-item">Source<input name="source" value="staff"></label>
            <label class="form-item wide">Evidence note<input name="note"></label>
            <div class="actions form-item wide"><button class="btn">Record consent</button></div>
          </form>
        </div>
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Purpose</th><th>State</th><th>Source</th><th>Call ID</th><th>Recorded</th></tr></thead><tbody>
          ${(data.consents || []).map(c => `<tr><td>${esc(c.purpose)}</td><td>${pill(c.state, c.state === 'GRANTED' ? 'ok' : (c.state === 'WITHDRAWN' ? 'warn' : ''))}</td><td>${esc(c.source)}</td><td>${esc(c.call_id || '—')}</td><td>${esc(dt(c.recorded_at))}</td></tr>`).join('') || '<tr><td colspan="5">No consent records yet.</td></tr>'}
        </tbody></table></div></div>`;
    }

    if (sub === 'requests') {
      const data = await api(`${widBase()}/privacy/requests`);
      actions.p24CreateReq = async form => {
        try {
          await api(`${widBase()}/privacy/requests`, json('POST', {
            request_type: form.request_type.value, subject_label: form.subject_label.value,
            reason: form.reason.value, legal_hold: form.legal_hold.checked,
          }));
          setMessage('Privacy request submitted.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      actions.p24TransitionReq = async btn => {
        try {
          await api(`${widBase()}/privacy/requests/${btn.dataset.id}/status`, json('POST', { status: btn.dataset.status }));
          setMessage(`Request moved to ${btn.dataset.status}.`); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Privacy Centre', 'Data subject requests', 'Access, correction, export, and deletion requests with immutable audit & ledger preservation.')}${tabs}
        <div class="card" style="margin-bottom:14px"><h3>Submit privacy request</h3>
          <form data-action="p24CreateReq" class="form-grid" style="margin-top:8px">
            <label class="form-item">Type<select name="request_type"><option value="access">Access</option><option value="correction">Correction</option><option value="export">Export</option><option value="deletion">Deletion</option></select></label>
            <label class="form-item">Subject label<input name="subject_label" required placeholder="e.g. Customer #1042"></label>
            <label class="form-item wide">Reason<input name="reason"></label>
            <label class="form-item wide"><input type="checkbox" name="legal_hold"> Legal hold (blocks deletion)</label>
            <div class="actions form-item wide"><button class="btn">Submit request</button></div>
          </form>
        </div>
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Subject</th><th>Type</th><th>Status</th><th>Hold</th><th>Actions</th></tr></thead><tbody>
          ${(data.requests || []).map(r => `<tr>
            <td><strong>${esc(r.subject_label)}</strong><br><small class="muted">${esc(r.reason)}</small></td>
            <td>${esc(r.request_type)}</td>
            <td>${pill(r.status, r.status === 'COMPLETED' ? 'ok' : (r.status === 'REJECTED' ? 'warn' : ''))}</td>
            <td>${r.legal_hold ? pill('Hold', 'warn') : 'No'}</td>
            <td>${r.status === 'SUBMITTED' ? `<button class="btn secondary" type="button" data-action-btn="p24TransitionReq" data-id="${esc(r.id)}" data-status="APPROVED">Approve</button> <button class="btn danger" type="button" data-action-btn="p24TransitionReq" data-id="${esc(r.id)}" data-status="REJECTED">Reject</button>` : (r.status === 'APPROVED' ? `<button class="btn" type="button" data-action-btn="p24TransitionReq" data-id="${esc(r.id)}" data-status="COMPLETED">Complete</button>` : '—')}</td>
          </tr>`).join('') || '<tr><td colspan="5">No privacy requests yet.</td></tr>'}
        </tbody></table></div></div>`;
    }

    if (sub === 'retention') {
      const [pol, runs] = await Promise.all([
        api(`${widBase()}/privacy/retention/policy`),
        api(`${widBase()}/privacy/retention/runs`),
      ]);
      actions.p24SaveRetention = async form => {
        try {
          await api(`${widBase()}/privacy/retention/policy`, json('PUT', {
            recordings_days: Number(form.recordings_days.value),
            transcripts_days: Number(form.transcripts_days.value),
            analyses_days: Number(form.analyses_days.value),
            exports_days: Number(form.exports_days.value),
            legal_hold_enabled: form.legal_hold_enabled.checked,
          }));
          setMessage('Retention policy saved.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      actions.p24RunRetention = async btn => {
        const mode = btn.dataset.mode;
        if (mode === 'execute' && !confirm('Delete expired synthetic encrypted objects not under legal hold?')) return;
        try {
          const out = await api(`${widBase()}/privacy/retention/run`, json('POST', { mode }));
          setMessage(`Retention ${mode} finished. Eligible: ${out.preview_counts.eligible_for_delete}, Deleted: ${out.deleted_counts.encrypted_objects}.`); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Privacy Centre', 'Retention automation', 'Configure retention windows, preview expirations, and run legal-hold-safe cleanup.', `<button class="btn secondary" type="button" data-action-btn="p24RunRetention" data-mode="dry_run">Dry-run preview</button> <button class="btn danger" type="button" data-action-btn="p24RunRetention" data-mode="execute">Execute cleanup</button>`)}${tabs}
        <div class="grid two">
          <div class="card"><h3>Retention policy</h3>
            <form data-action="p24SaveRetention" class="form-grid" style="margin-top:8px">
              <label class="form-item">Recordings (days)<input type="number" name="recordings_days" min="1" max="3650" value="${esc(pol.recordings_days)}"></label>
              <label class="form-item">Transcripts (days)<input type="number" name="transcripts_days" min="1" max="3650" value="${esc(pol.transcripts_days)}"></label>
              <label class="form-item">Analyses (days)<input type="number" name="analyses_days" min="1" max="3650" value="${esc(pol.analyses_days)}"></label>
              <label class="form-item">Exports (days)<input type="number" name="exports_days" min="1" max="365" value="${esc(pol.exports_days)}"></label>
              <label class="form-item wide"><input type="checkbox" name="legal_hold_enabled" ${pol.legal_hold_enabled ? 'checked' : ''}> Enable workspace-wide legal hold</label>
              <div class="actions form-item wide"><button class="btn">Save policy</button></div>
            </form>
          </div>
          <div class="card"><h3>Run history</h3>
            ${(runs.runs || []).map(r => `<div style="border-top:1px solid var(--line);padding:8px 0"><strong>${esc(r.mode)}</strong> · ${pill(r.status, 'ok')}<br><small class="muted">${esc(dt(r.started_at))} · Eligible: ${esc(r.preview_counts?.eligible_for_delete ?? 0)} · Deleted: ${esc(r.deleted_counts?.encrypted_objects ?? 0)}</small></div>`).join('') || '<div class="empty">No retention runs yet.</div>'}
          </div>
        </div>`;
    }

    if (sub === 'storage') {
      const [objs, audit] = await Promise.all([
        api(`${widBase()}/privacy/storage/objects`),
        api(`${widBase()}/privacy/storage/audit`).catch(() => ({ events: [] })),
      ]);
      actions.p24LegacyScan = async () => {
        try {
          const res = await api(`${widBase()}/privacy/storage/legacy-scan`, json('POST', {}));
          setMessage(`Dry-run scan: ${res.file_count} files (${res.total_bytes} bytes). No files modified.`); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Privacy Centre', 'Encrypted private storage', 'Tenant-isolated Fernet-encrypted object metadata, integrity checks, and access audit.', `<button class="btn secondary" type="button" data-action-btn="p24LegacyScan">Dry-run legacy scan</button>`)}${tabs}
        <div class="grid two">
          <div class="card"><h3>Encrypted objects</h3>
            <div class="table-wrap"><table><thead><tr><th>Kind</th><th>Ref</th><th>Size</th><th>Key</th><th>Status</th></tr></thead><tbody>
              ${(objs.objects || []).map(o => `<tr><td>${esc(o.object_kind)}</td><td>${esc(o.object_ref)}</td><td>${esc(o.size_bytes)} B</td><td>${esc(o.key_version)}</td><td>${o.deleted_at ? pill('Deleted', 'warn') : pill('Active', 'ok')}</td></tr>`).join('') || '<tr><td colspan="5">No encrypted objects stored yet.</td></tr>'}
            </tbody></table></div>
          </div>
          <div class="card"><h3>Access audit</h3>
            ${(audit.events || []).map(ev => `<div style="border-top:1px solid var(--line);padding:6px 0"><strong>${esc(ev.action)}</strong> · ${ev.allowed ? pill('Allowed', 'ok') : pill('Denied', 'warn')}<br><small class="muted">${esc(ev.reason)} · ${esc(dt(ev.occurred_at))}</small></div>`).join('') || '<div class="empty">No storage access events yet.</div>'}
          </div>
        </div>`;
    }

    const ov = await api(`${widBase()}/privacy/overview`);
    return `${head('Privacy Centre', 'Privacy & data lifecycle', 'Centralized consent, data subject requests, encrypted storage, and retention governance.')}${tabs}
      <div class="stats">
        <div class="card stat"><span>Consent records</span><strong>${esc(ov.consents_total)}</strong></div>
        <div class="card stat"><span>Withdrawn consents</span><strong>${esc(ov.consents_withdrawn)}</strong></div>
        <div class="card stat"><span>Open privacy requests</span><strong>${esc(ov.requests_open)}</strong></div>
        <div class="card stat"><span>Active encrypted objects</span><strong>${esc(ov.encrypted_objects_active)}</strong></div>
      </div>
      <div class="card" style="margin-top:14px"><h3>Retention defaults</h3><p class="muted">${esc(ov.immutable_ledger_note)}</p>
        <div class="kv"><dt>Recordings</dt><dd>${esc(ov.retention_policy.recordings_days)} days</dd></div>
        <div class="kv"><dt>Transcripts</dt><dd>${esc(ov.retention_policy.transcripts_days)} days</dd></div>
        <div class="kv"><dt>Analyses</dt><dd>${esc(ov.retention_policy.analyses_days)} days</dd></div>
        <div class="kv"><dt>Legal hold</dt><dd>${ov.retention_policy.legal_hold_enabled ? pill('Enabled', 'warn') : pill('Off')}</dd></div>
      </div>`;
  }

  // =========================================================================
  // PLATFORM ADMIN PANEL: /admin/security/*
  // =========================================================================
  async function renderAdminSecurity(ctx, sub) {
    const { api, json, head, setNotice, render } = ctx;
    const tabs = tabBar([
      ['Sessions', '/admin/security/sessions', !sub || sub === 'sessions'],
      ['Auth Policies', '/admin/security/policies', sub === 'policies'],
      ['Support Access', '/admin/security/support-access', sub === 'support-access'],
      ['Security Audit', '/admin/security/audit', sub === 'audit'],
      ['Privacy Summary', '/admin/security/privacy', sub === 'privacy'],
      ['Storage & Retention', '/admin/security/storage', sub === 'storage' || sub === 'retention'],
    ]);

    if (sub === 'policies') {
      const data = await api('/api/platform/v1/security/policies');
      const cfg = data.config || {};
      return `${head('Platform Security', 'Authentication policies', 'Global lockout, session lifetime, recovery TTL, and platform MFA policy.')}${tabs}
        <div class="card"><form id="p24-admin-pol" class="form-grid">
          <label class="form-item">Max failed attempts<input type="number" name="max_failed_attempts" value="${esc(cfg.max_failed_attempts ?? 5)}"></label>
          <label class="form-item">Lockout (seconds)<input type="number" name="lockout_seconds" value="${esc(cfg.lockout_seconds ?? 900)}"></label>
          <label class="form-item">Session TTL (minutes)<input type="number" name="session_ttl_minutes" value="${esc(cfg.session_ttl_minutes ?? 480)}"></label>
          <label class="form-item">Idle timeout (minutes)<input type="number" name="idle_timeout_minutes" value="${esc(cfg.idle_timeout_minutes ?? 120)}"></label>
          <label class="form-item">Max active sessions<input type="number" name="max_active_sessions" value="${esc(cfg.max_active_sessions ?? 10)}"></label>
          <label class="form-item">Reauth window (min)<input type="number" name="reauth_window_minutes" value="${esc(cfg.reauth_window_minutes ?? 15)}"></label>
          <label class="form-item">Recovery TTL (min)<input type="number" name="recovery_ttl_minutes" value="${esc(cfg.recovery_ttl_minutes ?? 30)}"></label>
          <label class="form-item">Verify TTL (min)<input type="number" name="verify_ttl_minutes" value="${esc(cfg.verify_ttl_minutes ?? 60)}"></label>
          <label class="form-item">Resend cooldown (s)<input type="number" name="resend_cooldown_seconds" value="${esc(cfg.resend_cooldown_seconds ?? 60)}"></label>
          <label class="form-item wide"><input type="checkbox" name="require_platform_mfa" ${cfg.require_platform_mfa ? 'checked' : ''}> Require MFA for platform administrators</label>
          <div class="actions form-item wide"><button class="btn" type="submit">Save global policy</button></div>
        </form></div>`;
    }

    if (sub === 'support-access') {
      const data = await api('/api/platform/v1/security/support-access');
      return `${head('Platform Security', 'Purpose-limited support access', 'Time-boxed, auditable support access requests.')}${tabs}
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Workspace</th><th>Purpose</th><th>Status</th><th>Expires</th><th>Actions</th></tr></thead><tbody>
          ${(data.requests || []).map(r => `<tr>
            <td><code>${esc(r.workspace_id)}</code></td><td>${esc(r.purpose)}</td><td>${pill(r.status)}</td><td>${esc(dt(r.expires_at))}</td>
            <td>${r.status === 'REQUESTED' ? `<button class="btn secondary" data-sa-act="approve" data-id="${esc(r.id)}">Approve</button> <button class="btn danger" data-sa-act="reject" data-id="${esc(r.id)}">Reject</button>` : (r.status === 'APPROVED' ? `<button class="btn" data-sa-act="activate" data-id="${esc(r.id)}">Activate</button>` : (r.status === 'ACTIVE' ? `<button class="btn danger" data-sa-act="revoke" data-id="${esc(r.id)}">Revoke</button>` : '—'))}</td>
          </tr>`).join('') || '<tr><td colspan="5">No support access requests.</td></tr>'}
        </tbody></table></div></div>`;
    }

    if (sub === 'audit') {
      const data = await api('/api/platform/v1/security/audit');
      return `${head('Platform Security', 'Security audit events', 'Recent platform authentication, session, policy, and support-access audit events.')}${tabs}
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Time</th><th>Event</th><th>Target</th><th>Reason</th></tr></thead><tbody>
          ${(data.events || []).map(ev => `<tr><td>${esc(dt(ev.occurred_at))}</td><td><code>${esc(ev.event)}</code></td><td>${esc(ev.target_type || '—')}</td><td>${esc(ev.reason || '—')}</td></tr>`).join('') || '<tr><td colspan="4">No events yet.</td></tr>'}
        </tbody></table></div></div>`;
    }

    if (sub === 'privacy') {
      const data = await api('/api/platform/v1/security/privacy-summary');
      return `${head('Platform Security', 'Privacy summary', 'Aggregate data-subject request counts across workspaces.')}${tabs}
        <div class="stats"><div class="card stat"><span>Total requests</span><strong>${esc(data.total_requests)}</strong></div><div class="card stat"><span>Open requests</span><strong>${esc(data.open_requests)}</strong></div></div>`;
    }

    if (sub === 'storage' || sub === 'retention') {
      const [st, rt] = await Promise.all([
        api('/api/platform/v1/security/storage-summary'),
        api('/api/platform/v1/security/retention-summary'),
      ]);
      return `${head('Platform Security', 'Storage & retention summary', 'Aggregate encrypted storage and retention run metrics.')}${tabs}
        <div class="stats">
          <div class="card stat"><span>Active encrypted objects</span><strong>${esc(st.active_objects)}</strong></div>
          <div class="card stat"><span>Deleted objects</span><strong>${esc(st.deleted_objects)}</strong></div>
          <div class="card stat"><span>Total bytes</span><strong>${esc(st.total_bytes)}</strong></div>
          <div class="card stat"><span>Retention policies</span><strong>${esc(rt.configured_policies)}</strong></div>
          <div class="card stat"><span>Retention runs</span><strong>${esc(rt.total_runs)}</strong></div>
        </div>`;
    }

    const data = await api('/api/platform/v1/security/sessions');
    return `${head('Platform Security', 'Platform staff sessions', 'Separate from business workspace sessions.')}${tabs}
      <div class="card"><div class="table-wrap"><table><thead><tr><th>Device</th><th>Status</th><th>Last Active</th><th>Expires</th><th>Action</th></tr></thead><tbody>
        ${(data.sessions || []).map(s => `<tr>
          <td><strong>${esc(s.device_label)}</strong> ${s.is_current ? pill('Current', 'ok') : ''}</td>
          <td>${pill(s.status, s.status === 'active' ? 'ok' : 'warn')}</td>
          <td>${esc(dt(s.last_active_at))}</td><td>${esc(dt(s.expires_at))}</td>
          <td>${s.status === 'active' ? `<button class="btn secondary" data-ps-revoke="${esc(s.id)}">Revoke</button>` : '—'}</td>
        </tr>`).join('') || '<tr><td colspan="5">No platform sessions found.</td></tr>'}
      </tbody></table></div></div>`;
  }

  window.part4Security = { renderSettingsSecurity, renderPrivacy, renderAdminSecurity };
})();
