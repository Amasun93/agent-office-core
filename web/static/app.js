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
    wizardSelectedPlugins: new Set(['meeting_notes', 'easy_ledger']),
    chatDraftObj: null,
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

    // Home ask (Enter sends, Shift+Enter newline, auto-resize)
    const homeInp = document.getElementById('homeAskInput');
    homeInp.addEventListener('input', () => {
      homeInp.style.height = 'auto';
      homeInp.style.height = Math.min(160, Math.max(48, homeInp.scrollHeight)) + 'px';
    });
    homeInp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendHomeAsk(false);
      }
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

    document.getElementById('chatRecruitForm').addEventListener('submit', submitChatRecruitPreview);
    document.getElementById('recruitForm').addEventListener('submit', submitRecruitForm);

    // Settings
    document.getElementById('saveLlmCfgBtn').addEventListener('click', saveLlmConfig);
    document.getElementById('sysSettingsForm').addEventListener('submit', saveSysSettings);
    document.getElementById('changePwdForm').addEventListener('submit', changePwd);
  }

  async function onAuthenticated(authData) {
    state.user = authData.user;
    document.getElementById('loginView').classList.add('hidden');
    document.getElementById('appShell').classList.remove('hidden');
    updateHeroTimeGreeting();
    document.getElementById('heroDisplayName').textContent = state.user.display_name || state.user.username;
    document.getElementById('topPresenceSelect').value = state.user.presence_status || 'office';
    const mcpEl = document.getElementById('mcpEndpointText');
    if (mcpEl) mcpEl.textContent = `POST ${location.origin}/mcp`;

    await loadAllMeta();
    startHomeSloganTyping(false);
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
      if (boot.plugins) state.plugins = boot.plugins;

      const sname = state.settings.studio_name || '我的数字工作室';
      document.getElementById('sideStudioName').textContent = sname;
      document.title = `${sname} · AgentOffice Core`;
      document.getElementById('navEmpCntBadge').textContent = String(state.employees.length);
      document.getElementById('kpiEmpCount').textContent = String(state.employees.length);
      document.getElementById('kpiTicketCount').textContent = String((boot.office && boot.office.stats && boot.office.stats.awaiting_tickets) || 0);
      document.getElementById('kpiMemoryCount').textContent = String((boot.office && boot.office.stats && boot.office.stats.total_memories) || 0);

      renderOnboardingCard();
      renderMarket();
      renderRoster();
    }
    if (pluginsRes.ok) {
      state.plugins = pluginsRes.plugins || [];
    }
    renderPluginNav();
    renderHomeWidgets();
    if (state.currentTab === 'plugins') renderPluginMarket();

    if (llmRes.ok) {
      state.llmConfig = llmRes;
      document.getElementById('kpiLlmStatus').textContent = llmRes.any_configured ? '已连好大脑' : '待填入密钥';
      document.getElementById('kpiLlmModel').textContent = `${llmRes.primary_slot.provider} · ${llmRes.primary_slot.model}`;
      updateCompactWarnBar();
      renderLlmSettings();
    }
  }

  function renderPluginNav() {
    const enabled = state.plugins.filter((p) => p.enabled);
    const slot = document.getElementById('pluginNavSlot');
    slot.innerHTML = enabled.map((p) => `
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
    const badge = document.getElementById('navPluginsBadge');
    if (badge) badge.textContent = `${state.plugins.length}款`;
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
      home: '✦ 首页 · 对话中枢',
      chatroom: '💬 消息与跨岗交接',
      office: '🏢 赛博办公室',
      workforce: '👥 团队与人才市场（5大功能区）',
      plugins: '🧩 插件市场（按需一键开启）',
      settings: '⚙️ 系统与 AI 设置',
    };
    const pObj = state.plugins.find((x) => x.id === pluginId);
    document.getElementById('topTabTitle').textContent = pObj ? `${pObj.icon} ${pObj.name}` : (titleMap[tab] || '工作台');

    if (tab === 'home') {
      updateHeroTimeGreeting();
      startHomeSloganTyping(false);
    } else if (tab === 'chatroom') {
      await loadRooms();
      await loadTickets();
    } else if (tab === 'office') {
      await refreshOfficeSnapshot();
      ensureOfficeStage();
    } else if (tab === 'plugins') {
      renderPluginMarket();
    } else if (tab === 'settings') {
      populateSysSettings();
    } else if (tab === 'plugin' && pluginId) {
      await mountPlugin(pluginId);
    }
  }

  async function askAgent(alias, promptText) {
    let emp = state.employees.find((e) => e.alias === alias);
    if (!emp) {
      const tpl = state.market.find((t) => t.alias === alias);
      if (tpl) {
        const ob = await api('/api/market/onboard', { method: 'POST', body: { template_key: tpl.template_key } });
        if (ob.ok && ob.employee) {
          emp = ob.employee;
          toast(`已自动请「${alias}」上岗！`);
          await loadAllMeta();
        }
      }
    }
    if (!emp) {
      toast(`未找到数字员工「${alias}」，请先在人才市场请他上岗`);
      switchTab('workforce');
      return;
    }
    state.activeRoomId = `dm:${state.user.username}:${emp.id}`;
    await switchTab('chatroom');
    const inp = document.getElementById('deskMsgInput');
    if (inp && promptText) {
      inp.value = promptText;
      inp.focus();
    }
  }

  async function mountPlugin(pluginId) {
    const root = document.getElementById('pluginMountRoot');
    const pObj = state.plugins.find((x) => x.id === pluginId);
    if (!pObj || !pObj.has_panel) {
      root.innerHTML = '<div class="bento-card">该插件暂无界面。</div>';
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
      await window.AOC_PLUGINS[pluginId].mount(root, { api, esc, toast, switchTab, askAgent });
    }
  }

  function renderPluginMarket() {
    const root = document.getElementById('pluginMarketRoot');
    if (!root) return;
    const cats = Array.from(new Set(state.plugins.map((p) => p.category || '效率与日常')));

    root.innerHTML = `
      <div class="bento-card" style="margin-bottom:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div>
            <h2 style="margin:0;font-size:17px;">🧩 工作台插件市场（出厂全离线内置，一键即用）</h2>
            <p class="muted" style="margin:4px 0 0;font-size:12.5px;">需要什么能力就开什么，不用就关掉，保持左侧菜单干干净净；也可以直接在首页说“打开某某插件”。</p>
          </div>
          <span class="badge-soft badge-blue">已开启 ${state.plugins.filter((p) => p.enabled).length} / ${state.plugins.length} 个</span>
        </div>
        <form id="pmQuickForm" style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;">
          <input id="pmQuickInp" class="inp" style="flex:1;min-width:220px;" placeholder="直接说想开/关哪个插件，比如：打开 AI 邮箱助手 / 开启智能设备中心" />
          <button type="submit" class="btn btn-primary">一句话开关</button>
        </form>
      </div>
      ${cats.map((cat) => {
        const items = state.plugins.filter((p) => (p.category || '效率与日常') === cat);
        return `
          <div style="margin-bottom:16px;">
            <div style="font-weight:700;font-size:15px;margin-bottom:10px;">${esc(cat)}</div>
            <div class="cards-grid-3">
              ${items.map((p) => {
                const paired = (p.paired_agents || []).map((al) => {
                  const active = state.employees.some((e) => e.alias === al);
                  return active
                    ? `<span class="badge-soft badge-green">${esc(al)} 在岗</span>`
                    : `<button type="button" class="btn btn-sm btn-ghost" style="padding:2px 6px;height:22px;font-size:11px;" onclick="AOC.onboardMarketByAlias('${esc(al)}')">+ 请${esc(al)}上岗</button>`;
                }).join(' ');
                return `
                  <div class="bento-card" style="display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                    <div>
                      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                        <strong style="font-size:15.5px;">${esc(p.icon)} ${esc(p.name)}</strong>
                        <span class="badge-soft ${p.enabled ? 'badge-green' : ''}">${p.enabled ? '已开启' : '未开启'}</span>
                      </div>
                      <p class="muted" style="font-size:12.5px;margin:8px 0;">${esc(p.description)}</p>
                      ${p.live_summary ? `<div style="font-size:12px;padding:6px 8px;border-radius:8px;background:var(--bg);margin-bottom:6px;">${esc(p.live_summary)}</div>` : ''}
                      ${p.quick_example ? `<div class="muted" style="font-size:11.5px;">💬 对阿秘说：“${esc(p.quick_example)}”</div>` : ''}
                      ${paired ? `<div style="margin-top:6px;display:flex;gap:4px;flex-wrap:wrap;align-items:center;font-size:11.5px;">搭档：${paired}</div>` : ''}
                    </div>
                    <div style="display:flex;gap:8px;">
                      ${p.enabled
                        ? `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.switchTab('plugin','${esc(p.id)}')">打开使用 →</button>
                           <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.togglePlugin('${esc(p.id)}', false)">收起</button>`
                        : `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.togglePlugin('${esc(p.id)}', true)">⚡ 开启插件</button>`}
                    </div>
                  </div>
                `;
              }).join('')}
            </div>
          </div>
        `;
      }).join('')}
    `;

    const qf = root.querySelector('#pmQuickForm');
    if (qf) {
      qf.addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = root.querySelector('#pmQuickInp').value.trim();
        if (!text) return;
        const targetEmp = state.employees.find((x) => x.alias === '阿秘') || state.employees[0];
        if (!targetEmp) return;
        const r = await api('/api/im/send', {
          method: 'POST',
          body: { room_id: `dm:${state.user.username}:${targetEmp.id}`, content: text },
        });
        if (r.ok) {
          root.querySelector('#pmQuickInp').value = '';
          const rec = (r.action_receipts && r.action_receipts[0]) || null;
          toast(rec ? rec.title : '已处理');
          await loadAllMeta();
        }
      });
    }
  }

  async function togglePlugin(pid, enabled) {
    const res = await api('/api/plugins/toggle', { method: 'POST', body: { plugin_id: pid, enabled } });
    if (res.ok) {
      state.plugins = res.plugins || [];
      renderPluginNav();
      renderHomeWidgets();
      if (state.currentTab === 'plugins') renderPluginMarket();
      toast(enabled ? `已开启「${res.plugin.name}」，可从左侧栏打开` : `已收起「${res.plugin.name}」`);
    }
  }

  function renderReceiptPillsHtml(receipts) {
    if (!receipts || !receipts.length) return '';
    return receipts.map((r) => `
      <button type="button" class="quick-pill" style="border-color:var(--primary);background:var(--primary-soft);color:var(--primary);font-weight:600;" onclick="AOC.switchTab('${esc(r.target_tab)}','${esc(r.plugin_id || '')}')">
        <span>${esc(r.icon || '✅')} ${esc(r.title)}</span>
        <span style="opacity:.8;font-weight:400;"> · ${esc(r.summary || '点击查看 →')}</span>
      </button>
    `).join('');
  }

  /* ==================== Home Editorial Stage & Typewriter ==================== */
  let _sloganRunId = 0;
  let _sloganTimers = [];
  let _sloganPlayed = false;

  function updateHeroTimeGreeting() {
    const el = document.getElementById('heroTimeGreet');
    if (!el) return;
    const hr = new Date().getHours();
    el.textContent = hr < 11 ? '早上好' : (hr < 14 ? '中午好' : (hr < 19 ? '下午好' : '晚上好'));
  }

  function _clearSloganTimers() {
    if (_sloganTimers.length) {
      _sloganTimers.forEach((id) => clearTimeout(id));
      _sloganTimers = [];
    }
  }

  function _renderSloganHtml(textEl, ghostStr, chatStr, restStr) {
    if (!textEl) return;
    let html = '';
    if (ghostStr) html += `<span class="hero-slogan-ghost">${esc(ghostStr)}</span>`;
    if (chatStr) html += `<span class="hero-slogan-accent">${esc(chatStr)}</span>`;
    if (restStr) html += `<span class="hero-slogan-rest">${esc(restStr)}</span>`;
    textEl.innerHTML = html;
  }

  function _setCaretMode(caretEl, mode) {
    if (!caretEl) return;
    caretEl.classList.remove('is-typing', 'is-blinking', 'is-idle');
    if (mode) caretEl.classList.add(mode);
  }

  function startHomeSloganTyping(forceReplay) {
    const tabHome = document.getElementById('tab-home');
    const textEl = document.getElementById('homeHeroSloganText');
    const caretEl = document.getElementById('homeHeroSloganCaret');
    if (!textEl || !caretEl || !tabHome || tabHome.classList.contains('hidden')) return;

    const reduceMotion = typeof window !== 'undefined'
      && window.matchMedia
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduceMotion) {
      _clearSloganTimers();
      _sloganPlayed = true;
      _renderSloganHtml(textEl, '', 'Chat', ' is all you need.');
      _setCaretMode(caretEl, 'is-idle');
      return;
    }

    if (!forceReplay && _sloganPlayed) return;
    _sloganPlayed = true;
    const runId = ++_sloganRunId;
    _clearSloganTimers();

    const ghostWord = 'Attention';
    const chatWord = 'Chat';
    const restWords = ' is all you need.';
    const ghostDelays = [46, 58, 50, 44, 54, 48, 60, 50, 52];
    const chatDelays = [64, 58, 70, 62];
    const schedule = (fn, delay) => {
      const tid = setTimeout(() => { if (runId === _sloganRunId) fn(); }, delay);
      _sloganTimers.push(tid);
    };

    _renderSloganHtml(textEl, '', '', '');
    _setCaretMode(caretEl, 'is-blinking');
    let t = 180;
    for (let i = 1; i <= ghostWord.length; i++) {
      const sub = ghostWord.slice(0, i);
      schedule(() => { _setCaretMode(caretEl, 'is-typing'); _renderSloganHtml(textEl, sub, '', ''); }, t);
      t += ghostDelays[i - 1] || 50;
    }
    schedule(() => _setCaretMode(caretEl, 'is-blinking'), t);
    t += 440;
    for (let i = ghostWord.length - 1; i >= 0; i--) {
      const sub = ghostWord.slice(0, i);
      schedule(() => { _setCaretMode(caretEl, 'is-typing'); _renderSloganHtml(textEl, sub, '', ''); }, t);
      t += 24;
    }
    t += 120;
    for (let i = 1; i <= chatWord.length; i++) {
      const sub = chatWord.slice(0, i);
      schedule(() => { _setCaretMode(caretEl, 'is-typing'); _renderSloganHtml(textEl, '', sub, ''); }, t);
      t += chatDelays[i - 1] || 62;
    }
    t += 85;
    for (let i = 1; i <= restWords.length; i++) {
      const sub = restWords.slice(0, i);
      const ch = restWords[i - 1];
      if (ch === '.') t += 80;
      schedule(() => { _setCaretMode(caretEl, 'is-typing'); _renderSloganHtml(textEl, '', chatWord, sub); }, t);
      t += (ch === ' ' ? 50 : (40 + ((i * 7) % 14)));
    }
    schedule(() => _setCaretMode(caretEl, 'is-blinking'), t);
    schedule(() => _setCaretMode(caretEl, 'is-idle'), t + 4200);
  }

  function replayHomeSloganTyping() {
    startHomeSloganTyping(true);
  }

  function insertHomeAgent(alias) {
    const inp = document.getElementById('homeAskInput');
    if (!inp) return;
    const cur = inp.value.trim();
    if (!cur.includes(`@${alias}`)) {
      inp.value = cur ? `@${alias} ${cur}` : `@${alias} `;
    }
    inp.focus();
  }

  function renderHomeWidgets() {
    const abEl = document.getElementById('homeAgentBar');
    if (abEl) {
      const activeCnt = state.employees.length;
      const topEmps = state.employees.slice(0, 5);
      abEl.innerHTML = `<span class="hero-standby-lbl"><span class="hero-standby-dot"></span><span class="num">${activeCnt}</span> 位同事待命</span>` +
        topEmps.map((e) => `<button type="button" class="hero-agent-chip" onclick="AOC.insertHomeAgent('${esc(e.alias)}')">@${esc(e.alias)}</button>`).join('');
    }
    const pEl = document.getElementById('homePluginsList');
    if (pEl) {
      const enabled = state.plugins.filter((p) => p.enabled);
      pEl.innerHTML = enabled.length
        ? enabled.map((p) => `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:7px 0;border-bottom:1px solid var(--border);">
              <div>
                <strong>${esc(p.icon)} ${esc(p.name)}</strong>
                <div class="muted" style="font-size:12px;">${esc(p.live_summary || p.description)}</div>
              </div>
              <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.switchTab('plugin','${esc(p.id)}')">打开</button>
            </div>
          `).join('')
        : '当前未开启插件，可点击右上角「去插件市场逛逛」开启日程、纪要、记账或智能设备。';
    }
    const lEl = document.getElementById('homeLoungePreview');
    if (lEl && state.officeSnap) {
      const dlg = state.officeSnap.latest_lounge;
      if (dlg && dlg.turns && dlg.turns.length) {
        lEl.innerHTML = `<div style="font-weight:600;color:var(--text-1);margin-bottom:6px;">话题：${esc(dlg.topic)}</div>` +
          dlg.turns.slice(0, 3).map((t) => `<div style="margin-bottom:4px;"><strong>${esc(t.alias)}：</strong>${esc(t.text)}</div>`).join('');
      } else {
        lEl.innerHTML = '茶水间当前安静待命（默认不偷跑后台额度），进办公室随时点「☕ 开聊一次」。';
      }
    }
  }

  async function sendHomeAsk(autoRoute) {
    const inp = document.getElementById('homeAskInput');
    const text = inp.value.trim();
    if (!text) return;
    const wrap = document.getElementById('homeReplyWrap');
    const card = document.getElementById('homeReplyCard');
    const meta = document.getElementById('homeReplyMeta');
    const jumpBtn = document.getElementById('homeJumpChatBtn');
    const box = document.getElementById('homeReplyBox');
    const recBox = document.getElementById('homeActionReceipts');
    const sendBtn = document.getElementById('homeAskBtn');

    wrap.classList.remove('hidden');
    card.classList.remove('hidden');
    recBox.classList.add('hidden');
    recBox.innerHTML = '';
    meta.textContent = '正在分析与交代中...';
    box.textContent = '';
    if (sendBtn) sendBtn.disabled = true;

    let targetEmp = state.employees.find((e) => e.alias === '阿秘') || state.employees[0];
    const mentionMatched = state.employees.find((e) => text.includes(`@${e.alias}`));
    if (mentionMatched) {
      targetEmp = mentionMatched;
    } else if (autoRoute) {
      const rr = await api('/api/workforce/route', { method: 'POST', body: { task: text } });
      if (rr.ok && rr.employee) targetEmp = rr.employee;
    }
    if (!targetEmp) {
      if (sendBtn) sendBtn.disabled = false;
      box.textContent = '暂无可用数字员工';
      return;
    }
    const roomId = `dm:${state.user.username}:${targetEmp.id}`;
    const res = await api('/api/im/send', { method: 'POST', body: { room_id: roomId, content: text } });
    if (sendBtn) sendBtn.disabled = false;
    if (!res.ok) {
      meta.textContent = '未能完成处理';
      box.textContent = res.error || '发送失败';
      return;
    }
    inp.value = '';
    inp.style.height = '48px';
    if (res.action_receipts && res.action_receipts.length) {
      recBox.innerHTML = renderReceiptPillsHtml(res.action_receipts);
      recBox.classList.remove('hidden');
    }
    meta.textContent = `${targetEmp.badge_icon || ''} ${targetEmp.alias} · ${targetEmp.title}`;
    if (jumpBtn) {
      jumpBtn.onclick = () => openDmWith(targetEmp.id);
    }
    const reply = (res.replies && res.replies[0]) ? res.replies[0].content : '已收到';
    box.textContent = reply;
    loadAllMeta();
  }

  function quickHomeAsk(q) {
    const inp = document.getElementById('homeAskInput');
    inp.value = q;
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
      ? '群里可同时 @多个员工 按顺序接力干活（例如 @阿模 @阿闲）'
      : '1v1 私聊窗口 · 平时说“记住 / 下次注意”，员工会自动记住这条规矩';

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
      const receipts = (m.meta && m.meta.action_receipts) || [];
      return `
        <div class="msg-row ${cls}">
          <div class="msg-meta">
            <span>${esc(m.sender_badge || '')} <strong>${esc(m.sender_name)}</strong></span>
            <span>${esc(m.created_at)}</span>
            ${m.sender_type === 'agent' ? `<button type="button" class="btn btn-sm btn-ghost" style="height:22px;padding:0 6px;font-size:11px;" onclick="AOC.saveMsgRule('${esc(m.sender_id)}', '${esc(m.sender_name)}')">📌 记住这条做法</button>` : ''}
          </div>
          <div class="msg-bubble">${esc(m.content)}</div>
          ${receipts.length ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">${renderReceiptPillsHtml(receipts)}</div>` : ''}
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
      toast('已自动记入该员工的工作经验本');
    }
    await loadRooms(true);
    await loadActiveRoomMessages();
    loadAllMeta();
    document.getElementById('deskMsgsScroll').scrollTop = document.getElementById('deskMsgsScroll').scrollHeight;
  }

  async function saveMsgRule(agentId, agentName) {
    const note = prompt(`把这次做法变成「${agentName}」的长期工作经验：`, '下次同类问题直接按刚才这套标准处理');
    if (!note) return;
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}/memories`, {
      method: 'POST',
      body: { title: note.slice(0, 24), content: note, tier: 'experience' },
    });
    if (res.queued_for_approval) toast('涉及重要底线改动，已送去经验本里等你确认');
    else if (res.ok) toast('已记入员工工作经验本');
    loadAllMeta();
  }

  async function loadTickets() {
    const res = await api('/api/tickets');
    if (!res.ok) return;
    state.tickets = res.tickets || [];
    const el = document.getElementById('deskTicketsList');
    if (!state.tickets.length) {
      el.innerHTML = '<div class="bento-card muted">暂无交接任务单，可以在对话里说“给阿鸿派个单：…”或点右上角按钮发起。</div>';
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
            ${t.status !== 'completed' ? `<button type="button" class="btn btn-sm btn-danger" onclick="AOC.reworkTicket('${esc(t.id)}')">↩ 打回返工（记住教训）</button>` : ''}
          </div>
        </div>
      `;
    }).join('');
  }

  async function actTicket(id, action, note = '') {
    const res = await api(`/api/tickets/${encodeURIComponent(id)}/action`, { method: 'POST', body: { action, note } });
    if (res.ok) {
      toast(res.captured_encounter ? '已打回返工，并自动给这位员工记下一条避坑经验' : '工单状态已更新');
      loadTickets();
      loadAllMeta();
    }
  }

  function reworkTicket(id) {
    const reason = prompt('说说哪里没做好（会自动记入这位员工的工作经验，以后不再犯）：');
    if (reason === null) return;
    actTicket(id, 'rework', reason || '需再核对一遍细节');
  }

  function openNewGroupModal() {
    openModal(`
      <h3 style="margin:0 0 12px;">+ 新建多员工讨论群</h3>
      <form id="newGrpForm" style="display:flex;flex-direction:column;gap:12px;">
        <input id="ngTitle" class="inp" placeholder="起个群名（例如：车改配件上架专班）" required />
        <div>
          <div class="muted" style="font-size:12px;margin-bottom:6px;">拉哪些数字员工进群：</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            ${state.employees.map((e) => `<label style="display:inline-flex;align-items:center;gap:4px;padding:5px 10px;border:1px solid var(--hairline);border-radius:8px;font-size:12.5px;"><input type="checkbox" name="m" value="${esc(e.id)}" checked /> ${esc(e.badge_icon)} ${esc(e.alias)}</label>`).join('')}
          </div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary">拉群开聊</button>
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
      <h3 style="margin:0 0 12px;">+ 一句话交代任务单</h3>
      <form id="newTktForm" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <label class="muted" style="font-size:12px;">交给谁办</label>
          <select id="ntTo" class="inp">
            ${state.employees.map((e) => `<option value="${esc(e.id)}">${esc(e.badge_icon)} ${esc(e.alias)} · ${esc(e.title)}</option>`).join('')}
          </select>
        </div>
        <textarea id="ntDetail" class="textarea" rows="3" placeholder="直接说要他干什么、做完做到什么程度..." required></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary">交给他办</button>
        </div>
      </form>
    `);
    document.getElementById('newTktForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const detail = document.getElementById('ntDetail').value.trim();
      const res = await api('/api/tickets', {
        method: 'POST',
        body: {
          title: detail.slice(0, 28) || '任务交接单',
          to_agent: document.getElementById('ntTo').value,
          detail,
        },
      });
      if (res.ok) {
        closeModal();
        toast('任务单已发出');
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
              <span class="badge-soft badge-blue num">${esc(actor.memory_count)} 条经验</span>
            </div>
            <h3 style="margin:6px 0 2px;">${esc(actor.badge_icon || '')} ${esc(actor.alias)}（${esc(actor.real_name || actor.alias)}）</h3>
            <div class="muted" style="font-size:13px;">${esc(actor.title)}</div>
          </div>
        </div>
        <div style="margin-top:14px;padding:12px;border-radius:12px;background:var(--bg);font-size:13px;">
          <strong>他能帮你干啥：</strong>${esc(actor.duties)}
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.openEmpMemoryModal('${esc(actor.id)}')">📒 查看工作经验</button>
          <button type="button" class="btn btn-primary" onclick="AOC.closeModal();AOC.openDmWith('${esc(actor.id)}')">💬 直接找他聊</button>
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

  function openFirstEmpMemory() {
    if (state.employees.length) openEmpMemoryModal(state.employees[0].id);
  }

  /* ==================== Plain-Language Working Experience Modal ==================== */
  async function openEmpMemoryModal(agentId) {
    state.memAgentId = agentId || (state.employees[0] && state.employees[0].id) || '';
    if (!state.memAgentId) return;
    openModal('<div style="padding:20px;text-align:center;" class="muted">正在打开工作经验本...</div>');
    const [memRes, appRes] = await Promise.all([
      api(`/api/employees/${encodeURIComponent(state.memAgentId)}/memories`),
      api('/api/approvals'),
    ]);
    const emp = state.employees.find((e) => e.id === state.memAgentId) || { alias: '员工', badge_icon: '📒', title: '' };
    const mems = (memRes && memRes.memories) || [];
    const pendingApps = ((appRes && appRes.items) || []).filter((a) => a.status === 'pending' && a.agent_id === state.memAgentId);

    openModal(`
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap;">
        <div>
          <h3 style="margin:0;font-size:17px;">📒 ${esc(emp.badge_icon)} ${esc(emp.alias)} 的工作经验本</h3>
          <div class="muted" style="font-size:12px;margin-top:2px;">记录他已经学会的规矩和习惯，平时聊天也会自动更新</div>
        </div>
        <select id="modalMemEmpSel" class="inp" style="height:32px;width:auto;">
          ${state.employees.map((e) => `<option value="${esc(e.id)}" ${e.id === state.memAgentId ? 'selected' : ''}>${esc(e.badge_icon)} ${esc(e.alias)} (${e.memory_count})</option>`).join('')}
        </select>
      </div>

      <form id="modalTeachMemForm" style="display:flex;gap:8px;margin-bottom:14px;">
        <input id="modalTeachInp" class="inp" placeholder="直接输一句话教「${esc(emp.alias)}」新规矩（回车即记住，例如：每次汇报先写三条结论）" required />
        <button type="submit" class="btn btn-primary btn-sm" style="white-space:nowrap;">记住这条</button>
      </form>

      ${pendingApps.length ? `
        <div style="padding:10px 12px;border-radius:10px;background:#fff7ed;border:1px solid #fed7aa;margin-bottom:12px;">
          <strong style="font-size:13px;color:#c2410c;">⚠️ 有涉及工作底线的修改待你点一下确认：</strong>
          ${pendingApps.map((a) => `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:8px;font-size:12.5px;">
              <span>${esc(a.summary)}</span>
              <div style="display:flex;gap:6px;flex-shrink:0;">
                <button type="button" class="btn btn-sm btn-primary" onclick="AOC.decideApprovalModal('${esc(a.id)}','approve')">允许</button>
                <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.decideApprovalModal('${esc(a.id)}','reject')">拒绝</button>
              </div>
            </div>
          `).join('')}
        </div>
      ` : ''}

      <div style="display:flex;flex-direction:column;gap:10px;max-height:420px;overflow-y:auto;">
        ${mems.map((m) => `
          <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <div>
                <span class="badge-soft ${m.tier === 'principle' ? 'badge-blue' : ''}">${esc(m.tier_label)}</span>
                <span class="badge-soft">${esc(m.origin_label)}</span>
                <strong style="margin-left:6px;font-size:14px;">${esc(m.title)}</strong>
              </div>
              <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.deleteMemoryModal('${esc(m.id)}')">忘掉这条</button>
            </div>
            <div style="font-size:12.5px;color:var(--text-2);margin-top:8px;line-height:1.55;">
              <div><strong>遇到什么情况：</strong>${esc(m.plain_scene || m.title)}</div>
              <div style="margin-top:3px;"><strong>他会怎么做：</strong>${esc(m.plain_rule || '')}</div>
            </div>
          </div>
        `).join('') || '<div class="muted" style="text-align:center;padding:20px;">还没有记录工作经验，在上面写一句话教他吧。</div>'}
      </div>

      <div style="display:flex;justify-content:flex-end;margin-top:14px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
      </div>
    `);

    const sel = document.getElementById('modalMemEmpSel');
    if (sel) sel.addEventListener('change', (e) => openEmpMemoryModal(e.target.value));
    const form = document.getElementById('modalTeachMemForm');
    if (form) {
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const txt = document.getElementById('modalTeachInp').value.trim();
        if (!txt) return;
        const r = await api(`/api/employees/${encodeURIComponent(state.memAgentId)}/memories`, {
          method: 'POST',
          body: { title: txt.slice(0, 24), content: txt, tier: 'experience' },
        });
        toast(r.queued_for_approval ? '涉及重要底线，请在上方黄色提示框确认' : '已记住这条新规矩');
        await loadAllMeta();
        openEmpMemoryModal(state.memAgentId);
      });
    }
  }

  async function deleteMemoryModal(memId) {
    const res = await api(`/api/employees/${encodeURIComponent(state.memAgentId)}/memories/${encodeURIComponent(memId)}/deactivate`, { method: 'POST' });
    toast(res.queued_for_approval ? '出厂自带底线需要在上方确认后才能删' : '已让这位员工忘掉这条规矩');
    await loadAllMeta();
    openEmpMemoryModal(state.memAgentId);
  }

  async function decideApprovalModal(id, decision) {
    const res = await api(`/api/approvals/${encodeURIComponent(id)}/decide`, { method: 'POST', body: { decision } });
    if (res.ok) toast(decision === 'approve' ? '已确认生效' : '已拒绝修改');
    await loadAllMeta();
    openEmpMemoryModal(state.memAgentId);
  }

  /* ==================== Workforce & 5-Zone Talent Market ==================== */
  function renderMarket() {
    const cats = ['all'].concat(Array.from(new Set(state.market.map((x) => x.category))));
    document.getElementById('marketCatPills').innerHTML = cats.map((c) => `
      <button type="button" class="quick-pill ${state.marketCat === c ? 'badge-blue' : ''}" onclick="AOC.setMarketCat('${esc(c)}')">
        ${c === 'all' ? `全部功能区 (${state.market.length}人)` : esc(c)}
      </button>
    `).join('');

    const visibleCats = state.marketCat === 'all' ? cats.slice(1) : [state.marketCat];
    const container = document.getElementById('marketZoneContainer');
    container.innerHTML = visibleCats.map((cat) => {
      const group = state.market.filter((t) => t.category === cat);
      if (!group.length) return '';
      const head = group[0];
      const unHiredKeys = group.filter((t) => !t.boot_core && !t.onboarded).map((t) => t.template_key);
      return `
        <div class="bento-card" style="background:#fff;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px;">
            <div>
              <strong style="font-size:16px;">${esc(head.zone_icon || '✨')} ${esc(cat)}</strong>
              <div class="muted" style="font-size:12.5px;margin-top:2px;">${esc(head.zone_desc || '')}</div>
            </div>
            ${unHiredKeys.length
              ? `<button type="button" class="btn btn-sm btn-primary" onclick="AOC.onboardBatchZone('${esc(cat)}')">⚡ 一键配齐本区 (${unHiredKeys.length}人)</button>`
              : '<span class="badge-soft badge-green">本区已配齐</span>'}
          </div>
          <div class="cards-grid-3">
            ${group.map((t) => `
              <div style="padding:14px;border-radius:14px;border:1px solid var(--hairline);background:var(--bg);display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
                <div>
                  <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
                    <div>
                      <strong style="font-size:15.5px;">${esc(t.badge_icon)} ${esc(t.alias)}（${esc(t.real_name)}）</strong>
                      <div style="font-size:12.5px;color:var(--primary);font-weight:600;margin-top:2px;">${esc(t.title)}</div>
                    </div>
                    <span class="badge-soft ${t.onboarded ? 'badge-green' : ''}">${t.boot_core ? '出厂自带' : (t.onboarded ? '✓ 已上岗' : '一键上岗')}</span>
                  </div>
                  <p class="muted" style="font-size:12.5px;margin:8px 0 4px;">${esc(t.tagline)}</p>
                  <div class="muted" style="font-size:11.5px;">自带 <strong class="num">${t.memory_seed_count}</strong> 条行家工作经验</div>
                </div>
                <div style="display:flex;gap:8px;align-items:center;">
                  ${t.onboarded
                    ? `<button type="button" class="btn btn-sm btn-tonal" style="flex:1;" onclick="AOC.openDmWithAlias('${esc(t.alias)}')">💬 找他干活</button>`
                    : `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.onboardMarket('${esc(t.template_key)}')">⚡ 一键上岗</button>`}
                  <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.previewMarketTemplate('${esc(t.template_key)}')">看本领</button>
                </div>
              </div>
            `).join('')}
          </div>
        </div>
      `;
    }).join('');
  }

  function setMarketCat(cat) {
    state.marketCat = cat;
    renderMarket();
  }

  async function onboardMarket(templateKey) {
    const res = await api('/api/market/onboard', { method: 'POST', body: { template_key: templateKey } });
    if (!res.ok) return toast(res.error || '上岗失败');
    toast(`「${res.employee.alias}」已入驻办公室并向你打招呼！`);
    await loadAllMeta();
  }

  async function onboardMarketByAlias(alias) {
    const tpl = state.market.find((t) => t.alias === alias);
    if (!tpl) return toast(`未找到 ${alias}`);
    await onboardMarket(tpl.template_key);
  }

  async function onboardBatchZone(catName) {
    const keys = state.market.filter((t) => t.category === catName && !t.boot_core && !t.onboarded).map((t) => t.template_key);
    if (!keys.length) return;
    const res = await api('/api/market/onboard-batch', { method: 'POST', body: { template_keys: keys } });
    if (res.ok) {
      toast(`「${catName}」${res.count} 位新员工已一键配齐上岗！`);
      await loadAllMeta();
    }
  }

  function openDmWithAlias(alias) {
    const emp = state.employees.find((e) => e.alias === alias);
    if (emp) openDmWith(emp.id);
  }

  function previewMarketTemplate(tkey) {
    const t = state.market.find((x) => x.template_key === tkey);
    if (!t) return;
    const plainMems = t.plain_memories || [];
    openModal(`
      <h3 style="margin:0 0 4px;">${esc(t.badge_icon)} ${esc(t.alias)}（${esc(t.real_name)}）· ${esc(t.title)}</h3>
      <div class="muted" style="font-size:12.5px;margin-bottom:12px;">所在功能区：${esc(t.category)} · 部门：${esc(t.department)}</div>
      <div style="font-size:13px;margin-bottom:8px;"><strong>做事风格：</strong>${esc(t.soul_anchor)}</div>
      <div style="font-size:13px;margin-bottom:8px;"><strong>主要能帮你：</strong>${esc(t.duties)}</div>
      <div style="font-size:13px;margin-bottom:12px;color:var(--red);"><strong>绝不越界：</strong>${esc(t.red_lines)}</div>
      <div style="font-weight:600;font-size:13px;margin-bottom:6px;">出厂自带工作经验：</div>
      <div style="display:flex;flex-direction:column;gap:8px;max-height:280px;overflow-y:auto;">
        ${plainMems.map((m) => `
          <div style="padding:10px 12px;border-radius:10px;background:var(--bg);font-size:12.5px;">
            <strong>${esc(m.title)}</strong> <span class="badge-soft">${esc(m.tier_label)}</span>
            <div class="muted" style="margin-top:4px;">${esc(m.plain_scene)} → ${esc(m.plain_rule)}</div>
          </div>
        `).join('')}
      </div>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:16px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
        ${t.onboarded ? '' : `<button type="button" class="btn btn-primary" onclick="AOC.closeModal();AOC.onboardMarket('${esc(t.template_key)}')">⚡ 立即上岗</button>`}
      </div>
    `);
  }

  function renderRoster() {
    document.getElementById('rosterGrid').innerHTML = state.employees.map((e) => `
      <div class="bento-card" style="display:flex;flex-direction:column;justify-content:space-between;gap:10px;">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="badge-soft">${esc(e.department_name)}</span>
            <span class="badge-soft badge-blue num">${e.memory_count} 条经验</span>
          </div>
          <h3 style="margin:8px 0 2px;font-size:16px;">${esc(e.badge_icon)} ${esc(e.alias)}（${esc(e.real_name)}）</h3>
          <div class="muted" style="font-size:12.5px;">${esc(e.title)}</div>
          <p style="font-size:12.5px;color:var(--text-2);margin:8px 0 0;">${esc(e.duties)}</p>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openDmWith('${esc(e.id)}')">💬 对话</button>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openEmpMemoryModal('${esc(e.id)}')">📒 工作经验</button>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.exportTemplate('${esc(e.id)}')">📤 分享给朋友</button>
          ${['阿秘', '阿招'].includes(e.alias) ? '' : `<button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.archiveEmp('${esc(e.id)}','${esc(e.alias)}')">停用</button>`}
        </div>
      </div>
    `).join('');
  }

  function fillChatRecruit(txt) {
    const inp = document.getElementById('chatRecruitInp');
    if (inp) {
      inp.value = txt;
      inp.focus();
    }
  }

  async function submitChatRecruitPreview(e) {
    e.preventDefault();
    const promptText = document.getElementById('chatRecruitInp').value.trim();
    if (!promptText) return;
    const btn = document.getElementById('chatRecruitGenBtn');
    btn.disabled = true;
    btn.textContent = '阿招正在安排岗位...';
    const res = await api('/api/workforce/chat-recruit', {
      method: 'POST',
      body: { prompt: promptText, confirm: false },
    });
    btn.disabled = false;
    btn.textContent = '✨ 让阿招生成新员工';
    if (!res.ok || !res.draft) return toast(res.error || '生成失败');
    state.chatDraftObj = res.draft;
    const d = res.draft;
    const box = document.getElementById('chatRecruitDraftBox');
    box.classList.remove('hidden');
    box.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
        <strong style="font-size:15px;">${esc(d.badge_icon)} 候选人：${esc(d.alias)}（${esc(d.real_name)}）· ${esc(d.title)}</strong>
        <span class="badge-soft badge-blue">${esc(d.department)}</span>
      </div>
      <div style="font-size:13px;margin-bottom:6px;"><strong>他帮你干啥：</strong>${esc(d.goal)}</div>
      <div style="font-size:12.5px;margin-bottom:6px;"><strong>做事风格：</strong>${esc(d.soul_anchor)}</div>
      <div style="font-size:12.5px;color:var(--red);margin-bottom:12px;"><strong>重要红线：</strong>${esc(d.red_lines)}</div>
      <div style="display:flex;gap:8px;">
        <button type="button" class="btn btn-primary" onclick="AOC.confirmChatRecruit()">✓ 确认入职并落座办公室</button>
        <button type="button" class="btn btn-tonal" onclick="document.getElementById('chatRecruitDraftBox').classList.add('hidden')">再改改描述</button>
      </div>
    `;
  }

  async function confirmChatRecruit() {
    if (!state.chatDraftObj) return;
    const res = await api('/api/workforce/recruit', {
      method: 'POST',
      body: Object.assign({ use_llm_polish: false }, state.chatDraftObj),
    });
    if (!res.ok) return toast(res.error || '入职失败');
    toast(`「${res.employee.alias}」已正式落座办公室！`);
    document.getElementById('chatRecruitInp').value = '';
    document.getElementById('chatRecruitDraftBox').classList.add('hidden');
    state.chatDraftObj = null;
    await loadAllMeta();
    document.querySelector('#wfSubSeg .seg-btn[data-sub="roster"]').click();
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
    if (!res.ok) return toast(res.error || '创建失败');
    toast(`新员工「${res.employee.alias}」已落座！`);
    e.target.reset();
    await loadAllMeta();
    document.querySelector('#wfSubSeg .seg-btn[data-sub="roster"]').click();
  }

  async function exportTemplate(agentId) {
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}/export-template`);
    if (!res.ok) return;
    const jsonStr = JSON.stringify(res.template, null, 2);
    openModal(`
      <h3 style="margin:0 0 8px;">📤 分享数字员工卡片</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 10px;">复制下面这串内容发给朋友，他在人才市场点「导入朋友分享的员工」就能直接用。</p>
      <textarea id="expTplJson" class="textarea" rows="11" style="font-family:var(--font-mono);font-size:12px;">${esc(jsonStr)}</textarea>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
        <button type="button" class="btn btn-primary" onclick="navigator.clipboard && navigator.clipboard.writeText(document.getElementById('expTplJson').value);AOC.toast('已复制')">复制发给朋友</button>
      </div>
    `);
  }

  function openImportTemplateModal() {
    openModal(`
      <h3 style="margin:0 0 8px;">📥 导入朋友分享的员工</h3>
      <textarea id="impTplJson" class="textarea" rows="10" placeholder="粘贴朋友发来的员工配置代码..."></textarea>
      <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:12px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
        <button type="button" class="btn btn-primary" onclick="AOC.submitImportTemplate()">导入并立即上岗</button>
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
      toast('内容格式不对，请完整复制粘贴');
    }
  }

  async function archiveEmp(agentId, alias) {
    if (!confirm(`确定先让「${alias}」下岗休息吗？历史对话和经验依然留着，随时可以再请回来。`)) return;
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}/archive`, { method: 'POST' });
    if (res.ok) {
      toast(`已让「${alias}」下岗休息`);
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
            <span class="badge-soft ${p.configured ? 'badge-green' : ''}" style="margin-left:4px;">${p.configured ? '已连通' : esc(p.badge)}</span>
          </div>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.testProvider('${esc(p.id)}')">⚡ 测一下通不通</button>
        </div>
        <div style="display:flex;flex-direction:column;gap:7px;">
          <input class="inp llm-url" placeholder="接口网址" value="${esc(p.base_url)}" style="height:34px;font-size:12.5px;" />
          <input class="inp llm-key" type="password" autocomplete="new-password" placeholder="${p.has_key ? '已保存密钥 ' + esc(p.api_key_masked) + '（留空不变）' : '填入你的 API Key'}" style="height:34px;font-size:12.5px;" />
          <div style="display:flex;gap:6px;">
            <input class="inp llm-pm" placeholder="常用模型" value="${esc(p.primary_model)}" style="height:34px;font-size:12.5px;" />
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
      toast('AI 大脑密钥已安全保存');
      await loadAllMeta();
    } else {
      toast(res.error || '保存失败');
    }
  }

  async function testProvider(pid) {
    const card = document.querySelector(`#llmProvidersGrid [data-pid="${pid}"]`);
    const out = card.querySelector('.llm-test-res');
    out.textContent = '正在测试能不能正常连上...';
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
      out.textContent = `✓ 连上了 (${res.latency_ms}ms) · 回复正常`;
      out.style.color = 'var(--green)';
    } else {
      out.textContent = `✕ 连不上: ${res.error}`;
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
      toast('设置已保存');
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
    if (needPwd) parts.push('改一下默认密码 admin123');
    if (needLlm) parts.push('填入 DeepSeek 或豆包 API Key');
    txt.textContent = `友情提醒：建议完成「${parts.join('」和「')}」，马上就能正常聊天干活。`;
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
      { done: prog.step_profile, label: '1. 起工作室名 & 改密', step: 1 },
      { done: prog.step_llm, label: '2. 连上 AI 大脑密钥', step: 2 },
      { done: prog.step_hire, label: '3. 选首批数字员工', step: 3 },
      { done: prog.step_chat, label: '4. 挑常用插件 & 开聊', step: 4 },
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
      ['mkt_ahong', 'mkt_abao', 'mkt_ake'].forEach((k) => {
        const found = state.market.find((t) => t.template_key === k && !t.onboarded);
        if (found) state.wizardSelectedTemplates.add(k);
      });
    }
    renderWizardStep();
  }

  function renderWizardStep() {
    const s = state.wizardStep;
    const stepLabels = [
      { n: 1, t: '工作室与改密' },
      { n: 2, t: '连 AI 大脑' },
      { n: 3, t: '按区选员工' },
      { n: 4, t: '挑插件与玩法' },
    ];
    const headerHtml = `
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <div>
          <h3 style="margin:0;font-size:18px;">🧭 数字员工办公室 · 新手开箱向导</h3>
          <div class="muted" style="font-size:12px;margin-top:2px;">不用懂技术，跟着点 4 步就能直接用语音/文字指挥员工干活</div>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.deferOnboarding()">先逛逛</button>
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
            <label class="muted" style="font-size:12px;">怎么称呼你（员工聊天时会这样叫你）</label>
            <input id="wizDisplayName" class="inp" value="${esc(dname)}" placeholder="例如：李哥 / 店长" />
          </div>
          <div style="padding:12px;border-radius:12px;background:var(--bg);border:1px solid var(--hairline);">
            <div style="font-weight:600;font-size:13px;margin-bottom:6px;">🔒 修改默认密码（${mustPwd ? '当前是默认密码 admin123，建议改一下' : '已改过密码，留空保持不变'}）</div>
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
            <label class="muted" style="font-size:12px;">选你充值的国内大模型（推荐 DeepSeek 或 火山方舟豆包，充 10 块钱能用很久）</label>
            <select id="wizLlmProvider" class="inp" onchange="AOC.onWizProviderChange(this.value)">
              ${provs.map((p) => `<option value="${esc(p.id)}" ${p.id === curPid ? 'selected' : ''}>${esc(p.name)} ${p.configured ? '（已连好）' : ''}</option>`).join('')}
            </select>
          </div>
          <div class="cards-grid-2">
            <div>
              <label class="muted" style="font-size:12px;">平台接口网址（一般不用改）</label>
              <input id="wizLlmUrl" class="inp" value="${esc(curP.base_url || '')}" />
            </div>
            <div>
              <label class="muted" style="font-size:12px;">选用模型</label>
              <input id="wizLlmModel" class="inp" value="${esc(curP.primary_model || '')}" />
            </div>
          </div>
          <div>
            <label class="muted" style="font-size:12px;">粘贴你的 API Key 密钥（只存你自己的电脑或服务器）</label>
            <div style="display:flex;gap:8px;">
              <input id="wizLlmKey" type="password" class="inp" placeholder="${curP.has_key ? '已保存 ' + esc(curP.api_key_masked) + '（留空不变）' : '粘贴 sk-... 密钥'}" />
              <button type="button" class="btn btn-tonal" onclick="AOC.testWizardLlm()">⚡ 测一下通不通</button>
            </div>
            <div id="wizLlmHint" class="muted" style="font-size:12px;margin-top:6px;">${esc(curP.doc_hint || '')}</div>
          </div>
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:6px;">
            <button type="button" class="btn btn-ghost" onclick="AOC.openOnboardingWizard(1)">← 上一步</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn btn-tonal" onclick="AOC.openOnboardingWizard(3)">待会再填，先选员工 →</button>
              <button type="button" class="btn btn-primary" onclick="AOC.saveWizardStep2()">保存密钥并下一步 →</button>
            </div>
          </div>
        </div>
      `;
    } else if (s === 3) {
      const mkt = state.market.filter((t) => !t.boot_core);
      const zoneNames = Array.from(new Set(mkt.map((t) => t.category)));
      bodyHtml = `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="padding:10px 12px;border-radius:10px;background:var(--bg);font-size:12.5px;">
            出厂已默认配齐 <strong>📋 阿秘（运营秘书）+ 🧭 阿招（人事）+ 🛠️ 阿台（系统）+ 🎨 阿设（界面设计）</strong> 四人核心班底。下面按功能区勾选需要一起干活的同事：
          </div>
          <div style="max-height:310px;overflow-y:auto;display:flex;flex-direction:column;gap:10px;padding-right:4px;">
            ${zoneNames.map((zn) => `
              <div>
                <div style="font-weight:700;font-size:12.5px;margin-bottom:6px;color:var(--text-2);">${esc(zn)}</div>
                <div class="wiz-role-grid">
                  ${mkt.filter((t) => t.category === zn).map((t) => {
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
              </div>
            `).join('')}
          </div>
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:4px;">
            <button type="button" class="btn btn-ghost" onclick="AOC.openOnboardingWizard(2)">← 上一步</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn btn-tonal" onclick="AOC.openOnboardingWizard(4)">跳过，先用 4 人班底 →</button>
              <button type="button" class="btn btn-primary" onclick="AOC.saveWizardStep3()">⚡ 一键入职并下一步 →</button>
            </div>
          </div>
        </div>
      `;
    } else {
      const recPlugins = state.plugins.filter((p) => p.id !== 'schedule_todos');
      bodyHtml = `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="font-size:12.5px;font-weight:600;">按需要勾选要顺便打开的小工具（默认已开「📅 日程与待办」）：</div>
          <div class="wiz-role-grid" style="max-height:190px;overflow-y:auto;">
            ${recPlugins.map((p) => {
              const checked = p.enabled || state.wizardSelectedPlugins.has(p.id);
              return `
                <label class="wiz-role-pick ${checked ? 'is-selected' : ''}" onclick="AOC.toggleWizPlugin('${esc(p.id)}', this)">
                  <input type="checkbox" ${checked ? 'checked' : ''} style="margin-top:3px;" />
                  <div style="min-width:0;">
                    <div style="font-weight:700;font-size:13px;">${esc(p.icon)} ${esc(p.name)}</div>
                    <div class="muted" style="font-size:11.5px;margin-top:2px;">${esc(p.description.slice(0, 36))}...</div>
                  </div>
                </label>
              `;
            }).join('')}
          </div>
          <div class="wiz-guide-grid">
            <div style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);">
              <strong style="font-size:13px;">💬 用嘴巴/打字一句话办事</strong>
              <p class="muted" style="font-size:12px;margin:4px 0 0;">用电脑或手机语音转文字往输入框一发就行：说“明天3点开会”记日程，说“花了98元”自动记账，说“记住以后…”员工就长记性。</p>
            </div>
            <div style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);">
              <strong style="font-size:13px;">📱 电脑 + 手机四端互通</strong>
              <p class="muted" style="font-size:12px;margin:4px 0 0;">手机访问 <code>/im</code> 像微信一样和员工聊天派活；副屏开 <code>/tv</code> 看赛博办公室大屏。</p>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;gap:8px;margin-top:4px;">
            <button type="button" class="btn btn-ghost" onclick="AOC.openOnboardingWizard(3)">← 上一步</button>
            <div style="display:flex;gap:8px;">
              <button type="button" class="btn btn-tonal" onclick="AOC.finishOnboarding('office')">🏢 开启并看办公室</button>
              <button type="button" class="btn btn-primary" onclick="AOC.finishOnboarding('home')">✦ 开启并回到首页</button>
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
    document.getElementById('wizLlmKey').placeholder = p.has_key ? `已保存 ${p.api_key_masked}（留空不变）` : '粘贴 sk-... 密钥';
    document.getElementById('wizLlmHint').textContent = p.doc_hint || '';
  }

  async function testWizardLlm() {
    const pid = document.getElementById('wizLlmProvider').value;
    const url = document.getElementById('wizLlmUrl').value.trim();
    const key = document.getElementById('wizLlmKey').value.trim();
    const model = document.getElementById('wizLlmModel').value.trim();
    const hint = document.getElementById('wizLlmHint');
    hint.textContent = '正在测试能不能正常连上...';
    hint.style.color = 'var(--text-2)';
    const res = await api('/api/llm/test', { method: 'POST', body: { provider: pid, base_url: url, api_key: key, model } });
    if (res.ok) {
      hint.textContent = `✓ 连上了 (${res.latency_ms}ms) · 对话正常`;
      hint.style.color = 'var(--green)';
    } else {
      hint.textContent = `✕ 连不上: ${res.error}`;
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
      toast('AI 密钥已保存');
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

  function toggleWizPlugin(pid, labelEl) {
    setTimeout(() => {
      const cb = labelEl.querySelector('input[type="checkbox"]');
      if (!cb) return;
      if (cb.checked) state.wizardSelectedPlugins.add(pid);
      else state.wizardSelectedPlugins.delete(pid);
      labelEl.classList.toggle('is-selected', cb.checked);
    }, 0);
  }

  async function saveWizardStep3() {
    const keys = Array.from(state.wizardSelectedTemplates);
    if (keys.length) {
      const res = await api('/api/market/onboard-batch', { method: 'POST', body: { template_keys: keys } });
      if (res.ok && res.count) {
        toast(`已请 ${res.count} 位数字员工入职落座！`);
      }
    }
    await loadAllMeta();
    openOnboardingWizard(4);
  }

  async function finishOnboarding(targetTab) {
    for (const pid of state.wizardSelectedPlugins) {
      await api('/api/plugins/toggle', { method: 'POST', body: { plugin_id: pid, enabled: true } });
    }
    await api('/api/settings', { method: 'POST', body: { onboarding_completed: '1' } });
    if (state.settings) state.settings.onboarding_completed = '1';
    closeModal();
    await loadAllMeta();
    if (targetTab) switchTab(targetTab);
  }

  window.AOC = {
    switchTab,
    quickHomeAsk,
    replayHomeSloganTyping,
    insertHomeAgent,
    insertMention,
    saveMsgRule,
    actTicket,
    reworkTicket,
    openNewGroupModal,
    openNewTicketModal,
    openBadgeById,
    openDmWith,
    openDmWithAlias,
    openFirstEmpMemory,
    openEmpMemoryModal,
    deleteMemoryModal,
    decideApprovalModal,
    setMarketCat,
    onboardMarket,
    onboardMarketByAlias,
    onboardBatchZone,
    previewMarketTemplate,
    fillChatRecruit,
    confirmChatRecruit,
    exportTemplate,
    openImportTemplateModal,
    submitImportTemplate,
    archiveEmp,
    togglePlugin,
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
    toggleWizPlugin,
    saveWizardStep3,
    finishOnboarding,
    closeModal,
    toast,
  };

  window.addEventListener('DOMContentLoaded', init);
})();
