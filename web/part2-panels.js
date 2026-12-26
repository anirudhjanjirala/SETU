/* Part 2 — Phases 19 (Inbox & Omnichannel), 20 (Integrations), 21 (Advanced Telephony Ops) panels. */
(() => {
  'use strict';
  const e = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const dt = v => { if (!v) return '—'; const d = new Date(v); return Number.isNaN(d.valueOf()) ? e(v) : d.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }); };

  function makeTabs(items, active) {
    return `<div class="tabs">${items.map(([k, l, h]) => `<a href="${h}" style="padding:9px 10px;border-bottom:2px solid ${active === k ? 'var(--green)' : 'transparent'};color:${active === k ? 'var(--green)' : 'var(--muted)'};font-weight:${active === k ? '700' : '450'}">${e(l)}</a>`).join('')}</div>`;
  }

  async function renderInbox(ctx, convId) {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const convs = await api(`${widBase()}/comm/conversations`);
    const activeId = convId || convs.items?.[0]?.id || null;
    let conv = null, msgs = [];
    if (activeId) {
      [conv, msgs] = await Promise.all([
        api(`${widBase()}/comm/conversations/${activeId}`),
        api(`${widBase()}/comm/conversations/${activeId}/messages`).then(r => r.items || []),
      ]);
    }
    ctx.actions.inboxSimInbound = async () => {
      try {
        const out = await api(`${widBase()}/comm/simulate/inbound`, json('POST', {
          channel: 'whatsapp',
          external_thread_id: 'sim-wa-' + Date.now(),
          provider_message_id: 'pmid-' + Date.now(),
          subject: 'Healthcare enquiry (simulated)',
          body: 'Hello, I want to check Cardiology doctor availability tomorrow morning.',
        }));
        history.pushState({}, '', `/app/inbox/${out.conversation_id}`);
        setMessage('Simulated inbound WhatsApp message received.');
        render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    ctx.actions.inboxSend = async form => {
      try {
        const out = await api(`${widBase()}/comm/conversations/${form.dataset.id}/messages`, json('POST', {
          direction: form.direction.value,
          sender_type: 'human',
          body: form.body.value,
          idempotency_key: 'ui-' + crypto.randomUUID(),
        }));
        setMessage(`Message ${out.delivery_status}${out.is_simulated ? ' (simulated)' : ''}${out.reason ? ' · ' + out.reason : ''}`);
        render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    ctx.actions.inboxTakeover = async btn => {
      try {
        await api(`${widBase()}/comm/conversations/${btn.dataset.id}/ownership`, json('PATCH', {
          ownership_state: btn.dataset.state,
          escalation_reason: btn.dataset.state === 'HUMAN_ACTIVE' ? 'Operator takeover from inbox' : null,
        }));
        setMessage(`Ownership updated to ${btn.dataset.state}.`);
        render();
      } catch (err) { setMessage(err.message, true); render(); }
    };

    const leftList = (convs.items || []).map(c =>
      `<a href="/app/inbox/${e(c.id)}" style="display:block;padding:10px;border-bottom:1px solid var(--line);background:${String(c.id) === String(activeId) ? 'var(--green-soft)' : 'transparent'}">
        <div style="display:flex;justify-content:space-between;gap:6px"><strong>${e(c.contact_name || c.subject || c.channel)}</strong><span class="pill">${e(c.channel)}</span></div>
        <div class="muted" style="font-size:11px;margin-top:3px">${e(c.last_message_preview || 'No messages yet')}</div>
        <small class="muted">${e(c.ownership_state)}${c.unread_count ? ` · ${c.unread_count} unread` : ''}</small>
      </a>`
    ).join('') || '<div class="empty"><strong>No conversations</strong>Click "Simulate inbound" to test.</div>';

    const centerPane = conv ? `
      <div style="display:flex;justify-content:space-between;align-items:center;padding-bottom:10px;border-bottom:1px solid var(--line);margin-bottom:10px">
        <div><strong>${e(conv.subject || conv.channel)}</strong><br><small class="muted">${e(conv.channel)} · ${e(conv.ownership_state)} · gen ${e(conv.ai_generation)}</small></div>
        <div class="actions">
          <button type="button" class="btn secondary" data-action-btn="inboxTakeover" data-id="${e(conv.id)}" data-state="HUMAN_ACTIVE">Human takeover</button>
          <button type="button" class="btn secondary" data-action-btn="inboxTakeover" data-id="${e(conv.id)}" data-state="AI_ASSIGNED">Assign AI</button>
        </div>
      </div>
      <div style="display:grid;gap:8px;max-height:360px;overflow:auto;margin-bottom:12px">
        ${msgs.map(m => `<div style="padding:10px;border-radius:10px;border:1px solid var(--line);background:${m.direction === 'outbound' ? 'var(--green-soft)' : 'var(--canvas)'}">
          <div style="display:flex;justify-content:space-between;font-size:11px" class="muted"><strong>${e(m.sender_type)} · ${e(m.direction)}</strong><span>${e(m.delivery_status)}${m.is_simulated ? ' (mock)' : ''} · ${dt(m.created_at)}</span></div>
          <div style="margin-top:5px;font-size:13px;white-space:pre-wrap">${e(m.body)}</div>
        </div>`).join('') || '<div class="empty">No messages in this thread yet.</div>'}
      </div>
      <form class="form-grid" data-action="inboxSend" data-id="${e(conv.id)}">
        <label class="form-item">Type<select name="direction"><option value="outbound">Reply</option><option value="internal">Internal note</option></select></label>
        <label class="form-item wide">Message<textarea name="body" rows="2" required placeholder="Type reply or internal note…"></textarea></label>
        <div class="actions form-item wide"><button class="btn">Send message</button></div>
      </form>` : '<div class="empty"><strong>Select a conversation</strong>Or simulate an inbound WhatsApp enquiry.</div>';

    const rightPane = conv ? `
      <h3 style="margin:0 0 10px;font-size:14px">Customer context</h3>
      <dl class="kv"><dt>Contact</dt><dd>${e(conv.contact_name || 'Unlinked')}</dd></dl>
      <dl class="kv"><dt>Phone</dt><dd>${e(conv.contact_phone || '—')}</dd></dl>
      <dl class="kv"><dt>Email</dt><dd>${e(conv.contact_email || '—')}</dd></dl>
      <dl class="kv"><dt>Ownership</dt><dd>${e(conv.ownership_state)}</dd></dl>
      <dl class="kv"><dt>Priority</dt><dd>${e(conv.priority)}</dd></dl>
      <dl class="kv"><dt>Status</dt><dd>${e(conv.status)}</dd></dl>
    ` : '<div class="empty">No customer selected.</div>';

    return `${head('Omnichannel', 'Unified Inbox', 'Simulated local channels only until external provider credentials are authorised.', '<button type="button" class="btn secondary" data-action-btn="inboxSimInbound">Simulate inbound</button> <a class="btn secondary" href="/app/communications/channels">Channels</a>')}
      <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr));align-items:start">
        <section class="card" style="padding:0;overflow:hidden">${leftList}</section>
        <section class="card" style="grid-column:span 2 / auto">${centerPane}</section>
        <section class="card">${rightPane}</section>
      </div>`;
  }

  async function renderCommunications(ctx, tab = 'channels') {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const tabs = [['channels', 'Channels', '/app/communications/channels'], ['templates', 'Templates', '/app/communications/templates'], ['scheduled', 'Scheduled', '/app/communications/scheduled']];
    const bar = makeTabs(tabs, tab);
    ctx.actions.commAddChannel = async form => {
      try {
        await api(`${widBase()}/comm/channels`, json('POST', { channel: form.channel.value, display_name: form.display_name.value, address_ref: form.address_ref.value || '', provider: 'mock', connection_status: 'MOCK' }));
        setMessage('Mock channel account added.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    ctx.actions.commAddTemplate = async form => {
      try {
        await api(`${widBase()}/comm/templates`, json('POST', { name: form.name.value, channel: form.channel.value, category: form.category.value, language: form.language.value, body: form.body.value }));
        setMessage('Message template saved.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    if (tab === 'templates') {
      const t = await api(`${widBase()}/comm/templates`);
      return `${head('Omnichannel', 'Message Templates', 'Reusable cross-channel templates with dynamic {{variable}} validation.')}${bar}
        <form class="card form-grid" style="margin-bottom:16px" data-action="commAddTemplate">
          <label class="form-item">Name<input name="name" required></label>
          <label class="form-item">Channel<select name="channel"><option>whatsapp</option><option>sms</option><option>email</option></select></label>
          <label class="form-item">Category<select name="category"><option>transactional</option><option>promotional</option><option>utility</option></select></label>
          <label class="form-item">Language<select name="language"><option>en</option><option>te</option><option>hi</option><option>ta</option></select></label>
          <label class="form-item wide">Body<textarea name="body" rows="3" required placeholder="Hello {{customer.name}}, your appointment at {{business.name}} is confirmed."></textarea></label>
          <div class="actions form-item wide"><button class="btn">Create template</button></div>
        </form>
        <div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Channel</th><th>Category</th><th>Lang</th><th>Status</th></tr></thead><tbody>${(t.items || []).map(x => `<tr><td><strong>${e(x.name)}</strong><br><small class="muted">${e(x.body)}</small></td><td>${e(x.channel)}</td><td>${e(x.category)}</td><td>${e(x.language)}</td><td><span class="pill">${e(x.approval_status)}</span></td></tr>`).join('') || '<tr><td colspan="5" class="empty">No templates yet.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'scheduled') {
      const s = await api(`${widBase()}/comm/scheduled`);
      return `${head('Omnichannel', 'Scheduled Messages', 'Consent is rechecked immediately before dispatch.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Channel</th><th>Scheduled for</th><th>Status</th><th>Body</th><th>Reason</th></tr></thead><tbody>${(s.items || []).map(x => `<tr><td>${e(x.channel)}</td><td>${dt(x.scheduled_for)}</td><td><span class="pill ${x.status === 'suppressed' ? 'warn' : ''}">${e(x.status)}</span></td><td>${e(x.body)}</td><td>${e(x.reason || '—')}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No scheduled messages yet.</td></tr>'}</tbody></table></div>`;
    }
    const ch = await api(`${widBase()}/comm/channels`);
    return `${head('Omnichannel', 'Communication Channels', 'External messaging remains mock/unconfigured until provider credentials are authorised.')}${bar}
      <form class="card form-grid" style="margin-bottom:16px" data-action="commAddChannel">
        <label class="form-item">Channel<select name="channel"><option>whatsapp</option><option>sms</option><option>email</option><option>webchat</option></select></label>
        <label class="form-item">Display name<input name="display_name" required placeholder="WhatsApp Sandbox (Mock)"></label>
        <label class="form-item wide">Phone / Address reference<input name="address_ref" placeholder="+91... or sender ID"></label>
        <div class="actions form-item wide"><button class="btn">Add mock channel</button></div>
      </form>
      <div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Channel</th><th>Provider</th><th>Status</th><th>Address</th></tr></thead><tbody>${(ch.items || []).map(x => `<tr><td><strong>${e(x.display_name)}</strong></td><td>${e(x.channel)}</td><td>${e(x.provider)}</td><td><span class="pill warn">${e(x.connection_status)}</span></td><td>${e(x.address_ref || '—')}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No channels configured yet.</td></tr>'}</tbody></table></div>`;
  }

  async function renderIntegrations(ctx, tab = 'marketplace') {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const tabs = [
      ['marketplace', 'Marketplace', '/app/integrations/marketplace'],
      ['connections', 'Connections', '/app/integrations/connections'],
      ['mappings', 'Mappings', '/app/integrations/mappings'],
      ['webhooks', 'Webhooks', '/app/integrations/webhooks'],
      ['sync-history', 'Sync History', '/app/integrations/sync-history'],
    ];
    const bar = makeTabs(tabs, tab);
    ctx.actions.intConnect = async btn => {
      try {
        const out = await api(`${widBase()}/integrations/connections`, json('POST', { connector_key: btn.dataset.key, display_name: btn.dataset.name }));
        setMessage(`Connected "${btn.dataset.name}" (${out.connection_status}).`); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    ctx.actions.intAddWebhook = async form => {
      try {
        const out = await api(`${widBase()}/integrations/webhooks`, json('POST', { name: form.name.value, direction: form.direction.value, target_url: form.target_url.value || '' }));
        setMessage(`Webhook created. One-time secret: ${out.signing_secret_once}`); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    if (tab === 'connections') {
      const c = await api(`${widBase()}/integrations/connections`);
      return `${head('Integrations', 'Connections', 'Secrets are stored as digests and never exposed in APIs.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Connector</th><th>Category</th><th>Status</th><th>Last sync</th></tr></thead><tbody>${(c.items || []).map(x => `<tr><td><strong>${e(x.display_name)}</strong></td><td><code>${e(x.connector_key)}</code></td><td>${e(x.category)}</td><td><span class="pill warn">${e(x.connection_status)}</span></td><td>${dt(x.last_sync_at)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No connections yet. Add one from Marketplace.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'mappings') {
      const m = await api(`${widBase()}/integrations/mappings`);
      return `${head('Integrations', 'Field Mappings', 'Safe typed field transformations (zero executable code).')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Source</th><th>Destination</th><th>Rules</th></tr></thead><tbody>${(m.items || []).map(x => `<tr><td><strong>${e(x.name)}</strong></td><td>${e(x.source_object)}</td><td>${e(x.destination_object)}</td><td>${(x.rules || []).length}</td></tr>`).join('') || '<tr><td colspan="4" class="empty">No mappings saved yet.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'webhooks') {
      const w = await api(`${widBase()}/integrations/webhooks`);
      return `${head('Integrations', 'Webhooks', 'SSRF-protected outgoing/incoming webhooks with one-time signing secrets.')}${bar}
        <form class="card form-grid" style="margin-bottom:16px" data-action="intAddWebhook">
          <label class="form-item">Name<input name="name" required></label>
          <label class="form-item">Direction<select name="direction"><option>outgoing</option><option>incoming</option></select></label>
          <label class="form-item wide">Target URL (public HTTPS only; private IPs blocked)<input name="target_url" placeholder="https://example.com/webhook"></label>
          <div class="actions form-item wide"><button class="btn">Create webhook</button></div>
        </form>
        <div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Direction</th><th>Target</th><th>Status</th></tr></thead><tbody>${(w.items || []).map(x => `<tr><td><strong>${e(x.name)}</strong></td><td>${e(x.direction)}</td><td><code>${e(x.target_url || '—')}</code></td><td><span class="pill">${e(x.status)}</span></td></tr>`).join('') || '<tr><td colspan="4" class="empty">No webhooks configured.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'sync-history') {
      const s = await api(`${widBase()}/integrations/sync-jobs`);
      return `${head('Integrations', 'Sync History', 'Durable sync jobs and failure summaries.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Mode</th><th>Direction</th><th>Status</th><th>Processed / Failed</th><th>Started</th></tr></thead><tbody>${(s.items || []).map(x => `<tr><td>${e(x.sync_mode)}</td><td>${e(x.direction)}</td><td><span class="pill">${e(x.status)}</span></td><td>${x.records_processed} / ${x.records_failed}</td><td>${dt(x.started_at)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No sync jobs yet.</td></tr>'}</tbody></table></div>`;
    }
    const cat = await api('/api/v1/integrations/catalog');
    return `${head('Integrations', 'Integration Marketplace', 'Honest connector statuses: MOCK simulators available locally; external OAuth integrations remain UNCONFIGURED.', `<a class="btn secondary" href="${widBase()}/integrations/sheets/export-safe">Safe CSV Export</a>`)}${bar}
      <div class="grid stats" style="grid-template-columns:repeat(auto-fill,minmax(260px,1fr))">${(cat.items || []).map(x => `<div class="card" style="display:flex;flex-direction:column;gap:8px"><div style="display:flex;justify-content:space-between;gap:6px"><strong>${e(x.name)}</strong><span class="pill warn">${e(x.status)}</span></div><p class="sub">${e(x.description)}</p><small class="muted">${e(x.category)} · ${x.sandbox_available ? 'Local simulator ready' : 'Scaffold only'}</small><button type="button" class="btn secondary" style="margin-top:auto" data-action-btn="intConnect" data-key="${e(x.key)}" data-name="${e(x.name)}">Add connection</button></div>`).join('')}</div>`;
  }

  async function renderTelephony(ctx, tab = 'providers') {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const tabs = [['providers', 'Providers', '/app/telephony/providers'], ['routing', 'Routing', '/app/telephony/routing'], ['live', 'Live Ops', '/app/telephony/live']];
    const bar = makeTabs(tabs, tab);
    ctx.actions.telAddRule = async form => {
      try {
        await api(`${widBase()}/telephony-ops/routing`, json('POST', { name: form.name.value, language: form.language.value, schedule_kind: form.schedule_kind.value, target_kind: form.target_kind.value, priority: Number(form.priority.value || 100) }));
        setMessage('Routing rule added.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    if (tab === 'routing') {
      const r = await api(`${widBase()}/telephony-ops/routing`);
      return `${head('Telephony', 'Call Routing Rules', 'Branch, language, business-hours and overflow routing.')}${bar}
        <form class="card form-grid" style="margin-bottom:16px" data-action="telAddRule">
          <label class="form-item">Rule name<input name="name" required></label>
          <label class="form-item">Language<select name="language"><option value="any">Any</option><option value="te">Telugu</option><option value="hi">Hindi</option><option value="ta">Tamil</option><option value="en">English</option></select></label>
          <label class="form-item">Schedule<select name="schedule_kind"><option>business_hours</option><option>after_hours</option><option>holiday</option><option>always</option></select></label>
          <label class="form-item">Target<select name="target_kind"><option>ai_employee</option><option>human_team</option><option>queue</option><option>voicemail</option></select></label>
          <label class="form-item">Priority<input name="priority" type="number" value="100" min="1"></label>
          <div class="actions form-item wide"><button class="btn">Add routing rule</button></div>
        </form>
        <div class="table-wrap"><table class="table"><thead><tr><th>Priority</th><th>Name</th><th>Lang</th><th>Schedule</th><th>Target</th></tr></thead><tbody>${(r.items || []).map(x => `<tr><td>${x.priority}</td><td><strong>${e(x.name)}</strong></td><td>${e(x.language)}</td><td>${e(x.schedule_kind)}</td><td>${e(x.target_kind)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No routing rules yet.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'live') {
      const l = await api(`${widBase()}/telephony-ops/live`);
      return `${head('Telephony', 'Live Call Operations', 'Persisted active calls, 12-state transfers & capacity leases (MOCK mode only).')}${bar}
        <div class="grid stats">
          <div class="card"><div class="stat-label">Active calls</div><div class="stat-value">${(l.active_calls || []).length}</div></div>
          <div class="card"><div class="stat-label">Active transfers</div><div class="stat-value">${(l.active_transfers || []).length}</div></div>
          <div class="card"><div class="stat-label">Active capacity leases</div><div class="stat-value">${(l.capacity_usage || []).reduce((a, x) => a + Number(x.used || 0), 0)}</div></div>
          <div class="card"><div class="stat-label">Provider mode</div><div class="stat-value">${e(l.provider_mode)}</div></div>
        </div>
        <div class="table-wrap"><table class="table"><thead><tr><th>Transfer ID</th><th>Mode</th><th>State</th><th>Team</th><th>Bridge verified</th></tr></thead><tbody>${(l.active_transfers || []).map(t => `<tr><td><code>${e(t.id.slice(0, 8))}</code></td><td>${e(t.mode)}</td><td><span class="pill">${e(t.state)}</span></td><td>${e(t.target_team)}</td><td>${t.bridge_verified ? 'Yes' : 'No (simulated)'}</td></tr>`).join('') || '<tr><td colspan="5" class="empty">No active transfers.</td></tr>'}</tbody></table></div>`;
    }
    const p = await api(`${widBase()}/telephony-ops/providers`);
    return `${head('Telephony', 'Telephony Providers', 'Provider capabilities matrix. No real PSTN/SIP carrier is activated.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Provider</th><th>Status</th><th>Inbound</th><th>Outbound</th><th>Streaming</th><th>SIP</th><th>Transfer</th></tr></thead><tbody>${(p.items || []).map(x => `<tr><td><strong>${e(x.name)}</strong></td><td><span class="pill warn">${e(x.status)}</span></td><td>${x.inbound ? 'Yes' : 'No'}</td><td>${x.outbound ? 'Yes' : 'No'}</td><td>${x.streaming ? 'Yes' : 'No'}</td><td>${x.sip ? 'Yes' : 'No'}</td><td>${x.transfer ? 'Yes' : 'No'}</td></tr>`).join('')}</tbody></table></div>`;
  }

  window.part2Panels = { renderInbox, renderCommunications, renderIntegrations, renderTelephony };
})();
