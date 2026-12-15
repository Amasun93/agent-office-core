(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.meeting_notes = {
    async mount(container, ctx) {
      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <h2 style="margin:0;font-size:17px;">🎙️ 会议与语音纪要</h2>
          <p class="muted" style="margin:4px 0 12px;font-size:12.5px;">把手机语音转文字、微信聊完的事或开会流水直接丢进来，阿秘一键提炼结论并拆出待办。</p>
          <form id="mnForm" style="display:flex;flex-direction:column;gap:10px;">
            <textarea id="mnInp" class="textarea" rows="4" placeholder="粘贴或语音输入会议记录、聊天内容...（比如：今天和合作方聊定下周出第一版鸿蒙蓝牙控制Demo，3D打印外壳周五前出样，记得确认耐温材料）" required></textarea>
            <div style="display:flex;justify-content:flex-end;">
              <button id="mnBtn" type="submit" class="btn btn-primary">✨ 一键提炼纪要与待办</button>
            </div>
          </form>
        </div>
        <div id="mnListBox" style="display:flex;flex-direction:column;gap:12px;"><div class="bento-card muted">加载中...</div></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/meeting_notes/items');
        const el = container.querySelector('#mnListBox');
        const items = (res && res.items) || [];
        if (!items.length) {
          el.innerHTML = '<div class="bento-card muted" style="text-align:center;padding:24px;">还没有纪要，贴一段语音转写或文字试一下。</div>';
          return;
        }
        el.innerHTML = items.map((m) => `
          <div class="bento-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:15.5px;">🎙️ ${ctx.esc(m.title)}</strong>
              <span class="muted" style="font-size:12px;">${ctx.esc(m.created_at)}</span>
            </div>
            <p style="margin:8px 0 10px;font-size:13.5px;line-height:1.6;"><strong>核心结论：</strong>${ctx.esc(m.summary)}</p>
            ${(m.decisions || []).length ? `<div style="font-size:12.5px;margin-bottom:8px;"><strong>✅ 确认拍板：</strong>${m.decisions.map(ctx.esc).join('；')}</div>` : ''}
            ${(m.todos || []).length ? `
              <div style="padding:10px 12px;border-radius:10px;background:var(--bg);font-size:12.5px;">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>📌 拆出的待办 (${m.todos.length})</strong>
                  <button type="button" class="btn btn-sm btn-tonal" data-sync="${ctx.esc(m.id)}">同步到日程待办</button>
                </div>
                ${m.todos.map((t) => `<div>• ${ctx.esc(t)}</div>`).join('')}
              </div>
            ` : ''}
          </div>
        `).join('');

        el.querySelectorAll('button[data-sync]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const r = await ctx.api('/api/ext/meeting_notes/sync-todos', { method: 'POST', body: { id: btn.dataset.sync } });
            if (r.ok) ctx.toast(`已同步 ${r.added} 条到「📅 日程与待办」`);
          });
        });
      }

      container.querySelector('#mnForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const inp = container.querySelector('#mnInp');
        const btn = container.querySelector('#mnBtn');
        const text = inp.value.trim();
        if (!text) return;
        btn.disabled = true;
        const r = await ctx.api('/api/ext/meeting_notes/quick', { method: 'POST', body: { text } });
        btn.disabled = false;
        if (r.ok) {
          inp.value = '';
          ctx.toast('已提炼并保存会议纪要');
          reload();
        } else {
          ctx.toast(r.error || '整理失败');
        }
      });

      await reload();
    },
  };
})();
