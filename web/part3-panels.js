/* Part 3 — Phases 22 (Business Intelligence & Reports) and 23 (AI Conversation Intelligence) UI panels. */
(() => {
  'use strict';
  const e = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const dt = v => { if (!v) return '—'; const d = new Date(v); return Number.isNaN(d.valueOf()) ? e(v) : d.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' }); };

  function makeTabs(items, active) {
    return `<div class="tabs">${items.map(([k, l, h]) => `<a href="${h}" style="padding:9px 10px;border-bottom:2px solid ${active === k ? 'var(--green)' : 'transparent'};color:${active === k ? 'var(--green)' : 'var(--muted)'};font-weight:${active === k ? '700' : '450'}">${e(l)}</a>`).join('')}</div>`;
  }

  function svgBarChart(entries, emptyLabel = 'No data in selected range') {
    if (!entries || !entries.length) return `<div class="empty">${e(emptyLabel)}</div>`;
    const max = Math.max(...entries.map(x => Number(x.value || 0)), 1);
    const barW = Math.max(24, Math.min(72, Math.floor(420 / entries.length)));
    const w = Math.max(320, entries.length * (barW + 18) + 40);
    const bars = entries.map((x, i) => {
      const h = Math.round((Number(x.value || 0) / max) * 120);
      const bx = 24 + i * (barW + 18);
      return `<g><rect x="${bx}" y="${140 - h}" width="${barW}" height="${h}" rx="4" fill="var(--green)"/><text x="${bx + barW / 2}" y="${134 - h}" text-anchor="middle" font-size="10" fill="var(--ink)">${e(x.value)}</text><text x="${bx + barW / 2}" y="158" text-anchor="middle" font-size="10" fill="var(--muted)">${e(String(x.label).slice(0, 10))}</text></g>`;
    }).join('');
    return `<svg viewBox="0 0 ${w} 170" role="img" aria-label="Bar chart" style="width:100%;max-height:190px;background:var(--canvas);border:1px solid var(--line);border-radius:10px">${bars}</svg>`;
  }

  async function renderAnalytics(ctx, tab = 'overview') {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const tabs = [
      ['overview', 'Overview', '/app/analytics/overview'],
      ['sales', 'Sales & Funnel', '/app/analytics/sales'],
      ['calls', 'Calls & Voice', '/app/analytics/calls'],
      ['communications', 'Comms', '/app/analytics/communications'],
      ['metrics', 'Metric Registry', '/app/analytics/metrics'],
    ];
    const bar = makeTabs(tabs, tab);
    if (tab === 'metrics') {
      const m = await api(`${widBase()}/analytics/metrics`);
      return `${head('Analytics', 'Metric Definition Registry', 'Authoritative formulas, units, freshness and permissions.')}${bar}
        <div class="table-wrap"><table class="table"><thead><tr><th>ID</th><th>Name</th><th>Source</th><th>Unit</th><th>Freshness</th><th>Permission</th></tr></thead><tbody>${(m.items || []).map(x => `<tr><td><code>${e(x.id)}</code></td><td><strong>${e(x.name)}</strong></td><td>${e(x.source)}</td><td>${e(x.unit)}</td><td>${e(x.freshness)}</td><td><code>${e(x.permission)}</code></td></tr>`).join('')}</tbody></table></div>`;
    }
    const preset = new URLSearchParams(location.search).get('preset') || '30d';
    const d = await api(`${widBase()}/analytics/overview?preset=${encodeURIComponent(preset)}`);
    const rangeBar = `<div class="toolbar" style="margin-bottom:14px">${['today', '7d', '30d', '90d'].map(p => `<a class="btn ${preset === p ? '' : 'secondary'}" href="/app/analytics/${e(tab)}?preset=${p}">${p}</a>`).join('')}<a class="btn secondary" href="/app/reports">Custom Reports →</a><span class="pill" style="margin-left:auto">Data: ${e(d.data_status)}</span></div>`;

    if (tab === 'sales') {
      const f = (d.sales.funnel || []).map(x => ({ label: x.stage, value: x.count }));
      return `${head('Analytics', 'Sales & CRM Funnel', 'Zero denominators return N/A instead of fabricated percentages.')}${bar}${rangeBar}
        <div class="grid stats">
          <div class="card"><div class="stat-label">Leads</div><div class="stat-value">${d.sales.leads_total}</div></div>
          <div class="card"><div class="stat-label">Conversion rate</div><div class="stat-value">${d.sales.lead_conversion_rate_pct !== null ? d.sales.lead_conversion_rate_pct + '%' : 'N/A'}</div></div>
          <div class="card"><div class="stat-label">Open Deals</div><div class="stat-value">${d.sales.deals_total}</div></div>
          <div class="card"><div class="stat-label">Task Completion</div><div class="stat-value">${d.sales.task_completion_rate_pct !== null ? d.sales.task_completion_rate_pct + '%' : 'N/A'}</div></div>
        </div>
        <section class="card"><h2 class="section-title">Pipeline Funnel</h2>${svgBarChart(f, 'No pipeline stages yet.')}</section>`;
    }
    if (tab === 'calls') {
      const cData = Object.entries(d.calls.by_status || {}).map(([label, value]) => ({ label, value }));
      return `${head('Analytics', 'Voice & Call Analytics', 'Mock and real attempts strictly separated. Simulated latency never mixed with live.')}${bar}${rangeBar}
        <div class="grid stats">
          <div class="card"><div class="stat-label">Mock attempts</div><div class="stat-value">${d.calls.mock_attempts}</div></div>
          <div class="card"><div class="stat-label">Real attempts</div><div class="stat-value">${d.calls.real_attempts}</div></div>
          <div class="card"><div class="stat-label">Live TTFA P50</div><div class="stat-value">${d.calls.latency_live_ms.p50 ?? '—'}</div></div>
          <div class="card"><div class="stat-label">Simulated TTFA P50</div><div class="stat-value">${d.calls.latency_simulated_ms.p50 ?? '—'}</div></div>
        </div>
        <section class="card"><h2 class="section-title">Calls by status</h2>${svgBarChart(cData, 'No call attempts in range.')}</section>`;
    }
    if (tab === 'communications') {
      const chData = Object.entries(d.communications.by_channel || {}).map(([label, value]) => ({ label, value }));
      return `${head('Analytics', 'Communication Analytics', 'Simulated messages explicitly tracked separately from real provider delivery.')}${bar}${rangeBar}
        <div class="grid stats">
          <div class="card"><div class="stat-label">Messages total</div><div class="stat-value">${d.communications.messages_total}</div></div>
          <div class="card"><div class="stat-label">Simulated</div><div class="stat-value">${d.communications.messages_simulated}</div></div>
          <div class="card"><div class="stat-label">Real</div><div class="stat-value">${d.communications.messages_real}</div></div>
          <div class="card"><div class="stat-label">Appointments</div><div class="stat-value">${d.appointments.total}</div></div>
        </div>
        <section class="card"><h2 class="section-title">Messages by channel</h2>${svgBarChart(chData, 'No messages in range.')}</section>`;
    }
    return `${head('Analytics', 'Business Intelligence', '100% database-derived metrics. Zero fabricated revenue or performance claims.')}${bar}${rangeBar}
      <div class="grid stats">
        <div class="card"><div class="stat-label">Contacts</div><div class="stat-value">${d.sales.contacts_total}</div></div>
        <div class="card"><div class="stat-label">Leads</div><div class="stat-value">${d.sales.leads_total}</div></div>
        <div class="card"><div class="stat-label">Calls (mock / real)</div><div class="stat-value">${d.calls.mock_attempts} / ${d.calls.real_attempts}</div></div>
        <div class="card"><div class="stat-label">Appointments</div><div class="stat-value">${d.appointments.total}</div></div>
      </div>
      <div class="grid stats">
        <div class="card"><div class="stat-label">Messages (sim / real)</div><div class="stat-value">${d.communications.messages_simulated} / ${d.communications.messages_real}</div></div>
        <div class="card"><div class="stat-label">Workflow runs</div><div class="stat-value">${d.workflows.total}</div></div>
        <div class="card"><div class="stat-label">AI employees (pub / total)</div><div class="stat-value">${d.employees.published} / ${d.employees.total}</div></div>
        <div class="card"><div class="stat-label">Available credits</div><div class="stat-value">${d.finance.wallet ? e(d.finance.wallet.available_balance) : '—'}</div></div>
      </div>`;
  }

  async function renderReports(ctx) {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const list = await api(`${widBase()}/analytics/reports`);
    ctx.actions.biCreateReport = async form => {
      try {
        await api(`${widBase()}/analytics/reports`, json('POST', { name: form.name.value, data_source: form.data_source.value, chart_type: form.chart_type.value }));
        setMessage('Saved report created.'); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    return `${head('Analytics', 'Custom Report Builder', 'Typed validated queries (zero raw SQL). Export real CSV, XLSX, or PDF.')}
      <form class="card form-grid" style="margin-bottom:16px" data-action="biCreateReport">
        <label class="form-item">Report name<input name="name" required placeholder="Weekly Leads Report"></label>
        <label class="form-item">Data source<select name="data_source"><option>leads</option><option>contacts</option><option>deals</option><option>calls</option><option>appointments</option><option>campaigns</option><option>messages</option><option>workflows</option><option>usage</option></select></label>
        <label class="form-item">Chart type<select name="chart_type"><option>table</option><option>bar</option><option>line</option><option>funnel</option></select></label>
        <div class="actions form-item wide"><button class="btn">Save report</button></div>
      </form>
      <div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Source</th><th>Chart</th><th>Exports</th></tr></thead><tbody>${(list.items || []).map(r => `<tr><td><strong>${e(r.name)}</strong></td><td><code>${e(r.data_source)}</code></td><td>${e(r.chart_type)}</td><td class="actions"><a class="btn secondary" href="${widBase()}/analytics/reports/${e(r.id)}/export?fmt=csv">CSV</a><a class="btn secondary" href="${widBase()}/analytics/reports/${e(r.id)}/export?fmt=xlsx">XLSX</a><a class="btn secondary" href="${widBase()}/analytics/reports/${e(r.id)}/export?fmt=pdf">PDF</a></td></tr>`).join('') || '<tr><td colspan="4" class="empty">No saved reports yet.</td></tr>'}</tbody></table></div>`;
  }

  async function renderIntelligence(ctx, tab = 'reviews') {
    const { api, widBase, head, json, setMessage, render } = ctx;
    const tabs = [
      ['reviews', 'Quality Reviews', '/app/intelligence/reviews'],
      ['lead-scoring', 'Lead Scoring', '/app/intelligence/lead-scoring'],
      ['knowledge-gaps', 'Knowledge Gaps', '/app/intelligence/knowledge-gaps'],
      ['recommendations', 'Improvements', '/app/intelligence/improvements'],
      ['experiments', 'A/B Experiments', '/app/intelligence/experiments'],
    ];
    const bar = makeTabs(tabs, tab);
    ctx.actions.intelAnalyze = async form => {
      try {
        const turns = form.turns.value.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
          const idx = l.indexOf(':');
          return idx > 0 ? { role: l.slice(0, idx).trim().toLowerCase(), text: l.slice(idx + 1).trim() } : { role: 'user', text: l };
        });
        const out = await api(`${widBase()}/intelligence/analyze`, json('POST', { source_kind: 'synthetic', source_ref: 'ui-' + Date.now(), turns }));
        setMessage(`Analysis complete (${out.analysis_method}) · Score: ${out.quality_score ?? 'N/A'} · Mistakes: ${out.mistakes.length}`);
        render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    ctx.actions.intelScoreLead = async form => {
      try {
        const signals = {};
        form.querySelectorAll('input[type="checkbox"]:checked').forEach(cb => { signals[cb.name] = true; });
        const out = await api(`${widBase()}/intelligence/lead-score`, json('POST', { signals }));
        const box = document.querySelector('#lead-score-out');
        if (box) box.innerHTML = `<div class="success"><strong>Score: ${out.score}/100 (${e(out.tier)})</strong> · ${e(out.method)} · Advisory only<br><small>${out.reasons.map(r => `${e(r.signal)} (+${r.points})`).join(', ') || 'No signals selected.'}</small></div>`;
      } catch (err) { setMessage(err.message, true); render(); }
    };
    if (tab === 'lead-scoring') {
      return `${head('Intelligence', 'Explainable Lead Scoring', 'Advisory-only configurable business signals. Zero sensitive or demographic traits.')}${bar}
        <form class="card form-grid" data-action="intelScoreLead">
          ${['purchase_interest', 'appointment_request', 'pricing_enquiry', 'followup_request', 'product_enquiry', 'has_explicit_timeline', 'recency_within_7d'].map(s => `<label style="display:flex;gap:8px;align-items:center"><input type="checkbox" name="${s}"> ${e(s.replace(/_/g, ' '))}</label>`).join('')}
          <div class="actions form-item wide"><button class="btn">Calculate score</button></div>
        </form><div id="lead-score-out" style="margin-top:12px"></div>`;
    }
    if (tab === 'knowledge-gaps') {
      const g = await api(`${widBase()}/intelligence/knowledge-gaps`);
      return `${head('Intelligence', 'Knowledge Gaps', 'Recurring unanswered questions requiring authorised business verification.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Topic</th><th>Sample question</th><th>Frequency</th><th>Status</th></tr></thead><tbody>${(g.items || []).map(x => `<tr><td><strong>${e(x.topic)}</strong></td><td>${e(x.sample_question)}</td><td>${x.frequency}</td><td><span class="pill warn">${e(x.status)}</span></td></tr>`).join('') || '<tr><td colspan="4" class="empty">No knowledge gaps logged yet.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'improvements') {
      const r = await api(`${widBase()}/intelligence/recommendations`);
      return `${head('Intelligence', 'Improvement Recommendations', 'Accepted items move to draft only — never auto-published.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Title</th><th>Category</th><th>Priority</th><th>Status</th></tr></thead><tbody>${(r.items || []).map(x => `<tr><td><strong>${e(x.title)}</strong><br><small class="muted">${e(x.proposed_change)}</small></td><td>${e(x.category)}</td><td>${e(x.priority)}</td><td><span class="pill">${e(x.status)}</span></td></tr>`).join('') || '<tr><td colspan="4" class="empty">No recommendations yet.</td></tr>'}</tbody></table></div>`;
    }
    if (tab === 'experiments') {
      const x = await api(`${widBase()}/intelligence/experiments`);
      return `${head('Intelligence', 'Employee A/B Experiments', 'Stable SHA-256 bucketing with insufficient-sample warnings. Winners never auto-publish.')}${bar}<div class="table-wrap"><table class="table"><thead><tr><th>Name</th><th>Split</th><th>Samples</th><th>Sufficient?</th><th>Status</th></tr></thead><tbody>${(x.items || []).map(a => `<tr><td><strong>${e(a.name)}</strong></td><td>${a.traffic_pct}%</td><td>${a.sample_count} / ${a.min_sample_size}</td><td>${a.sufficient_sample ? 'Yes' : 'Insufficient data'}</td><td><span class="pill">${e(a.status)}</span></td></tr>`).join('') || '<tr><td colspan="5" class="empty">No experiments yet.</td></tr>'}</tbody></table></div>`;
    }
    const list = await api(`${widBase()}/intelligence/analyses`);
    return `${head('Intelligence', 'Conversation Quality Reviews', 'Honest RULE_BASED analysis (zero paid AI calls; never masquerades as LLM understanding).')}${bar}
      <form class="card form-grid" style="margin-bottom:16px" data-action="intelAnalyze">
        <label class="form-item wide">Sample transcript (one turn per line, prefix with user: or assistant:)<textarea name="turns" rows="4" required placeholder="user: I want to book Cardiology at 10:10\nassistant: Your appointment confirmed at 10:10 AM\nuser: Call cut cheyi\nassistant: Anything else?"></textarea></label>
        <div class="actions form-item wide"><button class="btn">Run RULE_BASED analysis</button></div>
      </form>
      <div class="table-wrap"><table class="table"><thead><tr><th>Ref</th><th>Method</th><th>Sentiment</th><th>Score</th><th>Mistakes</th><th>Review</th></tr></thead><tbody>${(list.items || []).map(a => `<tr><td><code>${e(a.source_ref)}</code></td><td><span class="pill">${e(a.analysis_method)}</span></td><td>${e(a.sentiment)}</td><td>${a.quality_score ?? 'N/A'}</td><td>${(a.mistakes || []).length ? (a.mistakes || []).map(m => e(m.code)).join(', ') : 'None'}</td><td>${e(a.human_review_status)}</td></tr>`).join('') || '<tr><td colspan="6" class="empty">No analyses yet.</td></tr>'}</tbody></table></div>`;
  }

  window.part3Panels = { renderAnalytics, renderReports, renderIntelligence };
})();
