(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.quick_notes = {
    async mount(container, ctx) {
      let currentCat = 'all';
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
            <div>
              <h2 style="margin:0;font-size:17px;">📌 待办与灵感板 <span class="badge-soft">插件示例 modules/quick_notes</span></h2>
              <p class="muted" style="margin:4px 0 0;font-size:12.5px;">演示如何零侵入挂接业务模块：独立数据库表 + 独立路由 + 自动注入阿秘上下文</p>
            </div>
            <div class="seg-group" id="qnCatGroup">
              <button type="button" class="seg-btn active" data-cat="all">全部</button>
              <button type="button" class="seg-btn" data-cat="待办">待办</button>
              <button type="button" class="seg-btn" data-cat="灵感">灵感</button>
              <button type="button" class="seg-btn" data-cat="系统上手">上手</button>
            </div>
          </div>
          <form id="qnAddForm" style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap;">
            <input id="qnTitleInp" class="inp" style="flex:1;min-width:200px;" placeholder="记一条待办或灵感（例如：测试新款ASA卡扣公差 / 周五前交国企周报）" required />
            <select id="qnCatInp" class="inp" style="width:110px;">
              <option value="待办">待办</option>
              <option value="灵感">灵感</option>
              <option value="业务">业务</option>
            </select>
            <select id="qnPrioInp" class="inp" style="width:100px;">
              <option value="normal">普通</option>
              <option value="high">高优</option>
            </select>
            <button type="submit" class="btn btn-primary">+ 添加</button>
          </form>
        </div>
        <div id="qnListWrap" class="bento-card"><div class="muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api(`/api/ext/quick_notes/items?category=${encodeURIComponent(currentCat)}`);
        const listEl = container.querySelector('#qnListWrap');
        if (!res.ok) {
          listEl.innerHTML = `<div class="muted">${ctx.esc(res.error || '加载失败')}</div>`;
          return;
        }
        const items = res.items || [];
        if (!items.length) {
          listEl.innerHTML = '<div class="muted" style="padding:20px 0;text-align:center;">暂无记录，在上方写一条吧</div>';
          return;
        }
        listEl.innerHTML = items.map(it => `
          <div class="qn-row" style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:11px 0;border-bottom:1px solid var(--hairline);">
            <label style="display:flex;align-items:flex-start;gap:10px;cursor:pointer;flex:1;">
              <input type="checkbox" ${it.done ? 'checked' : ''} data-toggle="${ctx.esc(it.id)}" style="margin-top:3px;width:16px;height:16px;" />
              <div>
                <div style="font-weight:600;${it.done ? 'text-decoration:line-through;color:var(--text-3);' : ''}">
                  ${it.priority === 'high' ? '<span style="color:#d93025;margin-right:4px;">●</span>' : ''}${ctx.esc(it.title)}
                </div>
                <div class="muted" style="font-size:12px;margin-top:2px;">
                  <span>${ctx.esc(it.category)}</span> · <span>${ctx.esc(it.created_at)}</span>
                  ${it.note ? ' · ' + ctx.esc(it.note) : ''}
                </div>
              </div>
            </label>
            <button type="button" class="btn btn-sm btn-ghost" data-del="${ctx.esc(it.id)}">删除</button>
          </div>
        `).join('');

        listEl.querySelectorAll('[data-toggle]').forEach(cb => {
          cb.addEventListener('change', async () => {
            await ctx.api('/api/ext/quick_notes/toggle', { method: 'POST', body: { id: cb.dataset.toggle } });
            reload();
          });
        });
        listEl.querySelectorAll('[data-del]').forEach(btn => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/quick_notes/delete', { method: 'POST', body: { id: btn.dataset.del } });
            reload();
          });
        });
      }

      container.querySelectorAll('#qnCatGroup .seg-btn').forEach(b => {
        b.addEventListener('click', () => {
          container.querySelectorAll('#qnCatGroup .seg-btn').forEach(x => x.classList.remove('active'));
          b.classList.add('active');
          currentCat = b.dataset.cat;
          reload();
        });
      });

      container.querySelector('#qnAddForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const title = container.querySelector('#qnTitleInp').value.trim();
        if (!title) return;
        const res = await ctx.api('/api/ext/quick_notes/items', {
          method: 'POST',
          body: {
            title,
            category: container.querySelector('#qnCatInp').value,
            priority: container.querySelector('#qnPrioInp').value,
          },
        });
        if (res.ok) {
          container.querySelector('#qnTitleInp').value = '';
          ctx.toast('已添加到待办与灵感板');
          reload();
        }
      });

      await reload();
    }
  };
})();
