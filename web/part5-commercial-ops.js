/* Phase 25 & 26 — Infrastructure Operations Admin UI + Commercial Invoices, Payment Methods, White-Label Branding & Workspace Lifecycle UI. */
(function () {
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const dt = v => (v ? new Date(v).toLocaleString() : '—');
  const pill = (text, cls = '') => `<span class="pill ${esc(cls)}">${esc(text)}</span>`;
  const tabBar = items => `<div class="actions" style="margin-bottom:14px;flex-wrap:wrap">${items.map(([label, href, active]) => `<a class="btn ${active ? '' : 'secondary'}" data-route href="${esc(href)}">${esc(label)}</a>`).join('')}</div>`;

  async function renderCommercialBilling(ctx, sub) {
    const { api, widBase, head, json, setMessage, render, actions } = ctx;
    const tabs = tabBar([
      ['Overview', '/app/billing', false],
      ['Plans', '/app/billing/plans', sub === 'plans'],
      ['Invoices', '/app/billing/invoices', sub === 'invoices'],
      ['Payment Methods', '/app/billing/payment-methods', sub === 'payment-methods'],
      ['Branding', '/app/settings/branding', false],
    ]);
    if (sub === 'invoices') {
      const data = await api(`${widBase()}/commercial/invoices`);
      actions.p26CreateInv = async form => {
        try {
          await api(`${widBase()}/commercial/invoices`, json('POST', {
            description: form.description.value,
            subtotal_minor: Number(form.subtotal_minor.value),
            tax_minor: Number(form.tax_minor.value || 0),
            discount_minor: Number(form.discount_minor.value || 0),
            currency: form.currency.value || 'INR',
            business_tax_id: form.business_tax_id.value || '',
          }));
          setMessage('Test PDF invoice generated.'); render();
        } catch (err) { setMessage(err.message, true); render(); }
      };
      return `${head('Billing', 'Invoices (test documents)', 'Generate and download synthetic PDF invoices. No real charges or statutory filings.')}${tabs}
        <div class="card" style="margin-bottom:14px"><h3>Generate test invoice</h3>
          <form data-action="p26CreateInv" class="form-grid" style="margin-top:8px">
            <label class="form-item wide">Description<input name="description" required value="Starter Plan — Monthly (Synthetic)"></label>
            <label class="form-item">Subtotal (minor units)<input type="number" name="subtotal_minor" min="0" value="99900"></label>
            <label class="form-item">Tax (minor units)<input type="number" name="tax_minor" min="0" value="0"></label>
            <label class="form-item">Discount (minor units)<input type="number" name="discount_minor" min="0" value="0"></label>
            <label class="form-item">Currency<input name="currency" maxlength="3" value="INR"></label>
            <label class="form-item wide">Business Tax ID (optional)<input name="business_tax_id" placeholder="e.g. GSTIN (not validated)"></label>
            <div class="actions form-item wide"><button class="btn">Generate invoice</button></div>
          </form>
        </div>
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Number</th><th>Total</th><th>Status</th><th>Issued</th><th>PDF</th></tr></thead><tbody>
          ${(data.invoices || []).map(i => `<tr>
            <td><strong>${esc(i.invoice_number)}</strong> ${i.is_test_document ? pill('TEST', 'warn') : ''}</td>
            <td>${esc(i.currency)} ${(i.total_minor / 100).toFixed(2)}</td>
            <td>${pill(i.status, 'ok')}</td>
            <td>${esc(dt(i.issued_at))}</td>
            <td><a class="btn secondary" href="${esc(widBase())}/commercial/invoices/${encodeURIComponent(i.id)}/pdf" target="_blank" rel="noopener">Download PDF</a></td>
          </tr>`).join('') || '<tr><td colspan="5">No invoices yet.</td></tr>'}
        </tbody></table></div></div>`;
    }
    if (sub === 'payment-methods') {
      const data = await api(`${widBase()}/commercial/payment-methods`);
      return `${head('Billing', 'Payment methods', 'Live payment gateways remain disabled until credentials are authorised.')}${tabs}
        <div class="card">${(data.methods || []).map(m => `<div style="border-top:1px solid var(--line);padding:10px 0;display:flex;justify-content:space-between;align-items:center">
          <strong>${esc(m.label)}</strong>${m.available ? pill('Simulator Available', 'ok') : pill('PROVIDER_BLOCKED', 'warn')}
        </div>`).join('')}</div>`;
    }
    return '';
  }

  async function renderBranding(ctx) {
    const { api, widBase, head, json, setMessage, render, actions } = ctx;
    const b = await api(`${widBase()}/commercial/branding`);
    actions.p26SaveBrand = async form => {
      try {
        const res = await api(`${widBase()}/commercial/branding`, json('PUT', {
          display_name: form.display_name.value,
          logo_url: form.logo_url.value,
          favicon_url: form.favicon_url.value,
          primary_color: form.primary_color.value,
          secondary_color: form.secondary_color.value,
          theme_default: form.theme_default.value,
          invoice_brand_name: form.invoice_brand_name.value,
          report_brand_name: form.report_brand_name.value,
          comm_brand_name: form.comm_brand_name.value,
          support_email: form.support_email.value,
          support_phone: form.support_phone.value,
          custom_domain: form.custom_domain.value,
        }));
        setMessage(`Branding saved (custom domain: ${res.custom_domain_status}).`); render();
      } catch (err) { setMessage(err.message, true); render(); }
    };
    return `${head('White-Label', 'Business branding', 'Independent branding per workspace. No cross-tenant leakage.')}
      <div class="card"><form data-action="p26SaveBrand" class="form-grid">
        <label class="form-item">Display name<input name="display_name" value="${esc(b.display_name)}"></label>
        <label class="form-item">Default theme<select name="theme_default">${['system', 'light', 'dark'].map(t => `<option value="${t}" ${b.theme_default === t ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
        <label class="form-item">Primary color<input type="color" name="primary_color" value="${esc(b.primary_color || '#116b59')}"></label>
        <label class="form-item">Secondary color<input type="color" name="secondary_color" value="${esc(b.secondary_color || '#d9f1e6')}"></label>
        <label class="form-item">Logo URL<input name="logo_url" value="${esc(b.logo_url)}"></label>
        <label class="form-item">Favicon URL<input name="favicon_url" value="${esc(b.favicon_url)}"></label>
        <label class="form-item">Invoice brand<input name="invoice_brand_name" value="${esc(b.invoice_brand_name)}"></label>
        <label class="form-item">Report brand<input name="report_brand_name" value="${esc(b.report_brand_name)}"></label>
        <label class="form-item">Communication brand<input name="comm_brand_name" value="${esc(b.comm_brand_name)}"></label>
        <label class="form-item">Support email<input name="support_email" value="${esc(b.support_email)}"></label>
        <label class="form-item">Support phone<input name="support_phone" value="${esc(b.support_phone)}"></label>
        <label class="form-item">Custom domain (future)<input name="custom_domain" value="${esc(b.custom_domain)}" placeholder="Status: ${esc(b.custom_domain_status || 'unconfigured')}"></label>
        <div class="actions form-item wide"><button class="btn">Save branding</button></div>
      </form></div>`;
  }

  async function renderAdminOperations(ctx, sub) {
    const { api, head } = ctx;
    const tabs = tabBar([
      ['Overview', '/admin/operations', !sub || sub === 'overview'],
      ['Workers', '/admin/operations/workers', sub === 'workers'],
      ['Queues', '/admin/operations/queues', sub === 'queues'],
      ['Database', '/admin/operations/database', sub === 'database'],
      ['Capacity', '/admin/operations/capacity', sub === 'capacity'],
      ['Alerts', '/admin/operations/alerts', sub === 'alerts'],
      ['Storage', '/admin/operations/storage', sub === 'storage'],
      ['Events', '/admin/operations/events', sub === 'events'],
    ]);
    if (sub === 'workers') {
      const d = await api('/api/platform/v1/operations/workers');
      return `${head('Operations', 'Background workers', 'Real heartbeat rows from worker_heartbeats.')}${tabs}
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Worker</th><th>Type</th><th>Status</th><th>Active</th><th>Failed</th><th>Queue</th><th>Last Heartbeat</th></tr></thead><tbody>
          ${(d.workers || []).map(w => `<tr><td>${esc(w.worker_id)}</td><td>${esc(w.worker_type)}</td><td>${pill(w.health_status, w.health_status === 'ONLINE' || w.health_status === 'IDLE' ? 'ok' : 'warn')}</td><td>${esc(w.active_jobs)}</td><td>${esc(w.failed_jobs)}</td><td>${esc(w.queue_depth)}</td><td>${esc(dt(w.last_heartbeat))}</td></tr>`).join('') || '<tr><td colspan="7">No workers reporting yet.</td></tr>'}
        </tbody></table></div></div>`;
    }
    if (sub === 'queues') {
      const d = await api('/api/platform/v1/operations/queues');
      return `${head('Operations', 'Job queues', 'Live durable platform_jobs counts.')}${tabs}
        <div class="card"><div class="table-wrap"><table><thead><tr><th>Job Type</th><th>Status</th><th>Count</th></tr></thead><tbody>
          ${(d.summary || []).map(r => `<tr><td>${esc(r.job_type)}</td><td>${pill(r.status)}</td><td>${esc(r.cnt)}</td></tr>`).join('') || '<tr><td colspan="3">Queue empty.</td></tr>'}
        </tbody></table></div></div>`;
    }
    if (sub === 'database') {
      const d = await api('/api/platform/v1/operations/database');
      return `${head('Operations', 'Database health', 'Live PostgreSQL diagnostics.')}${tabs}
        <div class="stats"><div class="card stat"><span>Status</span><strong>${esc(d.status)}</strong></div><div class="card stat"><span>Alembic head</span><strong>${esc(d.alembic_revision)}</strong></div><div class="card stat"><span>Connections</span><strong>${esc(d.active_connections)}</strong></div><div class="card stat"><span>DB size</span><strong>${(d.database_size_bytes / (1024 * 1024)).toFixed(2)} MB</strong></div></div>`;
    }
    if (sub === 'storage') {
      const d = await api('/api/platform/v1/operations/storage');
      return `${head('Operations', 'Storage status', 'Encrypted local & external storage boundary.')}${tabs}
        <div class="stats"><div class="card stat"><span>Encryption key</span><strong>${d.encrypted_local_configured ? 'Configured' : 'Missing'}</strong></div><div class="card stat"><span>Legacy bytes</span><strong>${esc(d.legacy_bytes ?? 'Unavailable')}</strong></div><div class="card stat"><span>S3</span><strong>${esc(d.s3_status)}</strong></div></div>`;
    }
    if (sub === 'alerts') {
      const d = await api('/api/platform/v1/operations/alerts');
      return `${head('Operations', 'Operational alerts', 'Open and historical alerts.')}${tabs}
        <div class="card">${(d.alerts || []).map(a => `<div style="border-top:1px solid var(--line);padding:8px 0">${pill(a.severity, a.severity === 'critical' ? 'warn' : '')} <strong>${esc(a.title)}</strong> <small class="muted">${esc(dt(a.created_at))}</small></div>`).join('') || '<div class="empty">No alerts.</div>'}</div>`;
    }
    const d = await api('/api/platform/v1/operations/overview');
    return `${head('Operations', 'Infrastructure overview', 'Measured platform health. Unconfigured dependencies are shown honestly.')}${tabs}
      <div class="stats">
        <div class="card stat"><span>API</span><strong>${esc(d.api_status)}</strong></div>
        <div class="card stat"><span>PostgreSQL</span><strong>${esc(d.database_status)}</strong></div>
        <div class="card stat"><span>Redis</span><strong>${esc(d.redis?.status || 'UNCONFIGURED')}</strong></div>
        <div class="card stat"><span>Jobs queued / dead</span><strong>${esc(d.jobs.queued)} / ${esc(d.jobs.dead_letter)}</strong></div>
        <div class="card stat"><span>Open alerts</span><strong>${esc(d.alerts_open)}</strong></div>
        <div class="card stat"><span>Telephony</span><strong>${esc(d.telephony_provider)}</strong></div>
      </div>`;
  }

  window.part5CommercialOps = { renderCommercialBilling, renderBranding, renderAdminOperations };
})();
