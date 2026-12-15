(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.client_leads = {
    async mount(container, ctx) {
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <h2 style="margin:0;font-size:17px;">🎯 客户与询单本</h2>
          <p class="muted" style="margin:4px 0 12px;font-size:12.5px;">一句话记下买家/家长/合作方需求，需要回访直接让阿闲帮你拟话术。</p>
          <form id="clForm" style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="clInp" class="inp" style="flex:1;min-width:220px;" placeholder="例如：李哥，闲鱼来的，问界M7杯架报价168，周五提醒我回访" required />
            <button type="submit" class="btn btn-primary">记下客户</button>
          </form>
        </div>
        <div id="clListBox" class="cards-grid-2"><div class="bento-card muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/client_leads/items');
        const el = container.querySelector('#clListBox');
        const items = (res && res.items) || [];
        const lbls = (res && res.status_labels) || {};
        if (!items.length) {
          el.innerHTML = '<div class="bento-card muted" style="text-align:center;padding:24px;">暂无客户记录，在上面说一句即可添加。</div>';
          return;
        }
        el.innerHTML = items.map((l) => `
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <strong style="font-size:15px;">🎯 ${ctx.esc(l.name)} <span class="badge-soft">${ctx.esc(l.channel)}</span></strong>
              <span class="badge-soft ${l.status === 'won' ? 'badge-green' : 'badge-amber'}">${ctx.esc(lbls[l.status] || l.status)}</span>
            </div>
            <p style="margin:8px 0;font-size:13px;color:var(--text-2);">${ctx.esc(l.need_summary)}</p>
            ${l.next_followup ? `<div class="muted" style="font-size:12px;margin-bottom:8px;">⏰ 回访日期：${ctx.esc(l.next_followup)}</div>` : ''}
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn btn-sm btn-tonal" data-ask="${ctx.esc(l.name + '：' + l.need_summary)}">🏷️ 让阿闲拟跟进话术</button>
              ${l.status !== 'won' ? `<button type="button" class="btn btn-sm btn-primary" data-won="${ctx.esc(l.id)}">✓ 标记成交</button>` : ''}
            </div>
          </div>
        `).join('');

        el.querySelectorAll('button[data-won]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/client_leads/status', { method: 'POST', body: { id: btn.dataset.won, status: 'won' } });
            reload();
          });
        });
        el.querySelectorAll('button[data-ask]').forEach((btn) => {
          btn.addEventListener('click', () => {
            ctx.askAgent('阿闲', `帮我针对这位客户拟一段高情商跟进回复，注意防到手刀和说清细节：${btn.dataset.ask}`);
          });
        });
      }

      container.querySelector('#clForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#clInp');
        const text = inp.value.trim();
        if (!text) return;
        const r = await ctx.api('/api/ext/client_leads/quick', { method: 'POST', body: { text } });
        if (r.ok) {
          inp.value = '';
          ctx.toast('已记录客户需求');
          reload();
        }
      });

      await reload();
    },
  };
})();
