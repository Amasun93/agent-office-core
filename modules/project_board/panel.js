(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.project_board = {
    async mount(container, ctx) {
      const cols = [
        { key: 'idea', label: '💡 想法' },
        { key: 'doing', label: '🔨 进行中' },
        { key: 'waiting', label: '⏳ 等反馈' },
        { key: 'done', label: '✅ 已搞定' },
      ];
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <h2 style="margin:0;font-size:17px;">📊 轻量推进看板</h2>
          <p class="muted" style="margin:4px 0 12px;font-size:12.5px;">一句话记下要做的事，点一下按钮就能往下一阶段推进。</p>
          <form id="pbForm" style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="pbInp" class="inp" style="flex:1;min-width:220px;" placeholder="例如：新开个项目：用阿鸿和阿模联动做车机蓝牙控灯套件" required />
            <button type="submit" class="btn btn-primary">放进看板</button>
          </form>
        </div>
        <div id="pbGrid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;"></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/project_board/items');
        const items = (res && res.items) || [];
        const grid = container.querySelector('#pbGrid');
        grid.innerHTML = cols.map((col, ci) => {
          const list = items.filter((it) => it.stage === col.key);
          return `
            <div class="bento-card" style="background:var(--bg);">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
                <strong style="font-size:14px;">${col.label}</strong>
                <span class="badge-soft num">${list.length}</span>
              </div>
              <div style="display:flex;flex-direction:column;gap:8px;">
                ${list.length ? list.map((it) => {
                  const nextCol = cols[ci + 1];
                  return `
                    <div style="padding:10px 12px;border-radius:10px;background:#fff;border:1px solid var(--hairline);">
                      <div style="font-weight:600;font-size:13.5px;">${ctx.esc(it.title)}</div>
                      <div class="muted" style="font-size:11.5px;margin-top:4px;">负责参考：${ctx.esc(it.owner_alias)} · ${ctx.esc(it.updated_at.slice(0,10))}</div>
                      <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap;">
                        ${nextCol ? `<button type="button" class="btn btn-sm btn-tonal" data-move="${ctx.esc(it.id)}" data-stage="${nextCol.key}">推进到 ${nextCol.label.split(' ')[1]} →</button>` : ''}
                        <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" data-del="${ctx.esc(it.id)}">删</button>
                      </div>
                    </div>
                  `;
                }).join('') : '<div class="muted" style="font-size:12px;padding:12px 0;">空</div>'}
              </div>
            </div>
          `;
        }).join('');

        grid.querySelectorAll('button[data-move]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/project_board/move', { method: 'POST', body: { id: btn.dataset.move, stage: btn.dataset.stage } });
            reload();
          });
        });
        grid.querySelectorAll('button[data-del]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/project_board/delete', { method: 'POST', body: { id: btn.dataset.del } });
            reload();
          });
        });
      }

      container.querySelector('#pbForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#pbInp');
        const text = inp.value.trim();
        if (!text) return;
        const r = await ctx.api('/api/ext/project_board/quick', { method: 'POST', body: { text } });
        if (r.ok) {
          inp.value = '';
          ctx.toast('已放入推进看板');
          reload();
        }
      });

      await reload();
    },
  };
})();
