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
    departments: [],
    officeTree: [],
    workflows: [],
    workflowRuns: [],
    workFilter: 'waiting_you',
    workItems: [],
    workCounts: { waiting_you: 0, running: 0, done: 0, archived: 0, active: 0 },
    lastHomeAsk: null,
    activeRoomMessages: [],
    wflSelectedId: '',
    wflSelectedStepIdx: 0,
    wflDrawerOpen: false,
    wflSubView: 'canvas',
    wflLayoutDir: 'RIGHT',
    wflZoom: 1,
    wflPanX: 20,
    wflPanY: 40,
    wflGraphBox: { width: 960, height: 320 },
    wflSopEditing: false,
    wflVersionOpen: false,
    wflFullscreen: false,
    wflHoverEdgeId: '',
    storeFilter: 'all',
    capEmpId: '',
    capData: null,
    _recEmpId: '',
    appVersion: 'v3.0.1',
    latestVersion: 'v3.0.1',
    llmConfig: null,
    llmBalances: null,
    byoaOverview: null,
    chatEngines: null,
    engineChoice: null,
    openEnginePicker: '',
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
    wizardSelectedPlugins: new Set(),
    chatDraftObj: null,
  };

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function parseAgentBubbleDisplay(raw, meta) {
    let txt = String(raw == null ? '' : raw);
    let badgeNote = '';
    const lines = txt.split('\n');
    const first = (lines[0] || '').trim();
    const m = first.match(/^\[([^\]]*已上岗\s*·\s*已加载\s*(\d+)\s*条记忆)\]$/);
    if (m) {
      badgeNote = `已参考 ${m[2]} 条经验`;
      txt = lines.slice(1).join('\n').replace(/^\s*\n/, '');
    }
    const fbReason = (meta && meta.fallback_reason) ? String(meta.fallback_reason) : '';
    return { cleanText: txt.trim(), badgeNote, fallbackReason: fbReason };
  }

  function renderChatMarkdown(rawText) {
    const src = String(rawText == null ? '' : rawText).replace(/\r\n/g, '\n');
    const lines = src.split('\n');
    const blocks = [];
    let inCode = false;
    let codeLines = [];
    let listType = '';
    let listItems = [];

    const fmtInline = (s) => esc(s)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/@([\u4e00-\u9fffA-Za-z0-9_]{1,16})/g, '<span class="mention-hl">@$1</span>');

    const flushList = () => {
      if (!listItems.length) return;
      blocks.push(`<${listType}>${listItems.map((it) => `<li>${fmtInline(it)}</li>`).join('')}</${listType}>`);
      listItems = [];
      listType = '';
    };

    for (const rawLn of lines) {
      const trimmed = rawLn.trim();
      if (trimmed.startsWith('```')) {
        flushList();
        if (inCode) {
          blocks.push(`<pre><code>${esc(codeLines.join('\n'))}</code></pre>`);
          codeLines = [];
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }
      if (inCode) {
        codeLines.push(rawLn);
        continue;
      }
      if (!trimmed) {
        flushList();
        continue;
      }
      if (/^#{1,3}\s+/.test(trimmed)) {
        flushList();
        const lvl = trimmed.startsWith('### ') ? 'h3' : (trimmed.startsWith('## ') ? 'h2' : 'h1');
        blocks.push(`<${lvl}>${fmtInline(trimmed.replace(/^#{1,3}\s+/, ''))}</${lvl}>`);
        continue;
      }
      if (/^[-*•]\s+/.test(trimmed)) {
        if (listType && listType !== 'ul') flushList();
        listType = 'ul';
        listItems.push(trimmed.replace(/^[-*•]\s+/, ''));
        continue;
      }
      if (/^\d+\.\s+/.test(trimmed)) {
        if (listType && listType !== 'ol') flushList();
        listType = 'ol';
        listItems.push(trimmed.replace(/^\d+\.\s+/, ''));
        continue;
      }
      flushList();
      blocks.push(`<p>${fmtInline(rawLn.trimEnd())}</p>`);
    }
    flushList();
    if (inCode && codeLines.length) {
      blocks.push(`<pre><code>${esc(codeLines.join('\n'))}</code></pre>`);
    }
    return blocks.join('') || '<p></p>';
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

    document.getElementById('mobMenuBtn').addEventListener('click', toggleMobileSidebar);

    document.querySelectorAll('.sidebar .nav-btn[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        closeMobileSidebar();
        switchTab(btn.dataset.tab);
      });
    });

    document.querySelectorAll('#mobileTabbar .mob-tab[data-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        closeMobileSidebar();
        switchTab(btn.dataset.tab);
      });
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeMobileSidebar();
    });

    document.getElementById('topPresenceSelect').addEventListener('change', async (e) => {
      const res = await api('/api/auth/presence', { method: 'POST', body: { presence_status: e.target.value } });
      if (res.ok) {
        toast('在线状态已更新');
        refreshOfficeSnapshot();
      }
    });

    // Home ask (Enter sends, Shift+Enter newline, auto-resize, universal auto-routing by default)
    const homeInp = document.getElementById('homeAskInput');
    homeInp.addEventListener('input', () => {
      homeInp.style.height = 'auto';
      homeInp.style.height = Math.min(160, Math.max(48, homeInp.scrollHeight)) + 'px';
    });
    homeInp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendHomeAsk(true);
      }
    });
    document.getElementById('homeAskBtn').addEventListener('click', () => sendHomeAsk(true));
    document.getElementById('homeRouteBtn').addEventListener('click', openWorkflowQuickPicker);

    // Global Ctrl+K / Cmd+K & Escape
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        openCmdPalette();
      } else if (e.key === 'Escape') {
        if (state.openEnginePicker) {
          state.openEnginePicker = '';
          renderAllEnginePickers();
        }
        const cp = document.getElementById('cmdPaletteBackdrop');
        if (cp && !cp.classList.contains('hidden')) closeCmdPalette();
        else closeModal();
      }
    });
    document.addEventListener('click', (e) => {
      if (state.openEnginePicker && !e.target.closest('.engine-picker-wrap')) {
        state.openEnginePicker = '';
        renderAllEnginePickers();
      }
    });
    const cmdInp = document.getElementById('cmdPaletteInput');
    if (cmdInp) {
      cmdInp.addEventListener('input', () => runCmdSearch(cmdInp.value));
    }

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

    // Workforce sub seg (Capabilities / Workflows / Market / Reviews / Quick Recruit)
    document.querySelectorAll('#wfSubSeg .seg-btn').forEach((b) => {
      b.addEventListener('click', () => setWorkforceSub(b.dataset.sub));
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
    if (localStorage.getItem('aoc_side_collapsed') === '1') {
      document.body.classList.add('side-collapsed');
    }
    applyNavPrefs();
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
      state.departments = boot.departments || [];
      state.officeTree = boot.office_tree || [];
      state.workflows = boot.workflows || [];
      state.workflowRuns = boot.workflow_runs || [];
      state.workCounts = boot.work_counts || state.workCounts || { waiting_you: 0, running: 0, done: 0, archived: 0 };
      state.appVersion = boot.app_version || 'v3.0.1';
      state.latestVersion = boot.latest_version || state.appVersion;
      if (boot.chat_engines) state.chatEngines = boot.chat_engines;
      state.publicDefaultPwdRisk = !!boot.public_default_pwd_risk;
      state.officeSnap = boot.office || null;
      state.onboardingProgress = boot.onboarding_progress || null;
      const guideDone = state.settings.onboarding_completed === '1' || (state.onboardingProgress && state.onboardingProgress.done_count >= 4);
      const guideBtn = document.getElementById('openGuideBtn');
      if (guideBtn) guideBtn.classList.toggle('hidden', !!guideDone);
      if (boot.plugins) state.plugins = boot.plugins;
      if (!state.capEmpId && state.employees.length) state.capEmpId = state.employees[0].id;

      const sname = state.settings.studio_name || '我的数字工作室';
      document.getElementById('sideStudioName').textContent = sname;
      document.title = `${sname} · AgentOffice Core`;
      document.getElementById('navEmpCntBadge').textContent = String(state.employees.length);
      const wfB = document.getElementById('navWfBadge');
      const enWfCnt = (state.workflows || []).filter((w) => w.enabled !== false).length;
      if (wfB) wfB.textContent = `${enWfCnt}流程`;
      const verTag = document.getElementById('verSideTag');
      if (verTag) verTag.textContent = state.latestVersion;
      const verSub = document.getElementById('sideVersionSub');
      if (verSub) verSub.textContent = `数字员工办公室 ${state.appVersion}`;
      const seenVer = localStorage.getItem('aoc_seen_ver') || '';
      const dotEl = document.getElementById('verUnreadDot');
      if (dotEl) dotEl.classList.toggle('hidden', seenVer === state.latestVersion);
      const upgBadge = document.getElementById('upgAvailBadge');
      if (upgBadge) upgBadge.classList.toggle('hidden', !boot.has_upstream_update);

      document.getElementById('kpiEmpCount').textContent = String(state.employees.length);
      document.getElementById('kpiTicketCount').textContent = String((boot.office && boot.office.stats && boot.office.stats.awaiting_tickets) || 0);
      document.getElementById('kpiMemoryCount').textContent = String((boot.office && boot.office.stats && boot.office.stats.total_memories) || 0);

      renderOnboardingCard();
      if (state.currentTab === 'workforce') {
        renderCapabilitiesHub();
        renderWorkflowsView();
        const mktPane = document.getElementById('wfMarketPane');
        if (mktPane && !mktPane.classList.contains('hidden')) renderPluginMarket();
      } else if (state.currentTab === 'work') {
        renderWorkCenter();
      }
    }
    if (pluginsRes.ok) {
      state.plugins = pluginsRes.plugins || [];
    }
    renderPluginNav();
    renderHomeWidgets();
    updateWorkBadges();
    renderAllEnginePickers();

    if (llmRes.ok) {
      state.llmConfig = llmRes;
      updateHomeLlmKpi();
      updateCompactWarnBar();
      renderLlmSettings();
      loadLlmBalances(false);
    }
    loadClientMcpConfig();
    loadCapabilityHubConfig();
  }

  function _getOpenOfficeGroups() {
    try {
      const parsed = JSON.parse(localStorage.getItem('aoc_open_offices') || '{}');
      return (parsed && typeof parsed === 'object') ? parsed : {};
    } catch {
      return {};
    }
  }

  function toggleOfficeNavGroup(suiteId) {
    const map = _getOpenOfficeGroups();
    const wrap = document.querySelector(`.nav-sub-wrap[data-office-wrap="${suiteId}"]`);
    const tog = document.querySelector(`.nav-group-toggle[data-office-id="${suiteId}"]`);
    const currentlyOpen = wrap ? !wrap.classList.contains('is-collapsed') : true;
    const nextOpen = !currentlyOpen;
    map[suiteId] = nextOpen;
    try { localStorage.setItem('aoc_open_offices', JSON.stringify(map)); } catch {}
    if (wrap) wrap.classList.toggle('is-collapsed', !nextOpen);
    if (tog) tog.classList.toggle('is-open', nextOpen);
  }

  function renderPluginNav() {
    const slot = document.getElementById('pluginNavSlot');
    if (!slot) return;
    const tree = state.officeTree || [];
    if (!tree.length) {
      slot.innerHTML = `
        <button type="button" class="nav-btn" onclick="AOC.switchTab('plugins')" title="还没有配置办公室，去部门市场挑一位同事配好工具吧">
          <span class="nav-main"><span>➕</span><span class="nav-lbl muted">去部门市场配办公室</span></span>
        </button>
      `;
    } else {
      const openMap = _getOpenOfficeGroups();
      slot.innerHTML = tree.map((room) => {
        const hasActiveChild = (room.modules || []).some((m) => state.currentTab === 'plugin:' + m.id);
        const isOpen = openMap[room.id] !== false || hasActiveChild;
        const empCnt = (room.employees || []).length;
        return `
          <div class="office-nav-group">
            <button type="button" class="nav-group-toggle ${isOpen ? 'is-open' : ''}" data-office-id="${esc(room.id)}" onclick="AOC.toggleOfficeNavGroup('${esc(room.id)}')">
              <span class="nav-group-main">
                <span>${esc(room.icon)}</span>
                <span class="nav-lbl">${esc(room.name)}</span>
              </span>
              <span class="nav-group-right">
                <span class="nav-pill num">${(room.modules || []).length}项</span>
                <span class="nav-group-chevron">▸</span>
              </span>
            </button>
            <div class="nav-sub-wrap ${isOpen ? '' : 'is-collapsed'}" data-office-wrap="${esc(room.id)}">
              ${(room.modules || []).map((m) => `
                <button type="button" class="nav-btn is-sub ${state.currentTab === 'plugin:' + m.id ? 'active' : ''}" data-plugin="${esc(m.id)}">
                  <span class="nav-main"><span>${esc(m.icon)}</span><span class="nav-lbl">${esc(m.name)}</span></span>
                </button>
              `).join('')}
              ${empCnt ? `
                <button type="button" class="nav-btn is-sub" onclick="AOC.openCapabilityFor('${esc(room.first_agent_id)}')">
                  <span class="nav-main"><span>👥</span><span class="nav-lbl">本室同事 (${empCnt}人)</span></span>
                </button>
              ` : ''}
            </div>
          </div>
        `;
      }).join('');
      slot.querySelectorAll('[data-plugin]').forEach((btn) => {
        btn.addEventListener('click', () => {
          closeMobileSidebar();
          switchTab('plugin', btn.dataset.plugin);
        });
      });
    }
    const badge = document.getElementById('navPluginsBadge');
    if (badge) badge.textContent = tree.length ? `${tree.length}间已开` : '招人·配室';
  }

  function closeMobileSidebar() {
    const sb = document.getElementById('sidebar');
    const bd = document.getElementById('sidebarBackdrop');
    if (sb) sb.classList.remove('is-open');
    if (bd) bd.classList.add('hidden');
  }

  function toggleMobileSidebar() {
    const sb = document.getElementById('sidebar');
    const bd = document.getElementById('sidebarBackdrop');
    if (!sb) return;
    const willOpen = !sb.classList.contains('is-open');
    sb.classList.toggle('is-open', willOpen);
    if (bd) bd.classList.toggle('hidden', !willOpen);
  }

  function setWorkforceSub(sub) {
    const targetSub = sub || 'capabilities';
    document.querySelectorAll('#wfSubSeg .seg-btn').forEach((x) => {
      x.classList.toggle('active', x.dataset.sub === targetSub);
    });
    const capPane = document.getElementById('wfCapabilitiesPane');
    const wflPane = document.getElementById('wfWorkflowsPane');
    const mktPane = document.getElementById('wfMarketPane');
    const revPane = document.getElementById('wfReviewsPane');
    const recPane = document.getElementById('wfRecruitPane');
    if (capPane) capPane.classList.toggle('hidden', targetSub !== 'capabilities');
    if (wflPane) wflPane.classList.toggle('hidden', targetSub !== 'workflows');
    if (mktPane) mktPane.classList.toggle('hidden', targetSub !== 'market');
    if (revPane) revPane.classList.toggle('hidden', targetSub !== 'reviews');
    if (recPane) recPane.classList.toggle('hidden', targetSub !== 'recruit');
    if (targetSub === 'capabilities') renderCapabilitiesHub();
    else if (targetSub === 'workflows') renderWorkflowsView();
    else if (targetSub === 'market') renderPluginMarket();
    else if (targetSub === 'reviews') renderReviewsHub();
  }

  function updateWorkBadges() {
    const c = state.workCounts || { waiting_you: 0, running: 0, done: 0, archived: 0 };
    const waitN = Number(c.waiting_you || 0);
    const wb = document.getElementById('navWorkBadge');
    if (wb) {
      wb.textContent = String(waitN);
      wb.classList.toggle('hidden', waitN <= 0);
    }
    const mb = document.getElementById('mobWorkBadge');
    if (mb) {
      mb.textContent = waitN > 99 ? '99+' : String(waitN);
      mb.classList.toggle('hidden', waitN <= 0);
    }
    const strip = document.getElementById('homeWorkStrip');
    if (strip) {
      const wN = Number(c.waiting_you || 0);
      const rN = Number(c.running || 0);
      const dN = Number(c.done || 0);
      strip.innerHTML = `
        <button type="button" class="home-work-chip ${wN > 0 ? 'is-warn' : ''}" onclick="AOC.openWorkCenter('waiting_you')">
          <span>🟠 等你拍板</span><strong class="num">${wN}</strong>
        </button>
        <button type="button" class="home-work-chip" onclick="AOC.openWorkCenter('running')">
          <span>⚡ 推进中</span><strong class="num">${rN}</strong>
        </button>
        <button type="button" class="home-work-chip" onclick="AOC.openWorkCenter('done')">
          <span>✅ 已完成</span><strong class="num">${dN}</strong>
        </button>
      `;
    }
  }

  async function openWorkCenter(filter = '') {
    if (filter) state.workFilter = filter;
    await switchTab('work');
  }

  async function setWorkFilter(filter) {
    state.workFilter = filter || 'waiting_you';
    await renderWorkCenter();
  }

  async function renderWorkCenter() {
    const root = document.getElementById('workCenterRoot');
    if (!root) return;
    const f = state.workFilter || 'waiting_you';
    const res = await api(`/api/work-items?status=${encodeURIComponent(f)}`);
    if (!res || !res.ok) {
      root.innerHTML = '<div class="bento-card muted">暂时无法加载工作中心</div>';
      return;
    }
    state.workItems = res.items || [];
    state.workCounts = res.counts || state.workCounts;
    updateWorkBadges();
    const c = state.workCounts || { waiting_you: 0, running: 0, done: 0, archived: 0 };

    const filters = [
      { id: 'waiting_you', label: `🟠 等你拍板 (${c.waiting_you || 0})` },
      { id: 'running', label: `⚡ 推进中 (${c.running || 0})` },
      { id: 'done', label: `✅ 已完成 (${c.done || 0})` },
      { id: 'archived', label: `📦 已归档 (${c.archived || 0})` },
    ];

    const cardsHtml = state.workItems.length
      ? `<div class="work-cards-grid">${state.workItems.map((it) => {
          const lastEv = (it.events && it.events.length) ? it.events[it.events.length - 1] : null;
          let btns = '';
          if (it.status === 'waiting_you') {
            btns = `
              <button type="button" class="btn btn-sm btn-primary" onclick="AOC.actOnWorkItem('${esc(it.id)}','approve',false)">✅ 批准</button>
              <button type="button" class="btn btn-sm btn-danger" onclick="AOC.actOnWorkItem('${esc(it.id)}','reject',true)">↩ 打回</button>
            `;
          } else if (it.status === 'running') {
            btns = `
              <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.actOnWorkItem('${esc(it.id)}','advance',false)">▶ 推进</button>
              <button type="button" class="btn btn-sm btn-primary" onclick="AOC.actOnWorkItem('${esc(it.id)}','complete',false)">✅ 完成</button>
            `;
          } else if (it.status === 'done') {
            btns = `<button type="button" class="btn btn-sm btn-tonal" onclick="AOC.actOnWorkItem('${esc(it.id)}','archive',false)">📦 归档</button>`;
          } else if (it.status === 'archived') {
            btns = `<button type="button" class="btn btn-sm btn-tonal" onclick="AOC.actOnWorkItem('${esc(it.id)}','reopen',false)">🔄 重新打开</button>`;
          }
          return `
            <div class="work-card ${it.status === 'waiting_you' ? 'is-waiting' : ''}" data-wk-id="${esc(it.id)}">
              <div class="work-card-head">
                <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                  <span class="badge-soft num">${esc(it.code)}</span>
                  <span class="badge-soft">${esc(it.source_label)}</span>
                  <span class="badge-soft ${it.status === 'waiting_you' ? 'badge-amber' : (it.status === 'done' ? 'badge-green' : 'badge-blue')}">${esc(it.status_label)}</span>
                </div>
                ${it.owner_alias ? `<span class="badge-soft">👤 ${esc(it.owner_alias)}</span>` : ''}
              </div>
              <div>
                <strong style="font-size:15px;line-height:1.4;display:block;">${esc(it.title)}</strong>
                ${it.brief ? `<div class="muted" style="font-size:12.5px;margin-top:4px;line-height:1.5;">${esc(it.brief.slice(0, 140))}</div>` : ''}
              </div>
              <div class="work-last-ev">
                ${lastEv ? `${esc(lastEv.actor || '')}：${esc(lastEv.text || '')}` : '刚创建'}
                <span class="muted" style="margin-left:6px;font-size:11px;">· ${esc(it.updated_at)}</span>
              </div>
              <div class="work-card-actions">${btns}</div>
            </div>
          `;
        }).join('')}</div>`
      : '<div class="bento-card empty" style="padding:36px 20px;">当前分类下暂无工作项，可以直接在上方用一句话新建，或从首页/聊天室一键转入跟踪。</div>';

    root.innerHTML = `
      <div class="work-shell">
        <div class="bento-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:10px;">
            <div>
              <h2 style="margin:0;font-size:17px;">📋 统一工作中心</h2>
              <div class="muted" style="font-size:12.5px;margin-top:2px;">把对话转跟踪、跨岗交接单、成型工作流运行态和本机算力派活收拢到一屏处理。</div>
            </div>
          </div>
          <form id="workQuickForm" class="work-quick-form">
            <input id="workQuickTitle" class="inp" style="flex:1;min-width:220px;" placeholder="一句话新建要跟进的事，例如：本周五前确认客户最终报价" required />
            <button type="submit" class="btn btn-primary">+ 新建跟进</button>
          </form>
        </div>

        <div class="seg-group" style="align-self:flex-start;max-width:100%;flex-wrap:wrap;">
          ${filters.map((flt) => `
            <button type="button" class="seg-btn ${f === flt.id ? 'active' : ''}" onclick="AOC.setWorkFilter('${esc(flt.id)}')">${esc(flt.label)}</button>
          `).join('')}
        </div>

        ${cardsHtml}
      </div>
    `;

    const qf = document.getElementById('workQuickForm');
    if (qf) qf.addEventListener('submit', submitQuickWork);
  }

  async function submitQuickWork(e) {
    e.preventDefault();
    const inp = document.getElementById('workQuickTitle');
    const title = (inp ? inp.value : '').trim();
    if (!title) return;
    const res = await api('/api/work-items', { method: 'POST', body: { title, source: 'manual', status: 'running' } });
    if (!res.ok) return toast(res.error || '新建失败');
    if (inp) inp.value = '';
    state.workCounts = res.counts || state.workCounts;
    state.workFilter = 'running';
    toast('已加入工作中心推进中');
    await renderWorkCenter();
    updateWorkBadges();
  }

  async function actOnWorkItem(id, action, needNote = false) {
    let note = '';
    if (needNote) {
      const entered = window.prompt('写一句打回修改意见（可选）：', '');
      if (entered === null) return;
      note = entered.trim();
    }
    const res = await api(`/api/work-items/${encodeURIComponent(id)}/action`, {
      method: 'POST',
      body: { action, note },
    });
    if (!res.ok) return toast(res.error || '操作失败');
    state.workCounts = res.counts || state.workCounts;
    toast(res.captured_encounter ? '已打回并自动沉淀为经验' : '状态已更新');
    await renderWorkCenter();
    await loadAllMeta();
  }

  async function trackHomeReplyAsWork() {
    if (!state.lastHomeAsk) return;
    const d = state.lastHomeAsk;
    const res = await api('/api/work-items', {
      method: 'POST',
      body: {
        title: d.title.slice(0, 50),
        brief: d.brief.slice(0, 400),
        source: 'chat',
        status: 'running',
        owner_agent_id: d.owner_agent_id || '',
        owner_alias: d.owner_alias || '',
        room_id: d.room_id || 'grp:all-team',
      },
    });
    if (!res.ok) return toast(res.error || '转跟踪失败');
    state.workCounts = res.counts || state.workCounts;
    updateWorkBadges();
    toast('已加入「📋 工作」推进跟踪');
  }

  async function trackMsgAsWork(idx) {
    const m = (state.activeRoomMessages || [])[idx];
    if (!m) return;
    const cleanBody = String(m.content || '').replace(/^\[[^\]]+\]\s*/, '').trim();
    const title = cleanBody.split(/\r?\n/)[0].slice(0, 46) || '聊天转跟踪事项';
    const isAgent = m.sender_type === 'agent';
    const ownerAlias = isAgent ? String(m.sender_name || '').split(' · ')[0].trim() : '';
    const res = await api('/api/work-items', {
      method: 'POST',
      body: {
        title,
        brief: cleanBody.slice(0, 400),
        source: 'chat',
        status: 'running',
        owner_agent_id: isAgent ? (m.sender_id || '') : '',
        owner_alias: ownerAlias,
        room_id: state.activeRoomId || 'grp:all-team',
      },
    });
    if (!res.ok) return toast(res.error || '转跟踪失败');
    state.workCounts = res.counts || state.workCounts;
    updateWorkBadges();
    toast('已转为「📋 工作」跟踪事项');
  }

  async function switchTab(tab, pluginId = '') {
    let pendingWfSub = '';
    if (tab === 'plugins') {
      tab = 'workforce';
      pendingWfSub = 'market';
    }
    closeMobileSidebar();
    state.currentTab = pluginId ? `plugin:${pluginId}` : tab;
    document.querySelectorAll('.sidebar .nav-btn').forEach((b) => {
      const match = pluginId ? b.dataset.plugin === pluginId : b.dataset.tab === tab;
      b.classList.toggle('active', !!match);
    });
    document.querySelectorAll('#mobileTabbar .mob-tab[data-tab]').forEach((b) => {
      const match = !pluginId && b.dataset.tab === tab;
      b.classList.toggle('active', !!match);
    });
    document.querySelectorAll('.tab-pane').forEach((p) => p.classList.add('hidden'));
    const pane = document.getElementById('tab-' + tab);
    if (pane) pane.classList.remove('hidden');

    const titleMap = {
      home: '✦ 首页',
      chatroom: '💬 消息',
      work: '📋 工作',
      workforce: '🧬 团队',
      office: '🏢 办公室',
      plugins: '🏬 招人 · 开部门',
      byoa: '🔌 MCP 与本机算力',
      settings: '⚙️ 设置',
    };
    const pObj = state.plugins.find((x) => x.id === pluginId);
    document.getElementById('topTabTitle').textContent = pObj ? `${pObj.icon} ${pObj.name}` : (titleMap[tab] || '工作台');

    if (tab === 'home') {
      updateHeroTimeGreeting();
      startHomeSloganTyping(false);
      updateWorkBadges();
    } else if (tab === 'chatroom') {
      await loadRooms();
      await loadTickets();
    } else if (tab === 'work') {
      await renderWorkCenter();
    } else if (tab === 'office') {
      await refreshOfficeSnapshot();
      ensureOfficeStage();
    } else if (tab === 'workforce') {
      if (pendingWfSub) {
        setWorkforceSub(pendingWfSub);
      } else {
        await renderCapabilitiesHub();
        renderWorkflowsView();
      }
    } else if (tab === 'settings') {
      populateSysSettings();
      loadClientMcpConfig();
      loadCapabilityHubConfig();
      loadUsersCollabCard();
    } else if (tab === 'byoa') {
      await renderByoaHub();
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

  async function mountCustomModule(root, pObj) {
    const pid = pObj.id;
    const tpl = pObj.template_type || 'table';
    const fields = Array.isArray(pObj.fields) ? pObj.fields : [];

    async function refresh() {
      const res = await api(`/api/ext/${encodeURIComponent(pid)}/items`);
      const items = (res && res.items) || [];
      const hdrHtml = `
        <div class="bento-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
            <div>
              <strong style="font-size:17px;">${esc(pObj.icon)} ${esc(pObj.name)}</strong>
              <div class="muted" style="font-size:12.5px;margin-top:2px;">${esc(pObj.description || '零代码自建工作模块')}</div>
            </div>
            <div style="display:flex;gap:8px;align-items:center;">
              <span class="badge-soft badge-purple">自建·${tpl === 'kanban' ? '看板' : (tpl === 'embed' ? '外嵌网页' : '台账表')}</span>
              <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.deleteCustomModule('${esc(pid)}')">删除模块</button>
            </div>
          </div>
          ${tpl !== 'embed' ? `
            <form id="cmodAddForm" style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;">
              <input id="cmodTitleInp" class="inp" style="flex:2;min-width:180px;" placeholder="新增一条事项标题..." required />
              ${fields.slice(0, 2).map((f) => `<input class="inp cmod-extra-inp" data-fkey="${esc(f.key)}" style="flex:1;min-width:120px;" placeholder="${esc(f.label)}（选填）" />`).join('')}
              <button type="submit" class="btn btn-primary btn-sm">+ 添加</button>
            </form>
          ` : ''}
        </div>
      `;

      let bodyHtml = '';
      if (tpl === 'embed') {
        const u = pObj.external_url || '';
        bodyHtml = u
          ? `<div class="bento-card" style="padding:0;overflow:hidden;">
               <div style="padding:10px 14px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;">
                 <span class="muted" style="font-size:12px;word-break:break-all;">${esc(u)}</span>
                 <a href="${esc(u)}" target="_blank" rel="noopener" class="btn btn-sm btn-tonal">新窗口打开 ↗</a>
               </div>
               <iframe src="${esc(u)}" style="width:100%;height:560px;border:0;background:#fff;"></iframe>
             </div>`
          : '<div class="bento-card muted">暂无配置外嵌网址。</div>';
      } else if (tpl === 'kanban') {
        const cols = [
          { id: 'todo', label: '📌 待处理', next: 'doing', nextLbl: '开始推进 →' },
          { id: 'doing', label: '⚡ 进行中', next: 'done', nextLbl: '标为完成 ✓' },
          { id: 'done', label: '✅ 已完成', next: 'todo', nextLbl: '重开' },
        ];
        bodyHtml = `
          <div class="cmod-kanban-grid">
            ${cols.map((c) => {
              const list = items.filter((it) => it.status === c.id);
              return `
                <div class="cmod-col">
                  <div style="display:flex;justify-content:space-between;align-items:center;">
                    <strong style="font-size:13.5px;">${c.label}</strong>
                    <span class="badge-soft num">${list.length}</span>
                  </div>
                  ${list.length ? list.map((it) => `
                    <div class="bento-card" style="padding:10px 12px;">
                      <div style="font-weight:600;font-size:13.5px;">${esc(it.title)}</div>
                      <div class="muted" style="font-size:11.5px;margin-top:4px;">${fields.map((f) => (it.fields && it.fields[f.key]) ? `${esc(f.label)}：${esc(it.fields[f.key])}` : '').filter(Boolean).join(' · ') || esc(it.created_at.slice(0, 10))}</div>
                      <div style="display:flex;justify-content:space-between;gap:6px;margin-top:8px;">
                        <button type="button" class="btn btn-sm btn-tonal cmod-move-btn" data-id="${esc(it.id)}" data-st="${c.next}">${c.nextLbl}</button>
                        <button type="button" class="btn btn-sm btn-ghost cmod-del-btn" data-id="${esc(it.id)}" style="color:var(--red);">删</button>
                      </div>
                    </div>
                  `).join('') : '<div class="muted" style="font-size:12px;padding:12px 0;">空</div>'}
                </div>
              `;
            }).join('')}
          </div>
        `;
      } else {
        bodyHtml = `
          <div class="bento-card">
            ${items.length ? items.map((it) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 4px;border-bottom:1px solid var(--border);flex-wrap:wrap;">
                <div style="display:flex;align-items:center;gap:10px;min-width:0;flex:1;">
                  <input type="checkbox" class="cmod-chk" data-id="${esc(it.id)}" data-cur="${esc(it.status)}" ${it.status === 'done' ? 'checked' : ''} style="width:16px;height:16px;cursor:pointer;" />
                  <div style="min-width:0;">
                    <div style="font-weight:600;${it.status === 'done' ? 'text-decoration:line-through;opacity:0.6;' : ''}">${esc(it.title)}</div>
                    <div class="muted" style="font-size:12px;">${fields.map((f) => (it.fields && it.fields[f.key]) ? `${esc(f.label)}：${esc(it.fields[f.key])}` : '').filter(Boolean).join(' · ') || esc(it.created_at)}</div>
                  </div>
                </div>
                <button type="button" class="btn btn-sm btn-ghost cmod-del-btn" data-id="${esc(it.id)}" style="color:var(--red);">删除</button>
              </div>
            `).join('') : '<div class="empty" style="padding:24px;">还没有记录，在上方输入第一条吧。</div>'}
          </div>
        `;
      }
      root.innerHTML = hdrHtml + bodyHtml;

      root.querySelector('#cmodAddForm')?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const title = root.querySelector('#cmodTitleInp').value.trim();
        if (!title) return;
        const fieldsVal = {};
        root.querySelectorAll('.cmod-extra-inp').forEach((inp) => {
          if (inp.value.trim()) fieldsVal[inp.dataset.fkey] = inp.value.trim();
        });
        await api(`/api/ext/${encodeURIComponent(pid)}/quick`, { method: 'POST', body: { title, fields: fieldsVal } });
        refresh();
      });
      root.querySelectorAll('.cmod-move-btn').forEach((b) => {
        b.addEventListener('click', async () => {
          await api(`/api/ext/${encodeURIComponent(pid)}/save`, { method: 'POST', body: { id: b.dataset.id, status: b.dataset.st } });
          refresh();
        });
      });
      root.querySelectorAll('.cmod-chk').forEach((chk) => {
        chk.addEventListener('change', async () => {
          const nxt = chk.dataset.cur === 'done' ? 'todo' : 'done';
          await api(`/api/ext/${encodeURIComponent(pid)}/save`, { method: 'POST', body: { id: chk.dataset.id, status: nxt } });
          refresh();
        });
      });
      root.querySelectorAll('.cmod-del-btn').forEach((b) => {
        b.addEventListener('click', async () => {
          await api(`/api/ext/${encodeURIComponent(pid)}/delete`, { method: 'POST', body: { id: b.dataset.id } });
          refresh();
        });
      });
    }
    await refresh();
  }

  async function mountPlugin(pluginId) {
    const root = document.getElementById('pluginMountRoot');
    const pObj = state.plugins.find((x) => x.id === pluginId);
    if (!pObj) {
      root.innerHTML = '<div class="bento-card">该插件暂不可用。</div>';
      return;
    }
    if (pObj.is_custom) {
      return await mountCustomModule(root, pObj);
    }
    if (!pObj.has_panel) {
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
    const f = state.storeFilter || 'all';
    const cats = Array.from(new Set(state.plugins.map((p) => p.category || '效率与日常')));
    const mktCats = Array.from(new Set(state.market.map((x) => x.category)));

    const suitesHtml = (f === 'all' || f === 'suites') ? `
      <div style="margin-bottom:20px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap;">
          <div>
            <strong style="font-size:16px;">🏢 专职办公室样板间（开张一间，左侧栏自动长出这间办公室和二级工具）</strong>
            <div class="muted" style="font-size:12.5px;">默认不强塞预制办公室；需要哪一块业务，再在这里一键开张对应办公室。</div>
          </div>
          <span class="badge-soft badge-blue num">${(state.officeTree || []).length} / ${state.departments.length} 间已进左栏</span>
        </div>
        <div class="suites-grid">
          ${state.departments.map((d) => `
            <div class="suite-card ${d.is_opened ? 'is-ready' : ''}">
              <div>
                <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;">
                  <div>
                    <strong style="font-size:16px;">${esc(d.icon)} ${esc(d.name)}</strong>
                    <div class="muted" style="font-size:12.5px;margin-top:3px;">${esc(d.tagline)}</div>
                  </div>
                  <span class="badge-soft ${d.is_opened ? 'badge-green' : 'badge-blue'} num">
                    ${d.is_opened ? '✓ 已开张' : `${d.hired_count}/${d.total_employees}人 · ${d.modules_enabled_count}/${d.total_modules}配置`}
                  </span>
                </div>

                <div style="margin-top:12px;">
                  <div class="suite-row-lbl">👤 坐镇员工（单请员工时也会提示配齐这间办公室）</div>
                  <div class="suite-pills">
                    ${(d.employees_detail || []).map((em) => `
                      <button type="button" class="suite-chip ${em.onboarded ? 'is-on' : ''}" onclick="${em.onboarded ? `AOC.openCapabilityFor('${esc(em.agent_id)}')` : `AOC.onboardMarket('${esc(em.template_key)}')`}">
                        <span>${esc(em.badge_icon)} ${esc(em.alias)}</span>
                        <span>${em.onboarded ? '在岗' : '+请上岗'}</span>
                      </button>
                    `).join('')}
                  </div>
                </div>

                <div style="margin-top:10px;">
                  <div class="suite-row-lbl">🛋️ 办公室配置（二级子菜单工具）</div>
                  <div class="suite-pills">
                    ${(d.modules_detail || []).map((pm) => `
                      <button type="button" class="suite-chip ${pm.enabled ? 'is-on' : ''}" onclick="${pm.enabled ? `AOC.switchTab('plugin','${esc(pm.id)}')` : `AOC.togglePlugin('${esc(pm.id)}', true)`}">
                        <span>${esc(pm.icon)} ${esc(pm.name)}</span>
                        <span>${pm.enabled ? '已配' : '+配进办公室'}</span>
                      </button>
                    `).join('')}
                  </div>
                </div>

                ${(d.workflows_detail || []).length ? `
                  <div style="margin-top:10px;">
                    <div class="suite-row-lbl">🔀 成型办事流程</div>
                    <div class="suite-pills">
                      ${d.workflows_detail.map((w) => `
                        <button type="button" class="suite-chip" onclick="AOC.openWorkflowsTab('${esc(w.id)}')">
                          <span>${esc(w.icon)} 《${esc(w.name)}》</span>
                          <span class="muted num">${w.step_count}步</span>
                        </button>
                      `).join('')}
                    </div>
                  </div>
                ` : ''}
              </div>

              <div style="display:flex;gap:8px;padding-top:8px;border-top:1px solid var(--border);flex-wrap:wrap;">
                ${d.is_opened
                  ? `<button type="button" class="btn btn-sm btn-tonal" style="flex:1;" onclick="AOC.openWorkflowsTab('')">✓ 已显示在左栏 · 看技能流程</button>
                     <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.deactivateDepartment('${esc(d.id)}')">收起办公室</button>`
                  : `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.activateDepartment('${esc(d.id)}')">⚡ 开张「${esc(d.name)}」</button>`}
                ${d.is_custom ? `<button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.deleteCustomSuite('${esc(d.id)}')">删除</button>` : ''}
              </div>
            </div>
          `).join('')}
        </div>
      </div>
    ` : '';

    const modulesHtml = (f === 'all' || f === 'modules') ? `
      <div style="margin-bottom:20px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap;">
          <div>
            <strong style="font-size:16px;">🛋️ 单项办公室配置（9 种工具随开随用，自动归入对应办公室）</strong>
            <div class="muted" style="font-size:12.5px;">开启后自动长在左侧「办公室配置」对应的房间下面，不用就随时收起。</div>
          </div>
          <span class="badge-soft badge-blue num">已开启 ${state.plugins.filter((p) => p.enabled).length} / ${state.plugins.length} 项</span>
        </div>
        ${cats.map((cat) => {
          const items = state.plugins.filter((p) => (p.category || '效率与日常') === cat);
          return `
            <div style="margin-bottom:14px;">
              <div class="muted" style="font-weight:700;font-size:13px;margin-bottom:8px;">${esc(cat)}</div>
              <div class="cards-grid-3">
                ${items.map((p) => {
                  const paired = (p.paired_agents || []).map((al) => {
                    const emp = state.employees.find((e) => e.alias === al);
                    return emp
                      ? `<button type="button" class="suite-chip is-on" style="padding:1px 7px;font-size:11px;" onclick="AOC.openCapabilityFor('${esc(emp.id)}')">${esc(al)} 在岗</button>`
                      : `<button type="button" class="suite-chip" style="padding:1px 7px;font-size:11px;" onclick="AOC.onboardMarketByAlias('${esc(al)}')">+ 请${esc(al)}</button>`;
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
                        ${p.quick_example ? `<div class="muted" style="font-size:11.5px;">💬 直接说：“${esc(p.quick_example)}”</div>` : ''}
                        ${paired ? `<div style="margin-top:6px;display:flex;gap:4px;flex-wrap:wrap;align-items:center;font-size:11.5px;">搭档：${paired}</div>` : ''}
                      </div>
                      <div style="display:flex;gap:8px;">
                        ${p.enabled
                          ? `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.switchTab('plugin','${esc(p.id)}')">打开使用 →</button>
                             <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.togglePlugin('${esc(p.id)}', false)">收起</button>`
                          : `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.togglePlugin('${esc(p.id)}', true)">⚡ 开启模块</button>`}
                      </div>
                    </div>
                  `;
                }).join('')}
              </div>
            </div>
          `;
        }).join('')}
      </div>
    ` : '';

    const peopleHtml = (f === 'all' || f === 'people') ? `
      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;flex-wrap:wrap;">
          <div>
            <strong style="font-size:16px;">👤 16 位专职数字员工单人招用（按 5 大功能区）</strong>
            <div class="muted" style="font-size:12.5px;">单请任意员工上岗时，系统会自动推荐并可一键开启他配套的工作模块。</div>
          </div>
          <span class="badge-soft num">已上岗 ${state.employees.length} 位</span>
        </div>
        ${mktCats.map((cat) => {
          const group = state.market.filter((t) => t.category === cat);
          if (!group.length) return '';
          const head = group[0];
          const unHired = group.filter((t) => !t.boot_core && !t.onboarded);
          return `
            <div class="bento-card" style="margin-bottom:12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
                <div>
                  <strong style="font-size:15px;">${esc(head.zone_icon || '✨')} ${esc(cat)}</strong>
                  <div class="muted" style="font-size:12px;">${esc(head.zone_desc || '')}</div>
                </div>
                ${unHired.length
                  ? `<button type="button" class="btn btn-sm btn-primary" onclick="AOC.onboardBatchZone('${esc(cat)}')">⚡ 一键配齐本区 (${unHired.length}人)</button>`
                  : '<span class="badge-soft badge-green">本区已配齐</span>'}
              </div>
              <div class="cards-grid-3">
                ${group.map((t) => `
                  <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);display:flex;flex-direction:column;justify-content:space-between;gap:8px;">
                    <div>
                      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">
                        <div>
                          <strong style="font-size:14.5px;">${esc(t.badge_icon)} ${esc(t.alias)}（${esc(t.real_name)}）</strong>
                          <div style="font-size:12px;color:var(--accent);font-weight:600;margin-top:2px;">${esc(t.title)}</div>
                        </div>
                        <span class="badge-soft ${t.onboarded ? 'badge-green' : ''}">${t.boot_core ? '出厂自带' : (t.onboarded ? '✓ 在岗' : '可上岗')}</span>
                      </div>
                      <p class="muted" style="font-size:12px;margin:6px 0 2px;">${esc(t.tagline)}</p>
                    </div>
                    <div style="display:flex;gap:6px;">
                      ${t.onboarded
                        ? `<button type="button" class="btn btn-sm btn-tonal" style="flex:1;" onclick="AOC.openCapabilityFor('${esc((state.employees.find((x) => x.alias === t.alias) || {}).id || '')}')">🧬 看技能与经验</button>`
                        : `<button type="button" class="btn btn-sm btn-primary" style="flex:1;" onclick="AOC.onboardMarket('${esc(t.template_key)}')">⚡ 一键上岗</button>`}
                      <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.previewMarketTemplate('${esc(t.template_key)}')">详情</button>
                    </div>
                  </div>
                `).join('')}
              </div>
            </div>
          `;
        }).join('')}
      </div>
    ` : '';

    root.innerHTML = `
      <div class="bento-card" style="margin-bottom:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div>
            <h2 style="margin:0;font-size:17px;">🏬 部门与人才市场</h2>
            <p class="muted" style="margin:4px 0 0;font-size:12.5px;">默认不预先塞满办公室；请同事、开专职办公室，或自己零代码新建部门与工作台模块都会自动长进左侧栏。</p>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openCreateSuiteModal()">+ 新建办公室</button>
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openCreateModuleModal()">+ 新建办公模块</button>
            <div class="seg-group">
              <button type="button" class="seg-btn ${f === 'all' ? 'active' : ''}" onclick="AOC.setStoreFilter('all')">全部</button>
              <button type="button" class="seg-btn ${f === 'suites' ? 'active' : ''}" onclick="AOC.setStoreFilter('suites')">🏢 专职办公室</button>
              <button type="button" class="seg-btn ${f === 'people' ? 'active' : ''}" onclick="AOC.setStoreFilter('people')">👤 人才市场</button>
              <button type="button" class="seg-btn ${f === 'modules' ? 'active' : ''}" onclick="AOC.setStoreFilter('modules')">🛋️ 办公室配置</button>
            </div>
          </div>
        </div>
        <form id="pmQuickForm" style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;">
          <input id="pmQuickInp" class="inp" style="flex:1;min-width:220px;" placeholder="直接说想开什么或招什么人：招一个拼多多售后 / 开张财务室 / 我需要一个客户询价表..." />
          <button type="submit" class="btn btn-primary">一句话办理</button>
          <button type="button" class="btn btn-tonal" onclick="AOC.jumpToAzhaoConsult()">💬 找阿招聊用人需求 →</button>
        </form>
        <div id="pmQuickReply" class="hidden" style="margin-top:10px;padding:10px 12px;border-radius:10px;background:var(--bg);font-size:12.5px;white-space:pre-wrap;"></div>
      </div>
      ${suitesHtml}
      ${peopleHtml}
      ${modulesHtml}
    `;

    const qf = root.querySelector('#pmQuickForm');
    if (qf) {
      qf.addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = root.querySelector('#pmQuickInp').value.trim();
        if (!text) return;
        const r = await api('/api/chat/dispatch', { method: 'POST', body: { content: text, auto_onboard: true } });
        if (r.ok) {
          root.querySelector('#pmQuickInp').value = '';
          const rec = (r.action_receipts && r.action_receipts[0]) || null;
          const secEmp = state.employees.find((em) => em.role_key === 'secretary') || state.employees[0];
          toast(rec ? rec.title : `已由「${(r.target_employee && r.target_employee.alias) || (secEmp && secEmp.alias) || '总控秘书'}」办理`);
          await loadAllMeta();
          const rBox = document.getElementById('pmQuickReply');
          if (rBox) {
            const rawRep = (r.replies && r.replies[0] && r.replies[0].content) || (rec && rec.title) || '已办妥';
            const parsed = parseAgentBubbleDisplay(rawRep, r.replies && r.replies[0] && r.replies[0].meta);
            rBox.innerHTML = renderChatMarkdown(parsed.cleanText || rawRep);
            rBox.classList.add('md-prose');
            rBox.classList.remove('hidden');
          }
        } else {
          toast(r.error || '办理失败');
        }
      });
    }
  }

  function setStoreFilter(mode) {
    state.storeFilter = mode || 'all';
    renderPluginMarket();
  }

  async function activateDepartment(suiteId) {
    const res = await api('/api/departments/activate', { method: 'POST', body: { suite_id: suiteId } });
    if (!res.ok) return toast(res.error || '开张失败');
    const s = res.suite || {};
    const msg = `「${s.name || '办公室'}」已开张并添加到左侧栏！`;
    toast(msg);
    await loadAllMeta();
  }

  async function deactivateDepartment(suiteId) {
    const res = await api('/api/departments/deactivate', { method: 'POST', body: { suite_id: suiteId } });
    if (!res.ok) return toast(res.error || '收起失败');
    toast('已从左侧栏收起这间办公室的配置');
    await loadAllMeta();
  }

  async function togglePlugin(pid, enabled) {
    const res = await api('/api/plugins/toggle', { method: 'POST', body: { plugin_id: pid, enabled } });
    if (res.ok) {
      state.plugins = res.plugins || [];
      if (res.office_tree) state.officeTree = res.office_tree;
      renderPluginNav();
      renderHomeWidgets();
      if (state.currentTab === 'plugins') renderPluginMarket();
      toast(enabled ? `已把「${res.plugin.name}」放进左侧办公室配置` : `已收起「${res.plugin.name}」`);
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
        : '当前还是清爽空桌面，去「🏬 部门市场」请一位同事并配好工具，左栏就会长出对应办公室。';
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

  async function sendHomeAsk(autoRoute = true) {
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
    meta.textContent = '正在为你匹配最合适的同事并处理...';
    box.textContent = '';
    if (sendBtn) sendBtn.disabled = true;

    const curEng = _getEngineChoice();
    const res = await api('/api/chat/dispatch', {
      method: 'POST',
      body: {
        content: text,
        auto_onboard: autoRoute !== false,
        engine_mode: curEng.mode || 'auto',
        byoa_device_id: curEng.device_id || '',
        provider: curEng.mode === 'cloud' ? (curEng.provider || '') : '',
        model: curEng.mode === 'cloud' ? (curEng.model || '') : '',
      },
    });
    if (sendBtn) sendBtn.disabled = false;
    if (!res.ok) {
      meta.textContent = '未能完成处理';
      box.textContent = res.error || '发送失败';
      return;
    }
    const secEmp = state.employees.find((e) => e.role_key === 'secretary') || state.employees[0] || { id: '', alias: '总控秘书', badge_icon: '📋', title: '运营秘书' };
    const targetEmp = res.target_employee || secEmp;
    inp.value = '';
    inp.style.height = '48px';
    if (res.action_receipts && res.action_receipts.length) {
      recBox.innerHTML = renderReceiptPillsHtml(res.action_receipts);
      recBox.classList.remove('hidden');
    }
    const repObj = (res.replies && res.replies[0]) || null;
    const engBadge = (repObj && repObj.meta && repObj.meta.engine_label) ? ` · ${repObj.meta.engine_label}` : '';
    const autoBadge = res.auto_onboarded ? '（已为你自动请上岗）' : '';
    meta.textContent = `${targetEmp.badge_icon || ''} ${targetEmp.alias} · ${targetEmp.title}${autoBadge}${engBadge}`;
    if (jumpBtn && targetEmp.id) {
      jumpBtn.onclick = () => openDmWith(targetEmp.id);
    }
    const reply = repObj ? repObj.content : '已收到';
    state.lastHomeAsk = {
      title: text,
      brief: reply,
      owner_agent_id: targetEmp.id || '',
      owner_alias: targetEmp.alias || '',
      room_id: targetEmp.id ? `dm:admin:${targetEmp.id}` : 'grp:all-team',
    };
    const trackBtn = document.getElementById('homeTrackWorkBtn');
    if (trackBtn) trackBtn.classList.remove('hidden');
    const parsedHome = parseAgentBubbleDisplay(reply, repObj && repObj.meta);
    box.innerHTML = `${parsedHome.fallbackReason ? `<div class="msg-fb-note">☁️ ${esc(parsedHome.fallbackReason)}</div>` : ''}${renderChatMarkdown(parsedHome.cleanText || reply)}`;
    box.classList.add('md-prose');
    loadAllMeta();
  }

  function _getEngineChoice() {
    if (state.engineChoice && typeof state.engineChoice === 'object') return state.engineChoice;
    try {
      const parsed = JSON.parse(localStorage.getItem('aoc_chat_engine_choice') || 'null');
      if (parsed && typeof parsed === 'object' && parsed.mode) {
        state.engineChoice = parsed;
        return parsed;
      }
    } catch {}
    state.engineChoice = { mode: 'auto', device_id: '', provider: '', model: '' };
    return state.engineChoice;
  }

  function _saveEngineChoice(obj) {
    state.engineChoice = Object.assign({ mode: 'auto', device_id: '', provider: '', model: '' }, obj || {});
    try { localStorage.setItem('aoc_chat_engine_choice', JSON.stringify(state.engineChoice)); } catch {}
  }

  function _shortProvName(name) {
    return String(name || '').replace(/（.*?）|\(.*?\)/g, '').split('·')[0].trim() || String(name || '');
  }

  function renderAllEnginePickers() {
    _renderSingleEnginePicker('homeModelPickerMount');
    _renderSingleEnginePicker('deskModelPickerMount');
  }

  function _renderSingleEnginePicker(mountId) {
    const mount = document.getElementById(mountId);
    if (!mount) return;
    const cat = state.chatEngines || {};
    const devs = cat.byoa_devices || [];
    const models = cat.cloud_models || [];
    const cur = _getEngineChoice();
    const pSlot = cat.primary_slot || {};

    let pillCls = '';
    let pillDot = '';
    let pillTxt = '🤖 智能默认';

    if (cur.mode === 'byoa') {
      const dev = devs.find((d) => d.device_id === cur.device_id) || devs[0];
      if (dev && dev.online) {
        pillCls = 'is-byoa-on';
        pillDot = '<span class="engine-dot is-on"></span>';
        pillTxt = `BYOA · ${dev.device_name}`;
      } else if (dev) {
        pillCls = 'is-byoa-off';
        pillDot = '<span class="engine-dot"></span>';
        pillTxt = `${dev.device_name} 离线·兜底`;
      } else {
        pillTxt = '💻 配置 BYOA';
      }
    } else if (cur.mode === 'cloud' && cur.model) {
      const cm = models.find((m) => m.provider === cur.provider && m.model === cur.model);
      const pName = cm ? _shortProvName(cm.provider_name) : cur.provider;
      pillTxt = `☁️ ${pName} · ${cur.model}`;
    } else {
      const onDev = devs.find((d) => d.online);
      if (cat.default_strategy === 'byoa_first' && onDev) {
        pillCls = 'is-byoa-on';
        pillDot = '<span class="engine-dot is-on"></span>';
        pillTxt = `自动优先 · ${onDev.device_name}`;
      } else if (cat.any_cloud_configured && pSlot.model) {
        pillTxt = `☁️ 默认 · ${pSlot.model}`;
      } else {
        pillTxt = '🤖 智能默认 · 切模型';
      }
    }

    const isOpen = state.openEnginePicker === mountId;
    let menuHtml = '';
    if (isOpen) {
      const devRows = devs.length
        ? devs.map((d) => {
            const active = cur.mode === 'byoa' && cur.device_id === d.device_id;
            const caps = (d.capabilities && d.capabilities.length) ? d.capabilities.join('/') : '本机节点';
            return `
              <button type="button" class="engine-opt ${active ? 'is-active' : ''}" onclick="AOC.selectChatEngine('byoa','${esc(d.device_id)}','','')">
                <div class="engine-opt-main">
                  <div class="engine-opt-title"><span class="engine-dot ${d.online ? 'is-on' : ''}"></span><span>${esc(d.device_name)}</span></div>
                  <div class="engine-opt-sub">${d.online ? '在线就绪' : '当前离线（自动切云端兜底）'} · ${esc(caps)}</div>
                </div>
                <span class="badge-soft ${d.online ? 'badge-green' : ''}">${active ? '当前' : (d.online ? '在线' : '离线')}</span>
              </button>
            `;
          }).join('')
        : '<div class="muted" style="font-size:11.5px;padding:4px 8px;">尚未绑定家里 Mac mini 或办公室电脑</div>';

      const cloudRows = models.map((m) => {
        const active = cur.mode === 'cloud' && cur.provider === m.provider && cur.model === m.model;
        return `
          <button type="button" class="engine-opt ${active ? 'is-active' : ''}" style="${m.configured ? '' : 'opacity:0.62;'}" onclick="AOC.selectChatEngine('cloud','','${esc(m.provider)}','${esc(m.model)}')">
            <div class="engine-opt-main">
              <div class="engine-opt-title"><span>☁️ ${esc(m.model)}</span>${m.is_primary ? '<span class="badge-soft badge-blue" style="font-size:10px;">主力</span>' : ''}</div>
              <div class="engine-opt-sub">${esc(m.provider_name)} · ${m.configured ? '密钥已配好' : '未填密钥（需先去设置）'}</div>
            </div>
            ${active ? '<span class="badge-soft badge-green">已选</span>' : ''}
          </button>
        `;
      }).join('');

      menuHtml = `
        <div class="engine-menu" onclick="event.stopPropagation()">
          <button type="button" class="engine-opt ${cur.mode === 'auto' ? 'is-active' : ''}" onclick="AOC.selectChatEngine('auto','','','')">
            <div class="engine-opt-main">
              <div class="engine-opt-title">🔄 智能默认（自动调度）</div>
              <div class="engine-opt-sub">本机 BYOA 在线优先 0 扣费 · 离线自动切云端模型</div>
            </div>
            ${cur.mode === 'auto' ? '<span class="badge-soft badge-blue">默认</span>' : ''}
          </button>

          <div class="engine-sec-lbl">💻 本机 BYOA 算力（0 云端大模型扣费）</div>
          ${devRows}
          <button type="button" class="engine-opt" onclick="AOC.selectChatEngine('_close','','','');AOC.openBindByoaModal()">
            <div class="engine-opt-main">
              <div class="engine-opt-title" style="color:var(--accent);">💻 ${devs.length ? '新增 / 配置我的 BYOA 电脑 ›' : '配置我的 BYOA 电脑（支持 Codex / Ollama）›'}</div>
              <div class="engine-opt-sub">一键复制指令给电脑 AI 自动接入</div>
            </div>
          </button>

          <div class="engine-sec-lbl">☁️ 云端大模型 API（按次/Token 计费）</div>
          ${cloudRows}
          <button type="button" class="engine-opt" onclick="AOC.selectChatEngine('_close','','','');AOC.switchTab('settings')">
            <div class="engine-opt-main">
              <div class="engine-opt-title" style="color:var(--accent);">⚙️ 管理 AI 密钥与查实时余额 ›</div>
            </div>
          </button>
        </div>
      `;
    }

    mount.innerHTML = `
      <button type="button" class="engine-pill-btn ${pillCls}" onclick="AOC.toggleEnginePicker('${esc(mountId)}', event)" title="点击切换本次对话使用的本机 BYOA 或云端大模型">
        ${pillDot}
        <span class="engine-pill-lbl">${esc(pillTxt)}</span>
        <span style="font-size:10px;opacity:0.7;">▾</span>
      </button>
      ${menuHtml}
    `;
  }

  async function toggleEnginePicker(mountId, ev) {
    if (ev) ev.stopPropagation();
    if (state.openEnginePicker === mountId) {
      state.openEnginePicker = '';
      renderAllEnginePickers();
      return;
    }
    state.openEnginePicker = mountId;
    renderAllEnginePickers();
    const fresh = await api('/api/chat/engines').catch(() => null);
    if (fresh && fresh.ok && state.openEnginePicker === mountId) {
      state.chatEngines = fresh;
      renderAllEnginePickers();
    }
  }

  function selectChatEngine(mode, deviceId, provider, model) {
    state.openEnginePicker = '';
    if (mode === '_close') {
      renderAllEnginePickers();
      return;
    }
    _saveEngineChoice({
      mode: mode || 'auto',
      device_id: deviceId || '',
      provider: provider || '',
      model: model || '',
    });
    renderAllEnginePickers();
    if (mode === 'cloud') {
      const cat = state.chatEngines || {};
      const cm = (cat.cloud_models || []).find((m) => m.provider === provider && m.model === model);
      if (cm && !cm.configured) {
        toast(`已选中 ${model}（请先在「系统与 AI 设置」填入该平台密钥）`);
        return;
      }
      toast(`已切换模型：${model}`);
    } else if (mode === 'byoa') {
      toast('已切换为指定 BYOA 本机算力优先执行');
    } else {
      toast('已切换为智能默认调度');
    }
  }

  function quickHomeAsk(q) {
    const inp = document.getElementById('homeAskInput');
    inp.value = q;
    sendHomeAsk(true);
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
    const mobB = document.getElementById('mobUnreadBadge');
    if (mobB) {
      mobB.textContent = totalUnread > 99 ? '99+' : String(totalUnread);
      mobB.classList.toggle('hidden', totalUnread === 0);
    }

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

    if (!state.activeRoomId || !state.rooms.some((r) => r.id === state.activeRoomId)) {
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
    const actEl = document.getElementById('deskRoomActions');
    if (actEl) {
      const hrEmp = state.employees.find((e) => e.role_key === 'hr');
      const isHrRoom = !!(room && ((hrEmp && (room.id.includes(hrEmp.id) || (room.title && room.title.includes(hrEmp.alias)))) || (room.title && room.title.includes('人事'))));
      if (isHrRoom) {
        actEl.innerHTML = `
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.switchTab('workforce')">✨ 一句话招新员工</button>
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openCreateSuiteModal()">🏢 新建办公室</button>
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openCreateModuleModal()">🛋️ 新建办公模块</button>
          </div>
        `;
      } else {
        actEl.innerHTML = '';
      }
    }

    const mbar = document.getElementById('deskMentionBar');
    mbar.innerHTML = state.employees.map((e) => `
      <button type="button" class="quick-pill" style="padding:3px 9px;font-size:11.5px;" onclick="AOC.insertMention('${esc(e.alias)}')">@${esc(e.alias)}</button>
    `).join('');

    const draft = localStorage.getItem('aoc.draft.' + state.activeRoomId) || '';
    const inp = document.getElementById('deskMsgInput');
    if (document.activeElement !== inp) inp.value = draft;

    const res = await api(`/api/im/messages?room_id=${encodeURIComponent(state.activeRoomId)}`);
    if (!res.ok) return;
    state.activeRoomMessages = res.messages || [];
    const scroll = document.getElementById('deskMsgsScroll');
    const nearBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 120;
    scroll.innerHTML = state.activeRoomMessages.map((m, idx) => {
      const cls = m.sender_type === 'human' ? 'is-human' : (m.sender_type === 'system' ? 'is-system' : 'is-agent');
      if (cls === 'is-system') return `<div class="msg-row is-system">${esc(m.content)}</div>`;
      const receipts = (m.meta && m.meta.action_receipts) || [];
      let bodyHtml = '';
      let badgeNote = '';
      let fbHtml = '';
      if (cls === 'is-human') {
        bodyHtml = esc(m.content).replace(/@([\u4e00-\u9fffA-Za-z0-9_]{1,16})/g, '<span class="mention-hl">@$1</span>');
      } else {
        const parsed = parseAgentBubbleDisplay(m.content, m.meta);
        badgeNote = parsed.badgeNote;
        if (parsed.fallbackReason) {
          fbHtml = `<div class="msg-fb-note">☁️ ${esc(parsed.fallbackReason)}</div>`;
        }
        bodyHtml = renderChatMarkdown(parsed.cleanText || m.content);
      }
      const modeTag = cls === 'is-agent'
        ? ((m.meta && m.meta.engine_label)
            ? String(m.meta.engine_label)
            : ((m.meta && m.meta.mode === 'llm') ? `☁️ ${(m.meta && m.meta.model) || '云端大模型'}` : '💬 快捷应答'))
        : '';
      return `
        <div class="msg-row ${cls}">
          <div class="msg-meta">
            <span>${esc(m.sender_badge || '')} <strong>${esc(m.sender_name)}</strong></span>
            ${modeTag ? `<span class="badge-soft" style="font-size:10.5px;padding:1px 6px;">${esc(modeTag)}</span>` : ''}
            ${badgeNote ? `<span class="badge-soft badge-green" style="font-size:10.5px;padding:1px 6px;">${esc(badgeNote)}</span>` : ''}
            <span>${esc(m.created_at)}</span>
            ${m.sender_type === 'agent' ? `<button type="button" class="btn btn-sm btn-ghost" style="height:22px;padding:0 6px;font-size:11px;" onclick="AOC.saveMsgRule('${esc(m.sender_id)}', '${esc(m.sender_name)}')">📌 记住这条做法</button>` : ''}
            <button type="button" class="btn btn-sm btn-ghost" style="height:22px;padding:0 6px;font-size:11px;" onclick="AOC.trackMsgAsWork(${idx})">📌 转为工作</button>
          </div>
          <div class="msg-bubble md-prose">${fbHtml}${bodyHtml}</div>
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
    const curEng = _getEngineChoice();
    const res = await api('/api/im/send', {
      method: 'POST',
      body: {
        room_id: state.activeRoomId,
        content: text,
        engine_mode: curEng.mode || 'auto',
        byoa_device_id: curEng.device_id || '',
        provider: curEng.mode === 'cloud' ? (curEng.provider || '') : '',
        model: curEng.mode === 'cloud' ? (curEng.model || '') : '',
      },
    });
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

  /* ==================== Capabilities Hub (Memories + Skills) & Formed Workflows ==================== */
  async function openCapabilityFor(agentId) {
    if (agentId) state.capEmpId = agentId;
    await switchTab('workforce');
    const btn = document.querySelector('#wfSubSeg .seg-btn[data-sub="capabilities"]');
    if (btn) btn.click();
  }

  async function openWorkflowsTab(highlightWfId) {
    if (highlightWfId) {
      state.wflSelectedId = highlightWfId;
      state.wflSelectedStepIdx = 0;
      state.wflDrawerOpen = false;
    }
    await switchTab('workforce');
    const btn = document.querySelector('#wfSubSeg .seg-btn[data-sub="workflows"]');
    if (btn) btn.click();
  }

  async function saveEmpAlias(agentId) {
    const inp = document.getElementById('capAliasInp');
    const errEl = document.getElementById('capAliasErr');
    const alias = (inp ? inp.value : '').trim();
    if (errEl) errEl.textContent = '';
    const res = await api(`/api/employees/${encodeURIComponent(agentId)}`, {
      method: 'PUT',
      body: { alias },
    });
    if (!res || !res.ok) {
      const msg = (res && res.error) || '修改昵称失败';
      if (errEl) errEl.textContent = msg;
      return toast(msg);
    }
    toast(`已更新昵称为「${res.employee.alias}」`);
    await loadAllMeta();
    await renderCapabilitiesHub();
  }

  async function renderCapabilitiesHub() {
    const root = document.getElementById('capHubRoot');
    if (!root) return;
    if (!state.employees.length) {
      root.innerHTML = '<div class="bento-card muted">暂无在岗员工</div>';
      return;
    }
    if (!state.capEmpId || !state.employees.some((e) => e.id === state.capEmpId)) {
      state.capEmpId = state.employees[0].id;
    }
    const cap = await api(`/api/employees/${encodeURIComponent(state.capEmpId)}/capabilities`);
    if (!cap || !cap.ok) {
      root.innerHTML = '<div class="bento-card muted">无法加载员工能力详情</div>';
      return;
    }
    state.capData = cap;
    const emp = cap.employee;
    const skills = cap.skills || [];
    const mems = cap.memories || [];
    const pendingApps = cap.pending_approvals || [];
    const mods = cap.paired_modules || [];
    const wfs = cap.related_workflows || [];

    root.innerHTML = `
      <div class="cap-shell">
        <div class="cap-emp-list">
          ${state.employees.map((e) => `
            <button type="button" class="cap-emp-item ${e.id === emp.id ? 'active' : ''}" onclick="AOC.selectCapEmp('${esc(e.id)}')">
              <div style="min-width:0;">
                <div style="font-weight:700;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(e.badge_icon)} ${esc(e.alias)}</div>
                <div class="muted" style="font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(e.department_name)}</div>
              </div>
              <span class="badge-soft num" style="font-size:11px;">${e.memory_count}条</span>
            </button>
          `).join('')}
        </div>

        <div style="display:flex;flex-direction:column;gap:14px;min-width:0;">
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;">
              <div>
                <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:4px;">
                  <span class="badge-soft">${esc(emp.department_name)}</span>
                  ${cap.suite ? `<span class="badge-soft badge-blue">${esc(cap.suite.icon)} ${esc(cap.suite.name)}</span>` : ''}
                  <span class="badge-soft num">${skills.filter((s) => s.enabled).length} 项技能 · ${mems.length} 条经验</span>
                </div>
                <h2 style="margin:4px 0 2px;font-size:19px;">${esc(emp.badge_icon)} ${esc(emp.alias)}（${esc(emp.real_name)}）· ${esc(emp.title)}</h2>
                <div style="display:flex;gap:6px;align-items:center;margin-top:6px;flex-wrap:wrap;">
                  <span class="muted" style="font-size:12px;">昵称：</span>
                  <input id="capAliasInp" class="inp" style="height:28px;width:130px;padding:0 8px;font-size:12.5px;" value="${esc(emp.alias)}" maxlength="12" />
                  <button type="button" class="btn btn-sm btn-tonal" style="height:28px;" onclick="AOC.saveEmpAlias('${esc(emp.id)}')">保存昵称</button>
                  <span id="capAliasErr" class="muted" style="font-size:12px;color:var(--red);"></span>
                </div>
                <p class="muted" style="margin:6px 0 0;font-size:13px;">${esc(emp.duties)}</p>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openDmWith('${esc(emp.id)}')">💬 找他聊</button>
                <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.exportTemplate('${esc(emp.id)}')">📤 分享员工卡</button>
                ${['secretary', 'hr'].includes(emp.role_key) ? '' : `<button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.archiveEmp('${esc(emp.id)}','${esc(emp.alias)}')">停用</button>`}
              </div>
            </div>
            <div style="margin-top:10px;padding:8px 12px;border-radius:10px;background:rgba(217,48,37,0.06);color:var(--red);font-size:12px;">
              <strong>绝不越界：</strong>${esc(emp.red_lines)}
            </div>
            <form id="capDirectAskForm" style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;">
              <input id="capDirectAskInp" class="inp" style="flex:1;min-width:210px;" placeholder="直接给「${esc(emp.alias)}」派个活，或输入“记住：…”让他立刻学会" />
              <button type="submit" class="btn btn-tonal">发送给他办</button>
            </form>
            <div id="capDirectAskReply" class="hidden" style="margin-top:8px;padding:10px 12px;border-radius:10px;background:var(--bg);font-size:12.5px;white-space:pre-wrap;"></div>
          </div>

          <div class="cards-grid-2">
            <div class="bento-card">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <strong style="font-size:15px;">🖥️ 配套工作环境（模块）</strong>
                <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.switchTab('plugins')">去配齐 →</button>
              </div>
              <div style="display:flex;flex-direction:column;gap:8px;">
                ${mods.map((m) => `
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;background:var(--bg);">
                    <div style="min-width:0;">
                      <strong style="font-size:13px;">${esc(m.icon)} ${esc(m.name)}</strong>
                      <div class="muted" style="font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(m.description)}</div>
                    </div>
                    ${m.enabled
                      ? `<button type="button" class="btn btn-sm btn-tonal" onclick="AOC.switchTab('plugin','${esc(m.id)}')">打开</button>`
                      : `<button type="button" class="btn btn-sm btn-primary" onclick="AOC.togglePlugin('${esc(m.id)}', true)">开启</button>`}
                  </div>
                `).join('') || '<div class="muted" style="font-size:12.5px;">该岗位主要在对话框直接输出内容，暂无需额外模块。</div>'}
              </div>
            </div>

            <div class="bento-card">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <strong style="font-size:15px;">🔀 他参与的成型工作流</strong>
                <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.openWorkflowsTab('')">全部工作流 →</button>
              </div>
              <div style="display:flex;flex-direction:column;gap:8px;">
                ${wfs.map((w) => `
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:10px;background:var(--bg);">
                    <strong style="font-size:13px;">${esc(w.icon)} 《${esc(w.name)}》</strong>
                    <div style="display:flex;gap:6px;">
                      <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openWorkflowsTab('${esc(w.id)}')">看流程</button>
                      <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openRunWorkflowModal('${esc(w.id)}')">▶ 派活</button>
                    </div>
                  </div>
                `).join('') || '<div class="muted" style="font-size:12.5px;">暂未绑定工作流，去「成型工作流」说一句话即可把他加进流程。</div>'}
              </div>
            </div>
          </div>

          <!-- Skills Cards -->
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
              <div>
                <strong style="font-size:15.5px;">🛠️ 配套技能卡（Skills）</strong>
                <span class="muted" style="font-size:12px;margin-left:6px;">决定他干活时会调用哪些专业手艺与标准做法</span>
              </div>
            </div>
            <form id="capAddSkillForm" style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;">
              <input id="capAddSkillInp" class="inp" style="flex:1;min-width:220px;" placeholder="用一句话教「${esc(emp.alias)}」新技能，例如：顺丰运费核对：逐单对比月结重量与保价异常" required />
              <button type="submit" class="btn btn-primary btn-sm">+ 新增技能卡</button>
            </form>
            <div class="cards-grid-2">
              ${skills.map((sk) => `
                <div class="skill-card ${sk.enabled ? '' : 'is-off'}">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                    <strong style="font-size:14px;">${esc(sk.icon || '🛠️')} ${esc(sk.name)}</strong>
                    <div style="display:flex;gap:4px;align-items:center;">
                      <button type="button" class="btn btn-sm ${sk.enabled ? 'btn-tonal' : 'btn-primary'}" style="height:26px;font-size:11.5px;padding:0 8px;" onclick="AOC.toggleCapSkill('${esc(emp.id)}','${esc(sk.id)}',${!sk.enabled})">${sk.enabled ? '已启用' : '启用'}</button>
                      ${sk.origin === 'custom' ? `<button type="button" class="btn btn-sm btn-ghost" style="height:26px;padding:0 6px;color:var(--red);" onclick="AOC.deleteCapSkill('${esc(emp.id)}','${esc(sk.id)}')">删</button>` : ''}
                    </div>
                  </div>
                  <div style="font-size:12.5px;color:var(--text-2);line-height:1.5;">${esc(sk.summary || sk.instruction)}</div>
                  ${sk.paired_module ? `<div class="muted" style="font-size:11.5px;">关联模块：${esc((mods.find((x) => x.id === sk.paired_module) || {}).name || sk.paired_module)}</div>` : ''}
                </div>
              `).join('')}
            </div>
          </div>

          <!-- Working Memories -->
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
              <div>
                <strong style="font-size:15.5px;">📒 工作经验本（长期记忆）</strong>
                <span class="muted" style="font-size:12px;margin-left:6px;">平时聊天叮嘱或返工都会自动沉淀进来</span>
              </div>
            </div>
            <form id="capAddMemForm" style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;">
              <input id="capAddMemInp" class="inp" style="flex:1;min-width:220px;" placeholder="直接输一句话教「${esc(emp.alias)}」新规矩（回车即记住，例如：汇报先写三条结论）" required />
              <button type="submit" class="btn btn-primary btn-sm">记住这条</button>
            </form>
            ${pendingApps.length ? `
              <div style="padding:10px 12px;border-radius:10px;background:#fff7ed;border:1px solid #fed7aa;margin-bottom:10px;">
                <strong style="font-size:13px;color:#c2410c;">⚠️ 有涉及工作底线的修改待你点一下确认：</strong>
                ${pendingApps.map((a) => `
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:6px;font-size:12.5px;">
                    <span>${esc(a.summary)}</span>
                    <div style="display:flex;gap:6px;">
                      <button type="button" class="btn btn-sm btn-primary" onclick="AOC.decideCapApproval('${esc(a.id)}','approve')">允许</button>
                      <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.decideCapApproval('${esc(a.id)}','reject')">拒绝</button>
                    </div>
                  </div>
                `).join('')}
              </div>
            ` : ''}
            <div style="display:flex;flex-direction:column;gap:8px;">
              ${mems.map((m) => `
                <div style="padding:11px 13px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                    <div>
                      <span class="badge-soft ${m.tier === 'principle' ? 'badge-blue' : ''}">${esc(m.tier_label)}</span>
                      <span class="badge-soft">${esc(m.origin_label)}</span>
                      <strong style="margin-left:6px;font-size:13.5px;">${esc(m.title)}</strong>
                    </div>
                    <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.deleteCapMemory('${esc(emp.id)}','${esc(m.id)}')">忘掉这条</button>
                  </div>
                  <div style="font-size:12.5px;color:var(--text-2);margin-top:6px;line-height:1.5;">
                    <div><strong>遇到什么情况：</strong>${esc(m.plain_scene || m.title)}</div>
                    <div style="margin-top:2px;"><strong>他会怎么做：</strong>${esc(m.plain_rule || '')}</div>
                  </div>
                </div>
              `).join('') || '<div class="muted" style="font-size:12.5px;">还没有记录工作经验。</div>'}
            </div>
          </div>
        </div>
      </div>
    `;

    const dForm = document.getElementById('capDirectAskForm');
    if (dForm) {
      dForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const txt = document.getElementById('capDirectAskInp').value.trim();
        if (!txt) return;
        const r = await api('/api/im/send', { method: 'POST', body: { room_id: `dm:${state.user.username}:${emp.id}`, content: txt } });
        if (r.ok) {
          document.getElementById('capDirectAskInp').value = '';
          const rep = document.getElementById('capDirectAskReply');
          const rawRep = (r.replies && r.replies[0] && r.replies[0].content) || '已办妥';
          const parsed = parseAgentBubbleDisplay(rawRep, r.replies && r.replies[0] && r.replies[0].meta);
          rep.innerHTML = renderChatMarkdown(parsed.cleanText || rawRep);
          rep.classList.add('md-prose');
          rep.classList.remove('hidden');
          await loadAllMeta();
        }
      });
    }
    const skForm = document.getElementById('capAddSkillForm');
    if (skForm) {
      skForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const txt = document.getElementById('capAddSkillInp').value.trim();
        if (!txt) return;
        const r = await api(`/api/employees/${encodeURIComponent(emp.id)}/skills`, { method: 'POST', body: { text: txt } });
        if (r.ok) {
          toast(`已为「${emp.alias}」新增技能卡`);
          renderCapabilitiesHub();
        } else toast(r.error || '添加失败');
      });
    }
    const mForm = document.getElementById('capAddMemForm');
    if (mForm) {
      mForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const txt = document.getElementById('capAddMemInp').value.trim();
        if (!txt) return;
        const r = await api(`/api/employees/${encodeURIComponent(emp.id)}/memories`, {
          method: 'POST',
          body: { title: txt.slice(0, 24), content: txt, tier: 'experience' },
        });
        toast(r.queued_for_approval ? '涉及重要底线，请在上方黄色提示框确认' : '已记住这条新规矩');
        await loadAllMeta();
      });
    }
  }

  function selectCapEmp(agentId) {
    state.capEmpId = agentId;
    renderCapabilitiesHub();
  }

  async function toggleCapSkill(agentId, skillId, enabled) {
    const r = await api(`/api/employees/${encodeURIComponent(agentId)}/skills/${encodeURIComponent(skillId)}/toggle`, {
      method: 'POST',
      body: { enabled },
    });
    if (r.ok) {
      toast(enabled ? '技能卡已启用' : '技能卡已停用');
      renderCapabilitiesHub();
    }
  }

  async function deleteCapSkill(agentId, skillId) {
    const r = await api(`/api/employees/${encodeURIComponent(agentId)}/skills/${encodeURIComponent(skillId)}/delete`, { method: 'POST' });
    if (r.ok) {
      toast('已删除自定义技能卡');
      renderCapabilitiesHub();
    }
  }

  async function deleteCapMemory(agentId, memId) {
    const r = await api(`/api/employees/${encodeURIComponent(agentId)}/memories/${encodeURIComponent(memId)}/deactivate`, { method: 'POST' });
    toast(r.queued_for_approval ? '出厂自带底线需要在上方确认后才能删' : '已忘掉这条规矩');
    await loadAllMeta();
  }

  async function decideCapApproval(id, decision) {
    const r = await api(`/api/approvals/${encodeURIComponent(id)}/decide`, { method: 'POST', body: { decision } });
    if (r.ok) toast(decision === 'approve' ? '已确认生效' : '已拒绝修改');
    await loadAllMeta();
  }

  /* ==================== Ruichi-Style Workflow Center (Dot-Grid Canvas, SOP & Runs) ==================== */
  const _WFL_PALETTES = {
    '阿秘': { bg: '#eff6ff', text: '#1d4ed8', border: '#93c5fd', accent: '#2563eb', icon: '📋' },
    '阿招': { bg: '#fdf2f8', text: '#be185d', border: '#fbcfe8', accent: '#db2777', icon: '🧭' },
    '阿台': { bg: '#ecfeff', text: '#0e7490', border: '#a5f3fc', accent: '#0891b2', icon: '🛠️' },
    '阿设': { bg: '#f1f5f9', text: '#334155', border: '#cbd5e1', accent: '#475569', icon: '🎨' },
    '阿鸿': { bg: '#eef2ff', text: '#4338ca', border: '#c7d2fe', accent: '#4f46e5', icon: '💻' },
    '阿模': { bg: '#dbeafe', text: '#1d4ed8', border: '#93c5fd', accent: '#2563eb', icon: '🧱' },
    '阿嵌': { bg: '#ecfdf5', text: '#047857', border: '#a7f3d0', accent: '#10b981', icon: '🔌' },
    '阿账': { bg: '#fffbeb', text: '#b45309', border: '#fde68a', accent: '#d97706', icon: '🧾' },
    '阿闲': { bg: '#fff7ed', text: '#c2410c', border: '#fed7aa', accent: '#ea580c', icon: '🏷️' },
    '阿导': { bg: '#ede9fe', text: '#6d28d9', border: '#c4b5fd', accent: '#7c3aed', icon: '🎬' },
    '阿图': { bg: '#fff7ed', text: '#c2410c', border: '#fed7aa', accent: '#ea580c', icon: '🎨' },
    '阿剪': { bg: '#e0f2fe', text: '#0369a1', border: '#7dd3fc', accent: '#0284c7', icon: '✂️' },
    '阿文': { bg: '#fce7f3', text: '#be185d', border: '#f9a8d4', accent: '#db2777', icon: '✍️' },
    '阿报': { bg: '#eff6ff', text: '#1d4ed8', border: '#93c5fd', accent: '#2563eb', icon: '📊' },
    '阿课': { bg: '#f0fdf4', text: '#15803d', border: '#bbf7d0', accent: '#16a34a', icon: '📚' },
    '阿论': { bg: '#f5f3ff', text: '#5b21b6', border: '#ddd6fe', accent: '#7c3aed', icon: '📑' },
    '主理人': { bg: '#fef3c7', text: '#b45309', border: '#fcd34d', accent: '#d97706', icon: '👤' },
  };

  function _wflOwnerPal(alias, nodeType) {
    const k = String(alias || '').trim();
    if (_WFL_PALETTES[k]) return _WFL_PALETTES[k];
    if (nodeType === 'human_approval' || nodeType === 'human_task') return _WFL_PALETTES['主理人'];
    if (nodeType === 'tool') return { bg: '#dcfce7', text: '#15803d', border: '#86efac', accent: '#16a34a', icon: '🛠️' };
    return { bg: '#ede9fe', text: '#6d28d9', border: '#c4b5fd', accent: '#7c3aed', icon: '🤖' };
  }

  function _wflNodeMeta(nodeType) {
    if (nodeType === 'human_approval') return { icon: '🟠', label: '人工把关', cls: 'badge-amber' };
    if (nodeType === 'human_task') return { icon: '👤', label: '真人实操', cls: 'badge-purple' };
    if (nodeType === 'tool') return { icon: '🛠️', label: '工具模块', cls: 'badge-green' };
    return { icon: '🤖', label: '数字员工', cls: 'badge-blue' };
  }

  function _roundedPath(pts, r = 10) {
    if (!pts || pts.length < 2) return '';
    if (pts.length === 2) return `M ${pts[0].x} ${pts[0].y} L ${pts[1].x} ${pts[1].y}`;
    let d = `M ${pts[0].x} ${pts[0].y}`;
    for (let i = 1; i < pts.length - 1; i++) {
      const p0 = pts[i - 1], p1 = pts[i], p2 = pts[i + 1];
      const l1 = Math.hypot(p1.x - p0.x, p1.y - p0.y);
      const l2 = Math.hypot(p2.x - p1.x, p2.y - p1.y);
      if (l1 < 1 || l2 < 1) { d += ` L ${p1.x} ${p1.y}`; continue; }
      const rr = Math.min(r, l1 / 2, l2 / 2);
      const ax = p1.x - ((p1.x - p0.x) / l1) * rr;
      const ay = p1.y - ((p1.y - p0.y) / l1) * rr;
      const bx = p1.x + ((p2.x - p1.x) / l2) * rr;
      const by = p1.y + ((p2.y - p1.y) / l2) * rr;
      d += ` L ${ax.toFixed(1)} ${ay.toFixed(1)} Q ${p1.x.toFixed(1)} ${p1.y.toFixed(1)} ${bx.toFixed(1)} ${by.toFixed(1)}`;
    }
    const last = pts[pts.length - 1];
    return d + ` L ${last.x.toFixed(1)} ${last.y.toFixed(1)}`;
  }

  function _applyWflTransform() {
    const st = document.getElementById('wflCanvasStage');
    const lbl = document.getElementById('wflZoomLbl');
    if (st) st.style.transform = `translate(${state.wflPanX}px, ${state.wflPanY}px) scale(${state.wflZoom})`;
    if (lbl) lbl.textContent = `${Math.round(state.wflZoom * 100)}%`;
  }

  function zoomWfl(delta) {
    state.wflZoom = Math.max(0.45, Math.min(1.6, Number((state.wflZoom + delta).toFixed(2))));
    _applyWflTransform();
  }

  function fitWflCanvas(resetZoom = true) {
    const vp = document.getElementById('wflCanvasViewport');
    const g = state.wflGraphBox || { width: 960, height: 320 };
    if (!vp) return _applyWflTransform();
    const vw = vp.clientWidth || 740;
    const vh = vp.clientHeight || 390;
    const pad = 28;
    const fitZ = Math.max(0.55, Math.min(1.06, Number(Math.min((vw - pad * 2) / g.width, (vh - pad * 2) / g.height).toFixed(2))));
    if (resetZoom) state.wflZoom = fitZ;
    state.wflPanX = Math.max(12, Math.round((vw - g.width * state.wflZoom) / 2));
    state.wflPanY = Math.max(14, Math.round((vh - g.height * state.wflZoom) / 2));
    _applyWflTransform();
  }

  function _bindWflPanZoom() {
    const vp = document.getElementById('wflCanvasViewport');
    if (!vp || vp.dataset.boundPan) return;
    vp.dataset.boundPan = '1';
    let dragging = false, sx = 0, sy = 0, ox = 0, oy = 0, pid = null;
    vp.addEventListener('pointerdown', (e) => {
      if (e.target.closest('.wfl-cnode') || e.target.closest('.wfl-drawer') || e.target.closest('.wfl-edge-lbl')) return;
      dragging = true;
      pid = e.pointerId;
      sx = e.clientX; sy = e.clientY;
      ox = state.wflPanX; oy = state.wflPanY;
      vp.classList.add('is-panning');
    });
    window.addEventListener('pointermove', (e) => {
      if (!dragging || (pid !== null && e.pointerId !== pid)) return;
      state.wflPanX = ox + (e.clientX - sx);
      state.wflPanY = oy + (e.clientY - sy);
      _applyWflTransform();
    });
    const stop = () => {
      if (!dragging) return;
      dragging = false; pid = null;
      vp.classList.remove('is-panning');
    };
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
    vp.addEventListener('wheel', (e) => {
      if (e.target.closest('.wfl-drawer')) return;
      e.preventDefault();
      zoomWfl(e.deltaY > 0 ? -0.08 : 0.08);
    }, { passive: false });
  }

  function hoverWflEdge(eid) {
    state.wflHoverEdgeId = eid || '';
    const wf = state.workflows.find((w) => w.id === state.wflSelectedId);
    if (!wf) return;
    const hotId = state.wflHoverEdgeId;
    const connIds = new Set();
    if (hotId) {
      const ed = (wf.edges || []).find((x) => x.id === hotId);
      if (ed) { connIds.add(ed.from); connIds.add(ed.to); }
    }
    const selSid = state.wflDrawerOpen && wf.steps[state.wflSelectedStepIdx] ? wf.steps[state.wflSelectedStepIdx].id : '';
    document.querySelectorAll('#wflNodeLayer .wfl-cnode').forEach((el) => {
      el.classList.toggle('is-selected', Boolean(selSid && el.dataset.sid === selSid));
      el.classList.toggle('is-dimmed', Boolean(hotId && !connIds.has(el.dataset.sid)));
    });
    document.querySelectorAll('#wflEdgeSvg .wfl-edge-path').forEach((el) => {
      const isHot = hotId ? (el.dataset.eid === hotId) : (selSid && (el.dataset.from === selSid || el.dataset.to === selSid));
      el.classList.toggle('is-hot', Boolean(isHot));
      el.classList.toggle('is-dimmed', Boolean(hotId && el.dataset.eid !== hotId));
    });
    document.querySelectorAll('#wflNodeLayer .wfl-edge-lbl').forEach((el) => {
      el.classList.toggle('is-dimmed', Boolean(hotId && el.dataset.eid !== hotId));
    });
  }

  function _renderWflCanvas(curWf) {
    const stage = document.getElementById('wflCanvasStage');
    const svg = document.getElementById('wflEdgeSvg');
    const layer = document.getElementById('wflNodeLayer');
    if (!stage || !svg || !layer || !curWf) return;
    _bindWflPanZoom();

    const steps = curWf.steps || [];
    const edges = curWf.edges || [];
    if (!steps.length) {
      svg.innerHTML = '';
      layer.innerHTML = '';
      return;
    }
    const dir = state.wflLayoutDir || 'RIGHT';
    const nodeW = 256, nodeH = 124;
    const gapX = 326, gapY = 176;
    const hasLoop = edges.some((e) => e.kind === 'loop');
    const padTop = hasLoop && dir === 'RIGHT' ? 92 : 44;
    const padLeft = hasLoop && dir === 'DOWN' ? 140 : 44;

    const posMap = {};
    steps.forEach((st, idx) => {
      posMap[st.id] = {
        id: st.id,
        idx,
        x: dir === 'DOWN' ? padLeft : padLeft + idx * gapX,
        y: dir === 'DOWN' ? padTop + idx * gapY : padTop,
        w: nodeW,
        h: nodeH,
      };
    });

    const graphW = dir === 'DOWN' ? padLeft + nodeW + 120 : padLeft * 2 + Math.max(0, steps.length - 1) * gapX + nodeW;
    const graphH = dir === 'DOWN' ? padTop * 2 + Math.max(0, steps.length - 1) * gapY + nodeH : padTop + nodeH + 56;
    state.wflGraphBox = { width: graphW, height: graphH };
    stage.style.width = `${graphW}px`;
    stage.style.height = `${graphH}px`;
    svg.setAttribute('width', String(graphW));
    svg.setAttribute('height', String(graphH));

    const defsHtml = `
      <defs>
        <marker id="wflArrFwd" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M 0 1 L 7 4 L 0 7 z" fill="#64748b"></path></marker>
        <marker id="wflArrBr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M 0 1 L 7 4 L 0 7 z" fill="#2563eb"></path></marker>
        <marker id="wflArrLoop" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M 0 1 L 7 4 L 0 7 z" fill="#d97706"></path></marker>
      </defs>
    `;

    const lblsHtml = [];
    let loopSlot = 0;
    const pathsHtml = edges.map((ed, i) => {
      const a = posMap[ed.from], b = posMap[ed.to];
      if (!a || !b) return '';
      const eid = ed.id || `e_${i + 1}`;
      const kind = ed.kind || 'forward';
      let pts = [];
      let lx = 0, ly = 0;

      if (kind === 'loop') {
        const ls = loopSlot++;
        if (dir === 'DOWN') {
          const leftRail = Math.max(20, a.x - 58 - ls * 28);
          pts = [
            { x: a.x, y: a.y + a.h * 0.5 },
            { x: leftRail, y: a.y + a.h * 0.5 },
            { x: leftRail, y: b.y + b.h * 0.5 },
            { x: b.x, y: b.y + b.h * 0.5 },
          ];
          lx = leftRail;
          ly = (a.y + b.y + b.h) / 2;
        } else {
          const arcY = Math.max(22, Math.min(a.y, b.y) - 42 - ls * 26);
          pts = [
            { x: a.x + a.w * 0.5, y: a.y },
            { x: a.x + a.w * 0.5, y: arcY },
            { x: b.x + b.w * 0.5, y: arcY },
            { x: b.x + b.w * 0.5, y: b.y },
          ];
          lx = (a.x + b.x + b.w) / 2;
          ly = arcY;
        }
      } else if (dir === 'DOWN') {
        const x1 = a.x + a.w * 0.5, y1 = a.y + a.h;
        const x2 = b.x + b.w * 0.5, y2 = b.y;
        pts = [{ x: x1, y: y1 }, { x: x2, y: y2 }];
        lx = (x1 + x2) / 2;
        ly = (y1 + y2) / 2;
      } else {
        const x1 = a.x + a.w, y1 = a.y + a.h * 0.5;
        const x2 = b.x, y2 = b.y + b.h * 0.5;
        pts = [{ x: x1, y: y1 }, { x: x2, y: y2 }];
        lx = (x1 + x2) / 2;
        ly = (y1 + y2) / 2;
      }

      if (ed.label) {
        lblsHtml.push(`<div class="wfl-edge-lbl kind-${esc(kind)}" data-eid="${esc(eid)}" style="left:${lx.toFixed(1)}px;top:${ly.toFixed(1)}px;" onmouseenter="AOC.hoverWflEdge('${esc(eid)}')" onmouseleave="AOC.hoverWflEdge('')">${esc(ed.label)}</div>`);
      }
      const marker = kind === 'loop' ? 'url(#wflArrLoop)' : (kind === 'branch' ? 'url(#wflArrBr)' : 'url(#wflArrFwd)');
      const dStr = _roundedPath(pts, 10);
      return `<path class="wfl-edge-path kind-${esc(kind)}" data-eid="${esc(eid)}" data-from="${esc(ed.from)}" data-to="${esc(ed.to)}" d="${dStr}" marker-end="${marker}"></path>`;
    }).join('');
    svg.innerHTML = defsHtml + pathsHtml;

    const modMap = {};
    state.plugins.forEach((p) => { modMap[p.id] = p; });
    const nodesHtml = steps.map((st, idx) => {
      const pos = posMap[st.id];
      const meta = _wflNodeMeta(st.node_type);
      const pal = _wflOwnerPal(st.actor_alias || st.owner_name, st.node_type);
      const loopIn = edges.some((e) => e.to === st.id && e.kind === 'loop');
      const sks = (st.skill_names || []).slice(0, 2);
      const modObj = st.module_id ? modMap[st.module_id] : null;
      const isSel = state.wflDrawerOpen && state.wflSelectedStepIdx === idx;
      return `
        <button type="button" class="wfl-cnode type-${esc(st.node_type || 'agent')} ${isSel ? 'is-selected' : ''}" data-sid="${esc(st.id)}" style="left:${pos.x}px;top:${pos.y}px;border-left-color:${pal.accent};" onclick="AOC.selectWflStep(${idx}, true)">
          <div class="wfl-cnode-head">
            <div style="display:flex;align-items:center;gap:5px;">
              <span class="wfl-node-stepnum">#${idx + 1}</span>
              <span class="badge-soft ${meta.cls}" style="font-size:10.5px;padding:1px 6px;">${meta.icon} ${meta.label}</span>
            </div>
            ${loopIn ? '<span class="badge-soft badge-amber" style="font-size:10px;padding:1px 6px;">↩ 返修回环</span>' : ''}
          </div>
          <div class="wfl-cnode-title">${esc(st.title)}</div>
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
            <span class="wfl-owner-pill" style="background:${pal.bg};color:${pal.text};border-color:${pal.border};">${esc(pal.icon)} ${esc(st.owner_name || st.actor_alias)}</span>
            ${modObj ? `<span style="font-size:11px;color:var(--accent);">${esc(modObj.icon)} ${esc(modObj.name)}</span>` : ''}
          </div>
          ${sks.length ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${sks.map((sk) => `<span class="badge-soft" style="font-size:10px;padding:1px 5px;">${esc(sk)}</span>`).join('')}</div>` : ''}
        </button>
      `;
    }).join('');
    layer.innerHTML = nodesHtml + lblsHtml.join('');
    fitWflCanvas(true);
  }

  function renderWflDrawer(curWf) {
    const dEl = document.getElementById('wflNodeDrawer');
    if (!dEl) return;
    const steps = (curWf && curWf.steps) || [];
    if (!curWf || !state.wflDrawerOpen || !steps.length) {
      dEl.classList.add('hidden');
      dEl.innerHTML = '';
      return;
    }
    const idx = Math.min(state.wflSelectedStepIdx, steps.length - 1);
    const st = steps[idx];
    const meta = _wflNodeMeta(st.node_type);
    const pal = _wflOwnerPal(st.actor_alias || st.owner_name, st.node_type);
    const edges = curWf.edges || [];
    const byId = Object.fromEntries(steps.map((x, i) => [x.id, { ...x, _idx: i }]));
    const inEdges = edges.filter((e) => e.to === st.id);
    const outEdges = edges.filter((e) => e.from === st.id);
    const emp = state.employees.find((e) => e.alias === st.actor_alias);
    const modObj = st.module_id ? state.plugins.find((p) => p.id === st.module_id) : null;

    dEl.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;padding-bottom:6px;border-bottom:1px solid var(--border);">
        <span class="badge-soft ${meta.cls}">第 ${idx + 1} 步 · ${meta.icon} ${meta.label}</span>
        <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.closeWflDrawer()">关闭 ✕</button>
      </div>
      <div>
        <strong style="font-size:15px;">${esc(st.title)}</strong>
        <div style="margin-top:6px;">
          <span class="wfl-owner-pill" style="background:${pal.bg};color:${pal.text};border-color:${pal.border};">${esc(pal.icon)} ${esc(st.owner_name || st.actor_alias)}</span>
        </div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;">
        ${emp ? `<button type="button" class="btn btn-sm btn-primary" onclick="AOC.openDmWith('${esc(emp.id)}')">💬 去私聊找 ${esc(emp.alias)}</button>` : ''}
        ${modObj && modObj.enabled ? `<button type="button" class="btn btn-sm btn-tonal" onclick="AOC.switchTab('plugin','${esc(modObj.id)}')">${esc(modObj.icon)} 打开${esc(modObj.name)}</button>` : ''}
      </div>
      <div style="padding:8px 10px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);font-size:12px;">
        <div class="muted" style="font-size:11px;margin-bottom:2px;">📥 本步输入</div>
        <div>${esc(st.inputs || '待定')}</div>
      </div>
      <div style="padding:8px 10px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);font-size:12px;">
        <div class="muted" style="font-size:11px;margin-bottom:2px;">📤 产出与交付物</div>
        <div>${esc(st.outputs || '待定')}</div>
      </div>
      ${st.instructions ? `<div style="font-size:12px;color:var(--text-2);line-height:1.55;">📌 <strong>执行要点：</strong>${esc(st.instructions)}</div>` : ''}
      ${(st.skill_names || []).length ? `<div style="display:flex;gap:4px;flex-wrap:wrap;">${st.skill_names.map((s) => `<span class="badge-soft badge-blue">🛠️ ${esc(s)}</span>`).join('')}</div>` : ''}
      <div style="border-top:1px dashed var(--hairline);padding-top:8px;font-size:11.5px;display:flex;flex-direction:column;gap:5px;">
        <div><strong>上游来源 (${inEdges.length})：</strong>${inEdges.length ? inEdges.map((e) => {
          const src = byId[e.from];
          return `<div style="margin-top:3px;"><button type="button" class="btn btn-sm btn-tonal" style="height:24px;padding:0 8px;font-size:11px;" onclick="AOC.selectWflStep(${src ? src._idx : 0}, true)">${e.kind === 'loop' ? '↩' : '←'} #${src ? src._idx + 1 : '?'} ${esc(src ? src.title : e.from)}</button> ${e.label ? `<span class="muted">${esc(e.label)}</span>` : ''}</div>`;
        }).join('') : '<span class="muted">流程起点</span>'}</div>
        <div><strong>下游去向 (${outEdges.length})：</strong>${outEdges.length ? outEdges.map((e) => {
          const dst = byId[e.to];
          return `<div style="margin-top:3px;"><button type="button" class="btn btn-sm btn-tonal" style="height:24px;padding:0 8px;font-size:11px;" onclick="AOC.selectWflStep(${dst ? dst._idx : 0}, true)">${e.kind === 'loop' ? '↩' : '→'} #${dst ? dst._idx + 1 : '?'} ${esc(dst ? dst.title : e.to)}</button> ${e.label ? `<span class="muted">${esc(e.label)}</span>` : ''}</div>`;
        }).join('') : '<span class="muted">流程终点</span>'}</div>
      </div>
    `;
    dEl.classList.remove('hidden');
  }

  function selectWfl(wfId) {
    state.wflSelectedId = wfId;
    state.wflSelectedStepIdx = 0;
    state.wflDrawerOpen = false;
    state.wflSopEditing = false;
    state.wflVersionOpen = false;
    renderWorkflowsView();
  }

  function selectWflStep(idx, openDrawer = true) {
    state.wflSelectedStepIdx = Number(idx || 0);
    state.wflDrawerOpen = !!openDrawer;
    const wf = state.workflows.find((w) => w.id === state.wflSelectedId);
    renderWflDrawer(wf);
    hoverWflEdge('');
  }

  function closeWflDrawer() {
    state.wflDrawerOpen = false;
    const dEl = document.getElementById('wflNodeDrawer');
    if (dEl) dEl.classList.add('hidden');
    hoverWflEdge('');
  }

  function setWflSubView(v) {
    state.wflSubView = (v === 'sop' || v === 'runs') ? v : 'canvas';
    state.wflSopEditing = false;
    renderWorkflowsView();
  }

  function setWflDir(dir) {
    state.wflLayoutDir = dir === 'DOWN' ? 'DOWN' : 'RIGHT';
    renderWorkflowsView();
  }

  function toggleWflFullscreen() {
    state.wflFullscreen = !state.wflFullscreen;
    const sh = document.getElementById('wflCanvasShell');
    if (sh) sh.classList.toggle('is-fullscreen', state.wflFullscreen);
    const btn = document.getElementById('wflFullBtn');
    if (btn) btn.textContent = state.wflFullscreen ? '✕ 退出全屏' : '⛶ 全屏';
    setTimeout(() => fitWflCanvas(true), 60);
  }

  function toggleWflVersion() {
    state.wflVersionOpen = !state.wflVersionOpen;
    renderWorkflowsView();
  }

  function toggleWflSopEdit(on) {
    state.wflSopEditing = !!on;
    renderWorkflowsView();
  }

  async function saveWflSop(wfId) {
    const md = document.getElementById('wflSopEditorTa')?.value || '';
    const note = document.getElementById('wflSopNoteInp')?.value.trim() || '更新流程 SOP 手册';
    const res = await api(`/api/workflows/${encodeURIComponent(wfId)}/sop`, {
      method: 'POST',
      body: { sop_markdown: md, change_note: note },
    });
    if (!res.ok) return toast(res.error || '保存失败');
    state.wflSopEditing = false;
    toast('SOP 手册已保存并实时注入数字员工上岗协议！');
    await loadAllMeta();
  }

  function openCreateRunModal(wfId) {
    const wf = state.workflows.find((w) => w.id === wfId);
    if (!wf) return;
    openModal(`
      <h3 style="margin:0 0 6px;">📋 发起可追踪业务流转单：《${esc(wf.name)}》</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">系统会按流程快照依次流转每一步，到人工节点时等你点「放行」或「打回上游微调（自动沉淀经验）」。</p>
      <form id="createWfRunForm" style="display:flex;flex-direction:column;gap:10px;">
        <input id="cwrTitleInp" class="inp" placeholder="流转单标题（例：老王车改支架 12 月首批量产单）" required />
        <textarea id="cwrNoteInp" class="textarea" rows="3" placeholder="补充本次具体需求、材料要求或背景..."></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary">🚀 发起流转单</button>
        </div>
      </form>
    `);
    document.getElementById('createWfRunForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const title = document.getElementById('cwrTitleInp').value.trim();
      const context_note = document.getElementById('cwrNoteInp').value.trim();
      const res = await api('/api/workflow-runs', { method: 'POST', body: { workflow_id: wfId, title, context_note } });
      if (!res.ok) return toast(res.error || '发起失败');
      closeModal();
      state.wflSubView = 'runs';
      toast('流转单已启动！');
      await loadAllMeta();
    });
  }

  async function advanceWflRun(runId, action) {
    let note = '';
    if (action === 'reject') {
      const inp = prompt('填写打回修改意见（会自动记入对应同事的工作经验本）：');
      if (inp === null) return;
      note = inp || '需按意见调整细节后重提交';
    }
    const res = await api(`/api/workflow-runs/${encodeURIComponent(runId)}/advance`, {
      method: 'POST',
      body: { action, note },
    });
    if (!res.ok) return toast(res.error || '操作失败');
    toast(action === 'reject' ? '已打回上游微调，并沉淀避坑经验' : (res.run && res.run.status === 'completed' ? '🎉 整条流转单已完结！' : '已推进至下一步'));
    await loadAllMeta();
  }

  async function toggleWorkflowEnabled(wfId, enabled) {
    const res = await api(`/api/workflows/${encodeURIComponent(wfId)}/toggle`, {
      method: 'POST',
      body: { enabled: !!enabled },
    });
    if (!res || !res.ok) return toast((res && res.error) || '切换工作流状态失败');
    toast(enabled ? '已启用该工作流' : '已收进模板库');
    if (enabled) state.wflSelectedId = wfId;
    await loadAllMeta();
    closeModal();
    renderWorkflowsView();
  }

  function openWorkflowTemplateModal() {
    const allWfs = state.workflows || [];
    const disabledWfs = allWfs.filter((w) => w.enabled === false);
    const enabledWfs = allWfs.filter((w) => w.enabled !== false);
    openModal(`
      <h3 style="margin:0 0 6px;">📦 工作流模板库</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">新开箱默认只启用通用「会议闭环」，各行业专职流程在此按需一键启用。</p>
      <div style="display:flex;flex-direction:column;gap:8px;max-height:360px;overflow-y:auto;">
        ${disabledWfs.length ? disabledWfs.map((w) => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);">
            <div style="min-width:0;">
              <strong style="font-size:13.5px;">${esc(w.icon || '🔀')} ${esc(w.name)}</strong>
              <div class="muted" style="font-size:12px;margin-top:2px;">${esc(w.summary)}</div>
            </div>
            <button type="button" class="btn btn-sm btn-primary" style="flex-shrink:0;" onclick="AOC.toggleWorkflowEnabled('${esc(w.id)}', true)">启用</button>
          </div>
        `).join('') : '<div class="muted" style="font-size:12.5px;padding:8px 0;">全部模板都已启用啦。</div>'}
      </div>
      ${enabledWfs.length > 1 ? `
        <details style="margin-top:12px;padding-top:10px;border-top:1px solid var(--border);">
          <summary class="muted" style="cursor:pointer;font-size:12px;">管理已启用流程 (${enabledWfs.length})</summary>
          <div style="display:flex;flex-direction:column;gap:6px;margin-top:8px;">
            ${enabledWfs.map((w) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12.5px;">
                <span>${esc(w.icon || '🔀')} ${esc(w.name)}</span>
                <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.toggleWorkflowEnabled('${esc(w.id)}', false)">暂时收起</button>
              </div>
            `).join('')}
          </div>
        </details>
      ` : ''}
    `);
  }

  function renderWorkflowsView() {
    const root = document.getElementById('workflowsRoot');
    if (!root) return;
    const allWfs = state.workflows || [];
    const wfs = allWfs.filter((w) => w.enabled !== false);
    const disabledWfs = allWfs.filter((w) => w.enabled === false);
    if (!state.wflSelectedId || !wfs.some((w) => w.id === state.wflSelectedId)) {
      state.wflSelectedId = wfs[0] ? wfs[0].id : '';
      state.wflSelectedStepIdx = 0;
    }
    const curWf = wfs.find((w) => w.id === state.wflSelectedId) || wfs[0] || null;
    const subV = state.wflSubView || 'canvas';
    const runsForWf = curWf ? (state.workflowRuns || []).filter((r) => r.workflow_id === curWf.id) : [];

    const stripHtml = `
      <div class="wfl-strip">
        ${wfs.map((w) => `
          <button type="button" class="wfl-pill ${curWf && w.id === curWf.id ? 'is-active' : ''}" onclick="AOC.selectWfl('${esc(w.id)}')">
            <span>${esc(w.icon || '🔀')}</span>
            <span>${esc(w.name)}</span>
            <span class="muted num" style="font-size:11px;">V${w.version || 1}</span>
          </button>
        `).join('')}
        <button type="button" class="wfl-pill wfl-tpl-pill" onclick="AOC.openWorkflowTemplateModal()">📦 模板库 (${disabledWfs.length})</button>
      </div>
    `;

    let detailHtml = '<div class="bento-card muted">暂无成型工作流，可在下方用一句话新建。</div>';
    if (curWf) {
      const steps = curWf.steps || [];
      const edges = curWf.edges || [];
      const boundAliases = Array.from(new Set(steps.filter((s) => s.actor_type === 'agent').map((s) => s.actor_alias).filter(Boolean)));
      const clogs = curWf.change_log || [];

      let mainBodyHtml = '';
      if (subV === 'canvas') {
        const isDown = state.wflLayoutDir === 'DOWN';
        mainBodyHtml = `
          <div id="wflCanvasShell" class="wfl-canvas-shell ${state.wflFullscreen ? 'is-fullscreen' : ''}">
            <div class="wfl-canvas-bar">
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                <span class="badge-soft badge-blue">🤖 数字员工</span>
                <span class="badge-soft badge-amber">🟠 人工把关</span>
                <span class="badge-soft badge-green">🛠️ 工具模块</span>
                <span class="muted" style="font-size:11.5px;margin-left:4px;">━ 推进 · <strong style="color:#b45309;">┄ 返工循环</strong>（点击任意节点看输入/产出/交接）</span>
              </div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
                <button type="button" class="btn btn-sm ${!isDown ? 'btn-primary' : 'btn-tonal'}" style="height:26px;padding:0 8px;font-size:11.5px;" onclick="AOC.setWflDir('RIGHT')">横排 LR</button>
                <button type="button" class="btn btn-sm ${isDown ? 'btn-primary' : 'btn-tonal'}" style="height:26px;padding:0 8px;font-size:11.5px;" onclick="AOC.setWflDir('DOWN')">竖排 TB</button>
                <button type="button" class="btn btn-sm btn-tonal" style="height:26px;padding:0 8px;" onclick="AOC.zoomWfl(-0.15)">－</button>
                <span id="wflZoomLbl" class="muted num" style="font-size:11.5px;min-width:38px;text-align:center;">100%</span>
                <button type="button" class="btn btn-sm btn-tonal" style="height:26px;padding:0 8px;" onclick="AOC.zoomWfl(0.15)">＋</button>
                <button type="button" class="btn btn-sm btn-tonal" style="height:26px;padding:0 8px;font-size:11.5px;" onclick="AOC.fitWflCanvas(true)">⊡ 适应</button>
                <button id="wflFullBtn" type="button" class="btn btn-sm btn-tonal" style="height:26px;padding:0 8px;font-size:11.5px;" onclick="AOC.toggleWflFullscreen()">${state.wflFullscreen ? '✕ 退出全屏' : '⛶ 全屏'}</button>
              </div>
            </div>
            <div id="wflCanvasViewport" class="wfl-canvas-viewport">
              <div id="wflCanvasStage" class="wfl-canvas-stage">
                <svg id="wflEdgeSvg" class="wfl-edge-svg"></svg>
                <div id="wflNodeLayer" class="wfl-node-layer"></div>
              </div>
            </div>
            <div id="wflNodeDrawer" class="wfl-drawer hidden"></div>
          </div>
        `;
      } else if (subV === 'sop') {
        if (state.wflSopEditing) {
          mainBodyHtml = `
            <div class="wfl-sop-box">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong>✏️ 编辑《${esc(curWf.name)}》SOP 操作手册（保存后实时注入同事对话协议）</strong>
                <div style="display:flex;gap:6px;">
                  <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.toggleWflSopEdit(false)">取消</button>
                  <button type="button" class="btn btn-sm btn-primary" onclick="AOC.saveWflSop('${esc(curWf.id)}')">保存手册并升版</button>
                </div>
              </div>
              <input id="wflSopNoteInp" class="inp" placeholder="本次修改说明（例：补充报价含运费红线）" />
              <textarea id="wflSopEditorTa" class="textarea" rows="12" style="font-family:var(--font-mono);font-size:12.5px;">${esc(curWf.sop_markdown || '')}</textarea>
            </div>
          `;
        } else {
          mainBodyHtml = `
            <div class="wfl-sop-box">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding-bottom:8px;border-bottom:1px solid var(--border);">
                <div>
                  <strong style="font-size:14px;">📄 流程详细操作手册（SOP）</strong>
                  <span class="muted" style="font-size:12px;margin-left:8px;">与左侧点阵画布及数字同事对话协议实时同源</span>
                </div>
                <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.toggleWflSopEdit(true)">✏️ 编辑手册</button>
              </div>
              <div class="md-prose" style="font-size:13px;line-height:1.6;">${renderChatMarkdown(curWf.sop_markdown || curWf.summary || '')}</div>
            </div>
          `;
        }
      } else {
        mainBodyHtml = `
          <div style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="muted" style="font-size:12.5px;">本流程共发起过 ${runsForWf.length} 条流转追踪单（支持人工放行与打回上游沉淀经验）</span>
              <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openCreateRunModal('${esc(curWf.id)}')">+ 新建一条流转单</button>
            </div>
            ${runsForWf.length ? runsForWf.map((rn) => {
              const curSt = rn.current_step;
              const isDone = rn.status === 'completed' || rn.status === 'cancelled';
              return `
                <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                    <div>
                      <strong style="font-size:14px;">${esc(rn.title)}</strong>
                      <span class="badge-soft ${rn.status === 'completed' ? 'badge-green' : (rn.status === 'waiting_approval' ? 'badge-amber' : 'badge-blue')}" style="margin-left:6px;">
                        ${rn.status === 'completed' ? '✓ 已完结' : (rn.status === 'waiting_approval' ? '🟠 待你拍板放行' : (rn.status === 'cancelled' ? '已取消' : '⚡ 推进中'))}
                      </span>
                    </div>
                    <span class="muted num" style="font-size:12px;">进度 ${rn.progress_pct}% · ${esc(rn.updated_at)}</span>
                  </div>
                  ${curSt && !isDone ? `<div style="margin-top:6px;font-size:12.5px;">当前节点：<strong>第 ${rn.current_step_index + 1} 步 · ${esc(curSt.title)}</strong>（${esc(curSt.owner_name || curSt.actor_alias)}）</div>` : ''}
                  ${rn.context_note ? `<div class="muted" style="font-size:12px;margin-top:4px;">${esc(rn.context_note)}</div>` : ''}
                  ${!isDone ? `
                    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px;">
                      <button type="button" class="btn btn-sm btn-primary" onclick="AOC.advanceWflRun('${esc(rn.id)}', '${curSt && curSt.node_type === 'human_approval' ? 'approve' : 'complete'}')">${curSt && curSt.node_type === 'human_approval' ? '✅ 拍板通过并放行' : '✓ 完成本步并推进'}</button>
                      ${rn.current_step_index > 0 ? `<button type="button" class="btn btn-sm btn-danger" onclick="AOC.advanceWflRun('${esc(rn.id)}', 'reject')">↩ 打回上步微调</button>` : ''}
                    </div>
                  ` : ''}
                </div>
              `;
            }).join('') : '<div class="empty" style="padding:22px;">还没有运行中的流转单，点右上角发起第一条吧。</div>'}
          </div>
        `;
      }

      detailHtml = `
        <div class="bento-card" data-wf-id="${esc(curWf.id)}" style="display:flex;flex-direction:column;gap:12px;">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;">
            <div style="flex:1;min-width:240px;">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                <span style="font-size:20px;">${esc(curWf.icon || '🔀')}</span>
                <strong style="font-size:17px;">《${esc(curWf.name)}》</strong>
                <span class="badge-soft">${esc(curWf.category || '业务协作流')}</span>
                <span class="badge-soft badge-blue num">V${curWf.version || 1} · ${steps.length}节点 / ${edges.length}连线</span>
                ${curWf.has_loops ? '<span class="badge-soft badge-amber">🔄 含打回循环</span>' : ''}
              </div>
              <p class="muted" style="font-size:12.5px;margin:6px 0 4px;">${esc(curWf.summary)}</p>
              ${curWf.trigger_hint ? `<div class="muted" style="font-size:12px;">💬 ${esc(curWf.trigger_hint)}</div>` : ''}
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openCreateRunModal('${esc(curWf.id)}')">📋 发起流转单</button>
              <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openRunWorkflowModal('${esc(curWf.id)}')">▶ 群内一键派活</button>
              <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.toggleWflVersion()">🕘 版本 (${clogs.length})</button>
            </div>
          </div>

          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div class="seg-group">
              <button type="button" class="seg-btn ${subV === 'canvas' ? 'active' : ''}" onclick="AOC.setWflSubView('canvas')">🗺️ 点阵画布视图</button>
              <button type="button" class="seg-btn ${subV === 'sop' ? 'active' : ''}" onclick="AOC.setWflSubView('sop')">📄 详细 SOP 手册</button>
              <button type="button" class="seg-btn ${subV === 'runs' ? 'active' : ''}" onclick="AOC.setWflSubView('runs')">📋 业务流转单 (${runsForWf.length})</button>
            </div>
            <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
              <span class="muted" style="font-size:11.5px;">🤖 已注入协议：</span>
              ${boundAliases.map((al) => {
                const pal = _wflOwnerPal(al, 'agent');
                return `<span class="wfl-owner-pill" style="background:${pal.bg};color:${pal.text};border-color:${pal.border};">${esc(pal.icon)} ${esc(al)}</span>`;
              }).join('')}
            </div>
          </div>

          ${state.wflVersionOpen ? `
            <div style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);font-size:12px;">
              <strong>🕘 《${esc(curWf.name)}》演进记录</strong>
              ${clogs.length ? clogs.map((c) => `<div class="muted" style="margin-top:4px;"><strong>V${c.version}</strong> · ${esc(c.at)} · ${esc(c.by)}：${esc(c.note)}</div>`).join('') : '<div class="muted" style="margin-top:4px;">当前为初始出厂蓝图</div>'}
            </div>
          ` : ''}

          ${mainBodyHtml}
        </div>
      `;
    }

    root.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:14px;">
        ${stripHtml}
        ${detailHtml}
        <div class="bento-card" style="background:linear-gradient(135deg,#FFFFFF 0%,#F7F9FC 100%);">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px;">
            <div>
              <strong style="font-size:15.5px;">🗣️ 对话式调整或新建工作流（自动同步画布、打回循环与同事协议）</strong>
              <div class="muted" style="font-size:12.5px;margin-top:2px;">直接说“在某一步后面加一步谁干嘛”、“不通过时打回给谁重修”，或直接描述一条新流程。</div>
            </div>
            <span class="badge-soft badge-blue num">共 ${wfs.length} 条成型工作流</span>
          </div>
          <form id="wfChatEditForm" style="display:flex;flex-direction:column;gap:8px;">
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <select id="wfTargetSel" class="inp" style="width:240px;max-width:100%;">
                <option value="">自动识别目标流程 / 新建流程</option>
                ${wfs.map((w) => `<option value="${esc(w.id)}" ${curWf && w.id === curWf.id ? 'selected' : ''}>${esc(w.icon)} ${esc(w.name)}</option>`).join('')}
              </select>
              <input id="wfChatEditInp" class="inp" style="flex:1;min-width:240px;" placeholder="说你想怎么调整流程，比如：审核不通过时打回给阿模重修" required />
              <button type="submit" class="btn btn-primary">✨ 交代调整</button>
            </div>
            <div class="quick-pills" style="margin-top:2px;">
              <button type="button" class="quick-pill" onclick="AOC.fillWfEdit('在《月度收支与邮箱账单关账流程》第2步后面加一步让阿秘把汇总表存进资料库')">+ 加一步归档资料库</button>
              <button type="button" class="quick-pill" onclick="AOC.fillWfEdit('在当前流程加上审核不通过时打回给阿模重修循环')">+ 加打回重修循环</button>
              <button type="button" class="quick-pill" onclick="AOC.fillWfEdit('新建《客户定制急单处理流程》，先让阿闲确认车模参数，再让阿模排产打印，最后找我拍板')">+ 新建一条急单流程</button>
            </div>
          </form>
          <div id="wfChatEditReply" class="hidden md-prose" style="margin-top:10px;padding:10px 12px;border-radius:10px;background:#fff;border:1px solid var(--hairline);font-size:12.5px;"></div>
        </div>
      </div>
    `;

    if (curWf && subV === 'canvas') {
      _renderWflCanvas(curWf);
      renderWflDrawer(curWf);
    }

    const f = document.getElementById('wfChatEditForm');
    if (f) {
      f.addEventListener('submit', async (e) => {
        e.preventDefault();
        const promptText = document.getElementById('wfChatEditInp').value.trim();
        if (!promptText) return;
        const targetId = document.getElementById('wfTargetSel').value;
        const res = await api('/api/workflows/chat-edit', {
          method: 'POST',
          body: { prompt: promptText, target_wf_id: targetId },
        });
        if (!res.ok) return toast(res.error || '调整失败');
        document.getElementById('wfChatEditInp').value = '';
        if (res.workflow && res.workflow.id) state.wflSelectedId = res.workflow.id;
        toast(res.action === 'created' ? '已新建成型工作流' : '工作流已更新');
        await loadAllMeta();
        const box = document.getElementById('wfChatEditReply');
        if (box) {
          const parsed = parseAgentBubbleDisplay(res.reply_text || '已更新工作流');
          box.innerHTML = renderChatMarkdown(parsed.cleanText || '已更新工作流');
          box.classList.remove('hidden');
        }
      });
    }
  }

  function fillWfEdit(txt) {
    const inp = document.getElementById('wfChatEditInp');
    if (inp) {
      inp.value = txt;
      inp.focus();
    }
  }

  function openRunWorkflowModal(wfId) {
    const wf = state.workflows.find((w) => w.id === wfId);
    if (!wf) return;
    openModal(`
      <h3 style="margin:0 0 6px;">▶ 按工作流派活：《${esc(wf.name)}》</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">写清楚这次的具体需求，系统会自动拉齐参与同事和所需模块，按步骤接力推进并在需要你拍板的地方停下来。</p>
      <form id="runWfForm" style="display:flex;flex-direction:column;gap:12px;">
        <textarea id="runWfTaskInp" class="textarea" rows="3" placeholder="例如：${esc((wf.trigger_hint || '').replace('对团队说：', '') || '输入本次任务说明...')}" required></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="submit" class="btn btn-primary" id="runWfSubmitBtn">🚀 发起接力执行</button>
        </div>
      </form>
    `);
    document.getElementById('runWfForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const btn = document.getElementById('runWfSubmitBtn');
      btn.disabled = true;
      btn.textContent = '团队接力推进中...';
      const task = document.getElementById('runWfTaskInp').value.trim();
      const res = await api(`/api/workflows/${encodeURIComponent(wfId)}/run`, { method: 'POST', body: { task } });
      btn.disabled = false;
      if (!res.ok) return toast(res.error || '发起失败');
      closeModal();
      toast('工作流已发出！已在协作群接力办理');
      await loadAllMeta();
      state.activeRoomId = 'grp:all-team';
      switchTab('chatroom');
    });
  }

  function openWorkflowQuickPicker() {
    openModal(`
      <h3 style="margin:0 0 6px;">🔀 按成型工作流一键派活</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">选一条已经成型的工作流，交代一句需求，团队就会按规定步骤协同完成。</p>
      <div style="display:flex;flex-direction:column;gap:8px;max-height:380px;overflow-y:auto;">
        ${state.workflows.map((w) => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;border-radius:12px;background:var(--bg);border:1px solid var(--hairline);">
            <div style="min-width:0;">
              <strong style="font-size:13.5px;">${esc(w.icon)} ${esc(w.name)}</strong>
              <div class="muted" style="font-size:11.5px;">${(w.steps || []).map((s) => s.actor_alias).join(' → ')}</div>
            </div>
            <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openRunWorkflowModal('${esc(w.id)}')">▶ 派活</button>
          </div>
        `).join('')}
      </div>
      <div style="display:flex;justify-content:space-between;margin-top:14px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal();AOC.openWorkflowsTab('')">管理或修改工作流 →</button>
        <button type="button" class="btn btn-ghost" onclick="AOC.closeModal()">关闭</button>
      </div>
    `);
  }

  /* ==================== Single-Hire Module Recommendation & DSM Studio OS ==================== */
  function openSuiteRecommendModal(emp, recs) {
    const offMods = (recs && recs.recommended_modules ? recs.recommended_modules : []).filter((m) => !m.enabled);
    if (!offMods.length) return;
    state._recEmpId = emp.id;
    const suiteName = (recs && recs.suite && recs.suite.name) ? `「${recs.suite.icon} ${recs.suite.name}」` : '专属办公室';
    const wfs = (recs && recs.recommended_workflows) || [];
    openModal(`
      <h3 style="margin:0 0 6px;">🛋️ 「${esc(emp.alias)}」已上岗！顺手配好${esc(suiteName)}吗？</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">勾选后会直接在左侧「办公室配置」长出一级/二级菜单，随时点开就用：</p>
      <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px;">
        ${offMods.map((m) => `
          <label style="display:flex;align-items:flex-start;gap:8px;padding:10px 12px;border-radius:12px;background:var(--bg);border:1px solid var(--hairline);cursor:pointer;">
            <input type="checkbox" class="rec-mod-cb" value="${esc(m.id)}" checked style="margin-top:3px;" />
            <div>
              <strong style="font-size:13.5px;">${esc(m.icon)} ${esc(m.name)}</strong>
              <div class="muted" style="font-size:12px;">${esc(m.description)}</div>
            </div>
          </label>
        `).join('')}
      </div>
      ${wfs.length ? `<div class="muted" style="font-size:12px;margin-bottom:14px;">配套办事流程：${wfs.map((w) => `${w.icon}《${w.name}》`).join('、')}</div>` : ''}
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">暂不配置，先直接聊</button>
        <button type="button" class="btn btn-primary" onclick="AOC.confirmSuiteRecommend()">✓ 配好办公室并显示在左栏</button>
      </div>
    `);
  }

  async function confirmSuiteRecommend() {
    const ids = Array.from(document.querySelectorAll('.rec-mod-cb:checked')).map((x) => x.value);
    if (state._recEmpId && ids.length) {
      await api(`/api/employees/${encodeURIComponent(state._recEmpId)}/equip-office`, {
        method: 'POST',
        body: { module_ids: ids },
      });
    } else {
      for (const pid of ids) {
        await api('/api/plugins/toggle', { method: 'POST', body: { plugin_id: pid, enabled: true } });
      }
    }
    closeModal();
    toast(ids.length ? `已在左栏配好办公室（含 ${ids.length} 项配置）！` : '已保留当前清爽布局');
    await loadAllMeta();
  }

  function toggleDesktopSidebar() {
    const collapsed = document.body.classList.toggle('side-collapsed');
    localStorage.setItem('aoc_side_collapsed', collapsed ? '1' : '0');
  }

  async function openChangelogModal() {
    openModal('<div class="muted" style="padding:20px;text-align:center;">加载版本进化日志中...</div>');
    const res = await api('/api/changelog');
    const entries = (res && res.entries) || [];
    const latest = (res && res.latest_version) || state.latestVersion;
    localStorage.setItem('aoc_seen_ver', latest);
    const dotEl = document.getElementById('verUnreadDot');
    if (dotEl) dotEl.classList.add('hidden');

    openModal(`
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px;flex-wrap:wrap;">
        <div>
          <h3 style="margin:0;font-size:17px;">🔖 版本说明与工作室自进化日志</h3>
          <div class="muted" style="font-size:12px;margin-top:2px;">仅由系统与 AI 自动维护——每次开张新部门、加技能、调工作流或升级改版都会自动记在这里</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openUpgradeCenterModal()">🔄 检查更新 / 一键升级</button>
          <span class="badge-soft badge-blue">${esc(latest)}</span>
        </div>
      </div>
      <div style="display:flex;flex-direction:column;gap:10px;max-height:440px;overflow-y:auto;">
        ${entries.map((ver, idx) => `
          <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:${idx === 0 ? 'var(--card)' : 'var(--bg)'};">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">
              <div>
                <span class="badge-soft ${idx === 0 ? 'badge-blue' : ''}">${esc(ver.version)}</span>
                <strong style="font-size:14px;margin-left:6px;">${esc(ver.title)}</strong>
              </div>
              <span class="muted" style="font-size:11.5px;">${esc(ver.date || '')} · ${esc(ver.author || '')}</span>
            </div>
            <div style="display:flex;flex-direction:column;gap:4px;">
              ${(ver.items || []).map((it) => `
                <div style="font-size:12.5px;color:var(--text-2);line-height:1.5;">
                  <span class="badge-soft badge-${esc(it.tone || 'blue')}" style="margin-right:6px;">${esc(it.tag || '更新')}</span>${esc(it.text)}
                </div>
              `).join('')}
            </div>
          </div>
        `).join('')}
      </div>
      <div style="display:flex;justify-content:flex-end;margin-top:14px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
      </div>
    `);
  }

  async function openWishModal() {
    openModal('<div class="muted" style="padding:20px;text-align:center;">正在打开定制工坊...</div>');
    const res = await api('/api/wishes');
    const wishes = (res && res.wishes) || [];
    openModal(`
      <h3 style="margin:0 0 4px;">💡 定制与提想法工坊（像搭积木一样改工作台）</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">写下你想新增的模块、新员工、工作流或界面调整，系统自动找对应同事给建议，并生成一段给外部 AI 助手的开发指令。</p>
      <form id="wishAddForm" style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px;">
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <select id="wishCatSel" class="inp" style="width:140px;">
            <option value="工作模块">🖥️ 工作模块</option>
            <option value="数字员工">👤 数字员工</option>
            <option value="成型工作流">🔀 成型工作流</option>
            <option value="界面布局">🎨 界面布局</option>
          </select>
          <input id="wishTxtInp" class="inp" style="flex:1;min-width:210px;" placeholder="写下你的定制想法，例如：想加一个3D打印报价单生成模块" required />
          <button type="submit" class="btn btn-primary">提交并出指令</button>
        </div>
      </form>
      <div style="display:flex;flex-direction:column;gap:10px;max-height:380px;overflow-y:auto;">
        ${wishes.map((w) => `
          <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <div>
                <span class="badge-soft ${w.status === 'done' ? 'badge-green' : 'badge-amber'}">${w.status === 'done' ? '✓ 已落地' : '待实现'}</span>
                <span class="badge-soft">${esc(w.category)} · ${esc(w.assigned_alias)}</span>
                <strong style="font-size:13.5px;margin-left:4px;">${esc(w.content)}</strong>
              </div>
              <div style="display:flex;gap:6px;">
                <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyWishPrompt('${esc(w.id)}')">📋 复制 AI 开发指令</button>
                ${w.status !== 'done' ? `<button type="button" class="btn btn-sm btn-primary" onclick="AOC.markWishDone('${esc(w.id)}')">✓ 标记已实现</button>` : ''}
              </div>
            </div>
            <div style="font-size:12px;color:var(--text-2);margin-top:6px;white-space:pre-wrap;">${esc(w.assigned_advice)}</div>
            <textarea id="wishPrompt_${esc(w.id)}" class="hidden">${esc(w.ai_prompt)}</textarea>
          </div>
        `).join('') || '<div class="muted" style="text-align:center;padding:16px;">还没有记下的定制想法，上面写一句试试！</div>'}
      </div>
      <div style="display:flex;justify-content:flex-end;margin-top:14px;">
        <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
      </div>
    `);
    const f = document.getElementById('wishAddForm');
    if (f) {
      f.addEventListener('submit', async (e) => {
        e.preventDefault();
        const r = await api('/api/wishes', {
          method: 'POST',
          body: {
            category: document.getElementById('wishCatSel').value,
            content: document.getElementById('wishTxtInp').value.trim(),
          },
        });
        if (r.ok) {
          toast(`已交给「${r.wish.assigned_alias}」评估并生成 AI 开发指令`);
          openWishModal();
        }
      });
    }
  }

  function copyWishPrompt(wid) {
    const el = document.getElementById(`wishPrompt_${wid}`);
    if (!el) return;
    if (navigator.clipboard) navigator.clipboard.writeText(el.value);
    toast('已复制发给 AI 助手的二开指令！');
  }

  async function markWishDone(wid) {
    const r = await api(`/api/wishes/${encodeURIComponent(wid)}/status`, { method: 'POST', body: { status: 'done' } });
    if (r.ok) {
      toast('已标记完成并记入版本日志！');
      await loadAllMeta();
      openWishModal();
    }
  }

  let _cmdItems = [];
  function openCmdPalette() {
    const bd = document.getElementById('cmdPaletteBackdrop');
    const inp = document.getElementById('cmdPaletteInput');
    if (!bd) return;
    bd.classList.remove('hidden');
    if (inp) {
      inp.value = '';
      inp.focus();
    }
    runCmdSearch('');
  }

  function closeCmdPalette() {
    const bd = document.getElementById('cmdPaletteBackdrop');
    if (bd) bd.classList.add('hidden');
  }

  async function runCmdSearch(q) {
    const box = document.getElementById('cmdPaletteResults');
    if (!box) return;
    const res = await api(`/api/search?q=${encodeURIComponent(q || '')}`);
    _cmdItems = (res && res.results) || [];
    if (!_cmdItems.length) {
      box.innerHTML = '<div class="muted" style="text-align:center;padding:24px;">没搜到相关部门、员工、技能或工作流</div>';
      return;
    }
    box.innerHTML = _cmdItems.map((it, i) => `
      <button type="button" class="cmd-row ${i === 0 ? 'is-active' : ''}" onclick="AOC.execCmdResult(${i})">
        <div style="display:flex;align-items:center;gap:10px;min-width:0;">
          <span style="font-size:16px;">${esc(it.icon || '✦')}</span>
          <div style="min-width:0;">
            <div style="font-weight:600;font-size:13.5px;color:var(--text-1);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(it.title)}</div>
            <div class="muted" style="font-size:11.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(it.sub || '')}</div>
          </div>
        </div>
        <span class="badge-soft">${esc(it.group)}</span>
      </button>
    `).join('');
  }

  async function execCmdResult(idx) {
    const it = _cmdItems[idx];
    closeCmdPalette();
    if (!it) return;
    if (it.action_type === 'module') await switchTab('plugin', it.target_id);
    else if (it.action_type === 'capability') await openCapabilityFor(it.target_id);
    else if (it.action_type === 'workflow') await openWorkflowsTab(it.target_id);
    else await switchTab(it.tab || 'home');
  }

  function _getDefaultNavPrefs() {
    return [
      { id: 'home', label: '首页', icon: '✦', visible: true, locked: true },
      { id: 'chatroom', label: '消息', icon: '💬', visible: true, locked: false },
      { id: 'work', label: '工作', icon: '📋', visible: true, locked: false },
      { id: 'workforce', label: '团队', icon: '🧬', visible: true, locked: false },
      { id: 'office', label: '办公室', icon: '🏢', visible: true, locked: false },
    ];
  }

  function _loadNavPrefs() {
    const def = _getDefaultNavPrefs();
    try {
      const saved = JSON.parse(localStorage.getItem('aoc_nav_prefs') || '[]');
      if (!Array.isArray(saved) || !saved.length) return def;
      const byId = {};
      def.forEach((d) => { byId[d.id] = d; });
      const out = [];
      saved.forEach((s) => {
        if (s && byId[s.id]) {
          out.push(Object.assign({}, byId[s.id], { visible: byId[s.id].locked ? true : s.visible !== false }));
          delete byId[s.id];
        }
      });
      Object.values(byId).forEach((rem) => out.push(rem));
      return out;
    } catch {
      return def;
    }
  }

  function applyNavPrefs() {
    const grp = document.getElementById('coreNavGroup');
    if (!grp) return;
    const prefs = _loadNavPrefs();
    prefs.forEach((p) => {
      const btn = grp.querySelector(`.nav-btn[data-tab="${p.id}"]`);
      if (btn) {
        btn.classList.toggle('hidden', !p.visible);
        grp.appendChild(btn);
      }
    });
  }

  let _dragNavState = { listType: '', fromIdx: -1 };

  function openNavPrefsModal() {
    const prefs = _loadNavPrefs();
    const offices = Array.isArray(state.officeTree) ? state.officeTree : [];
    openModal(`
      <h3 style="margin:0 0 6px;">🎛️ 自定义左侧菜单顺序与显隐</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">直接按住右侧 <strong>⋮⋮</strong> 或整行上下拖拽，即可顺手重排左侧栏顺序。</p>
      <div class="muted" style="font-size:11.5px;font-weight:700;margin-bottom:6px;">主工作台导航</div>
      <div id="navPrefsList" style="display:flex;flex-direction:column;gap:7px;">
        ${prefs.map((p, idx) => `
          <div class="nav-pref-row" draggable="${p.locked ? 'false' : 'true'}" data-list="core" data-idx="${idx}" data-np-id="${esc(p.id)}">
            <div style="display:flex;align-items:center;gap:8px;">
              <span class="nav-drag-handle">${p.locked ? '🔒' : '⋮⋮'}</span>
              <span>${esc(p.icon)}</span>
              <strong style="font-size:13.5px;">${esc(p.label)}</strong>
              ${p.locked ? '<span class="badge-soft">固定置顶</span>' : ''}
            </div>
            <label style="font-size:12px;display:inline-flex;align-items:center;gap:4px;">
              <input type="checkbox" ${p.visible ? 'checked' : ''} ${p.locked ? 'disabled' : ''} onchange="AOC.toggleNavPrefVis('${esc(p.id)}', this.checked)" /> 显示
            </label>
          </div>
        `).join('')}
      </div>
      ${offices.length > 1 ? `
        <div class="muted" style="font-size:11.5px;font-weight:700;margin:14px 0 6px;">已开张一级办公室排序（拖拽调整）</div>
        <div id="navOfficePrefsList" style="display:flex;flex-direction:column;gap:7px;">
          ${offices.map((o, idx) => `
            <div class="nav-pref-row" draggable="true" data-list="office" data-idx="${idx}" data-suite-id="${esc(o.id)}">
              <div style="display:flex;align-items:center;gap:8px;">
                <span class="nav-drag-handle">⋮⋮</span>
                <span>${esc(o.icon)}</span>
                <strong style="font-size:13.5px;">${esc(o.name)}</strong>
              </div>
              <span class="muted" style="font-size:11.5px;">${(o.modules || []).length} 项配置</span>
            </div>
          `).join('')}
        </div>
      ` : ''}
      <div style="display:flex;justify-content:space-between;margin-top:16px;">
        <button type="button" class="btn btn-ghost" onclick="localStorage.removeItem('aoc_nav_prefs');AOC.applyNavPrefs();AOC.closeModal();AOC.toast('已恢复默认菜单')">恢复默认</button>
        <button type="button" class="btn btn-primary" onclick="AOC.closeModal()">完成</button>
      </div>
    `);

    document.querySelectorAll('.nav-pref-row[draggable="true"]').forEach((row) => {
      row.addEventListener('dragstart', (e) => {
        _dragNavState = { listType: row.dataset.list, fromIdx: Number(row.dataset.idx) };
        row.classList.add('is-dragging');
        if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move';
      });
      row.addEventListener('dragend', () => {
        document.querySelectorAll('.nav-pref-row').forEach((r) => r.classList.remove('is-dragging', 'is-drag-over-top', 'is-drag-over-bottom'));
        _dragNavState = { listType: '', fromIdx: -1 };
      });
      row.addEventListener('dragover', (e) => {
        if (_dragNavState.listType !== row.dataset.list) return;
        const toIdx = Number(row.dataset.idx);
        if (row.dataset.list === 'core' && toIdx === 0) return;
        e.preventDefault();
        const rect = row.getBoundingClientRect();
        const isTop = (e.clientY - rect.top) < rect.height / 2;
        row.classList.toggle('is-drag-over-top', isTop);
        row.classList.toggle('is-drag-over-bottom', !isTop);
      });
      row.addEventListener('dragleave', () => {
        row.classList.remove('is-drag-over-top', 'is-drag-over-bottom');
      });
      row.addEventListener('drop', async (e) => {
        e.preventDefault();
        if (_dragNavState.listType !== row.dataset.list) return;
        const fromIdx = _dragNavState.fromIdx;
        const toIdx = Number(row.dataset.idx);
        if (fromIdx < 0 || fromIdx === toIdx) return;
        if (row.dataset.list === 'core') {
          if (fromIdx === 0 || toIdx === 0) return;
          const arr = _loadNavPrefs();
          const [moved] = arr.splice(fromIdx, 1);
          arr.splice(toIdx, 0, moved);
          localStorage.setItem('aoc_nav_prefs', JSON.stringify(arr));
          applyNavPrefs();
          openNavPrefsModal();
        } else if (row.dataset.list === 'office') {
          const arr = (state.officeTree || []).slice();
          const [moved] = arr.splice(fromIdx, 1);
          arr.splice(toIdx, 0, moved);
          const r = await api('/api/departments/reorder', { method: 'POST', body: { suite_ids: arr.map((x) => x.id) } });
          if (r.ok && r.office_tree) {
            state.officeTree = r.office_tree;
            renderPluginNav();
            openNavPrefsModal();
          }
        }
      });
    });
  }

  function toggleNavPrefVis(id, visible) {
    const prefs = _loadNavPrefs();
    const item = prefs.find((p) => p.id === id);
    if (item && !item.locked) item.visible = !!visible;
    localStorage.setItem('aoc_nav_prefs', JSON.stringify(prefs));
    applyNavPrefs();
  }

  async function jumpToAzhaoConsult(prefillText) {
    const q = prefillText || (document.getElementById('pmQuickInp') ? document.getElementById('pmQuickInp').value.trim() : '');
    const azhao = state.employees.find((e) => e.role_key === 'hr') || state.employees.find((e) => e.alias === '阿招');
    if (!azhao) return toast('未找到组织人事负责同事，请刷新重试');
    if (q) localStorage.setItem('aoc.draft.' + `dm:admin:${azhao.id}`, q);
    await openDmWith(azhao.id);
    const inp = document.getElementById('deskMsgInput');
    if (inp) {
      if (q) inp.value = q;
      else if (!inp.value.trim()) inp.placeholder = '告诉阿招你的业务场景（例：帮我规划一个拼多多售后与打包部门）...';
      inp.focus();
    }
  }

  function openCreateSuiteModal() {
    const empChecks = state.employees.map((e) => `
      <label class="suite-chip" style="cursor:pointer;">
        <input type="checkbox" class="cs-emp-chk" value="${esc(e.alias)}" />
        <span>${esc(e.badge_icon)} ${esc(e.alias)}</span>
      </label>
    `).join('');
    const modChecks = state.plugins.map((p) => `
      <label class="suite-chip" style="cursor:pointer;">
        <input type="checkbox" class="cs-mod-chk" value="${esc(p.id)}" />
        <span>${esc(p.icon)} ${esc(p.name)}</span>
      </label>
    `).join('');
    openModal(`
      <h3 style="margin:0 0 6px;">🏢 新建自定义办公室</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">创建一间专职一级办公室，可顺便挂上坐镇员工和现成模块，立即出现在左侧栏。</p>
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:flex;gap:8px;">
          <input id="csIconInp" class="inp" style="width:72px;text-align:center;" value="🏢" placeholder="图标" />
          <input id="csNameInp" class="inp" style="flex:1;" placeholder="办公室名称（例：客服售后室）" />
        </div>
        <input id="csTagInp" class="inp" placeholder="一句话说明这间办公室负责什么（选填）" />
        <div>
          <div class="suite-row-lbl">👤 选择进驻员工（可多选）</div>
          <div class="suite-pills">${empChecks}</div>
        </div>
        <div>
          <div class="suite-row-lbl">🛋️ 配好哪些办公工具（二级菜单）</div>
          <div class="suite-pills">${modChecks}</div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="button" class="btn btn-primary" onclick="AOC.submitCreateSuite()">确认建好办公室</button>
        </div>
      </div>
    `);
  }

  async function submitCreateSuite() {
    const name = document.getElementById('csNameInp').value.trim();
    const icon = document.getElementById('csIconInp').value.trim() || '🏢';
    const tagline = document.getElementById('csTagInp').value.trim();
    const empAliases = Array.from(document.querySelectorAll('.cs-emp-chk:checked')).map((c) => c.value);
    const modIds = Array.from(document.querySelectorAll('.cs-mod-chk:checked')).map((c) => c.value);
    const res = await api('/api/departments/custom', {
      method: 'POST',
      body: { name, icon, tagline, employee_aliases: empAliases, module_ids: modIds, auto_open: true },
    });
    if (!res.ok) return toast(res.error || '新建失败');
    closeModal();
    toast(`新办公室「${name}」已进驻左侧栏！`);
    await loadAllMeta();
  }

  async function deleteCustomSuite(suiteId) {
    const res = await api(`/api/departments/custom/${encodeURIComponent(suiteId)}/delete`, { method: 'POST', body: {} });
    if (!res.ok) return toast(res.error || '删除失败');
    toast('已删除自定义办公室');
    await loadAllMeta();
  }

  function openCreateModuleModal() {
    const suiteOpts = state.departments.map((d) => `<option value="${esc(d.id)}">${esc(d.icon)} ${esc(d.name)}</option>`).join('');
    openModal(`
      <h3 style="margin:0 0 6px;">🛋️ 零代码新建办公模块</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">挑一个通用模板（台账清单 / 推进看板 / 外嵌网页），不用写一行代码即可挂进左侧二级菜单。</p>
      <div style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:flex;gap:8px;">
          <input id="cmIconInp" class="inp" style="width:72px;text-align:center;" value="🧩" />
          <input id="cmNameInp" class="inp" style="flex:1;" placeholder="模块名称（例：客户车贴报价表）" />
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <div>
            <label class="muted" style="font-size:11.5px;">放到哪间办公室下</label>
            <select id="cmSuiteSel" class="inp">${suiteOpts}</select>
          </div>
          <div>
            <label class="muted" style="font-size:11.5px;">交互模板类型</label>
            <select id="cmTplSel" class="inp" onchange="document.getElementById('cmEmbedBox').classList.toggle('hidden', this.value!=='embed')">
              <option value="table">📋 清单台账表（记一笔/打勾）</option>
              <option value="kanban">🗂️ 推进看板（待处理/进行中/完成）</option>
              <option value="embed">🌐 外嵌网页工具（iframe）</option>
            </select>
          </div>
        </div>
        <div id="cmEmbedBox" class="hidden">
          <input id="cmExtUrlInp" class="inp" placeholder="外部工具链接（https://...）" />
        </div>
        <input id="cmDescInp" class="inp" placeholder="一句话说明这个模块用来做什么（选填）" />
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="button" class="btn btn-primary" onclick="AOC.submitCreateModule()">⚡ 立即生成并打开</button>
        </div>
      </div>
    `);
  }

  async function submitCreateModule() {
    const name = document.getElementById('cmNameInp').value.trim();
    const icon = document.getElementById('cmIconInp').value.trim() || '🧩';
    const suiteId = document.getElementById('cmSuiteSel').value;
    const tplType = document.getElementById('cmTplSel').value;
    const extUrl = document.getElementById('cmExtUrlInp') ? document.getElementById('cmExtUrlInp').value.trim() : '';
    const desc = document.getElementById('cmDescInp').value.trim();
    const res = await api('/api/modules/custom', {
      method: 'POST',
      body: { name, icon, suite_id: suiteId, template_type: tplType, external_url: extUrl, description: desc, auto_enable: true },
    });
    if (!res.ok) return toast(res.error || '生成失败');
    closeModal();
    toast(`自定义模块「${name}」已生成并挂入左栏！`);
    await loadAllMeta();
    if (res.plugin && res.plugin.id) await switchTab('plugin', res.plugin.id);
  }

  async function deleteCustomModule(modId) {
    const res = await api(`/api/modules/custom/${encodeURIComponent(modId)}/delete`, { method: 'POST', body: {} });
    if (!res.ok) return toast(res.error || '删除失败');
    toast('已删除自定义模块');
    await loadAllMeta();
    await switchTab('plugins');
  }

  async function openDeployCaptainModal() {
    openModal('<div class="muted" style="padding:20px;text-align:center;">🏗️ 装修队队长正在查看当前主机环境...</div>');
    const info = await api('/api/deploy-captain/info');
    if (!info.ok) return toast('获取部署环境信息失败');
    openModal(`
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
        <h3 style="margin:0;">🏗️ 办公室装修队队长 · 本地/云服务器部署向导</h3>
        <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.closeModal()">关闭</button>
      </div>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">把下面任一指令直接发给你的 AI 助手（Antigravity / Codex / Claude Code / Cursor / 豆包等），它就会先问你有没有云服务器，再全自动帮你装修好这间工作室。</p>

      <div style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);font-size:12px;margin-bottom:12px;display:flex;flex-wrap:wrap;gap:12px;">
        <span>💻 系统：<strong>${esc(info.os_name)}</strong></span>
        <span>🐍 Python：<strong>${esc(info.python_version)}</strong></span>
        <span>📶 局域网/当前访问：<strong>${esc(info.lan_url)}</strong></span>
      </div>

      <div style="margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <strong style="font-size:13px;">🏠 模式一：不确定 / 让 AI 先问我有没有服务器（最推荐）</strong>
          <button type="button" class="btn btn-sm btn-primary" onclick="AOC.copyDeployPrompt('dcPromptCaptain')">一键复制给 AI</button>
        </div>
        <textarea id="dcPromptCaptain" class="textarea" rows="5" readonly style="font-size:12px;line-height:1.5;">${esc(info.prompt_captain)}</textarea>
      </div>

      <div style="margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
          <strong style="font-size:13px;">☁️ 模式二：我已经有云服务器，填好 IP 直接让 AI 上架</strong>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyDeployPrompt('dcPromptCloud')">复制云服务器模板</button>
        </div>
        <textarea id="dcPromptCloud" class="textarea" rows="5" readonly style="font-size:12px;line-height:1.5;">${esc(info.prompt_cloud_quick)}</textarea>
      </div>
    `);
  }

  function copyDeployPrompt(elId) {
    const el = document.getElementById(elId);
    if (el && navigator.clipboard) {
      navigator.clipboard.writeText(el.value);
      toast('已复制到剪贴板，可以直接粘贴发给 AI 或朋友！');
    }
  }

  /* ==================== Workforce & 5-Zone Talent Market (Helper Modals) ==================== */
  function setMarketCat(cat) {
    state.marketCat = cat;
  }

  async function onboardMarket(templateKey) {
    const res = await api('/api/market/onboard', { method: 'POST', body: { template_key: templateKey } });
    if (!res.ok) return toast(res.error || '上岗失败');
    toast(`「${res.employee.alias}」已入驻办公室并向你打招呼！`);
    await loadAllMeta();
    if (res.recommendations) openSuiteRecommendModal(res.employee, res.recommendations);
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
    await openCapabilityFor(res.employee.id);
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
    await openCapabilityFor(res.employee.id);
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

  function _balTagCls(status) {
    if (status === 'ok') return 'badge-green';
    if (status === 'low') return 'badge-amber';
    if (status === 'depleted' || status === 'error') return 'badge-red';
    return '';
  }

  function updateHomeLlmKpi() {
    const stEl = document.getElementById('kpiLlmStatus');
    const modEl = document.getElementById('kpiLlmModel');
    if (!stEl || !modEl || !state.llmConfig) return;
    const cfg = state.llmConfig;
    const bal = state.llmBalances;
    const pb = bal && bal.primary_balance;
    if (!cfg.any_configured && (!pb || !pb.configured)) {
      stEl.textContent = '待填入密钥';
      stEl.style.color = '';
      modEl.textContent = `${cfg.primary_slot.provider} · ${cfg.primary_slot.model}`;
      return;
    }
    if (pb && pb.configured) {
      if (pb.status === 'depleted') {
        stEl.textContent = `🔴 ${pb.primary_value}`;
        stEl.style.color = 'var(--red)';
      } else if (pb.status === 'low') {
        stEl.textContent = `⚠️ 偏低 · ${pb.primary_value}`;
        stEl.style.color = '#b45309';
      } else {
        stEl.textContent = `已连通 · ${pb.primary_value}`;
        stEl.style.color = 'var(--green)';
      }
      const lowExtra = bal.low_count > 0 && pb.status === 'ok' ? ` · ⚠️ ${bal.low_count} 项余额偏低` : '';
      modEl.textContent = `${cfg.primary_slot.provider} · ${cfg.primary_slot.model}${lowExtra}`;
    } else {
      stEl.textContent = '已连好大脑';
      stEl.style.color = 'var(--green)';
      modEl.textContent = `${cfg.primary_slot.provider} · ${cfg.primary_slot.model}`;
    }
  }

  async function loadLlmBalances(forceRefresh = false) {
    const btn = document.getElementById('llmBalRefreshBtn');
    if (btn && forceRefresh) {
      btn.disabled = true;
      btn.textContent = '🔄 查询中...';
    }
    try {
      const res = await api('/api/llm/balances' + (forceRefresh ? '?refresh=1' : ''));
      if (res && res.ok) {
        state.llmBalances = res;
        renderLlmBalances();
        updateHomeLlmKpi();
        updateCompactWarnBar();
      }
    } catch {
      // Keep UI responsive on transient network error
    } finally {
      const btnAfter = document.getElementById('llmBalRefreshBtn');
      if (btnAfter) {
        btnAfter.disabled = false;
        btnAfter.textContent = '🔄 刷新全部余额';
      }
    }
  }

  function renderLlmBalances() {
    const box = document.getElementById('llmBalanceOverviewBox');
    const data = state.llmBalances;
    if (!box) return;
    if (!data || !Array.isArray(data.items)) {
      box.innerHTML = '';
      return;
    }
    const items = data.items;
    const configuredItems = items.filter((it) => it.configured);
    let summaryTag = '<span class="badge-soft">尚未配置密钥</span>';
    if (configuredItems.length) {
      if (data.low_count > 0) {
        summaryTag = `<span class="badge-soft badge-amber">⚠️ ${data.low_count} 项余额偏低 / 用完</span>`;
      } else if (data.error_count > 0) {
        summaryTag = `<span class="badge-soft badge-red">⚠️ ${data.error_count} 项探活异常</span>`;
      } else {
        summaryTag = `<span class="badge-soft badge-green">✓ 已配 ${configuredItems.length} 路 · 状态正常</span>`;
      }
    }

    const tokInfo = data.total_tokens > 0
      ? `<span class="muted num" style="font-size:12px;">今日消耗 ${data.today_tokens.toLocaleString()} Tokens · 累计 ${data.total_tokens.toLocaleString()}</span>`
      : '<span class="muted" style="font-size:12px;">支持直查 DeepSeek / Kimi / 硅基流动余额，及豆包/千问/智谱探活与参考余额</span>';

    const cardsHtml = configuredItems.length
      ? `<div class="pb-grid">
          ${configuredItems.map((it) => {
            const cls = it.status === 'low' ? 'is-low' : (it.status === 'depleted' ? 'is-depleted' : (it.status === 'error' ? 'is-error' : ''));
            const tcls = _balTagCls(it.status);
            return `
              <div class="pb-card ${cls}">
                <div>
                  <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">
                    <div style="min-width:0;">
                      <strong style="font-size:13.5px;color:var(--text-1);">${esc(it.name)}</strong>
                      <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:3px;">
                        ${it.is_primary ? '<span class="badge-soft badge-blue">主力大脑</span>' : ''}
                        ${it.is_fast ? '<span class="badge-soft">轻量槽</span>' : ''}
                      </div>
                    </div>
                    <span class="badge-soft ${tcls}">${esc(it.status_label)}</span>
                  </div>
                  <div class="pb-val" style="margin-top:8px;">${esc(it.primary_value)}</div>
                  <div class="pb-sub" style="margin-top:4px;">${esc(it.secondary)}</div>
                </div>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;padding-top:6px;border-top:1px dashed var(--hairline);">
                  <span class="muted" style="font-size:11px;">${it.checked_at ? `更新 ${esc(it.checked_at.slice(5, 16))}` : '已保存'}</span>
                  ${it.console_url ? `<a href="${esc(it.console_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-tonal" style="height:24px;padding:0 8px;font-size:11px;text-decoration:none;">${esc(it.action_label || '官网账单 ↗')}</a>` : ''}
                </div>
              </div>
            `;
          }).join('')}
        </div>`
      : `<div class="muted" style="font-size:12.5px;margin-top:8px;padding:10px 12px;border-radius:10px;background:#fff;border:1px dashed var(--hairline);">👇 在下方任选一个大模型卡片填入 API Key 并点 <strong>「💾 保存 AI 密钥配置」</strong>，保存后这里就会自动拉取并展示账户余额、预警线和消耗统计。</div>`;

    box.innerHTML = `
      <div class="pb-strip-box">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:14px;">💳 已配 AI 账户余额与额度实况</strong>
              ${summaryTag}
            </div>
            <div style="margin-top:3px;">${tokInfo}</div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;">
            ${data.updated_at ? `<span class="muted" style="font-size:11.5px;">刷新 ${esc(data.updated_at.slice(11, 16))}</span>` : ''}
            <button id="llmBalRefreshBtn" type="button" class="btn btn-sm btn-tonal" onclick="AOC.loadLlmBalances(true)">🔄 刷新全部余额</button>
          </div>
        </div>
        ${cardsHtml}
      </div>
    `;

    // Update each provider card badge & live balance strip in-place without disturbing inputs
    const byId = {};
    items.forEach((it) => { byId[it.id] = it; });
    document.querySelectorAll('#llmProvidersGrid [data-pid]').forEach((card) => {
      const it = byId[card.dataset.pid];
      if (!it) return;
      const badgeEl = card.querySelector('.llm-card-status-badge');
      if (badgeEl) {
        if (it.configured) {
          badgeEl.className = `badge-soft llm-card-status-badge ${_balTagCls(it.status)}`;
          badgeEl.textContent = `${it.status_label} · ${it.primary_value}`;
        } else {
          badgeEl.className = 'badge-soft llm-card-status-badge';
          badgeEl.textContent = it.badge || '未配置';
        }
      }
      const slotEl = card.querySelector('.llm-card-bal-slot');
      if (slotEl) {
        if (!it.configured) {
          slotEl.innerHTML = '';
        } else {
          const bcls = it.status === 'low' ? 'is-low' : (it.status === 'depleted' ? 'is-depleted' : (it.status === 'error' ? 'is-error' : ''));
          slotEl.innerHTML = `
            <div class="llm-bal-bar ${bcls}">
              <div style="min-width:0;flex:1;">
                <strong class="num" style="font-size:13px;">${esc(it.primary_value)}</strong>
                <div class="muted" style="font-size:11px;margin-top:2px;">${esc(it.secondary)}</div>
              </div>
              ${it.console_url ? `<a href="${esc(it.console_url)}" target="_blank" rel="noopener noreferrer" style="font-size:11.5px;color:var(--accent);text-decoration:none;white-space:nowrap;">${esc(it.action_label || '账单 ↗')}</a>` : ''}
            </div>
          `;
        }
      }
    });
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

    document.getElementById('llmProvidersGrid').innerHTML = provs.map((p) => {
      const showManual = p.balance_mode === 'probe_and_manual' || p.balance_mode === 'hybrid_custom';
      return `
        <div class="bento-card" style="padding:14px 16px;background:var(--bg);" data-pid="${esc(p.id)}">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong>${esc(p.name)}</strong>
              <span class="badge-soft llm-card-status-badge ${p.configured ? 'badge-green' : ''}">${p.configured ? '已连通' : esc(p.badge)}</span>
            </div>
            <div style="display:flex;gap:6px;align-items:center;">
              ${p.has_key ? `<button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);padding:0 6px;height:28px;font-size:11.5px;" onclick="AOC.clearProviderKey('${esc(p.id)}', '${esc(p.name)}')">清空</button>` : ''}
              <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.testProvider('${esc(p.id)}')">⚡ 测一下通不通</button>
            </div>
          </div>
          <div class="llm-card-bal-slot" style="margin-bottom:8px;"></div>
          <div style="display:flex;flex-direction:column;gap:7px;">
            <input class="inp llm-url" placeholder="接口网址" value="${esc(p.base_url)}" style="height:34px;font-size:12.5px;" />
            <input class="inp llm-key" type="password" autocomplete="new-password" placeholder="${p.has_key ? '已保存密钥 ' + esc(p.api_key_masked) + '（留空不变）' : '填入你的 API Key'}" style="height:34px;font-size:12.5px;" />
            <div style="display:flex;gap:6px;">
              <input class="inp llm-pm" placeholder="常用模型" value="${esc(p.primary_model)}" style="height:34px;font-size:12.5px;" />
              <input class="inp llm-fm" placeholder="轻量模型" value="${esc(p.fast_model)}" style="height:34px;font-size:12.5px;" />
            </div>
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:4px;flex:1;min-width:120px;">
                <span class="muted" style="font-size:11.5px;white-space:nowrap;">预警线 ¥</span>
                <input class="inp llm-low-cny" type="number" step="1" min="0" value="${esc(p.low_balance_cny || '20.00')}" style="height:30px;font-size:12px;" title="余额低于此金额时在首页与设置页黄标提醒" />
              </div>
              ${showManual ? `
                <div style="display:flex;align-items:center;gap:4px;flex:1;min-width:130px;">
                  <span class="muted" style="font-size:11.5px;white-space:nowrap;">参考余额 ¥</span>
                  <input class="inp llm-manual-cny" type="number" step="0.01" min="0" placeholder="选填" value="${esc(p.manual_balance_cny || '')}" style="height:30px;font-size:12px;" title="官方接口暂不回传余额时，可登记从官网查到的参考余粮" />
                </div>
              ` : ''}
              ${p.console_url ? `<a href="${esc(p.console_url)}" target="_blank" rel="noopener noreferrer" style="font-size:11.5px;color:var(--accent);text-decoration:none;white-space:nowrap;">官方账单/充值 ↗</a>` : ''}
            </div>
            <div class="muted" style="font-size:11.5px;">${esc(p.doc_hint)}</div>
            <div class="llm-test-res muted" style="font-size:12px;"></div>
          </div>
        </div>
      `;
    }).join('');
    if (state.llmBalances) renderLlmBalances();
  }

  async function saveLlmConfig() {
    const providers = {};
    document.querySelectorAll('#llmProvidersGrid [data-pid]').forEach((card) => {
      const pid = card.dataset.pid;
      const keyVal = card.querySelector('.llm-key').value.trim();
      const lowEl = card.querySelector('.llm-low-cny');
      const manEl = card.querySelector('.llm-manual-cny');
      providers[pid] = {
        enabled: true,
        base_url: card.querySelector('.llm-url').value.trim(),
        primary_model: card.querySelector('.llm-pm').value.trim(),
        fast_model: card.querySelector('.llm-fm').value.trim(),
        low_balance_cny: lowEl ? lowEl.value.trim() : '20.00',
      };
      if (manEl) providers[pid].manual_balance_cny = manEl.value.trim();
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
      toast('AI 密钥已安全保存，正在自动查询最新余额...');
      await loadAllMeta();
      await loadLlmBalances(true);
    } else {
      toast(res.error || '保存失败');
    }
  }

  async function clearProviderKey(pid, pname) {
    if (!confirm(`确定清空「${pname || pid}」保存的 API Key 吗？`)) return;
    const res = await api('/api/llm/provider/clear-key', { method: 'POST', body: { provider: pid } });
    if (res.ok) {
      toast(`已清空「${pname || pid}」密钥`);
      await loadAllMeta();
      await loadLlmBalances(true);
    } else {
      toast(res.error || '清空失败');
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
      const balTxt = (res.balance_preview && res.balance_preview.primary_value)
        ? ` · 余额/状态：${res.balance_preview.primary_value}`
        : '';
      out.textContent = `✓ 连上了 (${res.latency_ms}ms) · 回复正常${balTxt}`;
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
    const lowItems = (state.llmBalances && state.llmBalances.low_items) || [];
    if (!needPwd && !needLlm && !lowItems.length) {
      bar.classList.add('hidden');
      bar.style.borderColor = '';
      return;
    }
    if (state.publicDefaultPwdRisk && needPwd) {
      txt.textContent = '⚠️ 安全紧急提醒：当前正在通过非本机地址访问工作台且仍在使用默认密码 admin123，请立即前往设置修改密码！';
      bar.style.borderColor = '#dc2626';
      bar.classList.remove('hidden');
      return;
    }
    if (!needPwd && !needLlm && lowItems.length) {
      const desc = lowItems.map((x) => `${x.name} (${x.primary_value})`).join('、');
      txt.textContent = `⚠️ AI 余额预警：${desc}，建议前往「系统与 AI 设置」及时充值或核对。`;
      bar.style.borderColor = '#d97706';
      bar.classList.remove('hidden');
      return;
    }
    bar.style.borderColor = '';
    const parts = [];
    if (needPwd) parts.push('改一下默认密码 admin123');
    if (needLlm) parts.push('填入 DeepSeek 或豆包 API Key');
    txt.textContent = `友情提醒：建议完成「${parts.join('」和「')}」，马上就能正常聊天干活。`;
    bar.classList.remove('hidden');
  }

  async function loadClientMcpConfig() {
    const mount = document.getElementById('mcpClientMount');
    if (!mount) return;
    const res = await api('/api/mcp/client-config').catch(() => null);
    if (!res || !res.ok) return;
    state.mcpClientInfo = res;
    mount.innerHTML = `
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px;margin-bottom:10px;">
        <div>
          <label class="muted" style="font-size:11.5px;">接入地址（MCP URL）</label>
          <div style="display:flex;gap:6px;margin-top:3px;">
            <input id="mcpClientUrlInp" class="inp" readonly value="${esc(res.mcp_url)}" />
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyDeployPrompt('mcpClientUrlInp')">复制</button>
          </div>
        </div>
        <div>
          <label class="muted" style="font-size:11.5px;">专属安全密钥（Bearer Token）</label>
          <div style="display:flex;gap:6px;margin-top:3px;">
            <input id="mcpClientTokInp" class="inp" readonly value="${esc(res.mcp_token)}" style="font-family:var(--font-mono);font-size:12px;" />
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyDeployPrompt('mcpClientTokInp')">复制</button>
            <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.rotateMcpToken()">换新密钥</button>
          </div>
        </div>
      </div>
      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
          <span class="muted" style="font-size:11.5px;">直接贴进客户端的 mcp_config.json 配置段：</span>
          <button type="button" class="btn btn-sm btn-primary" onclick="AOC.copyDeployPrompt('mcpClientJsonBox')">一键复制配置</button>
        </div>
        <textarea id="mcpClientJsonBox" class="textarea" rows="5" readonly style="font-family:var(--font-mono);font-size:11.5px;background:var(--bg);">${esc(res.config_json)}</textarea>
      </div>
      <div class="muted" style="font-size:11.5px;margin-top:8px;">体检命令：<code>${esc(res.doctor_cmd)}</code></div>
    `;
  }

  async function rotateMcpToken() {
    const res = await api('/api/mcp/rotate-token', { method: 'POST', body: { rotate: true } });
    if (res.ok) {
      toast('已生成新的 MCP 安全密钥，旧连接请同步替换');
      loadClientMcpConfig();
    }
  }

  async function loadCapabilityHubConfig() {
    const mount = document.getElementById('capHubMount');
    if (!mount) return;
    const res = await api('/api/capabilities/config').catch(() => null);
    if (!res || !res.ok) return;
    const caps = res.capabilities || {};
    const gr = res.guardrails || {};
    const usg = res.usage_today || {};
    const bp = res.blueprint || {};
    const v = caps.voice_asr || {};
    const g = caps.image_gen || {};
    const w = caps.wechat_draft || {};
    mount.innerHTML = `
      <div style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);margin-bottom:12px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
        <div style="font-size:12.5px;">
          🛡️ 今日护栏消耗：<strong class="num">${usg.calls_count || 0} / ${gr.daily_max_calls || 50}</strong> 次 · 估算费用 <strong class="num">¥${Number(usg.estimated_cost_rmb || 0).toFixed(2)} / ¥${Number(gr.daily_budget_rmb || 30).toFixed(2)}</strong>
        </div>
        <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.resetDailyQuota()">清零今日计数</button>
      </div>
      <div class="cards-grid-2" style="margin-bottom:12px;">
        <div style="padding:12px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong style="font-size:13.5px;">🎙️ 云端语音转写 ASR</strong>
            <span class="badge-soft ${v.has_key ? 'badge-green' : ''}">${v.has_key ? '已配' : '未配'}</span>
          </div>
          <input id="capAsrUrl" class="inp" style="margin-bottom:6px;" value="${esc(v.base_url || '')}" placeholder="Base URL（例如 https://api.siliconflow.cn/v1）" />
          <input id="capAsrModel" class="inp" style="margin-bottom:6px;" value="${esc(v.model || '')}" placeholder="模型名" />
          <input id="capAsrKey" type="password" class="inp" placeholder="${v.has_key ? '已保存（' + esc(v.api_key_masked) + '，留空保持）' : '粘贴 ASR API Key'}" />
        </div>
        <div style="padding:12px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong style="font-size:13.5px;">🎨 云端 AI 生图配图</strong>
            <span class="badge-soft ${g.has_key ? 'badge-green' : ''}">${g.has_key ? '已配' : '未配'}</span>
          </div>
          <input id="capImgUrl" class="inp" style="margin-bottom:6px;" value="${esc(g.base_url || '')}" placeholder="Base URL" />
          <input id="capImgModel" class="inp" style="margin-bottom:6px;" value="${esc(g.model || '')}" placeholder="模型名" />
          <input id="capImgKey" type="password" class="inp" placeholder="${g.has_key ? '已保存（' + esc(g.api_key_masked) + '，留空保持）' : '粘贴生图 API Key'}" />
        </div>
        <div style="padding:12px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong style="font-size:13.5px;">📰 微信公众号（物理锁死仅推草稿箱）</strong>
            <span class="badge-soft ${w.has_key ? 'badge-green' : ''}">${w.has_key ? '已配' : '未配'}</span>
          </div>
          <input id="capWxId" class="inp" style="margin-bottom:6px;" value="${esc(w.app_id || '')}" placeholder="AppID" />
          <input id="capWxSec" type="password" class="inp" placeholder="${w.has_key ? '已保存（' + esc(w.app_secret_masked) + '，留空保持）' : '粘贴 AppSecret（绝不开群发权限）'}" />
        </div>
        <div style="padding:12px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);">
          <strong style="font-size:13.5px;">⛔ 每日费用与次数熔断</strong>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px;">
            <div><label class="muted" style="font-size:11px;">每日预算上限 (¥)</label><input id="capBudgetInp" type="number" step="1" class="inp" value="${Number(gr.daily_budget_rmb || 30)}" /></div>
            <div><label class="muted" style="font-size:11px;">每日最大调用次数</label><input id="capCallsInp" type="number" step="1" class="inp" value="${Number(gr.daily_max_calls || 50)}" /></div>
          </div>
          <label style="display:flex;align-items:center;gap:6px;font-size:12px;margin-top:8px;"><input id="capBreakerChk" type="checkbox" ${gr.circuit_breaker_enabled ? 'checked' : ''} /> 启用超限自动熔断（防误刷烧额度）</label>
        </div>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:10px;margin-bottom:12px;">
        <div style="padding:10px 12px;border-radius:10px;border:1px solid rgba(22,163,74,0.25);background:rgba(22,163,74,0.04);font-size:12px;">
          <strong style="color:#15803d;">☁️ 85% 建议放云端多人/多机共享</strong>
          <ul style="margin:6px 0 0;padding-left:16px;line-height:1.6;">
            ${(bp.cloud_shared_85 || []).map((x) => `<li><strong>${esc(x.name)}</strong>：${esc(x.desc)}</li>`).join('')}
          </ul>
        </div>
        <div style="padding:10px 12px;border-radius:10px;border:1px solid rgba(220,38,38,0.25);background:rgba(220,38,38,0.04);font-size:12px;">
          <strong style="color:#b91c1c;">🔒 15% 严禁上云（留在本机隔离）</strong>
          <ul style="margin:6px 0 0;padding-left:16px;line-height:1.6;">
            ${(bp.local_isolated_15 || []).map((x) => `<li><strong>${esc(x.name)}</strong>：${esc(x.desc)}</li>`).join('')}
          </ul>
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;">
        <button type="button" class="btn btn-primary btn-sm" onclick="AOC.saveCapabilityHub()">💾 保存扩展能力与熔断规则</button>
      </div>
    `;
  }

  async function saveCapabilityHub() {
    const res = await api('/api/capabilities/config', {
      method: 'POST',
      body: {
        capabilities: {
          voice_asr: { base_url: document.getElementById('capAsrUrl').value.trim(), model: document.getElementById('capAsrModel').value.trim(), api_key: document.getElementById('capAsrKey').value.trim() },
          image_gen: { base_url: document.getElementById('capImgUrl').value.trim(), model: document.getElementById('capImgModel').value.trim(), api_key: document.getElementById('capImgKey').value.trim() },
          wechat_draft: { app_id: document.getElementById('capWxId').value.trim(), app_secret: document.getElementById('capWxSec').value.trim() },
        },
        guardrails: {
          daily_budget_rmb: Number(document.getElementById('capBudgetInp').value || 30),
          daily_max_calls: Number(document.getElementById('capCallsInp').value || 50),
          circuit_breaker_enabled: !!document.getElementById('capBreakerChk').checked,
        },
      },
    });
    if (res.ok) {
      toast('已保存公共扩展能力与每日熔断上限');
      loadCapabilityHubConfig();
    } else {
      toast(res.error || '保存失败');
    }
  }

  async function resetDailyQuota() {
    const res = await api('/api/capabilities/reset-daily', { method: 'POST', body: {} });
    if (res.ok) {
      toast('已清零今日护栏计数');
      loadCapabilityHubConfig();
    }
  }

  function openImportBackupModal() {
    openModal(`
      <h3 style="margin:0 0 6px;">📥 导入恢复工作台快照（本地调教 → 一键搬家上云）</h3>
      <p class="muted" style="font-size:12.5px;margin:0 0 10px;">选择从旧工作台导出的 <code>agent-office-backup.json</code>，或直接粘贴 JSON 内容。会合并恢复员工、工作经验、技能、工作流及零代码自建模块（不含密钥）。</p>
      <div style="display:flex;flex-direction:column;gap:10px;">
        <input id="impBackupFile" type="file" accept=".json,application/json" class="inp" />
        <textarea id="impBackupJson" class="textarea" rows="8" placeholder="也可直接把 agent-office-backup.json 的全部内容粘贴在这里..."></textarea>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">取消</button>
          <button type="button" class="btn btn-primary" onclick="AOC.submitImportBackup()">🚀 立即合并恢复</button>
        </div>
      </div>
    `);
    const fileInp = document.getElementById('impBackupFile');
    if (fileInp) {
      fileInp.addEventListener('change', () => {
        const f = fileInp.files && fileInp.files[0];
        if (!f) return;
        const reader = new FileReader();
        reader.onload = () => { document.getElementById('impBackupJson').value = String(reader.result || ''); };
        reader.readAsText(f, 'utf-8');
      });
    }
  }

  async function submitImportBackup() {
    const raw = (document.getElementById('impBackupJson').value || '').trim();
    if (!raw) return toast('请先选择备份文件或粘贴内容');
    try {
      const parsed = JSON.parse(raw);
      const res = await api('/api/backup/import', { method: 'POST', body: { backup: parsed } });
      if (!res.ok) return toast(res.error || '恢复失败');
      closeModal();
      toast(`搬家恢复完成！新导入员工 ${res.restored_employees} 位、经验 ${res.restored_memories} 条、自建模块 ${res.restored_custom_modules} 个`);
      await loadAllMeta();
    } catch (err) {
      toast('JSON 格式有误：' + (err.message || err));
    }
  }

  /* ==================== BYOA Local Compute, Scoped MCP Hub, Drop Box, Auto-Review & Morning Briefing ==================== */
  function setByoaSub(sub) {
    state.byoaSub = sub || 'nodes';
    renderByoaHub();
  }

  async function renderByoaHub() {
    const root = document.getElementById('byoaRoot');
    if (!root) return;
    const sub = state.byoaSub || 'nodes';
    root.innerHTML = '<div class="bento-card muted">正在加载 MCP 与本机算力中枢...</div>';

    const [byoaRes, mcpRes, boxRes] = await Promise.all([
      api('/api/byoa/overview'),
      api('/api/mcp/overview'),
      api('/api/inbox/items'),
    ]);
    state.byoaOverview = byoaRes;
    const devs = (byoaRes && byoaRes.devices) || [];
    const disps = (byoaRes && byoaRes.dispatches) || [];
    const strategy = (byoaRes && byoaRes.strategy) || 'byoa_first';
    const keys = (mcpRes && mcpRes.scoped_keys) || [];
    const logs = (mcpRes && mcpRes.logs) || [];
    const boxItems = (boxRes && boxRes.items) || [];
    const onlineCnt = devs.filter((d) => d.online).length;

    const badge = document.getElementById('navByoaBadge');
    if (badge) badge.textContent = onlineCnt ? `${onlineCnt}在线` : 'BYOA';

    const headerHtml = `
      <div class="bento-card" style="margin-bottom:14px;">
        <div style="margin-bottom:10px;">
          <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.switchTab('settings')">← 返回设置</button>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <div>
            <h2 style="margin:0;font-size:17px;">🔌 MCP 授权与本机算力协同中心 (BYOA)</h2>
            <p class="muted" style="margin:4px 0 0;font-size:12.5px;">把家里 Mac mini / 办公室电脑接进工作室，手机外网直接给本地电脑派活（0 云端大模型扣费），支持分权子钥匙与跨端互传文件。</p>
          </div>
          <div class="seg-group">
            <button type="button" class="seg-btn ${sub === 'nodes' ? 'active' : ''}" onclick="AOC.setByoaSub('nodes')">💻 本机算力 (${onlineCnt}/${devs.length})</button>
            <button type="button" class="seg-btn ${sub === 'mcp' ? 'active' : ''}" onclick="AOC.setByoaSub('mcp')">🔑 MCP 钥匙与监控</button>
            <button type="button" class="seg-btn ${sub === 'inbox' ? 'active' : ''}" onclick="AOC.setByoaSub('inbox')">📦 跨端文件箱 (${boxItems.length})</button>
          </div>
        </div>
      </div>
    `;

    let bodyHtml = '';
    if (sub === 'nodes') {
      const devOpts = ['<option value="auto">🤖 自动选在线电脑（离线切云端兜底）</option>']
        .concat(devs.map((d) => `<option value="${esc(d.device_id)}">${d.online ? '🟢' : '⚪'} ${esc(d.device_name)} (${esc(d.device_id)})</option>`))
        .join('');
      const empOpts = state.employees.map((e) => `<option value="${esc(e.alias)}">${esc(e.badge_icon)} ${esc(e.alias)}（${esc(e.title)}）</option>`).join('');

      bodyHtml = `
        <div class="cards-grid-2" style="margin-bottom:14px;">
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
              <strong style="font-size:15px;">💻 已绑定电脑节点</strong>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.renderByoaHub()">刷新心跳</button>
                <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyByoaAiPrompt()">🤖 复制给 AI 帮我配</button>
                <button type="button" class="btn btn-sm btn-primary" onclick="AOC.openBindByoaModal()">+ 绑定家里/办公室电脑</button>
              </div>
            </div>
            <div style="margin-bottom:10px;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span class="muted" style="font-size:12px;">算力路由策略：</span>
              <select id="byoaStrategySel" class="inp" style="width:auto;height:32px;font-size:12.5px;" onchange="AOC.saveByoaStrategy(this.value)">
                <option value="byoa_first" ${strategy === 'byoa_first' ? 'selected' : ''}>本机电脑优先（0 扣费 · 离线自动切云端）</option>
                <option value="cloud_first" ${strategy === 'cloud_first' ? 'selected' : ''}>云端大模型优先（极速响应）</option>
                <option value="byoa_only" ${strategy === 'byoa_only' ? 'selected' : ''}>仅限本机电脑执行（不走云端兜底）</option>
              </select>
            </div>
            ${devs.length ? devs.map((d) => `
              <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);background:var(--bg);margin-bottom:8px;">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                  <div>
                    <strong>${d.online ? '🟢' : '⚪'} ${esc(d.device_name)}</strong>
                    <span class="muted" style="font-size:11.5px;margin-left:4px;">(${esc(d.device_id)})</span>
                  </div>
                  <div style="display:flex;gap:6px;align-items:center;">
                    <span class="badge-soft ${d.online ? 'badge-green' : ''}">${d.online ? '在线就绪' : '离线'}</span>
                    <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);padding:2px 6px;" onclick="AOC.deleteByoaDevice('${esc(d.device_id)}')">移除</button>
                  </div>
                </div>
                <div class="muted" style="font-size:11.5px;margin-top:4px;">
                  系统：${esc(d.os_info || '未知')} · 归属：${esc(d.owner_username)} · 最近心跳：${esc(d.last_heartbeat_at || '从未连接')}
                  ${(d.capabilities && d.capabilities.length) ? ` · 引擎：<code>${esc(d.capabilities.join(', '))}</code>` : ''}
                </div>
                ${d.workspace_path ? `<div class="muted" style="font-size:11px;margin-top:2px;word-break:break-all;">工作区：<code>${esc(d.workspace_path)}</code></div>` : ''}
              </div>
            `).join('') : `
              <div style="padding:14px 16px;border-radius:12px;background:linear-gradient(180deg, rgba(0,113,227,0.04) 0%, #f8fafc 100%);border:1px dashed rgba(0,113,227,0.35);">
                <div style="font-weight:700;font-size:14px;color:var(--text-1);">🚀 还没接入 BYOA？一键复制给你的 AI，让它全自动帮你配好</div>
                <p class="muted" style="font-size:12px;margin:6px 0 10px;line-height:1.55;">
                  电脑装有 <strong>Codex / Claude Code / Antigravity / veCLI</strong> 命令行，或 Mac mini 跑了 <strong>Ollama</strong>，即可 0 云端加费远程干活；<br/>
                  若平时只用 <strong>豆包网页/App</strong>（暂不支持命令行接口），推荐让朋友用 <strong>火山方舟 Coding Plan / API Key</strong> 或 <strong>TRAE CN 接 MCP</strong>，无节点时也会自动走云端大模型兜底。
                </p>
                <div style="display:flex;gap:8px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-primary" onclick="AOC.copyByoaAiPrompt()">🤖 一键复制给我的 AI 自动配置 BYOA</button>
                  <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.openBindByoaModal()">查看完整指令 / 手动命令</button>
                </div>
              </div>
            `}
          </div>

          <div class="bento-card">
            <strong style="font-size:15px;">⚡ 手机/网页远程给电脑派活</strong>
            <p class="muted" style="font-size:12px;margin:4px 0 10px;">支持高危命令拦截（删除/改权限需你点批准）、3 跳防死循环与假成功检测；电脑关机时自动切云端兜底。</p>
            <form id="byoaDispatchForm" style="display:flex;flex-direction:column;gap:8px;">
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                <select id="byoaTargetSel" class="inp">${devOpts}</select>
                <select id="byoaEmpSel" class="inp">${empOpts}</select>
              </div>
              <textarea id="byoaTaskInp" class="textarea" rows="3" placeholder="例如：帮我检查家里工作区里的 3D 打印切片 STL 文件，列出待打印清单并总结给阿模..." required></textarea>
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <select id="byoaPermSel" class="inp" style="width:auto;font-size:12px;">
                  <option value="safe">安全只读模式（推荐）</option>
                  <option value="auto">允许读写本机工作区</option>
                </select>
                <button type="submit" class="btn btn-primary btn-sm">🚀 派发任务</button>
              </div>
            </form>
          </div>
        </div>

        <div class="bento-card">
          <strong style="font-size:15px;">📋 最近跨端派活与回执记录</strong>
          <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px;">
            ${disps.length ? disps.map((dp) => `
              <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);background:var(--bg);">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                  <div>
                    <span class="badge-soft ${dp.status === 'done' ? 'badge-green' : (dp.status === 'pending_approval' ? 'badge-blue' : '')}">${esc(dp.status)}</span>
                    <strong style="font-size:13.5px;margin-left:6px;">${esc(dp.agent_alias)} → ${esc(dp.actual_route || dp.target_device_id)}</strong>
                  </div>
                  <span class="muted" style="font-size:11.5px;">${esc(dp.created_at)}</span>
                </div>
                <div style="font-size:12.5px;margin-top:6px;">${esc(dp.task_text)}</div>
                ${dp.risk_reason ? `<div style="font-size:12px;color:#b45309;margin-top:4px;">⚠️ 高危护栏拦截：${esc(dp.risk_reason)}</div>` : ''}
                ${dp.output_text ? `<div class="muted" style="font-size:12px;margin-top:6px;white-space:pre-wrap;background:var(--card);padding:8px;border-radius:8px;">${esc(dp.output_text.slice(0, 360))}</div>` : ''}
                ${dp.error_text ? `<div style="font-size:12px;color:var(--red);margin-top:4px;">❌ ${esc(dp.error_text)}</div>` : ''}
                ${dp.status === 'pending_approval' ? `
                  <div style="display:flex;gap:8px;margin-top:8px;">
                    <button type="button" class="btn btn-sm btn-primary" onclick="AOC.decideByoaDispatch('${esc(dp.id)}', true)">✓ 批准放行执行</button>
                    <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.decideByoaDispatch('${esc(dp.id)}', false)">拒绝取消</button>
                  </div>
                ` : ''}
              </div>
            `).join('') : '<div class="muted" style="padding:12px 0;">暂无派活记录。</div>'}
          </div>
        </div>
      `;
    } else if (sub === 'mcp') {
      bodyHtml = `
        <div class="cards-grid-2" style="margin-bottom:14px;">
          <div class="bento-card">
            <strong style="font-size:15px;">🤖 给本地 AI 的一句话自动配置指令</strong>
            <p class="muted" style="font-size:12px;margin:4px 0 8px;">复制发给电脑上的 Antigravity / Codex / Claude / Cursor，AI 会自己写入 MCP 配置并调测试工具。</p>
            <textarea id="byoaAiPromptBox" class="textarea" rows="6" readonly style="font-family:var(--font-mono);font-size:11.5px;background:var(--bg);">${esc((mcpRes && mcpRes.ai_setup_prompt) || '')}</textarea>
            <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:8px;">
              <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.rotateMcpToken().then(()=>AOC.renderByoaHub())">重置我的密钥</button>
              <button type="button" class="btn btn-sm btn-primary" onclick="AOC.copyDeployPrompt('byoaAiPromptBox')">一键复制给 AI</button>
            </div>
          </div>

          <div class="bento-card">
            <strong style="font-size:15px;">🗝️ 签发受限子钥匙（只读 / 读写 / 算力节点）</strong>
            <p class="muted" style="font-size:12px;margin:4px 0 10px;">给外部协作者、测试机或单台 Mac mini 单独发受限钥匙，随时一键吊销，不影响你的主密钥。</p>
            <form id="mcpIssueKeyForm" style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px;">
              <input id="mcpKeyNameInp" class="inp" placeholder="备注名称（例：办公室公共机只读）" required />
              <div style="display:flex;gap:12px;font-size:12.5px;flex-wrap:wrap;">
                <label><input type="checkbox" class="mcp-sc-chk" value="read" checked /> 只读记忆与日程</label>
                <label><input type="checkbox" class="mcp-sc-chk" value="write" /> 写入日程/记账/文档</label>
                <label><input type="checkbox" class="mcp-sc-chk" value="byoa" /> 接入 BYOA 电脑节点</label>
              </div>
              <button type="submit" class="btn btn-primary btn-sm" style="align-self:flex-start;">+ 生成子钥匙</button>
            </form>
            <div id="mcpNewKeyReveal" class="hidden" style="padding:10px;border-radius:10px;background:rgba(22,163,74,0.08);border:1px solid rgba(22,163,74,0.3);margin-bottom:10px;font-size:12px;"></div>
            ${keys.map((k) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;border:1px solid var(--hairline);margin-bottom:6px;font-size:12px;">
                <div>
                  <strong>${esc(k.name)}</strong> <code class="muted">${esc(k.token_prefix)}</code>
                  <div class="muted" style="font-size:11px;">权限：${esc((k.scopes || []).join(', '))} · 调用 ${k.call_count || 0} 次</div>
                </div>
                ${k.active
                  ? `<button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.revokeMcpKey('${esc(k.id)}')">吊销</button>`
                  : '<span class="badge-soft">已吊销</span>'}
              </div>
            `).join('') || '<div class="muted" style="font-size:12px;">暂无签发子钥匙。</div>'}
          </div>
        </div>

        <div class="bento-card">
          <strong style="font-size:15px;">📡 最近 MCP 工具调用审计日志</strong>
          <div style="overflow-x:auto;margin-top:10px;">
            <table style="width:100%;border-collapse:collapse;font-size:12.5px;">
              <thead><tr style="text-align:left;border-bottom:1px solid var(--border);"><th style="padding:6px;">时间</th><th>钥匙身份</th><th>来源 IP</th><th>工具名称</th><th>状态</th><th>耗时</th></tr></thead>
              <tbody>
                ${logs.length ? logs.map((lg) => `
                  <tr style="border-bottom:1px solid var(--hairline);">
                    <td style="padding:6px;white-space:nowrap;">${esc(lg.created_at)}</td>
                    <td style="padding:6px;">${esc(lg.key_label)}</td>
                    <td style="padding:6px;">${esc(lg.client_ip)}</td>
                    <td style="padding:6px;"><code>${esc(lg.tool_name)}</code></td>
                    <td style="padding:6px;"><span class="badge-soft ${lg.status === 'ok' ? 'badge-green' : ''}">${esc(lg.status)}</span></td>
                    <td style="padding:6px;" class="num">${lg.duration_ms || 0}ms</td>
                  </tr>
                `).join('') : '<tr><td colspan="6" class="muted" style="padding:12px;">暂无 MCP 调用日志。</td></tr>'}
              </tbody>
            </table>
          </div>
        </div>
      `;
    } else {
      bodyHtml = `
        <div class="bento-card" style="margin-bottom:14px;">
          <strong style="font-size:15px;">📤 上传文件到跨端投递箱（手机 / 网页 / 家里电脑 AI 互通）</strong>
          <p class="muted" style="font-size:12px;margin:4px 0 10px;">单文件最大 35 MB；本地电脑 AI 可通过 MCP 工具 <code>list_shared_inbox</code> / <code>upload_shared_file</code> 自动收发方案、截图或 3D 模型。</p>
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
            <input id="inboxFileInp" type="file" class="inp" style="flex:1;min-width:200px;" />
            <select id="inboxTtlSel" class="inp" style="width:auto;">
              <option value="14">保留 14 天（默认）</option>
              <option value="3">保留 3 天</option>
              <option value="7">保留 7 天</option>
              <option value="30">保留 30 天</option>
              <option value="0">置顶长期保留</option>
            </select>
            <button type="button" class="btn btn-primary btn-sm" onclick="AOC.uploadSharedInboxFile()">⬆️ 立即投递</button>
          </div>
        </div>

        <div class="bento-card">
          <strong style="font-size:15px;">📥 当前投递箱文件（共 ${boxItems.length} 份）</strong>
          <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px;">
            ${boxItems.length ? boxItems.map((it) => `
              <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);background:var(--bg);flex-wrap:wrap;">
                <div style="min-width:0;flex:1;">
                  <div style="font-weight:600;font-size:13.5px;">${it.is_pinned ? '📌 ' : '📄 '}${esc(it.title)}</div>
                  <div class="muted" style="font-size:11.5px;margin-top:2px;">
                    ${esc(it.filename)} · ${Math.max(1, Math.round((it.size_bytes || 0) / 1024))} KB · 投递人：${esc(it.sender_name)} · ${it.is_pinned ? '长期置顶' : ('到期：' + esc(it.expires_at || '不限'))}
                  </div>
                </div>
                <div style="display:flex;gap:6px;">
                  <a href="${esc(it.download_url)}" class="btn btn-sm btn-tonal" download="${esc(it.filename)}">下载</a>
                  <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.pinInboxItem('${esc(it.id)}', ${!it.is_pinned})">${it.is_pinned ? '取消置顶' : '置顶'}</button>
                  <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" onclick="AOC.deleteInboxItem('${esc(it.id)}')">删除</button>
                </div>
              </div>
            `).join('') : '<div class="empty" style="padding:20px;">投递箱暂无文件。</div>'}
          </div>
        </div>
      `;
    }

    root.innerHTML = headerHtml + bodyHtml;

    root.querySelector('#byoaDispatchForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const res = await api('/api/byoa/dispatch', {
        method: 'POST',
        body: {
          target_device: document.getElementById('byoaTargetSel').value,
          employee: document.getElementById('byoaEmpSel').value,
          task: document.getElementById('byoaTaskInp').value.trim(),
          permission_mode: document.getElementById('byoaPermSel').value,
        },
      });
      if (res.ok) {
        toast(res.message || `派活状态：${res.status}`);
        renderByoaHub();
      } else {
        toast(res.error || '派活失败');
      }
    });

    root.querySelector('#mcpIssueKeyForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const name = document.getElementById('mcpKeyNameInp').value.trim();
      const scopes = Array.from(document.querySelectorAll('.mcp-sc-chk:checked')).map((c) => c.value);
      const res = await api('/api/mcp/keys', { method: 'POST', body: { name, scopes } });
      if (res.ok) {
        const box = document.getElementById('mcpNewKeyReveal');
        if (box) {
          box.innerHTML = `✅ 子钥匙已生成（仅展示这一次，请立即复制）：<br/><code style="word-break:break-all;font-weight:700;">${esc(res.raw_token)}</code>`;
          box.classList.remove('hidden');
        }
        toast('子钥匙已生成');
      } else {
        toast(res.error || '生成失败');
      }
    });
  }

  async function copyByoaAiPrompt() {
    let promptTxt = state.byoaOverview && state.byoaOverview.byoa_ai_setup_prompt;
    if (!promptTxt) {
      const res = await api('/api/byoa/overview').catch(() => null);
      if (res && res.ok) {
        state.byoaOverview = res;
        promptTxt = res.byoa_ai_setup_prompt;
      }
    }
    if (!promptTxt) return toast('暂未获取到 BYOA 配置指令');
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(promptTxt).catch(() => {});
    }
    toast('已复制 BYOA 自动配置指令！直接粘贴发给你的电脑 AI 即可');
  }

  function openBindByoaModal() {
    api('/api/byoa/overview').then((res) => {
      state.byoaOverview = res;
      const aiPrompt = (res && res.byoa_ai_setup_prompt) || '';
      const scriptUrl = (res && res.byoa_script_url) || `${location.origin}/api/byoa/script`;
      const tok = (res && res.mcp_token) || '';
      const cmd = (res && res.byoa_cmd) || 'python scripts/byoa_agent.py --server ... --token ... --device-id home-macmini';
      const downloadCmd = `curl -fsSL -H "Authorization: Bearer ${tok}" "${scriptUrl}" -o byoa_agent.py`;
      openModal(`
        <h3 style="margin:0 0 6px;">💻 绑定家里 / 办公室电脑为 BYOA 算力节点</h3>
        <p class="muted" style="font-size:12.5px;margin:0 0 12px;">无需路由器做端口映射！把第 1 步指令发给电脑上的 AI（Codex / Antigravity / Claude / TRAE CN / Cursor），它会自己下载节点脚本、做环境体检并帮你接入。</p>

        <div style="padding:12px 14px;border-radius:12px;background:rgba(0,113,227,0.04);border:1px solid rgba(0,113,227,0.22);margin-bottom:12px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap;">
            <strong style="font-size:13.5px;">🤖 方式一：一键复制给你的 AI 自动帮你配（最省心）</strong>
            <button type="button" class="btn btn-sm btn-primary" onclick="AOC.copyDeployPrompt('byoaAiBindBox')">🤖 一键复制给 AI</button>
          </div>
          <textarea id="byoaAiBindBox" class="textarea" rows="7" readonly style="font-family:var(--font-mono);font-size:11.5px;background:#fff;">${esc(aiPrompt)}</textarea>
          <div class="muted" style="font-size:11.5px;margin-top:6px;">提示：支持 CLI（<code>codex</code> / <code>claude</code> / <code>vecli</code>）、Mac mini <code>Ollama</code> 或环境变量 API；普通豆包网页/App 无命令行接口，可改用 TRAE CN 接 MCP 或云端大模型兜底。</div>
        </div>

        <details style="padding:10px 12px;border-radius:10px;background:var(--bg);border:1px solid var(--hairline);margin-bottom:12px;">
          <summary class="muted" style="cursor:pointer;font-size:12.5px;font-weight:600;">🛠️ 方式二：自己动手在终端运行命令（开发者向）</summary>
          <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px;">
            <div>
              <label class="muted" style="font-size:11.5px;">① 若目标电脑还没克隆仓库，先拉取单文件节点脚本：</label>
              <textarea id="byoaCurlBox" class="textarea" rows="2" readonly style="font-family:var(--font-mono);font-size:11.5px;background:#fff;">${esc(downloadCmd)}</textarea>
            </div>
            <div>
              <label class="muted" style="font-size:11.5px;">② 启动长轮询连接（支持 --detect 体检与 --runner auto/codex/claude/vecli/ollama/openai_env/builtin）：</label>
              <textarea id="byoaBindCmdBox" class="textarea" rows="3" readonly style="font-family:var(--font-mono);font-size:11.5px;background:#fff;">${esc(cmd)}</textarea>
            </div>
            <div style="display:flex;justify-content:flex-end;gap:6px;">
              <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyDeployPrompt('byoaCurlBox')">复制下载命令</button>
              <button type="button" class="btn btn-sm btn-primary" onclick="AOC.copyDeployPrompt('byoaBindCmdBox')">复制启动命令</button>
            </div>
          </div>
        </details>

        <div style="display:flex;justify-content:flex-end;">
          <button type="button" class="btn btn-tonal" onclick="AOC.closeModal()">关闭</button>
        </div>
      `);
    });
  }

  async function saveByoaStrategy(strategy) {
    const res = await api('/api/byoa/strategy', { method: 'POST', body: { strategy } });
    if (res.ok) toast('已更新全工作室算力调度策略');
  }

  async function decideByoaDispatch(id, approve) {
    const res = await api(`/api/byoa/dispatches/${encodeURIComponent(id)}/decide`, { method: 'POST', body: { approve } });
    if (res.ok) {
      toast(approve ? '已批准放行至电脑执行' : '已拒绝该高危任务');
      renderByoaHub();
    }
  }

  async function deleteByoaDevice(did) {
    await api(`/api/byoa/devices/${encodeURIComponent(did)}/delete`, { method: 'POST', body: {} });
    toast('已移除设备节点');
    renderByoaHub();
  }

  async function revokeMcpKey(kid) {
    await api(`/api/mcp/keys/${encodeURIComponent(kid)}/revoke`, { method: 'POST', body: {} });
    toast('子钥匙已吊销');
    renderByoaHub();
  }

  async function uploadSharedInboxFile() {
    const inp = document.getElementById('inboxFileInp');
    const f = inp && inp.files && inp.files[0];
    if (!f) return toast('请先选择一个文件');
    const ttl = document.getElementById('inboxTtlSel').value || '14';
    const resp = await fetch(`/api/inbox/upload?filename=${encodeURIComponent(f.name)}&ttl_days=${encodeURIComponent(ttl)}`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': encodeURIComponent(f.name) },
      body: f,
    });
    const res = await resp.json();
    if (res.ok) {
      toast(`已投递「${f.name}」`);
      renderByoaHub();
    } else {
      toast(res.error || '上传失败');
    }
  }

  async function pinInboxItem(id, pinned) {
    await api(`/api/inbox/items/${encodeURIComponent(id)}/pin`, { method: 'POST', body: { pinned } });
    renderByoaHub();
  }

  async function deleteInboxItem(id) {
    await api(`/api/inbox/items/${encodeURIComponent(id)}/delete`, { method: 'POST', body: {} });
    toast('已删除投递文件');
    renderByoaHub();
  }

  async function renderReviewsHub() {
    const root = document.getElementById('reviewsHubRoot');
    if (!root) return;
    const res = await api('/api/reviews/overview');
    if (!res.ok) return;
    const runs = res.runs || [];
    const items = res.items || [];
    root.innerHTML = `
      <div class="bento-card" style="margin-bottom:14px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div>
            <strong style="font-size:16px;">🌙 24h 事件门控自动复盘（有活才跑，闲时 0 消费）</strong>
            <div class="muted" style="font-size:12.5px;margin-top:2px;">待复盘作业回执：<strong class="num">${res.pending_receipts || 0}</strong> 条 · 低中风险自动写入经验（可一键撤销），涉及改职责/跳审核/财务密钥自动拦截待批</div>
          </div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <label style="font-size:12.5px;"><input type="checkbox" ${res.enabled ? 'checked' : ''} onchange="AOC.toggleAutoReview(this.checked)" /> 每晚 22:30 自动复盘</label>
            <button type="button" class="btn btn-primary btn-sm" onclick="AOC.runAutoReviewNow()">⚡ 立即复盘一次</button>
          </div>
        </div>
      </div>

      <div class="cards-grid-2">
        <div class="bento-card">
          <strong style="font-size:15px;">✨ 复盘提炼成果与风控审计</strong>
          <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px;">
            ${items.length ? items.map((it) => `
              <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);background:var(--bg);">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                  <strong>${esc(it.agent_alias)} · ${esc(it.proposed_title)}</strong>
                  <span class="badge-soft ${it.status === 'auto_approved' ? 'badge-green' : ''}">${esc(it.status)}</span>
                </div>
                <div style="font-size:12.5px;margin-top:4px;">${esc(it.proposed_rule)}</div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
                  <span class="muted" style="font-size:11.5px;">${esc(it.reason)}</span>
                  ${it.status === 'auto_approved' ? `<button type="button" class="btn btn-sm btn-ghost" onclick="AOC.rollbackReviewItem('${esc(it.id)}')">撤销纠偏</button>` : ''}
                </div>
              </div>
            `).join('') : '<div class="muted" style="font-size:12.5px;">暂无复盘条目，员工通过交接单或本机算力干活后会自动留痕。</div>'}
          </div>
        </div>

        <div class="bento-card">
          <strong style="font-size:15px;">🕒 最近复盘运行流水</strong>
          <div style="margin-top:10px;display:flex;flex-direction:column;gap:8px;">
            ${runs.length ? runs.map((r) => `
              <div style="padding:8px 10px;border-radius:8px;border:1px solid var(--hairline);font-size:12.5px;">
                <div style="display:flex;justify-content:space-between;">
                  <span class="badge-soft">${esc(r.status)}</span>
                  <span class="muted" style="font-size:11.5px;">${esc(r.created_at)}</span>
                </div>
                <div style="margin-top:4px;">${esc(r.summary_text)}</div>
              </div>
            `).join('') : '<div class="muted" style="font-size:12.5px;">暂无运行记录。</div>'}
          </div>
        </div>
      </div>
    `;
  }

  async function toggleAutoReview(enabled) {
    await api('/api/reviews/toggle', { method: 'POST', body: { enabled } });
    toast(enabled ? '已开启夜间 22:30 自动复盘（闲时 0 消费）' : '已暂停夜间自动复盘');
  }

  async function runAutoReviewNow() {
    const res = await api('/api/reviews/run', { method: 'POST', body: {} });
    toast(res.summary_text || res.message || '复盘完成');
    renderReviewsHub();
  }

  async function rollbackReviewItem(id) {
    const res = await api(`/api/reviews/items/${encodeURIComponent(id)}/rollback`, { method: 'POST', body: {} });
    if (res.ok) {
      toast('已撤销纠偏并停用该条经验');
      renderReviewsHub();
    }
  }

  async function openMorningBriefingModal() {
    openModal('<div class="muted" style="padding:20px;text-align:center;">☀️ 正在汇总今日早安简报...</div>');
    const b = await api('/api/briefing/morning');
    if (!b.ok) return toast('加载简报失败');
    state.lastBriefSpeakText = b.speak_text || '';
    openModal(`
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;">
        <h3 style="margin:0;">☀️ 今日早安语音简报（${esc(b.date)}）</h3>
        <button type="button" class="btn btn-sm btn-primary" onclick="AOC.speakMorningBriefing()">🔊 语音朗读</button>
      </div>
      <div style="padding:12px 14px;border-radius:12px;background:var(--bg);border:1px solid var(--hairline);font-size:13.5px;line-height:1.65;margin-bottom:12px;">
        ${esc(b.speak_text)}
      </div>
      <div class="cards-grid-3" style="margin-bottom:12px;">
        <div class="bento-card" style="padding:10px;">
          <div class="muted" style="font-size:11.5px;">待办日程</div>
          <div class="kpi-val num" style="font-size:22px;">${(b.today_schedules || []).length}</div>
        </div>
        <div class="bento-card" style="padding:10px;">
          <div class="muted" style="font-size:11.5px;">在线电脑节点</div>
          <div class="kpi-val num" style="font-size:22px;">${(b.online_devices || []).length}</div>
        </div>
        <div class="bento-card" style="padding:10px;">
          <div class="muted" style="font-size:11.5px;">投递箱文件</div>
          <div class="kpi-val num" style="font-size:22px;">${b.inbox_count || 0}</div>
        </div>
      </div>
      <div style="display:flex;justify-content:flex-end;">
        <button type="button" class="btn btn-tonal" onclick="window.speechSynthesis && window.speechSynthesis.cancel();AOC.closeModal()">关闭</button>
      </div>
    `);
  }

  function speakMorningBriefing() {
    if (!window.speechSynthesis || !state.lastBriefSpeakText) {
      return toast('当前浏览器不支持内置语音朗读');
    }
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(state.lastBriefSpeakText);
    u.lang = 'zh-CN';
    u.rate = 1.05;
    window.speechSynthesis.speak(u);
    toast('开始播报今日早安简报');
  }

  async function loadUsersCollabCard() {
    const mount = document.getElementById('usersCollabMount');
    if (!mount) return;
    const res = await api('/api/users');
    if (!res.ok) return;
    const users = res.users || [];
    const isAdmin = state.user && state.user.role === 'super_admin';
    mount.innerHTML = `
      ${isAdmin ? `
        <form id="addCollabForm" style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap;">
          <input id="colUserInp" class="inp" style="width:130px;" placeholder="英文账号" required />
          <input id="colNameInp" class="inp" style="width:130px;" placeholder="显示昵称" required />
          <input id="colPwdInp" type="password" class="inp" style="width:130px;" placeholder="初始密码(>=6位)" required />
          <select id="colRoleSel" class="inp" style="width:auto;">
            <option value="member">协作成员（可读写与配电脑）</option>
            <option value="viewer">访客观察者（只读）</option>
          </select>
          <button type="submit" class="btn btn-primary btn-sm">+ 新增协作者</button>
        </form>
      ` : '<div class="muted" style="margin-bottom:8px;">仅工作室主理人可添加协作者账号。</div>'}
      <div style="display:flex;flex-direction:column;gap:6px;">
        ${users.map((u) => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 10px;border-radius:8px;border:1px solid var(--hairline);background:var(--bg);">
            <div>
              <strong>${esc(u.display_name)}</strong> <span class="muted">(${esc(u.username)})</span>
              <span class="badge-soft" style="margin-left:6px;">${u.role === 'super_admin' ? '主理人' : (u.role === 'viewer' ? '只读观察者' : '协作成员')}</span>
            </div>
            ${(isAdmin && u.username !== 'admin') ? `
              <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.toggleCollabActive('${esc(u.id)}', ${!u.active})">${u.active ? '停用' : '启用'}</button>
            ` : `<span class="badge-soft badge-green">${u.active ? '正常' : '已停用'}</span>`}
          </div>
        `).join('')}
      </div>
    `;
    document.getElementById('addCollabForm')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await api('/api/users', {
        method: 'POST',
        body: {
          username: document.getElementById('colUserInp').value.trim(),
          display_name: document.getElementById('colNameInp').value.trim(),
          password: document.getElementById('colPwdInp').value,
          role: document.getElementById('colRoleSel').value,
        },
      });
      if (r.ok) {
        toast('已新增协作者账号');
        loadUsersCollabCard();
      } else {
        toast(r.error || '创建失败');
      }
    });
  }

  async function toggleCollabActive(uid, active) {
    await api(`/api/users/${encodeURIComponent(uid)}/toggle`, { method: 'POST', body: { active } });
    loadUsersCollabCard();
  }

  function _renderUpgradeModalContent(st, checkData) {
    const pers = (checkData && checkData.personalizations) || st.personalizations || {};
    const official = st.official_modules || [];
    const overridden = st.overridden_modules || [];
    const customAddons = st.custom_addon_modules || [];
    const zeroCode = st.zero_code_modules || [];
    const backups = st.backups || [];
    const proxyUrl = st.upgrade_proxy_url || '';

    const hasCheck = !!(checkData && checkData.ai_evaluation);
    const ev = hasCheck ? checkData.ai_evaluation : null;
    const hasUpdate = hasCheck ? !!checkData.has_update : !!(st.cached_check && st.cached_check.has_update);
    const localVer = (checkData && checkData.local_version) || st.app_version || state.appVersion;
    const upgVer = (checkData && checkData.upstream_version) || (st.cached_check && st.cached_check.upstream_version) || '';
    const safeOneClick = ev ? !!ev.safe_for_one_click : !!st.tracked_clean;

    const customWfs = pers.customized_workflows || [];
    const customEmps = pers.custom_employees || [];
    const memCnt = pers.user_memories_count || 0;
    const addonTotal = zeroCode.length + customAddons.length + overridden.length;

    let oneClickBtnHtml = '';
    if (!hasCheck) {
      oneClickBtnHtml = `<button type="button" class="btn btn-primary" onclick="AOC.checkUpstreamNow(true)">🔍 先检查 GitHub 更新并让阿台评估</button>`;
    } else if (!hasUpdate && !checkData.fetch_warning) {
      oneClickBtnHtml = `<button type="button" class="btn btn-tonal" disabled>✓ 当前已是最新版 (${esc(localVer)})</button>`;
    } else if (!safeOneClick) {
      oneClickBtnHtml = `<button type="button" class="btn btn-tonal" disabled>🔒 已检测到内置源码改动，已防覆盖锁定</button>`;
    } else {
      oneClickBtnHtml = `<button id="execOneClickUpgBtn" type="button" class="btn btn-primary" onclick="AOC.executeOneClickUpgrade()">⚡ 一键安全升级至 ${esc(upgVer)}（自动热备份 + 平滑重启）</button>`;
    }

    const aiPromptText = (ev && ev.external_ai_eval_prompt) || st.ai_merge_prompt || '';

    return `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;">
        <h3 style="margin:0;">🔄 一键升级与 AI 评估中心（绝不破坏你的个性化配置）</h3>
        <button type="button" class="btn btn-sm btn-ghost" onclick="AOC.closeModal()">关闭</button>
      </div>
      <p class="muted" style="font-size:12.5px;margin:0 0 12px;">不用怕更新把你调教好的员工、流程或自写模块弄丢——先由「阿台」或你的本地 AI 对照个性化现状评估，再决定直接一键升级还是按需挑着合并。</p>

      <!-- 1. 版本检测与代理设置 -->
      <div style="padding:12px 14px;border-radius:12px;background:var(--bg);border:1px solid var(--hairline);margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
          <div style="font-size:13px;">
            当前本地：<strong>${esc(localVer)}</strong> ${pers.local_sha ? `<span class="muted">(${esc(pers.local_sha)})</span>` : ''}
            ${upgVer ? ` → GitHub 上游：<strong>${esc(upgVer)}</strong>` : ''}
            ${hasCheck && checkData.behind_count > 0 ? `<span class="badge-soft badge-green" style="margin-left:6px;">有 ${checkData.behind_count} 条新提交</span>` : ''}
          </div>
          <button id="checkUpgNowBtn" type="button" class="btn btn-sm btn-primary" onclick="AOC.checkUpstreamNow(true)">🔍 检查 GitHub 最新更新 & 让阿台评估</button>
        </div>
        ${checkData && checkData.fetch_warning ? `<div style="margin-top:8px;font-size:12px;color:#b45309;">⚠️ ${esc(checkData.fetch_warning)}</div>` : ''}
        <details style="margin-top:8px;">
          <summary class="muted" style="cursor:pointer;font-size:11.5px;">🌐 国内网络直连 GitHub 较慢？点此填一下网络代理（选填）</summary>
          <div style="display:flex;gap:8px;margin-top:6px;flex-wrap:wrap;">
            <input id="upgProxyInp" class="inp" style="flex:1;min-width:220px;height:32px;font-size:12px;" placeholder="例如 http://127.0.0.1:7897（留空表示直连）" value="${esc(proxyUrl)}" />
            <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.saveUpgradeProxy()">保存代理</button>
          </div>
        </details>
      </div>

      <!-- 2. 个性化保护清单 -->
      <div style="padding:12px 14px;border-radius:12px;border:1px solid rgba(22,163,74,0.28);background:rgba(22,163,74,0.04);margin-bottom:12px;">
        <div style="font-size:12.5px;font-weight:700;color:#15803d;margin-bottom:6px;">🛡️ 你的个性化资产保护清单（升级全程 100% 原样保留）</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;font-size:12px;">
          <span class="badge-soft badge-green">✓ 工作室「${esc(pers.studio_name || '我的数字工作室')}」</span>
          <span class="badge-soft badge-green">✓ 教过员工的规矩 ${memCnt} 条</span>
          <span class="badge-soft badge-green">✓ 自改工作流 ${customWfs.length} 条</span>
          <span class="badge-soft badge-green">✓ 自招员工 ${customEmps.length} 位</span>
          <span class="badge-soft badge-blue">✓ 自建/分叉模块 ${addonTotal} 个</span>
          <span class="badge-soft ${pers.tracked_clean !== false ? 'badge-green' : 'badge-amber'}">${pers.tracked_clean !== false ? '✓ 内核源码未改动' : `⚠️ 已改动 ${pers.modified_tracked_files.length} 个内置文件`}</span>
        </div>
      </div>

      <!-- 3. 阿台智能评估报告 -->
      ${ev ? `
        <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:var(--card);margin-bottom:12px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
            <strong style="font-size:13.5px;">🛠️ ${esc(ev.advisor_name || '阿台评估结论')}</strong>
            <span class="badge-soft badge-${esc(ev.verdict_tone || 'blue')}">${esc(ev.verdict_label)}</span>
          </div>
          <div style="font-size:12.5px;line-height:1.6;color:var(--text-1);white-space:pre-wrap;">${esc(ev.advisor_summary)}</div>
          ${(ev.conflicts_warnings || []).length ? `
            <div style="margin-top:8px;padding:8px 10px;border-radius:8px;background:rgba(217,119,6,0.08);font-size:12px;color:#b45309;display:flex;flex-direction:column;gap:4px;">
              ${ev.conflicts_warnings.map((w) => `<div>${esc(w)}</div>`).join('')}
            </div>
          ` : ''}
          ${(ev.worth_upgrading || []).length ? `
            <div style="margin-top:8px;font-size:12px;">
              <strong>✨ 值得升级的核心优化：</strong>
              <ul style="margin:4px 0 0;padding-left:18px;line-height:1.55;">
                ${ev.worth_upgrading.map((x) => `<li>${esc(x)}</li>`).join('')}
              </ul>
            </div>
          ` : ''}
          ${(ev.optional_features || []).length ? `
            <div style="margin-top:6px;font-size:12px;">
              <strong>🎁 新增可选功能（默认不强塞进你的左栏，需要再开启）：</strong>
              <ul style="margin:4px 0 0;padding-left:18px;line-height:1.55;">
                ${ev.optional_features.map((x) => `<li>${esc(x)}</li>`).join('')}
              </ul>
            </div>
          ` : ''}
        </div>
      ` : ''}

      <!-- 4. 双路径升级操作 -->
      <div style="padding:12px 14px;border-radius:12px;border:1px solid var(--hairline);background:var(--bg);margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
          <strong style="font-size:13px;">🚀 选择你的升级方式（拒绝盲目覆盖）</strong>
          ${oneClickBtnHtml}
        </div>
        <div id="upgExecStatusBox" class="hidden" style="padding:8px 10px;border-radius:8px;background:var(--card);border:1px solid var(--hairline);font-size:12px;margin-bottom:10px;"></div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;gap:8px;flex-wrap:wrap;">
          <span class="muted" style="font-size:12px;"><strong>🤖 或者交给我的本地 AI 先评估：</strong>带上你的个性化清单与新版差异，让 AI 决定全量升还是只挑有用的合入</span>
          <button type="button" class="btn btn-sm btn-tonal" onclick="AOC.copyDeployPrompt('upgAiPromptBox')">一键复制评估单给 AI</button>
        </div>
        <textarea id="upgAiPromptBox" class="textarea" rows="5" readonly style="font-size:11.5px;line-height:1.5;">${esc(aiPromptText)}</textarea>
      </div>

      <!-- 5. 高级扩展与历史快照 -->
      <details style="padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);">
        <summary class="muted" style="cursor:pointer;font-size:12px;">🧩 内置模块安全分叉 (custom_addons/) & 升级前自动备份记录 (${backups.length} 份)</summary>
        <div style="margin-top:10px;">
          <div style="font-size:12px;font-weight:700;margin-bottom:6px;">想魔改内置插件？先分叉到 <code>custom_addons/</code> 再改（官方更新永不覆盖）：</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px;">
            ${official.map((p) => `<button type="button" class="btn btn-sm btn-tonal" onclick="AOC.forkOfficialPlugin('${esc(p.id)}')">${esc(p.icon)} 分叉 ${esc(p.name)}</button>`).join('')}
          </div>
          ${backups.length ? `
            <div style="font-size:12px;font-weight:700;margin-bottom:4px;">💾 最近升级前自动热备份（位于 data/backups/）：</div>
            <div class="muted" style="font-size:11.5px;display:flex;flex-direction:column;gap:2px;">
              ${backups.slice(0, 5).map((b) => `<div>• <code>${esc(b.filename)}</code> (${b.size_kb} KB · ${esc(b.created_at)})</div>`).join('')}
            </div>
          ` : ''}
        </div>
      </details>
    `;
  }

  async function openUpgradeCenterModal(checkData = null) {
    openModal('<div class="muted" style="padding:20px;text-align:center;">正在扫描代码仓状态、个性化资产与历史备份...</div>');
    const st = await api('/api/upgrade/status');
    if (!st.ok) return toast('读取升级状态失败');
    state._lastUpgradeStatus = st;
    if (checkData) state._lastUpgradeCheck = checkData;
    openModal(_renderUpgradeModalContent(st, state._lastUpgradeCheck || null));
  }

  async function checkUpstreamNow(allowLlm = true) {
    const btn = document.getElementById('checkUpgNowBtn');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ 正在连接 GitHub 并让阿台对照评估...';
    }
    const res = await api('/api/upgrade/check', { method: 'POST', body: { fetch_remote: true, allow_llm: !!allowLlm } });
    if (btn) {
      btn.disabled = false;
      btn.textContent = '🔍 检查 GitHub 最新更新 & 让阿台评估';
    }
    if (!res || !res.ok) return toast((res && res.error) || '检查更新失败');
    state._lastUpgradeCheck = res;
    const upgBadge = document.getElementById('upgAvailBadge');
    if (upgBadge) upgBadge.classList.toggle('hidden', !res.has_update);
    const st = await api('/api/upgrade/status');
    if (st.ok) state._lastUpgradeStatus = st;
    openModal(_renderUpgradeModalContent(state._lastUpgradeStatus || st, res));
  }

  async function saveUpgradeProxy() {
    const val = (document.getElementById('upgProxyInp')?.value || '').trim();
    const res = await api('/api/upgrade/settings', { method: 'POST', body: { upgrade_proxy_url: val } });
    if (res.ok) {
      toast(val ? '已保存更新代理，点击上方按钮重新检测即可' : '已清除代理配置（恢复直连）');
      if (state._lastUpgradeStatus) state._lastUpgradeStatus.upgrade_proxy_url = val;
    } else {
      toast(res.error || '保存失败');
    }
  }

  async function executeOneClickUpgrade() {
    if (!confirm('升级前系统会自动热备份当前数据库与配置文件，不会覆盖你的自定义员工、工作流与 custom_addons/。确定现在安全升级并自动重启吗？')) {
      return;
    }
    const btn = document.getElementById('execOneClickUpgBtn');
    const box = document.getElementById('upgExecStatusBox');
    if (btn) {
      btn.disabled = true;
      btn.textContent = '⏳ 正在备份数据、拉取新版并自检...';
    }
    if (box) {
      box.classList.remove('hidden');
      box.textContent = '步骤 1/3：正在热备份 SQLite 数据库与 JSON 配置快照...';
    }
    const res = await api('/api/upgrade/execute', { method: 'POST', body: { auto_restart: true } });
    if (!res || !res.ok) {
      if (btn) {
        btn.disabled = false;
        btn.textContent = '⚡ 重试安全升级';
      }
      if (box) {
        box.style.color = 'var(--red)';
        box.textContent = `✕ ${(res && res.error) || '升级未执行（本地配置未受影响）'}`;
      }
      return;
    }
    if (res.already_up_to_date) {
      toast(res.message || '当前已是最新版');
      openUpgradeCenterModal(state._lastUpgradeCheck);
      return;
    }
    if (!res.restarting) {
      toast(res.message || '升级成功！');
      await loadAllMeta();
      openUpgradeCenterModal(null);
      return;
    }
    if (box) {
      box.style.color = '#15803d';
      box.textContent = `✓ ${res.message} 正在平滑重启服务，请稍候 3 秒，页面将自动恢复...`;
    }
    let tries = 0;
    const poll = setInterval(async () => {
      tries += 1;
      try {
        const h = await fetch('/api/health', { cache: 'no-store' });
        if (h.ok) {
          const hj = await h.json();
          if (hj && hj.ok) {
            clearInterval(poll);
            toast(`🎉 已重启并切换至 ${hj.version || res.new_version}！`);
            setTimeout(() => window.location.reload(), 400);
          }
        }
      } catch {}
      if (tries >= 25) {
        clearInterval(poll);
        if (box) box.textContent = '升级代码已生效！若服务由守护进程托管，刷新页面即可看到新版本。';
      }
    }, 1000);
  }

  async function forkOfficialPlugin(pid) {
    const res = await api('/api/addons/fork', { method: 'POST', body: { plugin_id: pid } });
    if (res.ok) {
      toast(res.message || `已分叉至 custom_addons/${pid}`);
      await loadAllMeta();
      openUpgradeCenterModal();
    } else {
      toast(res.error || '分叉失败');
    }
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
      const balTxt = (res.balance_preview && res.balance_preview.primary_value)
        ? ` · 余额/状态：${res.balance_preview.primary_value}`
        : '';
      hint.textContent = `✓ 连上了 (${res.latency_ms}ms) · 对话正常${balTxt}`;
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
      toast('AI 密钥已保存，正在查验余额');
      await loadAllMeta();
      loadLlmBalances(true);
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
    setStoreFilter,
    activateDepartment,
    deactivateDepartment,
    toggleOfficeNavGroup,
    openCapabilityFor,
    selectCapEmp,
    toggleCapSkill,
    deleteCapSkill,
    deleteCapMemory,
    decideCapApproval,
    openWorkflowsTab,
    selectWfl,
    selectWflStep,
    closeWflDrawer,
    setWflSubView,
    setWflDir,
    zoomWfl,
    fitWflCanvas,
    toggleWflFullscreen,
    hoverWflEdge,
    toggleWflVersion,
    toggleWflSopEdit,
    saveWflSop,
    openCreateRunModal,
    advanceWflRun,
    fillWfEdit,
    openRunWorkflowModal,
    openWorkflowQuickPicker,
    confirmSuiteRecommend,
    toggleDesktopSidebar,
    closeMobileSidebar,
    toggleMobileSidebar,
    openChangelogModal,
    openWishModal,
    copyWishPrompt,
    markWishDone,
    openCmdPalette,
    closeCmdPalette,
    execCmdResult,
    openNavPrefsModal,
    toggleNavPrefVis,
    applyNavPrefs,
    jumpToAzhaoConsult,
    openCreateSuiteModal,
    submitCreateSuite,
    deleteCustomSuite,
    openCreateModuleModal,
    submitCreateModule,
    deleteCustomModule,
    openDeployCaptainModal,
    copyDeployPrompt,
    rotateMcpToken,
    saveCapabilityHub,
    resetDailyQuota,
    openImportBackupModal,
    submitImportBackup,
    openUpgradeCenterModal,
    checkUpstreamNow,
    saveUpgradeProxy,
    executeOneClickUpgrade,
    forkOfficialPlugin,
    setByoaSub,
    renderByoaHub,
    setWorkforceSub,
    openWorkCenter,
    setWorkFilter,
    actOnWorkItem,
    trackHomeReplyAsWork,
    trackMsgAsWork,
    openWorkflowTemplateModal,
    toggleWorkflowEnabled,
    saveEmpAlias,
    copyByoaAiPrompt,
    openBindByoaModal,
    toggleEnginePicker,
    selectChatEngine,
    saveByoaStrategy,
    decideByoaDispatch,
    deleteByoaDevice,
    revokeMcpKey,
    uploadSharedInboxFile,
    pinInboxItem,
    deleteInboxItem,
    renderReviewsHub,
    toggleAutoReview,
    runAutoReviewNow,
    rollbackReviewItem,
    openMorningBriefingModal,
    speakMorningBriefing,
    toggleCollabActive,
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
    loadLlmBalances,
    clearProviderKey,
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
