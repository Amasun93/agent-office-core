(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.schedule_todos = {
    async mount(container, ctx) {
      let curFilter = 'all';
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
            <div>
              <h2 style="margin:0;font-size:17px;">📅 日程与待办</h2>
              <p class="muted" style="margin:4px 0 0;font-size:12.5px;">直接说一句话，带日期时间的自动排进日程，没写时间的自动进待办。</p>
            </div>
            <div class="seg-group" id="stFilterSeg">
              <button type="button" class="seg-btn active" data-k="all">全部</button>
              <button type="button" class="seg-btn" data-k="schedule">📅 日程安排</button>
              <button type="button" class="seg-btn" data-k="todo">✅ 待办清单</button>
            </div>
          </div>
          <form id="stQuickForm" style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap;">
            <input id="stQuickInp" class="inp" style="flex:1;min-width:220px;" placeholder="例如：明天下午3点跟客户对方案 / 待办：买M3热熔螺母" required />
            <button type="submit" class="btn btn-primary">记下来</button>
          </form>
        </div>
        <div id="stListBox" class="bento-card"><div class="muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api(`/api/ext/schedule_todos/items?kind=${encodeURIComponent(curFilter)}`);
        const el = container.querySelector('#stListBox');
        if (!res.ok) {
          el.innerHTML = `<div class="muted">${ctx.esc(res.error || '读取失败')}</div>`;
          return;
        }
        const items = res.items || [];
        if (!items.length) {
          el.innerHTML = '<div class="muted" style="text-align:center;padding:24px 0;">暂时没有记录，在上面输入框说一句试试看吧。</div>';
          return;
        }
        el.innerHTML = items.map((it) => {
          const isSched = it.kind === 'schedule';
          const whenStr = it.due_date ? `${it.due_date}${it.due_time ? ' ' + it.due_time : ''}` : '随手待办';
          return `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid var(--hairline);">
              <label style="display:flex;align-items:center;gap:10px;cursor:pointer;flex:1;min-width:0;">
                <input type="checkbox" ${it.done ? 'checked' : ''} data-toggle="${ctx.esc(it.id)}" style="width:17px;height:17px;flex-shrink:0;" />
                <div style="min-width:0;">
                  <div style="font-weight:600;${it.done ? 'text-decoration:line-through;color:var(--text-3);' : ''}">
                    ${it.priority === 'high' ? '<span style="color:#d93025;">● </span>' : ''}${ctx.esc(it.title)}
                  </div>
                  <div class="muted" style="font-size:12px;margin-top:2px;">
                    <span class="badge-soft ${isSched ? 'badge-blue' : ''}">${isSched ? '📅 日程' : '✅ 待办'}</span>
                    <span style="margin-left:6px;">${ctx.esc(whenStr)}</span>
                  </div>
                </div>
              </label>
              <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" data-del="${ctx.esc(it.id)}">删除</button>
            </div>
          `;
        }).join('');

        el.querySelectorAll('input[data-toggle]').forEach((cb) => {
          cb.addEventListener('change', async () => {
            await ctx.api('/api/ext/schedule_todos/toggle', { method: 'POST', body: { id: cb.dataset.toggle } });
            reload();
          });
        });
        el.querySelectorAll('button[data-del]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/schedule_todos/delete', { method: 'POST', body: { id: btn.dataset.del } });
            reload();
          });
        });
      }

      container.querySelectorAll('#stFilterSeg .seg-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          container.querySelectorAll('#stFilterSeg .seg-btn').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          curFilter = btn.dataset.k;
          reload();
        });
      });

      container.querySelector('#stQuickForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#stQuickInp');
        const text = inp.value.trim();
        if (!text) return;
        const res = await ctx.api('/api/ext/schedule_todos/quick', { method: 'POST', body: { text } });
        if (res.ok) {
          inp.value = '';
          ctx.toast('已记下来');
          reload();
        }
      });

      await reload();
    },
  };
})();
