(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.easy_ledger = {
    async mount(container, ctx) {
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
            <div>
              <h2 style="margin:0;font-size:17px;">💰 随手记账本</h2>
              <p class="muted" style="margin:4px 0 0;font-size:12.5px;">直接说“收了多少钱”或“花了多少钱”，自动算清本月净赚多少。</p>
            </div>
            <button type="button" class="btn btn-sm btn-tonal" id="elAskAzhangBtn">🧾 让阿账帮我算利润</button>
          </div>
          <form id="elForm" style="display:flex;gap:8px;margin-top:14px;flex-wrap:wrap;">
            <input id="elInp" class="inp" style="flex:1;min-width:220px;" placeholder="例如：闲鱼卖出支架收了168元 / 买ASA耗材花95块" required />
            <button type="submit" class="btn btn-primary">记一笔</button>
          </form>
        </div>

        <div class="cards-grid-3" style="margin-bottom:14px;">
          <div class="bento-card"><div class="muted" style="font-size:12px;">本月总收入</div><div class="kpi-val num" style="color:var(--green);" id="elInc">¥0</div></div>
          <div class="bento-card"><div class="muted" style="font-size:12px;">本月总支出</div><div class="kpi-val num" style="color:var(--red);" id="elExp">¥0</div></div>
          <div class="bento-card"><div class="muted" style="font-size:12px;">本月净赚</div><div class="kpi-val num" id="elNet">¥0</div></div>
        </div>

        <div id="elListBox" class="bento-card"><div class="muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/easy_ledger/items');
        if (!res.ok) return;
        const st = res.stats || {};
        container.querySelector('#elInc').textContent = `¥${st.income_month || 0}`;
        container.querySelector('#elExp').textContent = `¥${st.expense_month || 0}`;
        container.querySelector('#elNet').textContent = `¥${st.net_month || 0}`;
        const listEl = container.querySelector('#elListBox');
        const items = res.items || [];
        if (!items.length) {
          listEl.innerHTML = '<div class="muted" style="text-align:center;padding:20px;">还没有流水，在上面输入框直接说一句试试。</div>';
          return;
        }
        listEl.innerHTML = items.map((it) => {
          const isInc = it.kind === 'income';
          return `
            <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--hairline);">
              <div>
                <div style="font-weight:600;">${ctx.esc(it.note)}</div>
                <div class="muted" style="font-size:12px;margin-top:2px;">
                  <span class="badge-soft">${ctx.esc(it.category)}</span>
                  <span style="margin-left:6px;">${ctx.esc(it.happened_date)}</span>
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:10px;">
                <strong class="num" style="font-size:15px;color:${isInc ? 'var(--green)' : 'var(--red)'};">${isInc ? '+' : '-'}¥${it.amount}</strong>
                <button type="button" class="btn btn-sm btn-ghost" data-del="${ctx.esc(it.id)}">删</button>
              </div>
            </div>
          `;
        }).join('');

        listEl.querySelectorAll('button[data-del]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/easy_ledger/delete', { method: 'POST', body: { id: btn.dataset.del } });
            reload();
          });
        });
      }

      container.querySelector('#elForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#elInp');
        const text = inp.value.trim();
        if (!text) return;
        const r = await ctx.api('/api/ext/easy_ledger/quick', { method: 'POST', body: { text } });
        if (r.ok) {
          inp.value = '';
          ctx.toast('已入账');
          reload();
        } else {
          ctx.toast(r.error || '没识别到金额');
        }
      });

      container.querySelector('#elAskAzhangBtn').addEventListener('click', () => {
        ctx.askAgent('阿账', '帮我结合随手记账本看看本月收支情况和改进建议');
      });

      await reload();
    },
  };
})();
