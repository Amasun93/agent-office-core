(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.media_planner = {
    async mount(container, ctx) {
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <h2 style="margin:0;font-size:17px;">📣 自媒体选题排期</h2>
          <p class="muted" style="margin:4px 0 12px;font-size:12.5px;">想到什么车改/3D打印/鸿蒙/教学好点子随时扔进来，一点就能叫阿导直接写出脚本。</p>
          <form id="mpForm" style="display:flex;gap:8px;flex-wrap:wrap;">
            <input id="mpInp" class="inp" style="flex:1;min-width:220px;" placeholder="例如：小红书拍一期车载3D打印件耐高温ASA与PLA暴晒对比实测" required />
            <button type="submit" class="btn btn-primary">加入选题库</button>
          </form>
        </div>
        <div id="mpListBox" class="cards-grid-2"><div class="bento-card muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/media_planner/items');
        const el = container.querySelector('#mpListBox');
        const items = (res && res.items) || [];
        const stages = (res && res.stages) || {};
        if (!items.length) {
          el.innerHTML = '<div class="bento-card muted" style="text-align:center;padding:24px;">还没有选题灵感，写一条试试吧。</div>';
          return;
        }
        el.innerHTML = items.map((it) => `
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <span class="badge-soft badge-blue">${ctx.esc(it.platform)}</span>
              <span class="badge-soft">${ctx.esc(stages[it.stage] || it.stage)}</span>
            </div>
            <h3 style="margin:8px 0 10px;font-size:15px;">${ctx.esc(it.title)}</h3>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn btn-sm btn-tonal" data-script="${ctx.esc(it.platform + '：' + it.title)}">🎬 找阿导写脚本</button>
              <button type="button" class="btn btn-sm btn-tonal" data-cover="${ctx.esc(it.title)}">🎨 找阿图定封面</button>
              ${it.stage !== 'published' ? `<button type="button" class="btn btn-sm btn-primary" data-adv="${ctx.esc(it.id)}">推进状态 →</button>` : ''}
            </div>
          </div>
        `).join('');

        el.querySelectorAll('button[data-adv]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            await ctx.api('/api/ext/media_planner/advance', { method: 'POST', body: { id: btn.dataset.adv } });
            reload();
          });
        });
        el.querySelectorAll('button[data-script]').forEach((btn) => {
          btn.addEventListener('click', () => {
            ctx.askAgent('阿导', `帮我针对这个选题写出黄金3秒开场、内容正文与4格实拍镜头清单：${btn.dataset.script}`);
          });
        });
        el.querySelectorAll('button[data-cover]').forEach((btn) => {
          btn.addEventListener('click', () => {
            ctx.askAgent('阿图', `帮我为这个内容设计小红书3:4封面大字标题与实拍构图：${btn.dataset.cover}`);
          });
        });
      }

      container.querySelector('#mpForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#mpInp');
        const text = inp.value.trim();
        if (!text) return;
        const r = await ctx.api('/api/ext/media_planner/quick', { method: 'POST', body: { text } });
        if (r.ok) {
          inp.value = '';
          ctx.toast('已放入选题库');
          reload();
        }
      });

      await reload();
    },
  };
})();
