(function () {
  'use strict';

  const state = {
    user: null,
    settings: {},
    employees: [],
    market: [],
    rooms: [],
    activeRoomId: 'grp:all-team',
    tickets: [],
    plugins: [],
    llmConfig: null,
    officeSnap: null,
    officeStage: null,
    currentTab: 'home',
    marketCat: 'all',
    memAgentId: '',
    pollTimer: null,
    onboardingProgress: null,
    wizardStep: 1,
    wizardAutoShown: false,
    wizardSelectedTemplates: new Set(),
  };

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function toast(msg) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add('hidden'), 2600);
  }

  async function api(url, opts = {}) {
    const cfg = {
      method: opts.method || 'GET',
      credentials: 'same-origin',
      headers: Object.assign({}, opts.headers || {}),
    };
    if (opts.body !== undefined) {
      cfg.headers['Content-Type'] = 'application/json';
      cfg.body = typeof opts.body === 'string' ? opts.body : JSON.stringify(opts.body);
    }
    const resp = await fetch(url, cfg);
    const text = await resp.text();
    try {
      return JSON.parse(text);
    } catch {
      return { ok: resp.ok, raw: text };
    }
  }

  function openModal(html) {
    document.getElementById('modalBox').innerHTML = html;
    document.getElementById('modalBackdrop').classList.remove('hidden');
  }

  function closeModal() {
    document.getElementById('modalBackdrop').classList.add('hidden');
  }

  async function init() {
    bindStaticEvents();
    const me = await api('/api/auth/me');
    if (!me.ok || !me.authenticated) {
      document.getElementById('loginView').classList.remove('hidden');
      document.getElementById('appShell').classList.add('hidden');
      return;
    }
    onAuthenticated(me);
  }

  function bindStaticEvents() {
    document.getElementById('loginForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const username = document.getElementById('loginUser').value.trim();
      const password = document.getElementById('loginPwd').value;
      const errEl = document.getElementById('loginErr');
      errEl.classList.add('hidden');
      const res = await api('/api/auth/login', { method: 'POST', body: { username, password } });
      if (!res.ok) {
        errEl.textContent = res.error || '账号或密码错误';
        errEl.classList.remove('hidden');
        return;
      }
      onAuthenticated(res);
    });

    document.getElementById('logoutBtn').addEventListener('click', async () => {
      await api('/api/auth/logout', { method: 'POST' });
      location.reload();
    });

    document.getElementById('mobMenuBtn').addEventListener('click', () => {
      document.getElementById('sidebar').classList.toggle('is-open');
    });

    document.querySelectorAll('.sidebar .nav-btn[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.getElementById('sidebar').classList.remove('is-open');
        switchTab(btn.dataset.tab);
      });
    });

    document.getElementById('topPresenceSelect').addEventListener('change', async (e) => {
      const res = await api('/api/auth/presence', { method: 'POST', body: { presence_status: e.target.value } });
      if (res.ok) {
        toast('在线状态已更新');
        refreshOfficeSnapshot();
      }
    });

    // Home ask
    document.getElementById('homeAskInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') sendHomeAsk(false);
    });
    document.getElementById('homeAskBtn').addEventListener('click', () => sendHomeAsk(false));
    document.getElementById('homeRouteBtn').addEventListener('click', () => sendHomeAsk(true));

    // Chatroom sub tabs
    document.querySelectorAll('#chatSubSeg .seg-btn').forEach((b) => {
      b.addEventListener('click', () => {
        document.querySelectorAll('#chatSubSeg .seg-btn').forEach((x) => x.classList.remove('active'));
        b.classList.add('active');
        const isIm = b.dataset.sub === 'im';
        document.getElementById('chatSubIm').classList.toggle('hidden', !isIm);
        document.getElementById('chatSubTickets').classList.toggle('hidden', isIm);
        if (!isIm) loadTickets();
      });
    });

    document.getElementById('deskSendBtn').addEventListener('click', sendDeskImMessage);
    const deskInp = document.getElementById('deskMsgInput');
    deskInp.addEventListener('input', () => {
      if (state.activeRoomId) localStorage.setItem('aoc.draft.' + state.activeRoomId, deskInp.value);
    });
    deskInp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendDeskImMessage();
      }
    });

    // Office zone seg
    document.querySelectorAll('#officeZoneSeg .seg-btn').forEach((b) => {
      b.addEventListener('click', () => {
        document.querySelectorAll('#officeZoneSeg .seg-btn').forEach((x) => x.classList.remove('active'));
        b.classList.add('active');
        if (state.officeStage) state.officeStage.setZone(b.dataset.zone);
      });
    });
    document.getElementById('triggerLoungeBtn').addEventListener('click', async () => {
      const btn = document.getElementById('triggerLoungeBtn');
      btn.disabled = true;
      const res = await api('/api/office/lounge/trigger', { method: 'POST' });
      btn.disabled = false;
      if (!res.ok) return toast(res.error || '触发失败');
      toast('茶水间开聊完成');
      refreshOfficeSnapshot();
    });

    // Workforce sub seg
    document.querySelectorAll('#wfSubSeg .seg-btn').forEach((b) => {
      b.addEventListener('click', () => {
        document.querySelectorAll('#wfSubSeg .seg-btn').forEach((x) => x.classList.remove('active'));
        b.classList.add('active');
        document.getElementById('wfMarketPane').classList.toggle('hidden', b.dataset.sub !== 'market');
        document.getElementById('wfRosterPane').classList.toggle('hidden', b.dataset.sub !== 'roster');
        document.getElementById('wfRecruitPane').classList.toggle('hidden', b.dataset.sub !== 'recruit');
      });
    });

    document.getElementById('recruitForm').addEventListener('submit', submitRecruitForm);

    // Memory actions
    document.getElementById('memAgentSelect').addEventListener('change', (e) => {
      state.memAgentId = e.target.value;
      loadAgentMemoryView();
    });
    document.getElementById('memDistillBtn').addEventListener('click', async () => {
      if (!state.memAgentId) return;
      const res = await api(`/api/employees/${encodeURIComponent(state.memAgentId)}/reflect`, { method: 'POST' });
      toast(res.distilled_count ? `已蒸馏生成 ${res.distilled_count} 条 Gherkin 记忆` : (res.message || '暂无待整理经历'));
      loadAgentMemoryView();
      loadAllMeta();
    });
    document.getElementById('memAddBtn').addEventListener('click', openAddMemoryModal);

    // Settings
    document.getElementById('saveLlmCfgBtn').addEventListener('click', saveLlmConfig);
    document.getElementById('sysSettingsForm').addEventListener('submit', saveSysSettings);
    document.getElementById('changePwdForm').addEventListener('submit', changePwd);
  }

  async function onAuthenticated(authData) {
    state.user = authData.user;
    document.getElementById('loginView').classList.add('hidden');
    document.getElementById('appShell').classList.remove('hidden');
    document.getElementById('heroDisplayName').textContent = state.user.display_name || state.user.username;
    document.getElementById('topPresenceSelect').value = state.user.presence_status || 'office';
    document.getElementById('mcpEndpointText').textContent = `POST ${location.origin}/mcp`;

    await loadAllMeta();
    if (
      state.settings.onboarding_completed !== '1' &&
      !state.wizardAutoShown &&
      !sessionStorage.getItem('aoc_wiz_deferred')
    ) {
      state.wizardAutoShown = true;
      openOnboardingWizard(1);
    }
    if (!state.pollTimer) {
      state.pollTimer = setInterval(() => {
        if (state.currentTab === 'office') refreshOfficeSnapshot();
        if (state.currentTab === 'chatroom') loadRooms(true);
      }, 6000);
    }
  }

  async function loadAllMeta() {
    const [boot, pluginsRes, llmRes] = await Promise.all([
      api('/api/bootstrap'),
      api('/api/plugins'),
      api('/api/llm/config'),
    ]);
    if (boot.ok) {
      state.settings = boot.settings || {};
      state.employees = boot.employees || [];
      state.market = boot.market || [];
      state.officeSnap = boot.office || null;
      state.onboardingProgress = boot.onboarding_progress || null;

      const sname = state.settings.studio_name || '我的数字工作室';
      document.getElementById('sideStudioName').textContent = sname;
      document.title = `${sname} · AgentOffice Core`;
      document.getElementById('navEmpCntBadge').textContent = String(state.employees.length);
      document.getElementById('kpiEmpCount').textContent = String(state.employees.length);
      document.getElementById('kpiTicketCount').textContent = String((boot.office && boot.office.stats && boot.office.stats.awaiting_tickets) || 0);
      document.getElementById('kpiMemoryCount').textContent = String((boot.office && boot.office.stats && boot.office.stats.total_memories) || 0);

      const appCnt = Number(boot.pending_approvals || 0);
      const appBadge = document.getElementById('navApprovalBadge');
      appBadge.textContent = String(appCnt);
      appBadge.classList.toggle('hidden', appCnt === 0);

      renderOnboardingCard();
      renderHomeWidgets();
      renderMarket();
      renderRoster();
      populateMemAgentSelect();
    }
    if (pluginsRes.ok) {
      state.plugins = pluginsRes.plugins || [];
      renderPluginNav();
      renderHomeWidgets();
    }
    if (llmRes.ok) {
      state.llmConfig = llmRes;
      document.getElementById('kpiLlmStatus').textContent = llmRes.any_configured ? '已配置就绪' : '待配置 Key';
      document.getElementById('kpiLlmModel').textContent = `${llmRes.primary_slot.provider} · ${llmRes.primary_slot.model}`;
      updateCompactWarnBar();
      renderLlmSettings();
    }
  }

  function renderPluginNav() {
    const slot = document.getElementById('pluginNavSlot');
    slot.innerHTML = state.plugins.map((p) => `
      <button class="nav-btn ${state.currentTab === 'plugin:' + p.id ? 'active' : ''}" data-plugin="${esc(p.id)}">
        <span class="nav-main"><span>${esc(p.icon)}</span><span class="nav-lbl">${esc(p.name)}</span></span>
      </button>
    `).join('');
    slot.querySelectorAll('[data-plugin]').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.getElementById('sidebar').classList.remove('is-open');
        switchTab('plugin', btn.dataset.plugin);
      });
    });
  }

  async function switchTab(tab, pluginId = '') {
    state.currentTab = pluginId ? `plugin:${pluginId}` : tab;
    document.querySelectorAll('.sidebar .nav-btn').forEach((b) => {
      const match = pluginId ? b.dataset.plugin === pluginId : b.dataset.tab === tab;
      b.classList.toggle('active', !!match);
    });
    document.querySelectorAll('.tab-pane').forEach((p) => p.classList.add('hidden'));
    const pane = document.getElementById('tab-' + tab);
    if (pane) pane.classList.remove('hidden');

    const titleMap = {
      home: '✦ 首页 · 搜问中枢',
      chatroom: '💬 消息与跨岗交接',
      office: '🏢 赛博办公室',
      workforce: '👥 团队与数字人才市场',
      memory: '🧠 Gherkin 记忆与高危审批',
      settings: '⚙️ 模型与系统后台',
    };
    const pObj = state.plugins.find((x) => x.id === pluginId);
    document.getElementById('topTabTitle').textContent = pObj ? `${pObj.icon} ${pObj.name}` : (titleMap[tab] || '工作台');

    if (tab === 'chatroom') {
      await loadRooms();
      await loadTickets();
    } else if (tab === 'office') {
      await refreshOfficeSnapshot();
      ensureOfficeStage();
    } else if (tab === 'memory') {
      await loadAgentMemoryView();
      await loadApprovals();
    } else if (tab === 'settings') {
      populateSysSettings();
    } else if (tab === 'plugin' && pluginId) {
      await mountPlugin(pluginId);
    }
  }

  async function mountPlugin(pluginId) {
    const root = document.getElementById('pluginMountRoot');
    const pObj = state.plugins.find((x) => x.id === pluginId);
    if (!pObj || !pObj.has_panel) {
      root.innerHTML = '<div class="bento-card">该插件暂无前端界面。</div>';
      return;
    }
    if (!window.AOC_PLUGINS || !window.AOC_PLUGINS[pluginId]) {
      await new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = pObj.panel_url + '?t=' + Date.now();
        s.onload = resolve;
        s.onerror = reject;
        document.body.appendChild(s);
      });
    }
    if (window.AOC_PLUGINS && window.AOC_PLUGINS[pluginId]) {
      await window.AOC_PLUGINS[pluginId].mount(root, { api, esc, toast });
    }
  }

  function renderHomeWidgets() {
    const pEl = document.getElementById('homePluginsList');
    if (pEl) {
      pEl.innerHTML = state.plugins.length
        ? state.plugins.map((p) => `<div style="padding:6px 0;border-bottom:1px solid var(--border);"><strong>${esc(p.icon)} ${esc(p.name)}</strong><div class="muted" style="font-size:12px;">${esc(p.description)}</div></div>`).join('')
        : '暂无扩展插件';
    }
    const lEl = document.getElementById('homeLoungePreview');
    if (lEl && state.officeSnap) {
      const dlg = state.officeSnap.latest_lounge;
      if (dlg && dlg.turns && dlg.turns.length) {
        lEl.innerHTML = `<div style="font-weight:600;color:var(--text-1);margin-bottom:6px;">话题：${esc(dlg.topic)}</div>` +
          dlg.turns.slice(0, 3).map((t) => `<div style="margin-bottom:4px;"><strong>${esc(t.alias)}：</strong>${esc(t.text)}</div>`).join('');
      } else {
        lEl.innerHTML = '茶水间当前安静待命（默认不偷跑后台 Token），可进入赛博办公室点击「☕ 开聊一次」。';
      }
    }
  }

  async function sendHomeAsk(autoRoute) {
    const inp = document.getElementById('homeAskInput');
    const text = inp.value.trim();
    if (!text) return;
    const box = document.getElementById('homeReplyBox');
    box.classList.remove('hidden');
    box.textContent = '正在调用认知记忆引擎与模型处理中...';

    let targetEmp = state.employees.find((e) => e.alias === '阿秘') || state.employees[0];
    if (autoRoute) {
      const rr = await api('/api/workforce/route', { method: 'POST', body: { task: text } });
      if (rr.ok && rr.employee) targetEmp = rr.employee;
    }
    if (!targetEmp) {
      box.textContent = '暂无可用数字员工';
      return;
    }
    const roomId = `dm:${state.user.username}:${targetEmp.id}`;
    const res = await api('/api/im/send', { method: 'POST', body: { room_id: roomId, content: text } });
    if (!res.ok) {
      box.textContent = res.error || '发送失败';
      return;
    }
    inp.value = '';
    const reply = (res.replies && res.replies[0]) ? res.replies[0].content : '已收到';
    box.textContent = reply;
    loadAllMeta();
  }

  function quickHomeAsk(q) {
    document.getElementById('homeAskInput').value = q;
    sendHomeAsk(false);
  }

  /* ==================== IM & Tickets ==================== */
  async function loadRooms(keepActive = false) {
    const res = await api('/api/im/rooms');
    if (!res.ok) return;
    state.rooms = res.rooms || [];
    let totalUnread = 0;
    state.rooms.forEach((r) => { totalUnread += Number(r.unread_count || 0); });
    const navB = document.getElementById('navUnreadBadge');
    navB.textContent = String(totalUnread);
    navB.classList.toggle('hidden', totalUnread === 0);

    const listEl = document.getElementById('deskRoomList');
    listEl.innerHTML = state.rooms.map((r) => `
      <div class="im-room-item ${r.id === state.activeRoomId ? 'active' : ''}" data-rid="${esc(r.id)}">
        <div style="min-width:0;flex:1;">
          <div style="font-weight:600;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
            ${r.kind === 'group' ? '👥 ' : esc((r.agent && r.agent.badge_icon) || '🤖') + ' '}${esc(r.title)}
          </div>
          <div class="muted" style="font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.last_preview)}</div>
        </div>
        ${r.unread_count ? `<span class="badge-soft badge-blue num">${r.unread_count}</span>` : ''}
      </div>
    `).join('');

    listEl.querySelectorAll('.im-room-item').forEach((el) => {
      el.addEventListener('click', () => {
        state.activeRoomId = el.dataset.rid;
        loadRooms(true);
        loadActiveRoomMessages();
      });
    });

    if (!keepActive || !state.rooms.some((r) => r.id === state.activeRoomId)) {
      state.activeRoomId = state.rooms[0] ? state.rooms[0].id : 'grp:all-team';
    }
    loadActiveRoomMessages();
  }

  async function loadActiveRoomMessages() {
    const room = state.rooms.find((r) => r.id === state.activeRoomId);
    document.getElementById('deskRoomTitle').textContent = room ? room.title : '会话';
    document.getElementById('deskRoomSub').textContent = room && room.kind === 'group'
      ? '群聊支持同时 @多个员工 按顺序接力（如 @阿模 @阿闲）'
      : '1v1 私聊严格按当前账号隔离 · 对话含“记住”自动入经历';

    // Render quick @ mention pills
    const mbar = document.getElementById('deskMentionBar');
    mbar.innerHTML = state.employees.map((e) => `
      <button type="button" class="quick-pill" style="padding:3px 9px;font-size:11.5px;" onclick="AOC.insertMention('${esc(e.alias)}')">@${esc(e.alias)}</button>
    `).join('');

    const draft = localStorage.getItem('aoc.draft.' + state.activeRoomId) || '';
    const inp = document.getElementById('deskMsgInput');
    if (document.activeElement !== inp) inp.value = draft;

    const res = await api(`/api/im/messages?room_id=${encodeURIComponent(state.activeRoomId)}`);
    if (!res.ok) return;
    const scroll = document.getElementById('deskMsgsScroll');
    const nearBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 120;
    scroll.innerHTML = (res.messages || []).map((m) => {
      const cls = m.sender_type === 'human' ? 'is-human' : (m.sender_type === 'system' ? 'is-system' : 'is-agent');
      if (cls === 'is-system') return `<div class="msg-row is-system">${esc(m.content)}</div>`;
      return `
        <div class="msg-row ${cls}">
          <div class="msg-meta">
            <span>${esc(m.sender_badge || '')} <strong>${esc(m.sender_name)}</strong></span>
            <span>${esc(m.created_at)}</span>
            ${m.sender_type === 'agent' ? `<button type="button" class="btn btn-sm btn-ghost" style="height:22px;padding:0 6px;font-size:11px;" onclick="AOC.captureMsgEncounter('${esc(m.sender_id)}', '${esc(m.sender_name)}', '${esc(m.id)}')">🧠 记入经历</button>` : ''}
          </div>
          <div class="msg-bubble">${esc(m.content)}</div>
        </div>
      `;
    }).join('');
    if (nearBottom || scroll.scrollTop === 0) {
      scroll.scrollTop = scroll.scrollHeight;
    }
  }

  function insertMention(alias) {
    const inp = document.getElementById('deskMsgInput');
    inp.value = `${inp.value ? inp.value + ' ' : ''}@${alias} `;
    inp.focus();
  }

  async function sendDeskImMessage() {
    const inp = document.getElementById('deskMsgInput');
    const text = inp.value.trim();
    if (!text || !state.activeRoomId) return;
    const btn = document.getElementById('deskSendBtn');
    btn.disabled = true;
    const res = await api('/api/im/send', { method: 'POST', body: { room_id: state.activeRoomId, content: text } });
    btn.disabled = false;
    if (!res.ok) return toast(res.error || '发送失败');
    inp.value = '';
    localStorage.removeItem('aoc.draft.' + state.activeRoomId);
    if (res.captured_encounters && res.captured_encounters.length) {
      toast('已自动捕获为员工 Gherkin 经历');
    }
    await loadRooms(true);
    await loadActiveRoomMessages();
    document.getElementById('deskMsgsScroll').scrollTop = document.getElementById('deskMsgsScroll').scrollHeight;
  }

  async function captureMsgEncounter(agentId, agentName, msgId) {
    const note = prompt(`将这条对话经验记入「${agentName}」的 Gherkin 经历流水：`, '本次输出做法值得沉淀，后续同类场景复用');
    if (!note) return;
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}/encounters`, {
      method: 'POST',
      body: { title: '对话经验收藏', raw_text: note, source_type: 'manual_bookmark' },
    });
    if (res.ok) toast('已写入员工 Encounter 经历流水');
  }

  async function loadTickets() {
    const res = await api('/api/tickets');
    if (!res.ok) return;
    state.tickets = res.tickets || [];
    const el = document.getElementById('deskTicketsList');
    if (!state.tickets.length) {
      el.innerHTML = '<div class="bento-card muted">暂无跨岗交接工单，点击右上角「+ 发起交接工单」给员工派单。</div>';
      return;
    }
    el.innerHTML = state.tickets.map((t) => {
      const bCls = t.status === 'awaiting_human' ? 'badge-amber' : (t.status === 'in_progress' ? 'badge-blue' : 'badge-green');
      return `
        <div class="bento-card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
            <div>
              <span class="badge-soft ${bCls}">${esc(t.status_label)}</span>
              <span class="muted num" style="font-size:12px;margin-left:6px;">${esc(t.short_code)}</span>
              <h3 style="margin:6px 0 4px;font-size:15px;">${esc(t.title)}</h3>
            </div>
            <span class="badge-soft">接收：${esc(t.to_agent_name)}</span>
          </div>
          <p style="margin:6px 0 10px;font-size:13px;color:var(--text-2);">${esc(t.detail)}</p>
          <div class="muted" style="font-size:12px;margin-bottom:10px;">
            发起人：${esc(t.from_actor)} · 返工次数：<span class="num">${t.rework_count}</span> · 更新：${esc(t.updated_at)}
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            ${t.status !== 'completed' ? `<button type="button" class="btn btn-sm btn-primary" onclick="AOC.actTicket('${esc(t.id)}','approve_complete')">✓ 确认通过结单</button>` : ''}
            ${t.status !== 'completed' ? `<button type="button" class="btn btn-sm btn-danger" onclick="AOC.reworkTicket('${esc(t.id)}')">↩ 打回返工（沉淀教训）</button>` : ''}
          </div>
        </div>
      `;
    }).join('');
  }

  async function actTicket(id, action, note = '') {
    const res = await api(`/api/tickets/${encodeURIComponent(id)}/action`, { method: 'POST', body: { action, note } });
    if (res.ok) {
      toast(res.captured_encounter ? '已打回返工，并自动写入员工 Gherkin 教训' : '工单状态已更新');
      loadTickets();
      loadAllMeta();
    }
  }

  function reworkTicket(id) {
    const reason = prompt('请输入打回返工原因（将自动作为一条纠偏经历记入该员工记忆）：');
    if (reason === null) return;
    actTicket(id, 'rework', reason || '需进一步完善核对');
  }

  function openNewGroupModal() {
    openModal(`
      <h3 style="margin:0 0 12px;">+ 新建多员工协作群</h3>
      <form id="newGrpForm" style="display:flex;flex-direction:column;gap:12px;">
        <input id="ngTitle" class="inp" placeholder="群名称（例如：车载改装品上架专班）" required />
        <div>
          <div class="muted" style="font-size:12px;margin-bottom:6px;">选择加入群聊的数字员工：</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            ${state.employees.map((e) => `<label style="display:inline-flex;align-items:center;gap:4px;padding:5px 10px;border:1px solid var(--hairline);border-radius:8px;font-size:12.5px;"><input type="checkbox" name="m" value="${esc(e.id)}" checked /> ${esc(e.badge_icon)} ${esc(e.alias)}</label>`).join('')}
          </div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary">创建群聊</button>
        </div>
      </form>
    `);
    document.getElementById('newGrpForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const title = document.getElementById('ngTitle').value.trim();
      const members = Array.from(document.querySelectorAll('#newGrpForm input[name="m"]:checked')).map((x) => x.value);
      const res = await api('/api/im/groups', { method: 'POST', body: { title, members } });
      if (res.ok) {
        closeModal();
        state.activeRoomId = res.room.id;
        loadRooms(true);
      }
    });
  }

  function openNewTicketModal() {
    openModal(`
      <h3 style="margin:0 0 12px;">+ 发起跨岗交接工单</h3>
      <form id="newTktForm" style="display:flex;flex-direction:column;gap:12px;">
        <input id="ntTitle" class="inp" placeholder="工单标题（例如：审核新款支架闲鱼上架详情页）" required />
        <div>
          <label class="muted" style="font-size:12px;">接收负责员工</label>
          <select id="ntTo" class="inp">
            ${state.employees.map((e) => `<option value="${esc(e.id)}">${esc(e.badge_icon)} ${esc(e.alias)} · ${esc(e.title)}</option>`).join('')}
          </select>
        </div>
        <textarea id="ntDetail" class="textarea" rows="3" placeholder="具体交接要求与验收标准..." required></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary">提交工单</button>
        </div>
      </form>
    `);
    document.getElementById('newTktForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const res = await api('/api/tickets', {
        method: 'POST',
        body: {
          title: document.getElementById('ntTitle').value.trim(),
          to_agent: document.getElementById('ntTo').value,
          detail: document.getElementById('ntDetail').value.trim(),
        },
      });
      if (res.ok) {
        closeModal();
        toast('交接工单已创建');
        loadTickets();
        loadAllMeta();
      }
    });
  }

  /* ==================== Cyber Office ==================== */
  async function refreshOfficeSnapshot() {
    const res = await api('/api/office/snapshot');
    if (!res.ok) return;
    state.officeSnap = res;
    if (state.officeStage) state.officeStage.updateSnapshot(res);

    const rEl = document.getElementById('officeRosterList');
    if (rEl) {
      rEl.innerHTML = (res.employees || []).map((e) => `
        <div style="display:flex;align-items:center;justify-content:space-between;padding:8px 10px;border-radius:10px;background:var(--bg);cursor:pointer;" onclick="AOC.openBadgeById('${esc(e.id)}')">
          <div>
            <strong>${esc(e.badge_icon)} ${esc(e.alias)}</strong> <span class="muted" style="font-size:12px;">${esc(e.title)}</span>
          </div>
          <span class="badge-soft ${e.state === 'approval' ? 'badge-amber' : (e.state === 'busy' ? 'badge-blue' : '')}">${esc(e.state_label)}</span>
        </div>
      `).join('');
    }
    const fEl = document.getElementById('officeLoungeFeed');
    if (fEl) {
      const dlgs = res.lounge_dialogues || [];
      fEl.innerHTML = dlgs.length
        ? dlgs.slice(0, 2).map((d) => `
            <div style="padding:10px 12px;border-radius:12px;background:var(--bg);">
              <div style="font-weight:600;font-size:13px;margin-bottom:6px;">☕ ${esc(d.topic)} <span class="muted" style="font-weight:400;font-size:11.5px;">(${esc(d.created_at)})</span></div>
              ${(d.turns || []).map((t) => `<div style="font-size:12.5px;margin-bottom:3px;"><strong>${esc(t.alias)}：</strong>${esc(t.text)}</div>`).join('')}
            </div>
          `).join('')
        : '<div class="muted" style="font-size:13px;">点击上方「☕ 茶水间开聊一次」即可看同事们聚在茶水间自然碰头。</div>';
    }
  }

  function ensureOfficeStage() {
    const canvas = document.getElementById('officeMainCanvas');
    if (!canvas || !window.AOC_PIXEL_OFFICE) return;
    if (!state.officeStage) {
      state.officeStage = new window.AOC_PIXEL_OFFICE.PixelOfficeStage(canvas, {
        onSelect: (actor) => openActorBadgeModal(actor),
      });
      state.officeStage.start();
    }
    if (state.officeSnap) state.officeStage.updateSnapshot(state.officeSnap);
  }

  function openBadgeById(id) {
    const emp = state.employees.find((x) => x.id === id);
    if (emp) openActorBadgeModal(Object.assign({ kind: 'agent', department: emp.department_name }, emp));
  }

  function openActorBadgeModal(actor) {
    if (actor.kind === 'human') {
      openModal(`
        <div style="display:flex;gap:16px;align-items:center;">
          <canvas id="empBadgeAvatarCanvas" width="64" height="72" style="width:64px;height:72px;image-rendering:pixelated;background:var(--bg);border-radius:12px;padding:4px;"></canvas>
          <div>
            <span class="badge-soft badge-green">主理人</span>
            <h3 style="margin:4px 0;">${esc(actor.alias)}</h3>
            <div class="muted" style="font-size:13px;">当前状态：${esc(actor.presence_label || '在办公室')}</div>
          </div>
        </div>
      `);
    } else {
      openModal(`
        <div style="display:flex;gap:16px;align-items:flex-start;">
          <canvas id="empBadgeAvatarCanvas" width="64" height="72" style="width:64px;height:72px;image-rendering:pixelated;background:var(--bg);border-radius:14px;border:1px solid var(--hairline);flex-shrink:0;"></canvas>
          <div style="flex:1;min-width:0;">
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <span class="badge-soft">${esc(actor.department || '')}</span>
              <span class="badge-soft badge-blue num">记忆 ${esc(actor.memory_count)} 条</span>
            </div>
            <h3 style="margin:6px 0 2px;">${esc(actor.badge_icon || '')} ${esc(actor.alias)}（${esc(actor.real_name || actor.alias)}）</h3>
            <div class="muted" style="font-size:13px;">${esc(actor.title)}</div>
          </div>
        </div>
        <div style="margin-top:14px;padding:12px;border-radius:12px;background:var(--bg);font-size:13px;">
          <strong>职责范围：</strong>${esc(actor.duties)}
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal();AOC.jumpToEmpMemory('${esc(actor.id)}')">🧠 看 Gherkin 记忆</button>
          <button type="button" class="btn btn-primary" onclick="AOC.closeModal();AOC.openDmWith('${esc(actor.id)}')">💬 发起私聊</button>
        </div>
      `);
    }
    const c = document.getElementById('empBadgeAvatarCanvas');
    if (c && window.AOC_PIXEL_OFFICE) {
      window.AOC_PIXEL_OFFICE.renderPortrait(c, actor.avatar_genes || actor.genes || {});
    }
  }

  function openDmWith(agentId) {
    state.activeRoomId = `dm:${state.user.username}:${agentId}`;
    switchTab('chatroom');
  }

  function jumpToEmpMemory(agentId) {
    state.memAgentId = agentId;
    switchTab('memory');
  }

  /* ==================== Workforce & Digital Talent Market ==================== */
  function renderMarket() {
    const items = state.market.filter((t) => !t.boot_core);
    const cats = ['all'].concat(Array.from(new Set(items.map((x) => x.category))));
    document.getElementById('marketCatPills').innerHTML = cats.map((c) => `
      <button type="button" class="quick-pill ${state.marketCat === c ? 'badge-blue' : ''}" onclick="AOC.setMarketCat('${esc(c)}')">
        ${c === 'all' ? '全部模板 (' + items.length + ')' : esc(c)}
      </button>
    `).join('');

    const visible = state.marketCat === 'all' ? items : items.filter((x) => x.category === state.marketCat);
    document.getElementById('marketGrid').innerHTML = visible.map((t) => `
      <div class="bento-card" style="display:flex;flex-direction:column;justify-content:space-between;gap:12px;">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
            <div>
              <span class="badge-soft">${esc(t.category)}</span>
              <h3 style="margin:8px 0 2px;font-size:16px;">${esc(t.badge_icon)} ${esc(t.alias)}（${esc(t.real_name)}）</h3>
              <div style="font-size:12.5px;color:var(--accent);font-weight:600;">${esc(t.title)}</div>
            </div>
            <span class="badge-soft ${t.onboarded ? 'badge-green' : ''}">${t.onboarded ? '✓ 已上岗' : '可一键上岗'}</span>
          </div>
          <p class="muted" style="font-size:12.5px;margin:10px 0 6px;">${esc(t.tagline)}</p>
          <div class="muted" style="font-size:11.5px;">预装 <strong class="num">${t.memory_seed_count}</strong> 条 Gherkin 专业认知记忆</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;">
          ${t.onboarded
            ? `<button type="button" class="btn btn-sm btn-tonal" style="flex:1;" onclick="AOC.openDmWithAlias('${esc(t.alias)}')">💬 去聊天</button>`
            : `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.onboardMarket('${esc(t.template_key)}')">⚡ 一键上岗</button>`
          }
          <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.previewMarketTemplate('${esc(t.template_key)}')">详情</button>
        </div>
      </div>
    `).join('');
  }

  function setMarketCat(cat) {
    state.marketCat = cat;
    renderMarket();
  }

  async function onboardMarket(templateKey) {
    const res = await api('/api/market/onboard', { method: 'POST', body: { template_key: templateKey } });
    if (!res.ok) return toast(res.error || '上岗失败');
    toast(`「${res.employee.alias}」已入驻赛博办公室并向你打招呼！`);
    await loadAllMeta();
  }

  function openDmWithAlias(alias) {
    const emp = state.employees.find((e) => e.alias === alias);
    if (emp) openDmWith(emp.id);
  }

  function previewMarketTemplate(tkey) {
    const t = state.market.find((x) => x.template_key === tkey);
    if (!t) return;
    openModal(`
      <h3 style="margin:0 0 4px;">${esc(t.badge_icon)} ${esc(t.alias)}（${esc(t.real_name)}）· ${esc(t.title)}</h3>
      <div class="muted" style="font-size:12.5px;margin-bottom:12px;">部门：${esc(t.department)} · 分类：${esc(t.category)}</div>
      <div style="font-size:13px;margin-bottom:8px;"><strong>职业灵魂锚点：</strong>${esc(t.soul_anchor)}</div>
      <div style="font-size:13px;margin-bottom:8px;"><strong>职责：</strong>${esc(t.duties)}</div>
      <div style="font-size:13px;margin-bottom:12px;color:var(--red);"><strong>红线：</strong>${esc(t.red_lines)}</div>
      <div style="font-weight:600;font-size:13px;margin-bottom:6px;">预装 Gherkin 记忆包：</div>
      ${(t.memories || []).map((m) => `<pre class="gherkin-pre">${esc(m.gherkin)}</pre>`).join('')}
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
        ${t.onboarded ? '' : `<button type="button" class="btn btn-primary" onclick="AOC.closeModal();AOC.onboardMarket('${esc(t.template_key)}')">⚡ 一键上岗</button>`}
      </div>
    `);
  }

  function renderRoster() {
    document.getElementById('rosterGrid').innerHTML = state.employees.map((e) => `
      <div class="bento-card" style="display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="badge-soft">${esc(e.department_name)}</span>
            <span class="badge-soft badge-blue num">${e.memory_count} 条记忆</span>
          </div>
          <h3 style="margin:8px 0 2px;font-size:16px;">${esc(e.badge_icon)} ${esc(e.alias)}（${esc(e.real_name)}）</h3>
          <div class="muted" style="font-size:12.5px;">${esc(e.title)}</div>
          <p style="font-size:12.5px;color:var(--text-2);margin:8px 0 0;">${esc(e.duties)}</p>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openDmWith('${esc(e.id)}')">💬 对话</button>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.jumpToEmpMemory('${esc(e.id)}')">🧠 记忆</button>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.exportTemplate('${esc(e.id)}')">📤 导出模板</button>
          ${['阿秘','阿招'].includes(e.alias) ? '' : `<button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.archiveEmp('${esc(e.id)}','${esc(e.alias)}')">卸岗</button>`}
        </div>
      </div>
    `).join('');
  }

  async function submitRecruitForm(e) {
    e.preventDefault();
    const res = await api('/api/workforce/recruit', {
      method: 'POST',
      body: {
        alias: document.getElementById('recAlias').value.trim(),
        real_name: document.getElementById('recRealName').value.trim(),
        title: document.getElementById('recTitle').value.trim(),
        department: document.getElementById('recDept').value.trim(),
        seat_zone: document.getElementById('recZone').value,
        goal: document.getElementById('recGoal').value.trim(),
        deliverables: document.getElementById('recDeliverables').value.trim(),
        route_keywords: document.getElementById('recKeywords').value.trim(),
        red_lines: document.getElementById('recRedLines').value.trim(),
        use_llm_polish: document.getElementById('recUseLlm').checked,
      },
    });
    if (!res.ok) return toast(res.error || '建岗失败');
    toast(`新员工「${res.employee.alias}」已建岗落座！`);
    e.target.reset();
    await loadAllMeta();
    document.querySelector('#wfSubSeg .seg-btn[data-sub="roster"]').click();
  }

  async function exportTemplate(agentId) {
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}/export-template`);
    if (!res.ok) return;
    const jsonStr = JSON.stringify(res.template, null, 2);
    openModal(`
      <h3 style="margin:0 0 8px;">📤 导出可复用岗位模板 (.json)</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 10px;">包含角色人设与已沉淀的 Gherkin 记忆，可分享给其他使用 AgentOffice Core 的朋友导入。</p>
      <textarea id="expTplJson" class="textarea" rows="12" style="font-family:var(--font-mono);font-size:12px;">${esc(jsonStr)}</textarea>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
        <button type="button" class="btn btn-primary" onclick="navigator.clipboard && navigator.clipboard.writeText(document.getElementById('expTplJson').value);AOC.toast('已复制到剪贴板')">复制 JSON</button>
      </div>
    `);
  }

  function openImportTemplateModal() {
    openModal(`
      <h3 style="margin:0 0 8px;">📥 导入岗位模板 JSON 一键上岗</h3>
      <textarea id="impTplJson" class="textarea" rows="10" placeholder="粘贴他人导出的岗位模板 JSON..."></textarea>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
        <button type="button" class="btn btn-primary" onclick="AOC.submitImportTemplate()">导入并上岗</button>
      </div>
    `);
  }

  async function submitImportTemplate() {
    try {
      const parsed = JSON.parse(document.getElementById('impTplJson').value);
      const res = await api('/api/market/import', { method: 'POST', body: { template: parsed } });
      if (!res.ok) return toast(res.error || '导入失败');
      closeModal();
      toast(`已成功导入「${res.employee.alias}」`);
      loadAllMeta();
    } catch {
      toast('JSON 格式无效，请检查');
    }
  }

  async function archiveEmp(agentId, alias) {
    if (!confirm(`确定将「${alias}」卸岗归档吗？历史记忆与对话仍保留在库中。`)) return;
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}/archive`, { method: 'POST' });
    if (res.ok) {
      toast(`已将「${alias}」卸岗`);
      loadAllMeta();
    }
  }

  /* ==================== Gherkin Memory & Approvals ==================== */
  function populateMemAgentSelect() {
    const sel = document.getElementById('memAgentSelect');
    if (!sel) return;
    sel.innerHTML = state.employees.map((e) => `<option value="${esc(e.id)}">${esc(e.badge_icon)} ${esc(e.alias)} (${e.memory_count})</option>`).join('');
    if (!state.memAgentId || !state.employees.some((e) => e.id === state.memAgentId)) {
      state.memAgentId = state.employees[0] ? state.employees[0].id : '';
    }
    sel.value = state.memAgentId;
  }

  async function loadAgentMemoryView() {
    if (!state.memAgentId) return;
    const res = await api(`/api/employees/${encodeURIComponent(state.memAgentId)}/memories`);
    if (!res.ok) return;
    const edgesEl = document.getElementById('memEdgesBox');
    edgesEl.innerHTML = (res.edges || []).slice(0, 12).map((ed) => `
      <span class="badge-soft">${esc(ed.concept_a)} ↔ ${esc(ed.concept_b)} <span class="num">${Number(ed.weight).toFixed(1)}</span></span>
    `).join('') || '<span class="muted" style="font-size:12px;">暂无概念关联网边</span>';

    const listEl = document.getElementById('memListContainer');
    const mems = res.memories || [];
    listEl.innerHTML = mems.map((m) => `
      <div style="padding:12px;border-radius:12px;border:1px solid var(--hairline);background:#fff;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
          <div>
            <span class="badge-soft ${m.tier === 'principle' ? 'badge-blue' : ''}">${esc(m.tier_label)}</span>
            <span class="badge-soft">${esc(m.origin_label)}</span>
            <strong style="margin-left:4px;">${esc(m.title)}</strong>
          </div>
          <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.deleteMemory('${esc(m.id)}')">停用</button>
        </div>
        <pre class="gherkin-pre">${esc(m.gherkin_text)}</pre>
      </div>
    `).join('') || '<div class="muted">暂无记忆条目</div>';

    const encEl = document.getElementById('encounterListContainer');
    const encs = res.encounters || [];
    encEl.innerHTML = encs.slice(0, 8).map((en) => `
      <div style="padding:9px 11px;border-radius:10px;background:var(--bg);font-size:12.5px;">
        <div style="display:flex;justify-content:space-between;gap:6px;">
          <strong>${esc(en.title)}</strong>
          <span class="badge-soft ${en.consumed_by_id ? 'badge-green' : 'badge-amber'}">${en.consumed_by_id ? '已蒸馏' : '待整理'}</span>
        </div>
        <div class="muted" style="font-size:11.5px;margin-top:3px;">${esc(en.created_at)}</div>
      </div>
    `).join('') || '<div class="muted" style="font-size:12.5px;">暂无新增工作经历</div>';
  }

  function openAddMemoryModal() {
    openModal(`
      <h3 style="margin:0 0 10px;">+ 新增 Gherkin 认知记忆</h3>
      <form id="addMemForm" style="display:flex;flex-direction:column;gap:10px;">
        <select id="amTier" class="inp">
          <option value="procedure">标准做法 (Procedure)</option>
          <option value="principle">核心原则 (Principle)</option>
          <option value="experience">经验洞察 (Experience)</option>
        </select>
        <input id="amTitle" class="inp" placeholder="记忆标题" required />
        <textarea id="amContent" class="textarea" rows="5" placeholder="可直接写 Gherkin (Feature/Scenario/Given/When/Then) 或直接写自然语言规则（系统自动转 Gherkin）" required></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary">保存记忆</button>
        </div>
      </form>
    `);
    document.getElementById('addMemForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const res = await api(`/api/employees/${encodeURIComponent(state.memAgentId)}/memories`, {
        method: 'POST',
        body: {
          tier: document.getElementById('amTier').value,
          title: document.getElementById('amTitle').value.trim(),
          content: document.getElementById('amContent').value.trim(),
        },
      });
      closeModal();
      if (res.queued_for_approval) {
        toast('命中高危边界，已提交至右侧审批台等待确认');
      } else if (res.ok) {
        toast('已写入 Gherkin 记忆');
      }
      loadAgentMemoryView();
      loadApprovals();
      loadAllMeta();
    });
  }

  async function deleteMemory(memId) {
    const res = await api(`/api/employees/${encodeURIComponent(state.memAgentId)}/memories/${encodeURIComponent(memId)}/deactivate`, { method: 'POST' });
    if (res.queued_for_approval) {
      toast('岗位原型种子记忆禁止直接遗忘，已送入审批台');
    } else if (res.ok) {
      toast('记忆已停用');
    }
    loadAgentMemoryView();
    loadApprovals();
    loadAllMeta();
  }

  async function loadApprovals() {
    const res = await api('/api/approvals');
    if (!res.ok) return;
    const el = document.getElementById('approvalListContainer');
    const list = res.items || [];
    el.innerHTML = list.length ? list.map((a) => `
      <div style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
          <span class="badge-soft ${a.status === 'pending' ? 'badge-amber' : (a.status === 'approved' ? 'badge-green' : '')}">${esc(a.status)}</span>
          <span class="muted" style="font-size:11.5px;">${esc(a.created_at)}</span>
        </div>
        <div style="font-weight:600;font-size:13px;margin:6px 0;">${esc(a.summary)}</div>
        ${a.status === 'pending' ? `
          <div style="display:flex;gap:8px;">
            <button type="button" class="btn btn-sm btn-primary" onclick="AOC.decideApproval('${esc(a.id)}','approve')">批准生效</button>
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.decideApproval('${esc(a.id)}','reject')">驳回</button>
          </div>
        ` : ''}
      </div>
    `).join('') : '<div class="muted" style="font-size:12.5px;">暂无待审批的高危记忆变更</div>';
  }

  async function decideApproval(id, decision) {
    const res = await api(`/api/approvals/${encodeURIComponent(id)}/decide`, { method: 'POST', body: { decision } });
    if (res.ok) {
      toast(decision === 'approve' ? '已批准并生效' : '已驳回请求');
      loadApprovals();
      loadAgentMemoryView();
      loadAllMeta();
    }
  }

  /* ==================== Settings & LLM Config ==================== */
  function toggleKeyDrawer() {
    document.getElementById('llmKeyDrawer').classList.toggle('hidden');
  }

  function renderLlmSettings() {
    const cfg = state.llmConfig;
    if (!cfg) return;
    const provs = cfg.providers || [];
    const pSel = document.getElementById('slotPrimaryProvider');
    const fSel = document.getElementById('slotFastProvider');
    const optsHtml = provs.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
    pSel.innerHTML = optsHtml;
    fSel.innerHTML = optsHtml;
    pSel.value = cfg.primary_slot.provider;
    document.getElementById('slotPrimaryModel').value = cfg.primary_slot.model;
    fSel.value = cfg.fast_slot.provider;
    document.getElementById('slotFastModel').value = cfg.fast_slot.model;

    document.getElementById('llmProvidersGrid').innerHTML = provs.map((p) => `
      <div class="bento-card" style="padding:14px 16px;background:var(--bg);" data-pid="${esc(p.id)}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
          <div>
            <strong>${esc(p.name)}</strong>
            <span class="badge-soft ${p.configured ? 'badge-green' : ''}" style="margin-left:4px;">${p.configured ? '已配置' : esc(p.badge)}</span>
          </div>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.testProvider('${esc(p.id)}')">⚡ 测试连通</button>
        </div>
        <div style="display:flex;flex-direction:column;gap:7px;">
          <input class="inp llm-url" placeholder="Base URL" value="${esc(p.base_url)}" style="height:34px;font-size:12.5px;" />
          <input class="inp llm-key" type="password" autocomplete="new-password" placeholder="${p.has_key ? '已保存 ' + esc(p.api_key_masked) + '（留空保持不变）' : '填入 API Key'}" style="height:34px;font-size:12.5px;" />
          <div style="display:flex;gap:6px;">
            <input class="inp llm-pm" placeholder="主力模型" value="${esc(p.primary_model)}" style="height:34px;font-size:12.5px;" />
            <input class="inp llm-fm" placeholder="轻量模型" value="${esc(p.fast_model)}" style="height:34px;font-size:12.5px;" />
          </div>
          <div class="muted" style="font-size:11.5px;">${esc(p.doc_hint)}</div>
          <div class="llm-test-res muted" style="font-size:12px;"></div>
        </div>
      </div>
    `).join('');
  }

  async function saveLlmConfig() {
    const providers = {};
    document.querySelectorAll('#llmProvidersGrid [data-pid]').forEach((card) => {
      const pid = card.dataset.pid;
      const keyVal = card.querySelector('.llm-key').value.trim();
      providers[pid] = {
        enabled: true,
        base_url: card.querySelector('.llm-url').value.trim(),
        primary_model: card.querySelector('.llm-pm').value.trim(),
        fast_model: card.querySelector('.llm-fm').value.trim(),
      };
      if (keyVal) providers[pid].api_key = keyVal;
    });
    const res = await api('/api/llm/config', {
      method: 'POST',
      body: {
        primary_slot: {
          provider: document.getElementById('slotPrimaryProvider').value,
          model: document.getElementById('slotPrimaryModel').value.trim(),
        },
        fast_slot: {
          provider: document.getElementById('slotFastProvider').value,
          model: document.getElementById('slotFastModel').value.trim(),
        },
        providers,
      },
    });
    if (res.ok) {
      toast('国内大模型配置已安全保存');
      await loadAllMeta();
    } else {
      toast(res.error || '保存失败');
    }
  }

  async function testProvider(pid) {
    const card = document.querySelector(`#llmProvidersGrid [data-pid="${pid}"]`);
    const out = card.querySelector('.llm-test-res');
    out.textContent = '正在发送探针请求测试连通性...';
    out.style.color = 'var(--text-2)';
    const res = await api('/api/llm/test', {
      method: 'POST',
      body: {
        provider: pid,
        base_url: card.querySelector('.llm-url').value.trim(),
        api_key: card.querySelector('.llm-key').value.trim(),
        model: card.querySelector('.llm-pm').value.trim(),
      },
    });
    if (res.ok) {
      out.textContent = `✓ 连通成功 (${res.latency_ms}ms) · 模型 ${res.model} · 返回: ${res.reply}`;
      out.style.color = 'var(--green)';
    } else {
      out.textContent = `✕ 连通失败: ${res.error}`;
      out.style.color = 'var(--red)';
    }
  }

  function populateSysSettings() {
    document.getElementById('setStudioName').value = state.settings.studio_name || '我的数字工作室';
    document.getElementById('setDisplayName').value = (state.user && state.user.display_name) || '工作室主理人';
    document.getElementById('setLoungeMode').value = state.settings.lounge_mode || 'manual';
  }

  async function saveSysSettings(e) {
    e.preventDefault();
    const res = await api('/api/settings', {
      method: 'POST',
      body: {
        studio_name: document.getElementById('setStudioName').value.trim(),
        display_name: document.getElementById('setDisplayName').value.trim(),
        lounge_mode: document.getElementById('setLoungeMode').value,
      },
    });
    if (res.ok) {
      toast('系统设置已保存');
      await loadAllMeta();
      document.getElementById('heroDisplayName').textContent = document.getElementById('setDisplayName').value.trim();
    }
  }

  async function changePwd(e) {
    e.preventDefault();
    const res = await api('/api/auth/password', {
      method: 'POST',
      body: {
        old_password: document.getElementById('pwdOld').value,
        new_password: document.getElementById('pwdNew').value,
      },
    });
    if (res.ok) {
      toast('密码已修改');
      e.target.reset();
      if (state.user) state.user.must_change_pwd = false;
      updateCompactWarnBar();
      loadAllMeta();
    } else {
      toast(res.error || '修改失败');
    }
  }

  /* ==================== Onboarding Checklist & 4-Step Wizard ==================== */
  function updateCompactWarnBar() {
    const bar = document.getElementById('compactWarnBar');
    const txt = document.getElementById('compactWarnText');
    if (!bar || !txt) return;
    const needPwd = state.user && state.user.must_change_pwd;
    const needLlm = state.llmConfig && !state.llmConfig.any_configured;
    if (!needPwd && !needLlm) {
      bar.classList.add('hidden');
      return;
    }
    const parts = [];
    if (needPwd) parts.push('修改初始密码 admin123');
    if (needLlm) parts.push('填入 DeepSeek / 豆包等国内大模型 API Key');
    txt.textContent = `待办提醒：建议完成 ${parts.join('、')}，解锁完整体验。`;
    bar.classList.remove('hidden');
  }

  function renderOnboardingCard() {
    const card = document.getElementById('homeOnboardingCard');
    const prog = state.onboardingProgress;
    if (!card || !prog) return;
    const dismissed = state.settings.onboarding_checklist_dismissed === '1';
    if (dismissed || prog.done_count >= 4) {
      card.classList.add('hidden');
      return;
    }
    card.classList.remove('hidden');
    document.getElementById('obProgText').textContent = `${prog.done_count}/4`;
    document.getElementById('obBarFill').style.width = `${(prog.done_count / 4) * 100}%`;

    const items = [
      { done: prog.step_profile, label: '1. 命名工作室 & 改密', step: 1 },
      { done: prog.step_llm, label: '2. 接通国内大模型 Key', step: 2 },
      { done: prog.step_hire, label: '3. 人才市场招入员工', step: 3 },
      { done: prog.step_chat, label: '4. 发出第一条工作指令', step: 4 },
    ];
    document.getElementById('obStepPills').innerHTML = items.map((it) => `
      <button type="button" class="ob-pill ${it.done ? 'is-done' : ''}" onclick="AOC.openOnboardingWizard(${it.step})">
        <span>${it.done ? '✓' : '○'}</span>
        <span>${esc(it.label)}</span>
      </button>
    `).join('');
  }

  async function dismissChecklist() {
    document.getElementById('homeOnboardingCard').classList.add('hidden');
    await api('/api/settings', { method: 'POST', body: { onboarding_checklist_dismissed: '1' } });
    if (state.settings) state.settings.onboarding_checklist_dismissed = '1';
  }

  function deferOnboarding() {
    sessionStorage.setItem('aoc_wiz_deferred', '1');
    closeModal();
  }

  function openOnboardingWizard(step = 1) {
    state.wizardStep = Math.max(1, Math.min(4, Number(step) || 1));
    if (state.wizardStep === 3 && state.wizardSelectedTemplates.size === 0) {
      state.market.filter((t) => !t.boot_core && !t.onboarded).slice(0, 3).forEach((t) => {
        state.wizardSelectedTemplates.add(t.template_key);
      });
    }
    renderWizardStep();
  }

  function renderWizardStep() {
    const s = state.wizardStep;
    const stepLabels = [
      { n: 1, t: '工作室与改密' },
      { n: 2, t: '国内大模型' },
      { n: 3, t: '人才市场招人' },
      { n: 4, t: '四端玩法指南' },
    ];
    const headerHtml = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <div>
          <h3 style="margin:0;font-size:18px;">🧭 数字员工办公室 · 新手开箱向导</h3>
          <div class="muted" style="font-size:12px;margin-top:2px;">只需 2 分钟完成基础配置，随时可从左侧栏重新打开</div>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.deferOnboarding()">暂缓</button>
      </div>
      <div class="wiz-steps">
        ${stepLabels.map((x) => `
          <div class="wiz-step ${s === x.n ? 'is-active' : (s > x.n ? 'is-done' : '')}" onclick="AOC.openOnboardingWizard(${x.n})">
            <span class="num">${s > x.n ? '✓' : x.n}</span>
            <span>${esc(x.t)}</span>
          </div>
        `).join('')}
      </div>
    `;

    let bodyHtml = '';
    if (s === 1) {
      const sname = state.settings.studio_name || '我的数字工作室';
      const dname = (state.user && state.user.display_name) || '工作室主理人';
      const mustPwd = state.user && state.user.must_change_pwd;
      bodyHtml = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div>
            <label class="muted" style="font-size:12px;">给你的数字工作室起个名字</label>
            <input id="wizStudioName" class="inp" value="${esc(sname)}" placeholder="例如：XX 创新工坊" />
          </div>
          <div>
            <label class="muted" style="font-size:12px;">你的主理人称呼（员工和驾驶舱都会显示这个名字）</label>
            <input id="wizDisplayName" class="inp" value="${esc(dname)}" placeholder="例如：李工 / 店长" />
          </div>
          <div style="padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--hairline);">
            <div style="font-weight:600;font-size:13px;margin-bottom:6px;">🔒 修改默认密码（${mustPwd ? '当前仍为 admin123，强烈建议修改' : '已修改过密码，留空则保持不变'}）</div>
            <div class="cards-grid-2">
              <input id="wizOldPwd" type="password" class="inp" value="${mustPwd ? 'admin123' : ''}" placeholder="当前密码" />
              <input id="wizNewPwd" type="password" class="inp" placeholder="输入新密码（≥6位，留空跳过）" />
            </div>
          </div>
          <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:6px;">
            <button type="button" class="btn btn-tonal" onclick="AOC.openOnboardingWizard(2)">跳过这步 →</button>
            <button type="button" class="btn btn-primary" onclick="AOC.saveWizardStep1()">保存并下一步 →</button>
          </div>
        </div>
      `;
    } else if (s === 2) {
      const provs = (state.llmConfig && state.llmConfig.providers) || [];
      const curPid = (state.llmConfig && state.llmConfig.primary_slot && state.llmConfig.primary_slot.provider) || 'deepseek';
      const curP = provs.find((p) => p.id === curPid) || provs[0] || {};
      bodyHtml = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div>
            <label class="muted" style="font-size:12px;">选择常用国内大模型平台（也可在后台同时配多平台主/轻双模型）</label>
            <select id="wizLlmProvider" class="inp" onchange="AOC.onWizProviderChange(this.value)">
              ${provs.map((p) => `<option value="${esc(p.id)}" ${p.id === curPid ? 'selected' : ''}>${esc(p.name)} ${p.configured ? '（已配置）' : ''}</option>`).join('')}
            </select>
          </div>
          <div class="cards-grid-2">
            <div>
              <label class="muted" style="font-size:12px;">接口地址 Base URL</label>
              <input id="wizLlmUrl" class="inp" value="${esc(curP.base_url || '')}" />
            </div>
            <div>
              <label class="muted" style="font-size:12px;">推荐主力模型</label>
              <input id="wizLlmModel" class="inp" value="${esc(curP.primary_model || '')}" />
            </div>
          </div>
          <div>
            <label class="muted" style="font-size:12px;">填入 API Key（仅存在本机，不会上传第三方）</label>
            <div style="display:flex;gap:8px;">
              <input id="wizLlmKey" type="password" class="inp" placeholder="${curP.has_key ? '已保存 ' + esc(curP.api_key_masked) + '（留空保持不变）' : '粘贴你的 sk-... API Key'}" />
              <button type="button" class="btn btn-tonal" onclick="AOC.testWizardLlm()">⚡ 测试连通</button>
            </div>
            <div id="wizLlmHint" class="muted" style="font-size:12px;margin-top:6px;">${esc(curP.doc_hint || '')}</div>
          </div>
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:6px;">
            <button type="button" class="btn btn-ghost" onclick="AOC.openOnboardingWizard(1)">← 上一步</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn btn-tonal" onclick="AOC.openOnboardingWizard(3)">暂不填 Key，先逛下 →</button>
              <button type="button" class="btn btn-primary" onclick="AOC.saveWizardStep2()">保存模型并下一步 →</button>
            </div>
          </div>
        </div>
      `;
    } else if (s === 3) {
      const mkt = state.market.filter((t) => !t.boot_core);
      bodyHtml = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div style="padding:10px 12px;border-radius:10px;background:var(--bg);font-size:12.5px;">
            出厂已自带 <strong>📋 阿秘（运营秘书）+ 🧭 阿招（人力总监）+ 🛠️ 阿台（架构师）</strong>。下面可按需勾选第一批专职数字员工一键落座（以后随时在「人才市场」增减）：
          </div>
          <div class="wiz-role-grid">
            ${mkt.map((t) => {
              const checked = t.onboarded || state.wizardSelectedTemplates.has(t.template_key);
              return `
                <label class="wiz-role-pick ${checked ? 'is-selected' : ''}" onclick="AOC.toggleWizRole('${esc(t.template_key)}', ${!!t.onboarded}, this)">
                  <input type="checkbox" ${checked ? 'checked' : ''} ${t.onboarded ? 'disabled' : ''} style="margin-top:3px;" />
                  <div style="min-width:0;">
                    <div style="font-weight:700;font-size:13px;">${esc(t.badge_icon)} ${esc(t.alias)} · ${esc(t.title)} ${t.onboarded ? '<span class="badge-soft badge-green">已上岗</span>' : ''}</div>
                    <div class="muted" style="font-size:11.5px;margin-top:2px;">${esc(t.tagline)}</div>
                  </div>
                </label>
              `;
            }).join('')}
          </div>
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:6px;">
            <button type="button" class="btn btn-ghost" onclick="AOC.openOnboardingWizard(2)">← 上一步</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn btn-tonal" onclick="AOC.openOnboardingWizard(4)">跳过，先只用底座 3 人 →</button>
              <button type="button" class="btn btn-primary" onclick="AOC.saveWizardStep3()">⚡ 一键入职并下一步 →</button>
            </div>
          </div>
        </div>
      `;
    } else {
      bodyHtml = `
        <div style="display:flex;flex-direction:column;gap:12px;">
          <div class="wiz-guide-grid">
            <div style="padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--border);">
              <strong style="font-size:13.5px;">1. 三种派活 &amp; 多员工接力</strong>
              <p class="muted" style="font-size:12px;margin:6px 0 0;">首页直接找「阿秘」或点「智能分诊」；进「消息」可 1v1 独立私聊，或在群里输入 <code>@阿模 @阿闲 帮我评估...</code> 让两位员工顺序接力！</p>
            </div>
            <div style="padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--border);">
              <strong style="font-size:13.5px;">2. 说话就能长 Gherkin 记忆</strong>
              <p class="muted" style="font-size:12px;margin:6px 0 0;">对话里说「记住：…」或工单点「打回返工」，自动沉淀为员工的原始经历，在记忆页一键蒸馏为可检索的 Gherkin 原则与做法。</p>
            </div>
            <div style="padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--border);">
              <strong style="font-size:13.5px;">3. 电脑 + 手机四端协同</strong>
              <p class="muted" style="font-size:12px;margin:6px 0 0;">电脑用主台 <code>/</code> 与像素大屏 <code>/tv</code>；手机浏览器收藏 <code>/im</code>（微信式消息与招新）和 <code>/office</code>（口袋沙盘）。</p>
            </div>
            <div style="padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--border);">
              <strong style="font-size:13.5px;">4. 零侵入扩展自己业务模块</strong>
              <p class="muted" style="font-size:12px;margin:6px 0 0;">看仓库里的 <code>PLUGIN_DEV_GUIDE.md</code>，复制 <code>modules/quick_notes/</code> 就能长出自己的订单、SKU 或客户看板，不改核心代码。</p>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:8px;">
            <button type="button" class="btn btn-ghost" onclick="AOC.openOnboardingWizard(3)">← 上一步</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn btn-tonal" onclick="AOC.finishOnboarding('office')">🏢 完成并看办公室</button>
              <button type="button" class="btn btn-primary" onclick="AOC.finishOnboarding('chatroom')">💬 完成并开始对话</button>
            </div>
          </div>
        </div>
      `;
    }

    openModal(headerHtml + bodyHtml);
  }

  async function saveWizardStep1() {
    const sname = document.getElementById('wizStudioName').value.trim();
    const dname = document.getElementById('wizDisplayName').value.trim();
    const oldPwd = document.getElementById('wizOldPwd').value;
    const newPwd = document.getElementById('wizNewPwd').value;
    if (newPwd) {
      const pr = await api('/api/auth/password', { method: 'POST', body: { old_password: oldPwd, new_password: newPwd } });
      if (!pr.ok) return toast(pr.error || '改密失败，请检查当前密码');
      if (state.user) state.user.must_change_pwd = false;
    }
    await api('/api/settings', { method: 'POST', body: { studio_name: sname || '我的数字工作室', display_name: dname || '工作室主理人' } });
    if (dname) document.getElementById('heroDisplayName').textContent = dname;
    toast('工作室基础信息已保存');
    await loadAllMeta();
    openOnboardingWizard(2);
  }

  function onWizProviderChange(pid) {
    const provs = (state.llmConfig && state.llmConfig.providers) || [];
    const p = provs.find((x) => x.id === pid);
    if (!p) return;
    document.getElementById('wizLlmUrl').value = p.base_url || '';
    document.getElementById('wizLlmModel').value = p.primary_model || '';
    document.getElementById('wizLlmKey').placeholder = p.has_key ? `已保存 ${p.api_key_masked}（留空保持不变）` : '粘贴你的 sk-... API Key';
    document.getElementById('wizLlmHint').textContent = p.doc_hint || '';
  }

  async function testWizardLlm() {
    const pid = document.getElementById('wizLlmProvider').value;
    const url = document.getElementById('wizLlmUrl').value.trim();
    const key = document.getElementById('wizLlmKey').value.trim();
    const model = document.getElementById('wizLlmModel').value.trim();
    const hint = document.getElementById('wizLlmHint');
    hint.textContent = '正在测试模型连通性...';
    hint.style.color = 'var(--text-2)';
    const res = await api('/api/llm/test', { method: 'POST', body: { provider: pid, base_url: url, api_key: key, model } });
    if (res.ok) {
      hint.textContent = `✓ 连通成功 (${res.latency_ms}ms) · 模型 ${res.model}`;
      hint.style.color = 'var(--green)';
    } else {
      hint.textContent = `✕ 连通失败: ${res.error}`;
      hint.style.color = 'var(--red)';
    }
  }

  async function saveWizardStep2() {
    const pid = document.getElementById('wizLlmProvider').value;
    const url = document.getElementById('wizLlmUrl').value.trim();
    const key = document.getElementById('wizLlmKey').value.trim();
    const model = document.getElementById('wizLlmModel').value.trim();
    const provPayload = { enabled: true, base_url: url, primary_model: model };
    if (key) provPayload.api_key = key;
    const res = await api('/api/llm/config', {
      method: 'POST',
      body: {
        primary_slot: { provider: pid, model },
        providers: { [pid]: provPayload },
      },
    });
    if (res.ok) {
      toast('模型配置已保存');
      await loadAllMeta();
      openOnboardingWizard(3);
    }
  }

  function toggleWizRole(tkey, alreadyOnboarded, labelEl) {
    if (alreadyOnboarded) return;
    setTimeout(() => {
      const cb = labelEl.querySelector('input[type="checkbox"]');
      if (!cb) return;
      if (cb.checked) state.wizardSelectedTemplates.add(tkey);
      else state.wizardSelectedTemplates.delete(tkey);
      labelEl.classList.toggle('is-selected', cb.checked);
    }, 0);
  }

  async function saveWizardStep3() {
    const keys = Array.from(state.wizardSelectedTemplates);
    if (keys.length) {
      const res = await api('/api/market/onboard-batch', { method: 'POST', body: { template_keys: keys } });
      if (res.ok && res.count) {
        toast(`已成功招入 ${res.count} 位数字员工落座办公室！`);
      }
    }
    await loadAllMeta();
    openOnboardingWizard(4);
  }

  async function finishOnboarding(targetTab) {
    await api('/api/settings', { method: 'POST', body: { onboarding_completed: '1' } });
    if (state.settings) state.settings.onboarding_completed = '1';
    closeModal();
    await loadAllMeta();
    if (targetTab) switchTab(targetTab);
  }

  window.AOC = {
    switchTab,
    quickHomeAsk,
    insertMention,
    captureMsgEncounter,
    actTicket,
    reworkTicket,
    openNewGroupModal,
    openNewTicketModal,
    openBadgeById,
    openDmWith,
    openDmWithAlias,
    jumpToEmpMemory,
    setMarketCat,
    onboardMarket,
    previewMarketTemplate,
    exportTemplate,
    openImportTemplateModal,
    submitImportTemplate,
    archiveEmp,
    deleteMemory,
    decideApproval,
    toggleKeyDrawer,
    testProvider,
    openOnboardingWizard,
    dismissChecklist,
    deferOnboarding,
    saveWizardStep1,
    onWizProviderChange,
    testWizardLlm,
    saveWizardStep2,
    toggleWizRole,
    saveWizardStep3,
    finishOnboarding,
    closeModal,
    toast,
  };

  window.addEventListener('DOMContentLoaded', init);
})();
