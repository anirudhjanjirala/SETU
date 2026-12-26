/* Phase 18 (Part 1.1) — Real interactive drag-and-drop workflow canvas editor. */
(() => {
  'use strict';

  const NODE_GROUPS = [
    ['Flow', [
      ['trigger', 'Trigger'], ['condition', 'Condition'], ['wait', 'Wait'],
      ['approval', 'Human approval'], ['stop', 'Stop'],
    ]],
    ['CRM Actions', [
      ['action.create_contact', 'Create contact'], ['action.update_contact', 'Update contact'],
      ['action.create_lead', 'Create lead'], ['action.assign_lead', 'Assign lead'],
      ['action.update_lead_status', 'Update lead status'], ['action.create_deal', 'Create deal'],
      ['action.move_deal_stage', 'Move deal stage'], ['action.create_task', 'Create task'],
      ['action.schedule_followup', 'Schedule follow-up'], ['action.add_note', 'Add note'],
      ['action.add_tag', 'Add tag'], ['action.remove_tag', 'Remove tag'],
      ['action.update_custom_field', 'Update custom field'],
    ]],
    ['Operations & Internal', [
      ['action.create_appointment_request', 'Appointment request'],
      ['action.check_availability', 'Check availability'],
      ['action.reserve_inventory', 'Reserve inventory'],
      ['action.internal_notification', 'Internal notification'],
      ['action.request_handoff', 'Request handoff'],
      ['action.call_subworkflow', 'Run sub-workflow'],
    ]],
    ['External (Provider Required)', [
      ['action.send_sms', 'Send SMS (blocked)'],
      ['action.send_whatsapp', 'WhatsApp (blocked)'],
      ['action.send_email', 'Send Email (blocked)'],
      ['action.initiate_call', 'Initiate Call (blocked)'],
    ]],
  ];

  const BLOCKED_TYPES = new Set([
    'action.send_sms', 'action.send_whatsapp', 'action.send_email', 'action.initiate_call',
  ]);

  const DEFAULT_CONFIGS = {
    trigger: { event: 'lead.created' },
    condition: { field: 'phone', op: 'not_empty', value: '' },
    wait: { seconds: 60 },
    approval: { reason: 'Manager sign-off required' },
    'action.create_task': { task_name: 'Follow up with customer', due_hours: 2 },
    'action.add_note': { note: 'Workflow note' },
    'action.add_tag': { tag_name: 'vip' },
    'action.update_lead_status': { status: 'qualified' },
    'action.internal_notification': { title: 'Workflow alert', message: 'Action completed', severity: 'info' },
    'action.schedule_followup': { name: 'Follow-up call', due_hours: 4 },
    'action.update_custom_field': { entity: 'contact', field_key: 'source', value: 'workflow' },
    'action.send_sms': { message: 'Reminder (requires provider)' },
    'action.send_whatsapp': { message: 'Reminder (requires provider)' },
    'action.send_email': { message: 'Reminder (requires provider)' },
    'action.initiate_call': { purpose: 'Follow-up (requires provider)' },
  };

  const esc = s => String(s ?? '').replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));

  function clone(v) { return JSON.parse(JSON.stringify(v)); }

  function mountWorkflowCanvas(host, opts) {
    let wf = clone(opts.workflow);
    let graph = {
      nodes: (wf.draft_graph?.nodes || []).map((n, i) => ({
        id: String(n.id),
        type: String(n.type || 'action.add_note'),
        label: n.label || n.type || n.id,
        x: typeof n.x === 'number' ? n.x : 80 + (i % 4) * 210,
        y: typeof n.y === 'number' ? n.y : 90 + Math.floor(i / 4) * 110,
        config: clone(n.config || {}),
      })),
      edges: (wf.draft_graph?.edges || []).map(ed => ({
        from: String(ed.from), to: String(ed.to), ...(ed.branch ? { branch: ed.branch } : {}),
      })),
    };
    const failedNodes = new Set(opts.failedNodes || []);
    const history = [clone(graph)];
    let hIdx = 0;
    let selected = new Set();
    let zoom = 1;
    let panX = 0;
    let panY = 0;
    let dirty = false;
    let paletteFilter = '';
    let autosaveTimer = null;
    let linking = null; // {from, branch}
    let dragState = null;

    function pushHistory() {
      history.splice(hIdx + 1);
      history.push(clone(graph));
      if (history.length > 40) history.shift();
      hIdx = history.length - 1;
      dirty = true;
      updateDirtyIndicator();
      scheduleAutosave();
    }

    function updateDirtyIndicator() {
      const el = host.querySelector('#wf-dirty');
      if (el) {
        el.textContent = dirty ? 'Unsaved changes' : 'Saved';
        el.className = 'pill ' + (dirty ? 'warn' : '');
      }
      const undoBtn = host.querySelector('#wf-undo');
      const redoBtn = host.querySelector('#wf-redo');
      if (undoBtn) undoBtn.disabled = hIdx <= 0;
      if (redoBtn) redoBtn.disabled = hIdx >= history.length - 1;
    }

    function scheduleAutosave() {
      if (!opts.onAutosave) return;
      clearTimeout(autosaveTimer);
      autosaveTimer = setTimeout(async () => {
        if (!dirty) return;
        try {
          await opts.onAutosave(currentPayload());
          dirty = false;
          updateDirtyIndicator();
        } catch {
          // Keep dirty indicator visible so user can save manually
        }
      }, 2500);
    }

    function currentPayload() {
      const nameEl = host.querySelector('#wf-name-input');
      const trigEl = host.querySelector('#wf-trigger-input');
      const descEl = host.querySelector('#wf-desc-input');
      return {
        name: nameEl ? nameEl.value : wf.name,
        trigger_type: trigEl ? trigEl.value : wf.trigger_type,
        description: descEl ? descEl.value : (wf.description || ''),
        graph: clone(graph),
      };
    }

    function addNode(type, x, y) {
      const id = 'n' + Date.now().toString(36).slice(-4) + Math.random().toString(36).slice(2, 5);
      const label = type.replace(/^action\./, '').replace(/_/g, ' ');
      graph.nodes.push({
        id,
        type,
        label: label.charAt(0).toUpperCase() + label.slice(1),
        x: Math.round(typeof x === 'number' ? x : 100 + (graph.nodes.length % 4) * 190),
        y: Math.round(typeof y === 'number' ? y : 100 + Math.floor(graph.nodes.length / 4) * 100),
        config: clone(DEFAULT_CONFIGS[type] || {}),
      });
      selected = new Set([id]);
      pushHistory();
      renderCanvas();
      renderInspector();
    }

    function duplicateSelected() {
      if (!selected.size) return;
      const nextSel = new Set();
      selected.forEach(id => {
        const orig = graph.nodes.find(n => n.id === id);
        if (!orig) return;
        const nid = 'n' + Date.now().toString(36).slice(-4) + Math.random().toString(36).slice(2, 5);
        graph.nodes.push({ ...clone(orig), id: nid, x: orig.x + 30, y: orig.y + 30 });
        nextSel.add(nid);
      });
      selected = nextSel;
      pushHistory();
      renderCanvas();
      renderInspector();
    }

    function deleteSelected() {
      if (!selected.size) return;
      graph.nodes = graph.nodes.filter(n => !selected.has(n.id));
      graph.edges = graph.edges.filter(ed => !selected.has(ed.from) && !selected.has(ed.to));
      selected.clear();
      pushHistory();
      renderCanvas();
      renderInspector();
    }

    function fitToScreen() {
      if (!graph.nodes.length) { zoom = 1; panX = 0; panY = 0; applyTransform(); return; }
      const wrap = host.querySelector('#wf-canvas-wrap');
      const w = wrap ? wrap.clientWidth : 800;
      const h = wrap ? wrap.clientHeight : 440;
      const maxX = Math.max(...graph.nodes.map(n => n.x + 170), 300);
      const maxY = Math.max(...graph.nodes.map(n => n.y + 80), 220);
      const minX = Math.min(...graph.nodes.map(n => n.x), 0);
      const minY = Math.min(...graph.nodes.map(n => n.y), 0);
      zoom = Math.max(0.45, Math.min(1.25, Math.min((w - 40) / (maxX - minX), (h - 40) / (maxY - minY))));
      panX = Math.round(20 - minX * zoom);
      panY = Math.round(20 - minY * zoom);
      applyTransform();
    }

    function applyTransform() {
      const stage = host.querySelector('#wf-stage');
      if (stage) stage.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
      const zLabel = host.querySelector('#wf-zoom-pct');
      if (zLabel) zLabel.textContent = `${Math.round(zoom * 100)}%`;
    }

    function renderEdges() {
      const svg = host.querySelector('#wf-edge-layer');
      if (!svg) return;
      const parts = graph.edges.map((ed, idx) => {
        const a = graph.nodes.find(n => n.id === ed.from);
        const b = graph.nodes.find(n => n.id === ed.to);
        if (!a || !b) return '';
        const x1 = a.x + 168;
        const y1 = a.y + (ed.branch === 'true' ? 18 : ed.branch === 'false' ? 42 : 30);
        const x2 = b.x;
        const y2 = b.y + 30;
        const dx = Math.max(40, Math.abs(x2 - x1) * 0.45);
        const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
        const color = ed.branch === 'false' ? '#b84f4f' : ed.branch === 'true' ? '#138262' : 'var(--green)';
        const mx = (x1 + x2) / 2;
        const my = (y1 + y2) / 2;
        return `<g class="wf-edge" data-edge-idx="${idx}">
          <path d="${d}" fill="none" stroke="${color}" stroke-width="2.2" marker-end="url(#wf-arrow)"/>
          <path d="${d}" fill="none" stroke="transparent" stroke-width="14" style="cursor:pointer" data-del-edge="${idx}"/>
          ${ed.branch ? `<text x="${mx}" y="${my - 6}" text-anchor="middle" font-size="10" font-weight="700" fill="${color}">${esc(ed.branch)}</text>` : ''}
        </g>`;
      });
      svg.innerHTML = `<defs><marker id="wf-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="var(--green)"/></marker></defs>${parts.join('')}`;
      svg.querySelectorAll('[data-del-edge]').forEach(el => {
        el.onclick = ev => {
          ev.stopPropagation();
          const idx = Number(el.dataset.delEdge);
          if (!Number.isNaN(idx)) {
            graph.edges.splice(idx, 1);
            pushHistory();
            renderEdges();
          }
        };
      });
    }

    function renderCanvas() {
      const layer = host.querySelector('#wf-node-layer');
      if (!layer) return;
      layer.innerHTML = graph.nodes.map(n => {
        const isSel = selected.has(n.id);
        const isFail = failedNodes.has(n.id);
        const isBlocked = BLOCKED_TYPES.has(n.type);
        const portsOut = n.type === 'condition'
          ? `<button type="button" class="wf-port out true" title="True branch output" data-port-out="${esc(n.id)}" data-branch="true">T</button>
             <button type="button" class="wf-port out false" title="False branch output" data-port-out="${esc(n.id)}" data-branch="false">F</button>`
          : (n.type === 'stop' ? '' : `<button type="button" class="wf-port out" title="Connect to another node" data-port-out="${esc(n.id)}" data-branch="">+</button>`);
        return `<div class="wf-node ${isSel ? 'selected' : ''} ${isFail ? 'failed' : ''} ${isBlocked ? 'blocked' : ''}"
          data-node-id="${esc(n.id)}" style="left:${n.x}px;top:${n.y}px">
          ${n.type === 'trigger' ? '' : `<button type="button" class="wf-port in" title="Input handle" data-port-in="${esc(n.id)}">•</button>`}
          <div class="wf-node-title">${esc(n.label || n.id)}</div>
          <div class="wf-node-type">${esc(n.type)}</div>
          ${portsOut}
        </div>`;
      }).join('');

      layer.querySelectorAll('.wf-node').forEach(el => {
        const nid = el.dataset.nodeId;
        el.onpointerdown = ev => {
          if (ev.target.closest('.wf-port')) return;
          ev.stopPropagation();
          if (ev.shiftKey) {
            if (selected.has(nid)) selected.delete(nid); else selected.add(nid);
          } else if (!selected.has(nid)) {
            selected = new Set([nid]);
          }
          renderCanvas();
          renderInspector();
          const startX = ev.clientX;
          const startY = ev.clientY;
          const origins = [...selected].map(id => {
            const node = graph.nodes.find(n => n.id === id);
            return node ? { node, ox: node.x, oy: node.y } : null;
          }).filter(Boolean);
          dragState = { moved: false, startX, startY, origins };
          const onMove = mv => {
            if (!dragState) return;
            const dx = (mv.clientX - dragState.startX) / zoom;
            const dy = (mv.clientY - dragState.startY) / zoom;
            if (Math.abs(dx) > 2 || Math.abs(dy) > 2) dragState.moved = true;
            dragState.origins.forEach(item => {
              item.node.x = Math.max(0, Math.round(item.ox + dx));
              item.node.y = Math.max(0, Math.round(item.oy + dy));
              const dom = layer.querySelector(`[data-node-id="${CSS.escape(item.node.id)}"]`);
              if (dom) { dom.style.left = item.node.x + 'px'; dom.style.top = item.node.y + 'px'; }
            });
            renderEdges();
          };
          const onUp = () => {
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            if (dragState?.moved) pushHistory();
            dragState = null;
          };
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
        };
      });

      layer.querySelectorAll('[data-port-out]').forEach(btn => {
        btn.onclick = ev => {
          ev.stopPropagation();
          linking = { from: btn.dataset.portOut, branch: btn.dataset.branch || '' };
          const hint = host.querySelector('#wf-link-hint');
          if (hint) hint.textContent = `Connecting from ${linking.from}${linking.branch ? ` (${linking.branch})` : ''} — click any node's left input handle.`;
        };
      });

      layer.querySelectorAll('[data-port-in]').forEach(btn => {
        btn.onclick = ev => {
          ev.stopPropagation();
          if (!linking) return;
          const to = btn.dataset.portIn;
          if (to && to !== linking.from) {
            const exists = graph.edges.some(ed => ed.from === linking.from && ed.to === to && (ed.branch || '') === linking.branch);
            if (!exists) {
              const edge = { from: linking.from, to };
              if (linking.branch) edge.branch = linking.branch;
              graph.edges.push(edge);
              pushHistory();
              renderEdges();
            }
          }
          linking = null;
          const hint = host.querySelector('#wf-link-hint');
          if (hint) hint.textContent = '';
        };
      });

      renderEdges();
      applyTransform();
    }

    function renderInspector() {
      const box = host.querySelector('#wf-inspector');
      if (!box) return;
      if (selected.size !== 1) {
        box.innerHTML = `<div class="empty"><strong>${selected.size ? `${selected.size} nodes selected` : 'Select a node'}</strong>${selected.size ? 'Drag to move together, duplicate, or delete.' : 'Click a node to edit its label and config, or drag from a right port to connect.'}</div>`;
        return;
      }
      const node = graph.nodes.find(n => selected.has(n.id));
      if (!node) return;
      box.innerHTML = `
        <h3 style="margin:0 0 8px;font-size:14px">Configure node</h3>
        <div class="muted" style="font-size:11px;margin-bottom:10px">ID: <code>${esc(node.id)}</code> · Type: <code>${esc(node.type)}</code></div>
        ${BLOCKED_TYPES.has(node.type) ? '<div class="notice">External provider required — executions stop honestly as <strong>provider_blocked</strong>.</div>' : ''}
        <label class="form-item">Label<input id="wfi-label" value="${esc(node.label || '')}"></label>
        <div class="form-grid" style="margin-top:8px">
          <label class="form-item">X<input id="wfi-x" type="number" value="${node.x}"></label>
          <label class="form-item">Y<input id="wfi-y" type="number" value="${node.y}"></label>
        </div>
        <label class="form-item" style="margin-top:8px">Config JSON<textarea id="wfi-cfg" rows="7" style="font-family:monospace;font-size:11px">${esc(JSON.stringify(node.config || {}, null, 2))}</textarea></label>
        <div id="wfi-err" class="muted" style="font-size:11px;margin-top:4px"></div>
        <div class="actions" style="margin-top:10px">
          <button type="button" class="btn secondary" id="wfi-apply">Apply</button>
          <button type="button" class="btn secondary" id="wfi-dup">Duplicate</button>
          <button type="button" class="btn danger" id="wfi-del">Delete</button>
        </div>`;
      box.querySelector('#wfi-apply').onclick = () => {
        try {
          node.label = box.querySelector('#wfi-label').value.trim() || node.id;
          node.x = Math.max(0, Number(box.querySelector('#wfi-x').value || 0));
          node.y = Math.max(0, Number(box.querySelector('#wfi-y').value || 0));
          node.config = JSON.parse(box.querySelector('#wfi-cfg').value || '{}');
          box.querySelector('#wfi-err').textContent = 'Applied to draft.';
          pushHistory();
          renderCanvas();
        } catch (err) {
          box.querySelector('#wfi-err').textContent = 'Invalid JSON: ' + err.message;
        }
      };
      box.querySelector('#wfi-dup').onclick = duplicateSelected;
      box.querySelector('#wfi-del').onclick = deleteSelected;
    }

    function renderPalette() {
      const box = host.querySelector('#wf-palette-list');
      if (!box) return;
      const q = paletteFilter.toLowerCase();
      box.innerHTML = NODE_GROUPS.map(([group, items]) => {
        const filtered = items.filter(([type, label]) => !q || label.toLowerCase().includes(q) || type.toLowerCase().includes(q));
        if (!filtered.length) return '';
        return `<div class="wf-pal-group"><div class="wf-pal-title">${esc(group)}</div>${filtered.map(([type, label]) =>
          `<button type="button" draggable="true" class="wf-pal-item ${BLOCKED_TYPES.has(type) ? 'blocked' : ''}" data-add-type="${esc(type)}">${esc(label)}</button>`
        ).join('')}</div>`;
      }).join('') || '<div class="muted" style="font-size:12px;padding:8px">No matching nodes.</div>';
      box.querySelectorAll('[data-add-type]').forEach(btn => {
        btn.onclick = () => addNode(btn.dataset.addType);
        btn.ondragstart = ev => ev.dataTransfer?.setData('text/wf-node-type', btn.dataset.addType);
      });
    }

    host.innerHTML = `
      <div class="card form-grid" style="margin-bottom:12px">
        <label class="form-item">Workflow name<input id="wf-name-input" value="${esc(wf.name)}" required></label>
        <label class="form-item">Trigger event<input id="wf-trigger-input" value="${esc(wf.trigger_type)}" required></label>
        <label class="form-item wide">Description<input id="wf-desc-input" value="${esc(wf.description || '')}"></label>
      </div>
      <div class="wf-toolbar">
        <span id="wf-dirty" class="pill">Saved</span>
        <button type="button" class="btn secondary" id="wf-undo" disabled>Undo</button>
        <button type="button" class="btn secondary" id="wf-redo" disabled>Redo</button>
        <button type="button" class="btn secondary" id="wf-zoom-out">−</button>
        <span id="wf-zoom-pct" class="muted" style="font-size:12px;min-width:42px;text-align:center">100%</span>
        <button type="button" class="btn secondary" id="wf-zoom-in">+</button>
        <button type="button" class="btn secondary" id="wf-fit">Fit</button>
        <button type="button" class="btn secondary" id="wf-dup-top">Duplicate</button>
        <button type="button" class="btn danger" id="wf-del-top">Delete</button>
        <button type="button" class="btn" id="wf-save-btn">Save draft</button>
        <span id="wf-link-hint" class="muted" style="font-size:12px"></span>
      </div>
      <div class="wf-studio">
        <aside class="wf-palette">
          <input id="wf-pal-search" placeholder="Search nodes…" style="width:100%;margin-bottom:8px;padding:7px 9px;font-size:12px">
          <div id="wf-palette-list"></div>
        </aside>
        <div class="wf-canvas-wrap" id="wf-canvas-wrap">
          <div class="wf-stage" id="wf-stage">
            <svg class="wf-edge-layer" id="wf-edge-layer" width="2200" height="1400"></svg>
            <div class="wf-node-layer" id="wf-node-layer"></div>
          </div>
        </div>
        <aside class="wf-inspector" id="wf-inspector"></aside>
      </div>
      <div class="muted" style="font-size:11px;margin-top:8px">Tip: Drag nodes from the left palette or click to add · Drag nodes to reposition · Shift+click to multi-select · Click a right output port then a left input port to connect · Click any line to delete connection.</div>
    `;

    host.querySelector('#wf-pal-search').oninput = ev => { paletteFilter = ev.target.value; renderPalette(); };
    host.querySelector('#wf-undo').onclick = () => { if (hIdx > 0) { hIdx--; graph = clone(history[hIdx]); dirty = true; renderCanvas(); renderInspector(); updateDirtyIndicator(); } };
    host.querySelector('#wf-redo').onclick = () => { if (hIdx < history.length - 1) { hIdx++; graph = clone(history[hIdx]); dirty = true; renderCanvas(); renderInspector(); updateDirtyIndicator(); } };
    host.querySelector('#wf-zoom-in').onclick = () => { zoom = Math.min(2, +(zoom + 0.15).toFixed(2)); applyTransform(); };
    host.querySelector('#wf-zoom-out').onclick = () => { zoom = Math.max(0.4, +(zoom - 0.15).toFixed(2)); applyTransform(); };
    host.querySelector('#wf-fit').onclick = fitToScreen;
    host.querySelector('#wf-dup-top').onclick = duplicateSelected;
    host.querySelector('#wf-del-top').onclick = deleteSelected;
    host.querySelector('#wf-save-btn').onclick = async () => {
      try {
        await opts.onSave(currentPayload());
        dirty = false;
        updateDirtyIndicator();
      } catch (err) {
        alert(err.message);
      }
    };
    ['#wf-name-input', '#wf-trigger-input', '#wf-desc-input'].forEach(sel => {
      host.querySelector(sel).oninput = () => { dirty = true; updateDirtyIndicator(); scheduleAutosave(); };
    });

    const wrap = host.querySelector('#wf-canvas-wrap');
    wrap.ondragover = ev => ev.preventDefault();
    wrap.ondrop = ev => {
      ev.preventDefault();
      const type = ev.dataTransfer?.getData('text/wf-node-type');
      if (!type) return;
      const rect = wrap.getBoundingClientRect();
      addNode(type, (ev.clientX - rect.left - panX) / zoom - 70, (ev.clientY - rect.top - panY) / zoom - 24);
    };
    wrap.onpointerdown = ev => {
      if (ev.target.closest('.wf-node') || ev.target.closest('.wf-port')) return;
      selected.clear();
      linking = null;
      const hint = host.querySelector('#wf-link-hint');
      if (hint) hint.textContent = '';
      renderCanvas();
      renderInspector();
      const sx = ev.clientX, sy = ev.clientY, ox = panX, oy = panY;
      const onMove = mv => { panX = ox + (mv.clientX - sx); panY = oy + (mv.clientY - sy); applyTransform(); };
      const onUp = () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
    };

    renderPalette();
    renderCanvas();
    renderInspector();
    updateDirtyIndicator();
    return { getPayload: currentPayload, destroy: () => clearTimeout(autosaveTimer) };
  }

  window.mountWorkflowCanvas = mountWorkflowCanvas;
})();
