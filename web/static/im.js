(function () {
  'use strict';

  const st = {
    user: null,
    rooms: [],
    employees: [],
    market: [],
    tickets: [],
    activeRoomId: '',
    chatEngines: null,
    miniStage: null,
    tab: 'messages',
  };

  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function toast(msg) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add('hidden'), 2400);
  }

  async function api(url, opts = {}) {
    const cfg = { method: opts.method || 'GET', credentials: 'same-origin', headers: {} };
    if (opts.body !== undefined) {
      cfg.headers['Content-Type'] = 'application/json';
      cfg.body = JSON.stringify(opts.body);
    }
    const r = await fetch(url, cfg);
    try { return await r.json(); } catch { return { ok: false }; }
  }

  async function init() {
    document.getElementById('imLoginForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const res = await api('/api/auth/login', {
        method: 'POST',
        body: { username: document.getElementById('imUser').value.trim(), password: document.getElementById('imPwd').value },
      });
      if (!res.ok) {
        const el = document.getElementById('imLoginErr');
        el.textContent = res.error || '登录失败';
        el.classList.remove('hidden');
        return;
      }
      bootApp(res);
    });

    document.querySelectorAll('.im-tab[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    document.getElementById('imPresenceSel').addEventListener('change', async (e) => {
      await api('/api/auth/presence', { method: 'POST', body: { presence_status: e.target.value } });
      toast('状态已更新');
    });

    document.getElementById('imChatSend').addEventListener('click', sendChat);
    const inp = document.getElementById('imChatInp');
    inp.addEventListener('input', () => {
      if (st.activeRoomId) localStorage.setItem('aoc.im.draft.' + st.activeRoomId, inp.value);
    });

    const me = await api('/api/auth/me');
    if (!me.ok || !me.authenticated) {
      document.getElementById('imLoginView').classList.remove('hidden');
      return;
    }
    bootApp(me);
  }

  async function bootApp(auth) {
    st.user = auth.user;
    document.getElementById('imLoginView').classList.add('hidden');
    document.getElementById('imMainView').classList.remove('hidden');
    await refreshAll();
    setInterval(() => {
      refreshRooms();
      if (st.activeRoomId) refreshActiveMessages(true);
    }, 6000);
  }

  async function refreshAll() {
    const boot = await api('/api/bootstrap');
    if (boot.ok) {
      st.employees = boot.employees || [];
      st.market = boot.market || [];
      st.chatEngines = boot.chat_engines || st.chatEngines;
      document.getElementById('imStudioBadge').textContent = (boot.settings && boot.settings.studio_name) || '工作室';
      renderContacts();
      renderMiniOffice(boot.office);
      renderImEngineSelect();
    }
    await Promise.all([refreshRooms(), refreshTickets()]);
  }

  function switchTab(tab) {
    st.tab = tab;
    document.querySelectorAll('.im-tab').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === tab));
    ['messages', 'contacts', 'tickets', 'office'].forEach((k) => {
      const cap = k[0].toUpperCase() + k.slice(1);
      document.getElementById('pane' + cap).classList.toggle('hidden', k !== tab);
    });
    const titles = { messages: '消息', contacts: '通讯录', tickets: '交接工单', office: '办公室' };
    document.getElementById('imTopTitle').textContent = titles[tab] || '消息';
    if (tab === 'office') refreshOffice();
  }

  async function refreshRooms() {
    const res = await api('/api/im/rooms');
    if (!res.ok) return;
    st.rooms = res.rooms || [];
    let unread = 0;
    st.rooms.forEach((r) => { unread += Number(r.unread_count || 0); });
    const b = document.getElementById('imNavUnread');
    b.textContent = String(unread);
    b.classList.toggle('hidden', unread === 0);

    document.getElementById('imRoomsList').innerHTML = st.rooms.map((r) => `
      <div class="im-room-row" onclick="IM_APP.openRoom('${esc(r.id)}')">
        <div style="min-width:0;flex:1;">
          <div style="font-weight:600;font-size:14.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
            ${r.kind === 'group' ? '👥 ' : esc((r.agent && r.agent.badge_icon) || '🤖') + ' '}${esc(r.title)}
          </div>
          <div class="muted" style="font-size:12.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px;">${esc(r.last_preview)}</div>
        </div>
        <div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px;">
          <span class="muted" style="font-size:11px;">${esc(String(r.last_at || '').slice(11, 16))}</span>
          ${r.unread_count ? `<span class="badge-soft badge-blue num">${r.unread_count}</span>` : ''}
        </div>
      </div>
    `).join('');
  }

  function renderContacts() {
    document.getElementById('imContactsList').innerHTML = st.employees.map((e) => `
      <div class="bento-card" style="padding:12px 14px;display:flex;align-items:center;justify-content:space-between;gap:10px;">
        <div style="min-width:0;">
          <div style="font-weight:700;font-size:14.5px;">${esc(e.badge_icon)} ${esc(e.alias)}（${esc(e.real_name)}）</div>
          <div class="muted" style="font-size:12px;">${esc(e.title)} · 工作经验 ${e.memory_count} 条</div>
        </div>
        <button type="button" class="btn btn-sm btn-primary" onclick="IM_APP.openDm('${esc(e.id)}')">发消息</button>
      </div>
    `).join('');
  }

  async function refreshTickets() {
    const res = await api('/api/tickets');
    if (!res.ok) return;
    st.tickets = res.tickets || [];
    const waitCnt = st.tickets.filter((t) => t.status === 'awaiting_human').length;
    const tb = document.getElementById('imNavTktBadge');
    tb.textContent = String(waitCnt);
    tb.classList.toggle('hidden', waitCnt === 0);

    document.getElementById('imTicketsList').innerHTML = st.tickets.length ? st.tickets.map((t) => `
      <div class="bento-card" style="padding:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="badge-soft ${t.status === 'awaiting_human' ? 'badge-amber' : 'badge-green'}">${esc(t.status_label)}</span>
          <span class="muted num" style="font-size:12px;">${esc(t.short_code)} · ${esc(t.to_agent_name)}</span>
        </div>
        <div style="font-weight:700;margin:6px 0 4px;">${esc(t.title)}</div>
        <div class="muted" style="font-size:12.5px;margin-bottom:10px;">${esc(t.detail)}</div>
        ${t.status !== 'completed' ? `
          <div style="display:flex;gap:8px;">
            <button type="button" class="btn btn-sm btn-primary" onclick="IM_APP.actTicket('${esc(t.id)}','approve_complete')">✓ 确认通过</button>
            <button type="button" class="btn btn-sm btn-danger" onclick="IM_APP.reworkTicket('${esc(t.id)}')">↩ 打回返工</button>
          </div>
        ` : ''}
      </div>
    `).join('') : '<div class="muted" style="text-align:center;padding:30px 0;">暂无交接工单</div>';
  }

  async function refreshOffice() {
    const snap = await api('/api/office/snapshot');
    if (snap.ok) renderMiniOffice(snap);
  }

  function renderMiniOffice(snap) {
    if (!snap) return;
    const canvas = document.getElementById('imOfficeMiniCanvas');
    if (canvas && window.AOC_PIXEL_OFFICE) {
      if (!st.miniStage) {
        st.miniStage = new window.AOC_PIXEL_OFFICE.PixelOfficeStage(canvas);
        st.miniStage.start();
      }
      st.miniStage.updateSnapshot(snap);
    }
    const lb = document.getElementById('imLoungeBox');
    if (lb) {
      const dlg = snap.latest_lounge;
      lb.innerHTML = (dlg && dlg.turns && dlg.turns.length)
        ? dlg.turns.map((t) => `<div style="margin-bottom:4px;"><strong>${esc(t.alias)}：</strong>${esc(t.text)}</div>`).join('')
        : '<span class="muted">暂无茶水间对话，点上方「☕ 开聊一次」试试。</span>';
    }
  }

  async function openRoom(roomId) {
    st.activeRoomId = roomId;
    const room = st.rooms.find((r) => r.id === roomId);
    document.getElementById('imChatTitle').textContent = room ? room.title : '会话';
    document.getElementById('imChatOverlay').classList.remove('hidden');
    document.getElementById('imChatInp').value = localStorage.getItem('aoc.im.draft.' + roomId) || '';
    document.getElementById('imMentionPills').innerHTML = st.employees.map((e) => `
      <button type="button" class="quick-pill" style="padding:3px 9px;font-size:11.5px;" onclick="IM_APP.addMention('${esc(e.alias)}')">@${esc(e.alias)}</button>
    `).join('');
    await refreshActiveMessages(false);
  }

  function closeRoom() {
    st.activeRoomId = '';
    document.getElementById('imChatOverlay').classList.add('hidden');
    refreshRooms();
  }

  function parseImBubbleDisplay(raw) {
    let txt = String(raw == null ? '' : raw);
    let badgeNote = '';
    const lines = txt.split('\n');
    const first = (lines[0] || '').trim();
    const bm = first.match(/^\[([^\]]*已上岗\s*·\s*已加载\s*(\d+)\s*条记忆)\]$/);
    if (bm) {
      badgeNote = `已参考 ${bm[2]} 条经验`;
      txt = lines.slice(1).join('\n').replace(/^\s*\n/, '');
    }
    return { cleanText: txt.trim(), badgeNote };
  }

  function renderImMarkdown(raw) {
    const blocks = String(raw || '').split('\n');
    const out = [];
    for (let ln of blocks) {
      const s = esc(ln.trimEnd());
      const fmt = s
        .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
        .replace(/`([^`]+)`/g, '<code>$1</code>');
      if (!fmt.trim()) {
        out.push('<div style="height:6px;"></div>');
      } else if (/^[-*]\s+/.test(fmt)) {
        out.push(`<div>• ${fmt.replace(/^[-*]\s+/, '')}</div>`);
      } else {
        out.push(`<div>${fmt}</div>`);
      }
    }
    return out.join('');
  }

  async function refreshActiveMessages(isPoll) {
    if (!st.activeRoomId) return;
    const res = await api(`/api/im/messages?room_id=${encodeURIComponent(st.activeRoomId)}`);
    if (!res.ok) return;
    const sc = document.getElementById('imMsgsScroll');
    const nearBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 120;
    sc.innerHTML = (res.messages || []).map((m) => {
      const cls = m.sender_type === 'human' ? 'is-human' : (m.sender_type === 'system' ? 'is-system' : 'is-agent');
      if (cls === 'is-system') return `<div class="im-bubble-row is-system">${esc(m.content)}</div>`;
      const receipts = (m.meta && m.meta.action_receipts) || [];
      let bodyHtml = esc(m.content);
      let badgeNote = '';
      if (cls === 'is-agent') {
        const parsed = parseImBubbleDisplay(m.content);
        badgeNote = parsed.badgeNote;
        bodyHtml = renderImMarkdown(parsed.cleanText);
      }
      return `
        <div class="im-bubble-row ${cls}">
          <div class="muted" style="font-size:11px;margin-bottom:2px;">${esc(m.sender_badge || '')} ${esc(m.sender_name)}${badgeNote ? ` · ${esc(badgeNote)}` : ''}</div>
          <div class="im-bubble">${bodyHtml}</div>
          ${receipts.length ? `<div style="margin-top:4px;font-size:11.5px;color:var(--primary);">${receipts.map((r) => `✓ ${esc(r.title)}`).join(' · ')}</div>` : ''}
        </div>
      `;
    }).join('');
    if (!isPoll || nearBottom) sc.scrollTop = sc.scrollHeight;
  }

  function _loadImEngineChoice() {
    try {
      const p = JSON.parse(localStorage.getItem('aoc_chat_engine_choice') || 'null');
      if (p && typeof p === 'object' && p.mode) return p;
    } catch {}
    return { mode: 'auto', device_id: '', provider: '', model: '' };
  }

  function renderImEngineSelect() {
    const sel = document.getElementById('imEngineSelect');
    if (!sel) return;
    const cat = st.chatEngines || {};
    const devs = cat.byoa_devices || [];
    const models = (cat.cloud_models || []).filter((m) => m.configured);
    const cur = _loadImEngineChoice();
    const opts = ['<option value="auto">🔄 智能默认</option>'];
    devs.forEach((d) => {
      opts.push(`<option value="byoa:${esc(d.device_id)}">${d.online ? '🟢' : '⚪'} BYOA · ${esc(d.device_name)}</option>`);
    });
    models.forEach((m) => {
      opts.push(`<option value="cloud:${esc(m.provider)}:${esc(m.model)}">☁️ ${esc(m.model)}</option>`);
    });
    sel.innerHTML = opts.join('');
    let val = 'auto';
    if (cur.mode === 'byoa' && cur.device_id) val = `byoa:${cur.device_id}`;
    else if (cur.mode === 'cloud' && cur.provider && cur.model) val = `cloud:${cur.provider}:${cur.model}`;
    sel.value = opts.some((o) => o.includes(`value="${esc(val)}"`)) ? val : 'auto';
    sel.onchange = () => {
      const v = sel.value || 'auto';
      let next = { mode: 'auto', device_id: '', provider: '', model: '' };
      if (v.startsWith('byoa:')) {
        next = { mode: 'byoa', device_id: v.slice(5), provider: '', model: '' };
      } else if (v.startsWith('cloud:')) {
        const rest = v.slice(6);
        const idx = rest.indexOf(':');
        next = { mode: 'cloud', device_id: '', provider: rest.slice(0, idx), model: rest.slice(idx + 1) };
      }
      try { localStorage.setItem('aoc_chat_engine_choice', JSON.stringify(next)); } catch {}
    };
  }

  async function sendChat() {
    const inp = document.getElementById('imChatInp');
    const txt = inp.value.trim();
    if (!txt || !st.activeRoomId) return;
    const eng = _loadImEngineChoice();
    const btn = document.getElementById('imChatSend');
    btn.disabled = true;
    const res = await api('/api/im/send', {
      method: 'POST',
      body: {
        room_id: st.activeRoomId,
        content: txt,
        engine_mode: eng.mode || 'auto',
        byoa_device_id: eng.device_id || '',
        provider: eng.mode === 'cloud' ? (eng.provider || '') : '',
        model: eng.mode === 'cloud' ? (eng.model || '') : '',
      },
    });
    btn.disabled = false;
    if (res.ok) {
      inp.value = '';
      localStorage.removeItem('aoc.im.draft.' + st.activeRoomId);
      await refreshActiveMessages(false);
      refreshRooms();
    } else {
      toast(res.error || '发送失败');
    }
  }

  function openMobileMarket() {
    const avail = st.market.filter((t) => !t.boot_core);
    document.getElementById('imModalBox').innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
        <strong style="font-size:15.5px;">🏪 数字人才市场一键招新</strong>
        <button type="button" class="btn btn-sm btn-ghost" onclick="IM_APP.closeSheet()">✕</button>
      </div>
      <div style="display:flex;flex-direction:column;gap:8px;">
        ${avail.map((t) => `
          <div style="padding:10px 12px;border-radius:12px;background:var(--bg);display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <div>
              <div style="font-weight:700;font-size:13.5px;">${esc(t.badge_icon)} ${esc(t.alias)} · ${esc(t.title)}</div>
              <div class="muted" style="font-size:11.5px;">${esc(t.category)} · ${t.memory_seed_count} 条工作经验</div>
            </div>
            ${t.onboarded
              ? '<span class="badge-soft badge-green">已上岗</span>'
              : `<button type="button" class="btn btn-sm btn-primary" onclick="IM_APP.onboard('${esc(t.template_key)}')">一键上岗</button>`}
          </div>
        `).join('')}
      </div>
    `;
    document.getElementById('imModalBackdrop').classList.remove('hidden');
  }

  async function onboard(tkey) {
    const res = await api('/api/market/onboard', { method: 'POST', body: { template_key: tkey } });
    if (res.ok) {
      toast(`「${res.employee.alias}」已上岗`);
      document.getElementById('imModalBackdrop').classList.add('hidden');
      await refreshAll();
    }
  }

  window.IM_APP = {
    openRoom,
    closeRoom,
    openDm(aid) { openRoom(`dm:${st.user.username}:${aid}`); },
    addMention(al) {
      const inp = document.getElementById('imChatInp');
      inp.value = `${inp.value ? inp.value + ' ' : ''}@${al} `;
      inp.focus();
    },
    openMobileMarket,
    closeSheet() { document.getElementById('imModalBackdrop').classList.add('hidden'); },
    onboard,
    async triggerLounge() {
      const r = await api('/api/office/lounge/trigger', { method: 'POST' });
      toast(r.ok ? '茶水间已开聊' : (r.error || '失败'));
      refreshOffice();
    },
    async actTicket(id, action, note = '') {
      const r = await api(`/api/tickets/${encodeURIComponent(id)}/action`, { method: 'POST', body: { action, note } });
      if (r.ok) { toast('已更新工单'); refreshTickets(); }
    },
    reworkTicket(id) {
      const n = prompt('说说哪里不对（会自动记住这条教训）：');
      if (n !== null) this.actTicket(id, 'rework', n || '需调整');
    },
  };

  window.addEventListener('DOMContentLoaded', init);
})();
