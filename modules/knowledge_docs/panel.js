(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.knowledge_docs = {
    async mount(container, ctx) {
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <h2 style="margin:0;font-size:17px;">🗂️ 个人常用资料库</h2>
          <p class="muted" style="margin:4px 0 12px;font-size:12.5px;">把你常用的产品参数、国企汇报模板、课程亮点、收发货地址丢在这里，所有数字员工聊天时都会自动翻阅它，绝不瞎编。</p>
          <form id="kdForm" style="display:flex;flex-direction:column;gap:8px;">
            <textarea id="kdInp" class="textarea" rows="3" placeholder="直接粘贴一段常用资料，第一行会自动当成标题..." required></textarea>
            <div style="display:flex;justify-content:flex-end;">
              <button type="submit" class="btn btn-primary">存进资料库</button>
            </div>
          </form>
        </div>
        <div id="kdListBox" style="display:flex;flex-direction:column;gap:10px;"><div class="bento-card muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/knowledge_docs/items');
        const el = container.querySelector('#kdListBox');
        const items = (res && res.items) || [];
        if (!items.length) {
          el.innerHTML = '<div class="bento-card muted" style="text-align:center;padding:24px;">资料库还是空的，存几条你常用的背景信息吧。</div>';
          return;
        }
        el.innerHTML = items.map((d) => `
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <strong style="font-size:15px;">📄 ${ctx.esc(d.title)}</strong>
              <button type="button" class="btn btn-sm btn-ghost" style="color:var(--red);" data-del="${ctx.esc(d.id)}">删除</button>
            </div>
            <div style="margin-top:8px;white-space:pre-wrap;font-size:13px;color:var(--text-2);line-height:1.55;">${ctx.esc(d.content)}</div>
          </div>
        `).join('');

        el.querySelectorAll('button[data-del]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/knowledge_docs/delete', { method: 'POST', body: { id: btn.dataset.del } });
            reload();
          });
        });
      }

      container.querySelector('#kdForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#kdInp');
        const text = inp.value.trim();
        if (!text) return;
        const r = await ctx.api('/api/ext/knowledge_docs/quick', { method: 'POST', body: { text } });
        if (r.ok) {
          inp.value = '';
          ctx.toast('已存进常用资料库');
          reload();
        }
      });

      await reload();
    },
  };
})();
