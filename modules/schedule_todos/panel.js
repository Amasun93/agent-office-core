(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};

  function esc(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  }

  function injectStyles() {
    if (document.getElementById('aocSchedStudioCss')) return;
    const st = document.createElement('style');
    st.id = 'aocSchedStudioCss';
    st.textContent = `
      .sch-wrap{display:grid;grid-template-columns:300px minmax(0,1fr);gap:14px;min-height:600px;}
      .sch-wrap.sec-collapsed{grid-template-columns:minmax(0,1fr);}
      .sch-sec{display:flex;flex-direction:column;background:var(--bg-elevated,#fff);border:1px solid var(--border);border-radius:16px;overflow:hidden;max-height:760px;}
      .sch-sec-hd{padding:12px 14px;border-bottom:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;gap:8px;background:rgba(37,99,235,0.03);}
      .sch-sec-msgs{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px;min-height:240px;}
      .sch-bub{padding:9px 11px;border-radius:12px;font-size:12.8px;line-height:1.55;white-space:pre-wrap;word-break:break-word;}
      .sch-bub.user{align-self:flex-end;background:var(--accent,#2563eb);color:#fff;max-width:88%;}
      .sch-bub.secretary{align-self:flex-start;background:rgba(15,23,42,0.045);border:1px solid var(--border);color:var(--text-primary);max-width:94%;}
      .sch-sec-chips{padding:6px 10px 4px;display:flex;gap:6px;flex-wrap:wrap;border-top:1px solid var(--border);}
      .sch-chip{font-size:11.5px;padding:4px 9px;border-radius:999px;border:1px solid var(--border);background:var(--bg-surface,#f8fafc);cursor:pointer;color:var(--text-secondary);}
      .sch-chip:hover{border-color:var(--accent);color:var(--accent);}
      .sch-sec-form{padding:10px;display:flex;gap:6px;border-top:1px solid var(--border);}
      .sch-main{background:var(--bg-elevated,#fff);border:1px solid var(--border);border-radius:16px;padding:14px;display:flex;flex-direction:column;gap:12px;min-width:0;}
      .sch-toolbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;}
      .sch-seg{display:inline-flex;background:rgba(15,23,42,0.05);padding:3px;border-radius:10px;gap:2px;}
      .sch-seg button{border:none;background:transparent;padding:5px 11px;border-radius:8px;font-size:12.5px;font-weight:600;color:var(--text-secondary);cursor:pointer;}
      .sch-seg button.active{background:#fff;color:var(--text-primary);box-shadow:0 1px 3px rgba(15,23,42,0.08);}
      .sch-cal-head{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px;text-align:center;font-size:11.5px;font-weight:600;color:var(--text-secondary);padding:2px 0;}
      .sch-cal-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:6px;}
      .sch-day{min-height:92px;border:1px solid var(--border);border-radius:10px;padding:6px;background:var(--bg-elevated,#fff);display:flex;flex-direction:column;gap:4px;cursor:pointer;min-width:0;}
      .sch-day:hover{border-color:rgba(37,99,235,0.4);}
      .sch-day.other{opacity:0.46;background:rgba(15,23,42,0.02);}
      .sch-day.today{border-color:var(--accent,#2563eb);background:rgba(37,99,235,0.04);}
      .sch-day-num{font-size:12px;font-weight:700;display:flex;justify-content:space-between;align-items:center;}
      .sch-day.today .sch-day-num span:first-child{background:var(--accent,#2563eb);color:#fff;border-radius:999px;padding:1px 6px;}
      .sch-pill{font-size:11px;padding:2px 5px;border-radius:6px;background:rgba(37,99,235,0.1);color:#1d4ed8;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:pointer;}
      .sch-pill.high{background:rgba(220,38,38,0.11);color:#b91c1c;}
      .sch-pill.done{background:rgba(15,23,42,0.06);color:var(--text-secondary);text-decoration:line-through;}
      .sch-week-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px;}
      .sch-week-col{border:1px solid var(--border);border-radius:12px;padding:10px;min-height:220px;display:flex;flex-direction:column;gap:6px;background:var(--bg-elevated,#fff);}
      .sch-week-col.today{border-color:var(--accent,#2563eb);background:rgba(37,99,235,0.03);}
      .sch-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;border:1px solid var(--border);border-radius:12px;background:var(--bg-elevated,#fff);}
      .sch-row.done{opacity:0.6;}
      .sch-modal-bg{position:fixed;inset:0;background:rgba(15,23,42,0.45);z-index:999;display:flex;align-items:center;justify-content:center;padding:16px;}
      .sch-modal{width:min(620px,100%);max-height:88vh;overflow-y:auto;background:var(--bg-elevated,#fff);border-radius:16px;border:1px solid var(--border);padding:18px;box-shadow:0 24px 60px rgba(15,23,42,0.2);}
      @media(max-width:860px){
        .sch-wrap{grid-template-columns:minmax(0,1fr);}
        .sch-sec{max-height:360px;}
        .sch-day{min-height:64px;padding:4px;}
      }
      @media(max-width:640px){
        .sch-main{padding:10px;}
        .sch-cal-head,.sch-cal-grid{gap:3px;}
        .sch-day{min-height:52px;padding:3px;}
        .sch-row{flex-wrap:wrap;}
      }
    `;
    document.head.appendChild(st);
  }

  window.AOC_PLUGINS.schedule_todos = {
    mount: function (root, ctx) {
      injectStyles();
      const today = new Date();
      const state = {
        view: 'month',
        filterStatus: 'all',
        anchorYear: today.getFullYear(),
        anchorMonth: today.getMonth(),
        anchorDate: new Date(today.getFullYear(), today.getMonth(), today.getDate()),
        items: [],
        stats: { pending: 0, done: 0, today: 0, week: 0 },
        messages: [],
        secCollapsed: window.innerWidth < 860,
        busyChat: false,
      };

      async function api(path, opt) {
        const res = await fetch('/api/ext/schedule_todos' + path, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opt || {}));
        const d = await res.json();
        if (!res.ok || !d.ok) throw new Error(d.error || '请求失败');
        return d;
      }

      async function refreshAll() {
        const [itRes, hisRes] = await Promise.all([
          api('/items'),
          api('/secretary-history').catch(() => ({ messages: [] })),
        ]);
        state.items = itRes.items || [];
        state.stats = itRes.stats || { pending: 0, done: 0, today: 0, week: 0 };
        state.messages = hisRes.messages || [];
        render();
      }

      function filteredItems() {
        if (state.filterStatus === 'todo') return state.items.filter((x) => x.status !== 'done');
        if (state.filterStatus === 'done') return state.items.filter((x) => x.status === 'done');
        return state.items;
      }

      function renderSecretaryHtml() {
        const welcome = state.messages.length
          ? ''
          : `<div class="sch-bub secretary">[📋 阿秘（秦秘）日程秘书]\n直接把日程一句话丢给我就行，比如：\n• “明天下午3点客户看样”\n• “把看样改到周五上午10点”\n• “今天有什么安排？”</div>`;
        const msgHtml = state.messages
          .map((m) => `<div class="sch-bub ${esc(m.role)}">${esc(m.content)}</div>`)
          .join('');
        return `
          <aside class="sch-sec">
            <div class="sch-sec-hd">
              <div style="font-weight:700;font-size:13.5px;">📋 阿秘 · 日程秘书</div>
              <button class="btn sm ghost" id="schToggleSecBtn" type="button" style="padding:3px 8px;">收起</button>
            </div>
            <div class="sch-sec-msgs" id="schSecMsgs">${welcome}${msgHtml}</div>
            <div class="sch-sec-chips">
              <button type="button" class="sch-chip" data-chip="今天有什么安排？">今日简报</button>
              <button type="button" class="sch-chip" data-chip="本周有哪些待办？">本周安排</button>
              <button type="button" class="sch-chip" data-chip="明天上午10点给客户寄样品">加测试日程</button>
            </div>
            <form class="sch-sec-form" id="schSecForm">
              <input class="inp" id="schSecInp" placeholder="跟阿秘说一句话，直接排期或改期..." style="flex:1;min-width:0;" />
              <button class="btn primary sm" type="submit" ${state.busyChat ? 'disabled' : ''}>${state.busyChat ? '…' : '安排'}</button>
            </form>
          </aside>
        `;
      }

      function renderMonthGrid() {
        const y = state.anchorYear;
        const m = state.anchorMonth;
        const first = new Date(y, m, 1);
        const startOffset = (first.getDay() + 6) % 7; // Monday first
        const gridStart = new Date(y, m, 1 - startOffset);
        const todayStr = fmtDate(new Date());
        const byDate = {};
        filteredItems().forEach((it) => {
          const d = it.due_date || '';
          if (!d) return;
          if (!byDate[d]) byDate[d] = [];
          byDate[d].push(it);
        });

        let cells = '';
        for (let i = 0; i < 42; i++) {
          const cur = new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + i);
          const dStr = fmtDate(cur);
          const isOther = cur.getMonth() !== m;
          const isToday = dStr === todayStr;
          const dayItems = byDate[dStr] || [];
          const pills = dayItems.slice(0, 3).map((it) => {
            const cls = it.status === 'done' ? 'done' : it.priority === 'high' ? 'high' : '';
            const tm = it.due_time ? `${it.due_time} ` : '';
            return `<div class="sch-pill ${cls}" data-edit-id="${esc(it.id)}" title="${esc(it.title)}">${esc(tm + it.title)}</div>`;
          }).join('');
          const more = dayItems.length > 3 ? `<div style="font-size:10.5px;color:var(--text-secondary);">+${dayItems.length - 3} 项</div>` : '';
          cells += `
            <div class="sch-day ${isOther ? 'other' : ''} ${isToday ? 'today' : ''}" data-day="${dStr}">
              <div class="sch-day-num">
                <span>${cur.getDate()}</span>
                ${dayItems.length ? `<span style="font-size:10.5px;color:var(--text-secondary);">${dayItems.length}</span>` : ''}
              </div>
              ${pills}${more}
            </div>
          `;
        }
        return `
          <div class="sch-cal-head"><div>周一</div><div>周二</div><div>周三</div><div>周四</div><div>周五</div><div>周六</div><div>周日</div></div>
          <div class="sch-cal-grid">${cells}</div>
        `;
      }

      function renderWeekGrid() {
        const d = state.anchorDate;
        const offset = (d.getDay() + 6) % 7;
        const mon = new Date(d.getFullYear(), d.getMonth(), d.getDate() - offset);
        const todayStr = fmtDate(new Date());
        const weekNames = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];
        const byDate = {};
        filteredItems().forEach((it) => {
          if (it.due_date) (byDate[it.due_date] = byDate[it.due_date] || []).push(it);
        });
        let cols = '';
        for (let i = 0; i < 7; i++) {
          const cur = new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + i);
          const dStr = fmtDate(cur);
          const list = byDate[dStr] || [];
          cols += `
            <div class="sch-week-col ${dStr === todayStr ? 'today' : ''}" data-day="${dStr}">
              <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--border);padding-bottom:6px;">
                <strong style="font-size:12.5px;">${weekNames[i]} ${cur.getMonth() + 1}/${cur.getDate()}</strong>
                <button type="button" class="btn sm ghost" data-add-day="${dStr}" style="padding:1px 6px;font-size:12px;">+</button>
              </div>
              ${list.length ? list.map((it) => `
                <div class="sch-pill ${it.status === 'done' ? 'done' : it.priority === 'high' ? 'high' : ''}" style="white-space:normal;padding:6px 7px;" data-edit-id="${esc(it.id)}">
                  <div style="font-weight:600;">${esc((it.due_time ? it.due_time + ' ' : '') + it.title)}</div>
                  <div style="font-size:10.5px;opacity:0.8;">${esc(it.category || '日常')} · ${esc(it.owner_alias || '阿秘')}</div>
                </div>
              `).join('') : '<div class="muted" style="font-size:11.5px;margin-top:8px;">暂无安排</div>'}
            </div>
          `;
        }
        return `<div class="sch-week-grid">${cols}</div>`;
      }

      function renderListView() {
        const list = filteredItems();
        if (!list.length) {
          return `<div class="empty" style="padding:36px 16px;">当前筛选下暂无日程，点「+ 新建日程」或在左侧跟阿秘说一句即可。</div>`;
        }
        return `<div style="display:flex;flex-direction:column;gap:8px;">${list.map((it) => `
          <div class="sch-row ${it.status === 'done' ? 'done' : ''}">
            <div style="display:flex;align-items:flex-start;gap:10px;min-width:0;flex:1;">
              <input type="checkbox" ${it.status === 'done' ? 'checked' : ''} data-toggle-id="${esc(it.id)}" style="width:17px;height:17px;margin-top:3px;cursor:pointer;" />
              <div style="min-width:0;flex:1;cursor:pointer;" data-edit-id="${esc(it.id)}">
                <div style="font-weight:600;font-size:13.8px;${it.status === 'done' ? 'text-decoration:line-through;' : ''}">
                  ${it.priority === 'high' ? '<span style="color:#dc2626;margin-right:4px;">[重要]</span>' : ''}${esc(it.title)}
                </div>
                <div class="muted" style="font-size:12px;margin-top:3px;">
                  📅 ${esc((it.due_date || it.due_label || '待定') + (it.due_time ? ' ' + it.due_time : ''))}
                  · 🏷️ ${esc(it.category || '日常')}
                  · 负责人 ${esc(it.owner_alias || '阿秘')}
                  ${it.dida_task_id ? ' · ☁️ 滴答已连' : ''}
                </div>
              </div>
            </div>
            <div style="display:flex;gap:6px;flex-shrink:0;">
              <button class="btn sm ghost" data-edit-id="${esc(it.id)}" type="button">编辑</button>
              <button class="btn sm ghost" data-del-id="${esc(it.id)}" type="button" style="color:var(--red);">删除</button>
            </div>
          </div>
        `).join('')}</div>`;
      }

      function openEditModal(itemOrDate) {
        const isObj = itemOrDate && typeof itemOrDate === 'object';
        const it = isObj ? itemOrDate : { due_date: itemOrDate || fmtDate(new Date()), priority: 'normal', category: '日常', owner_alias: '阿秘', status: 'todo' };
        const bg = document.createElement('div');
        bg.className = 'sch-modal-bg';
        bg.innerHTML = `
          <div class="sch-modal">
            <h3 style="margin:0 0 12px;">${it.id ? '✏️ 编辑日程' : '📅 新建日程 / 待办'}</h3>
            <div style="display:flex;flex-direction:column;gap:10px;">
              <div><label style="font-size:12px;font-weight:600;">事项标题</label><input class="inp" id="schEdTitle" value="${esc(it.title || '')}" placeholder="例如：给客户寄3D打印测试样品" /></div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                <div><label style="font-size:12px;font-weight:600;">日期</label><input class="inp" id="schEdDate" type="date" value="${esc(it.due_date || fmtDate(new Date()))}" /></div>
                <div><label style="font-size:12px;font-weight:600;">时间（选填）</label><input class="inp" id="schEdTime" type="time" value="${esc(it.due_time || '')}" /></div>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
                <div>
                  <label style="font-size:12px;font-weight:600;">分类</label>
                  <select class="inp" id="schEdCat">
                    ${['日常', '会议', '造物', '交付', '内容', '财务'].map((c) => `<option value="${c}" ${it.category === c ? 'selected' : ''}>${c}</option>`).join('')}
                  </select>
                </div>
                <div>
                  <label style="font-size:12px;font-weight:600;">优先级</label>
                  <select class="inp" id="schEdPrio">
                    <option value="normal" ${it.priority !== 'high' ? 'selected' : ''}>常规</option>
                    <option value="high" ${it.priority === 'high' ? 'selected' : ''}>重要/紧急</option>
                  </select>
                </div>
                <div>
                  <label style="font-size:12px;font-weight:600;">跟进同事</label>
                  <input class="inp" id="schEdOwner" value="${esc(it.owner_alias || '阿秘')}" />
                </div>
              </div>
              <div><label style="font-size:12px;font-weight:600;">备注</label><textarea class="inp" id="schEdNote" rows="2" placeholder="地点、客户联系方式或注意事项...">${esc(it.note || '')}</textarea></div>
              <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
                <div>${it.id ? `<button type="button" class="btn sm ghost" id="schEdDelBtn" style="color:var(--red);">删除这条</button>` : ''}</div>
                <div style="display:flex;gap:8px;">
                  <button type="button" class="btn ghost" id="schEdCancelBtn">取消</button>
                  <button type="button" class="btn primary" id="schEdSaveBtn">保存</button>
                </div>
              </div>
            </div>
          </div>
        `;
        document.body.appendChild(bg);
        bg.querySelector('#schEdCancelBtn').onclick = () => bg.remove();
        bg.onclick = (e) => { if (e.target === bg) bg.remove(); };
        if (it.id) {
          bg.querySelector('#schEdDelBtn').onclick = async () => {
            await api('/delete', { method: 'POST', body: JSON.stringify({ id: it.id }) });
            bg.remove();
            refreshAll();
          };
        }
        bg.querySelector('#schEdSaveBtn').onclick = async () => {
          const title = bg.querySelector('#schEdTitle').value.trim();
          if (!title) return alert('请先填写标题');
          await api('/save', {
            method: 'POST',
            body: JSON.stringify({
              id: it.id || '',
              title,
              due_date: bg.querySelector('#schEdDate').value,
              due_time: bg.querySelector('#schEdTime').value,
              category: bg.querySelector('#schEdCat').value,
              priority: bg.querySelector('#schEdPrio').value,
              owner_alias: bg.querySelector('#schEdOwner').value,
              note: bg.querySelector('#schEdNote').value,
              status: it.status || 'todo',
            }),
          });
          bg.remove();
          refreshAll();
        };
      }

      async function openSyncModal() {
        const info = await api('/integrations');
        const bg = document.createElement('div');
        bg.className = 'sch-modal-bg';
        bg.innerHTML = `
          <div class="sch-modal">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
              <h3 style="margin:0;">🔗 滴答清单与多端 IM / 日历联动</h3>
              <button type="button" class="btn sm ghost" id="schSyncClose">关闭</button>
            </div>
            <p class="muted" style="font-size:12.5px;margin:0 0 14px;">单人用可以直接从手机日历订阅，或配置滴答清单与飞书/钉钉/企业微信机器人双向打通。</p>

            <div style="border:1px solid var(--border);border-radius:12px;padding:12px;margin-bottom:12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                <strong>✅ 滴答清单（Dida365）双向同步</strong>
                <span class="pill" style="background:${info.dida_connected ? 'rgba(22,163,74,0.12);color:#15803d;' : 'rgba(15,23,42,0.06);'}">${info.dida_connected ? '已连接' : '未连接'}</span>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
                <div><label style="font-size:11.5px;">Client ID（开放平台应用）</label><input class="inp" id="didaCid" value="${esc(info.dida_client_id || '')}" placeholder="在 developer.dida365.com 申请" /></div>
                <div><label style="font-size:11.5px;">Client Secret</label><input class="inp" id="didaCsec" type="password" placeholder="${info.dida_has_secret ? '已保存（留空保持不变）' : '粘贴 Client Secret'}" /></div>
              </div>
              <div style="margin-bottom:8px;">
                <label style="font-size:11.5px;">回调地址（填进滴答开放平台 Redirect URI）</label>
                <div style="display:flex;gap:6px;"><input class="inp" readonly value="${esc(info.dida_redirect_uri)}" id="didaRedirInp" /><button class="btn sm ghost" type="button" data-copy-inp="didaRedirInp">复制</button></div>
              </div>
              <div style="margin-bottom:8px;">
                <label style="font-size:11.5px;">或直接粘贴 Access Token（快速调试免走 OAuth）</label>
                <input class="inp" id="didaTokInp" type="password" placeholder="${info.dida_has_token ? '已保存（留空保持不变）' : '已有 Token 可直接粘贴保存'}" />
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                <button class="btn sm" type="button" id="didaSaveBtn">保存凭证</button>
                <button class="btn sm ghost" type="button" id="didaOAuthBtn">跳转滴答授权</button>
                <button class="btn sm primary" type="button" id="didaSyncBtn">🔄 立即双向同步</button>
                <span class="muted" id="didaSyncTip" style="font-size:11.5px;">${esc(info.dida_last_sync_summary || '')}</span>
              </div>
            </div>

            <div style="border:1px solid var(--border);border-radius:12px;padding:12px;margin-bottom:12px;">
              <strong>📲 多端日历订阅 & IM 一句话写入入口</strong>
              <div style="margin-top:8px;">
                <label style="font-size:11.5px;">iPhone / Mac / 飞书 / Outlook 日历订阅链接（只读 .ics）</label>
                <div style="display:flex;gap:6px;"><input class="inp" readonly id="icsFeedInp" value="${esc(info.ics_subscribe_url)}" /><button class="btn sm ghost" type="button" data-copy-inp="icsFeedInp">复制</button></div>
              </div>
              <div style="margin-top:8px;">
                <label style="font-size:11.5px;">外部 IM / 苹果快捷指令写入 Webhook（POST JSON: {"text":"明天下午2点开会"}）</label>
                <div style="display:flex;gap:6px;"><input class="inp" readonly id="hookUrlInp" value="${esc(info.hook_url)}" /><button class="btn sm ghost" type="button" data-copy-inp="hookUrlInp">复制</button></div>
              </div>
              <div style="margin-top:8px;">
                <label style="font-size:11.5px;">外部日历拉取链接（选填，例如飞书日历导出 .ics 地址）</label>
                <div style="display:flex;gap:6px;"><input class="inp" id="extIcsInp" value="${esc(info.external_ics_url || '')}" placeholder="https://.../calendar.ics" /><button class="btn sm ghost" type="button" id="icsPullBtn">拉取导入</button></div>
              </div>
              <div style="margin-top:8px;">
                <label style="font-size:11.5px;">飞书 / 钉钉 / 企业微信群机器人 Webhook（选填，用于推今日简报）</label>
                <div style="display:flex;gap:6px;"><input class="inp" id="imHookOutInp" value="${esc(info.im_webhook_url || '')}" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..." /><button class="btn sm ghost" type="button" id="imPushBtn">推今日简报</button></div>
              </div>
              <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center;">
                <button class="btn sm ghost" type="button" id="rotateTokBtn">轮换私密订阅 Token</button>
                <button class="btn sm primary" type="button" id="saveImExtBtn">保存以上订阅与机器人地址</button>
              </div>
            </div>
          </div>
        `;
        document.body.appendChild(bg);
        bg.querySelector('#schSyncClose').onclick = () => bg.remove();
        bg.onclick = (e) => { if (e.target === bg) bg.remove(); };
        bg.querySelectorAll('[data-copy-inp]').forEach((b) => {
          b.onclick = () => {
            const inp = bg.querySelector('#' + b.dataset.copyInp);
            navigator.clipboard?.writeText(inp.value);
            ctx.toast('已复制到剪贴板');
          };
        });
        bg.querySelector('#didaSaveBtn').onclick = async () => {
          await api('/integrations', {
            method: 'POST',
            body: JSON.stringify({
              dida_client_id: bg.querySelector('#didaCid').value.trim(),
              dida_client_secret: bg.querySelector('#didaCsec').value.trim(),
              dida_access_token: bg.querySelector('#didaTokInp').value.trim(),
            }),
          });
          ctx.toast('已保存滴答清单配置');
          bg.remove();
          openSyncModal();
        };
        bg.querySelector('#didaOAuthBtn').onclick = async () => {
          try {
            await api('/integrations', { method: 'POST', body: JSON.stringify({ dida_client_id: bg.querySelector('#didaCid').value.trim(), dida_client_secret: bg.querySelector('#didaCsec').value.trim() }) });
            const r = await api('/dida/auth-url');
            window.open(r.auth_url, '_blank', 'noopener');
          } catch (err) {
            ctx.toast(err.message);
          }
        };
        bg.querySelector('#didaSyncBtn').onclick = async () => {
          const tip = bg.querySelector('#didaSyncTip');
          tip.textContent = '正在同步…';
          try {
            const r = await api('/dida/sync', { method: 'POST', body: '{}' });
            tip.textContent = r.summary;
            ctx.toast(r.summary);
            refreshAll();
          } catch (err) {
            tip.textContent = err.message;
            ctx.toast(err.message);
          }
        };
        bg.querySelector('#saveImExtBtn').onclick = async () => {
          await api('/integrations', {
            method: 'POST',
            body: JSON.stringify({
              external_ics_url: bg.querySelector('#extIcsInp').value.trim(),
              im_webhook_url: bg.querySelector('#imHookOutInp').value.trim(),
            }),
          });
          ctx.toast('已保存多端联动配置');
        };
        bg.querySelector('#icsPullBtn').onclick = async () => {
          try {
            const r = await api('/ics/pull', { method: 'POST', body: JSON.stringify({ url: bg.querySelector('#extIcsInp').value.trim() }) });
            ctx.toast(`导入 ${r.imported} 条外部日程（共解析 ${r.total_parsed} 条）`);
            refreshAll();
          } catch (err) {
            ctx.toast(err.message);
          }
        };
        bg.querySelector('#imPushBtn').onclick = async () => {
          try {
            const r = await api('/im-push-brief', { method: 'POST', body: JSON.stringify({ webhook_url: bg.querySelector('#imHookOutInp').value.trim() }) });
            ctx.toast(r.message);
          } catch (err) {
            ctx.toast(err.message);
          }
        };
        bg.querySelector('#rotateTokBtn').onclick = async () => {
          await api('/integrations', { method: 'POST', body: JSON.stringify({ rotate_tokens: true }) });
          ctx.toast('已刷新私密订阅 Token，请重新复制链接');
          bg.remove();
          openSyncModal();
        };
      }

      function render() {
        const periodLabel = state.view === 'month'
          ? `${state.anchorYear}年 ${state.anchorMonth + 1}月`
          : state.view === 'week'
            ? `${state.anchorDate.getFullYear()}年 ${state.anchorDate.getMonth() + 1}月 第 ${Math.ceil(state.anchorDate.getDate() / 7)} 周`
            : `待办清单（待办 ${state.stats.pending} · 今日 ${state.stats.today}）`;

        const viewHtml = state.view === 'month' ? renderMonthGrid() : state.view === 'week' ? renderWeekGrid() : renderListView();

        root.innerHTML = `
          <div class="sch-wrap ${state.secCollapsed ? 'sec-collapsed' : ''}">
            ${state.secCollapsed ? '' : renderSecretaryHtml()}
            <section class="sch-main">
              <div class="sch-toolbar">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  ${state.secCollapsed ? `<button class="btn sm ghost" id="schOpenSecBtn" type="button">📋 阿秘日程秘书</button>` : ''}
                  <div class="sch-seg">
                    <button type="button" data-view="month" class="${state.view === 'month' ? 'active' : ''}">📅 月历</button>
                    <button type="button" data-view="week" class="${state.view === 'week' ? 'active' : ''}">📆 周历</button>
                    <button type="button" data-view="list" class="${state.view === 'list' ? 'active' : ''}">📋 清单</button>
                  </div>
                  <div style="display:flex;align-items:center;gap:4px;">
                    <button type="button" class="btn sm ghost" id="schPrevBtn">‹</button>
                    <button type="button" class="btn sm ghost" id="schTodayBtn">今天</button>
                    <button type="button" class="btn sm ghost" id="schNextBtn">›</button>
                    <strong style="font-size:14px;margin-left:4px;">${esc(periodLabel)}</strong>
                  </div>
                </div>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <div class="sch-seg">
                    <button type="button" data-fst="all" class="${state.filterStatus === 'all' ? 'active' : ''}">全部</button>
                    <button type="button" data-fst="todo" class="${state.filterStatus === 'todo' ? 'active' : ''}">未完成</button>
                    <button type="button" data-fst="done" class="${state.filterStatus === 'done' ? 'active' : ''}">已完成</button>
                  </div>
                  <button type="button" class="btn sm ghost" id="schSyncOpenBtn">🔗 滴答与IM同步</button>
                  <button type="button" class="btn sm primary" id="schNewBtn">+ 新建日程</button>
                </div>
              </div>
              <div>${viewHtml}</div>
            </section>
          </div>
        `;

        const msgBox = root.querySelector('#schSecMsgs');
        if (msgBox) msgBox.scrollTop = msgBox.scrollHeight;

        root.querySelector('#schToggleSecBtn')?.addEventListener('click', () => { state.secCollapsed = true; render(); });
        root.querySelector('#schOpenSecBtn')?.addEventListener('click', () => { state.secCollapsed = false; render(); });
        root.querySelector('#schNewBtn')?.addEventListener('click', () => openEditModal(fmtDate(new Date())));
        root.querySelector('#schSyncOpenBtn')?.addEventListener('click', () => openSyncModal());

        root.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => { state.view = b.dataset.view; render(); }));
        root.querySelectorAll('[data-fst]').forEach((b) => b.addEventListener('click', () => { state.filterStatus = b.dataset.fst; render(); }));

        root.querySelector('#schPrevBtn')?.addEventListener('click', () => {
          if (state.view === 'month') {
            const d = new Date(state.anchorYear, state.anchorMonth - 1, 1);
            state.anchorYear = d.getFullYear(); state.anchorMonth = d.getMonth();
          } else {
            state.anchorDate = new Date(state.anchorDate.getFullYear(), state.anchorDate.getMonth(), state.anchorDate.getDate() - 7);
          }
          render();
        });
        root.querySelector('#schNextBtn')?.addEventListener('click', () => {
          if (state.view === 'month') {
            const d = new Date(state.anchorYear, state.anchorMonth + 1, 1);
            state.anchorYear = d.getFullYear(); state.anchorMonth = d.getMonth();
          } else {
            state.anchorDate = new Date(state.anchorDate.getFullYear(), state.anchorDate.getMonth(), state.anchorDate.getDate() + 7);
          }
          render();
        });
        root.querySelector('#schTodayBtn')?.addEventListener('click', () => {
          const n = new Date();
          state.anchorYear = n.getFullYear(); state.anchorMonth = n.getMonth(); state.anchorDate = n;
          render();
        });

        root.querySelectorAll('[data-edit-id]').forEach((el) => {
          el.addEventListener('click', (e) => {
            e.stopPropagation();
            const found = state.items.find((x) => x.id === el.dataset.editId);
            if (found) openEditModal(found);
          });
        });
        root.querySelectorAll('[data-day]').forEach((el) => {
          el.addEventListener('click', () => openEditModal(el.dataset.day));
        });
        root.querySelectorAll('[data-add-day]').forEach((el) => {
          el.addEventListener('click', (e) => { e.stopPropagation(); openEditModal(el.dataset.addDay); });
        });
        root.querySelectorAll('[data-toggle-id]').forEach((el) => {
          el.addEventListener('change', async () => {
            await api('/toggle', { method: 'POST', body: JSON.stringify({ id: el.dataset.toggleId }) });
            refreshAll();
          });
        });
        root.querySelectorAll('[data-del-id]').forEach((el) => {
          el.addEventListener('click', async (e) => {
            e.stopPropagation();
            await api('/delete', { method: 'POST', body: JSON.stringify({ id: el.dataset.delId }) });
            refreshAll();
          });
        });

        async function sendSecretary(txt) {
          if (!txt || state.busyChat) return;
          state.busyChat = true;
          render();
          try {
            const r = await api('/secretary-chat', { method: 'POST', body: JSON.stringify({ text: txt }) });
            state.items = r.items || state.items;
            state.stats = r.stats || state.stats;
            state.messages = r.messages || state.messages;
          } catch (err) {
            ctx.toast(err.message);
          } finally {
            state.busyChat = false;
            render();
          }
        }
        root.querySelectorAll('[data-chip]').forEach((b) => {
          b.addEventListener('click', () => sendSecretary(b.dataset.chip));
        });
        root.querySelector('#schSecForm')?.addEventListener('submit', (e) => {
          e.preventDefault();
          const inp = root.querySelector('#schSecInp');
          const txt = inp ? inp.value.trim() : '';
          if (txt) sendSecretary(txt);
        });
      }

      refreshAll().catch((err) => {
        root.innerHTML = `<div class="empty">日程模块加载失败：${esc(err.message)}</div>`;
      });
    },
  };
})();
