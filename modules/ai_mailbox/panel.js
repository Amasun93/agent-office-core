(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.ai_mailbox = {
    async mount(container, ctx) {
      let state = { presets: {}, account: {}, messages: [], drafts: [], activeMailId: '' };

      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
            <div>
              <h2 style="margin:0;font-size:17px;">📧 AI 邮箱助手</h2>
              <p class="muted" style="margin:4px 0 0;font-size:12.5px;">自动帮你收邮件、标出账单与重要事项；你要回信只要说一句话，写好草稿等你点头再发出。</p>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;">
              <button type="button" class="btn btn-sm btn-tonal" id="amToggleGuideBtn">🧭 新手3步连邮箱引导</button>
              <button type="button" class="btn btn-sm btn-primary" id="amSyncBtn">🔄 拉取最新邮件</button>
            </div>
          </div>
        </div>

        <!-- 3-Step Beginner Guide -->
        <div id="amGuideBox" class="bento-card" style="margin-bottom:14px;border:1px solid #bfdbfe;background:#f8fbff;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
            <strong style="font-size:15px;">🧭 新手 3 步连上自己的邮箱（不用懂服务器参数）</strong>
            <span id="amConnBadge" class="badge-soft">待配置</span>
          </div>
          <div id="amProvPills" class="quick-pills" style="margin-top:0;margin-bottom:10px;"></div>
          <div id="amProvGuideText" style="padding:10px 12px;border-radius:10px;background:#fff;border:1px solid var(--hairline);font-size:12.5px;line-height:1.55;margin-bottom:12px;"></div>
          <form id="amCfgForm" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;">
            <input id="amEmailInp" class="inp" placeholder="第2步：填你的完整邮箱地址（如 xxx@qq.com）" required />
            <input id="amAuthInp" type="password" class="inp" placeholder="第3步：粘贴 16 位邮箱授权码（非登录密码）" />
            <button type="submit" class="btn btn-primary">💾 保存并测试连邮箱</button>
          </form>
          <details style="margin-top:10px;font-size:12px;">
            <summary class="muted" style="cursor:pointer;">高级服务器端口设置（普通QQ/163邮箱不用点开）</summary>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px;margin-top:8px;">
              <input id="amImapHost" class="inp" placeholder="IMAP 地址" />
              <input id="amImapPort" class="inp" placeholder="IMAP 端口 (993)" />
              <input id="amSmtpHost" class="inp" placeholder="SMTP 地址" />
              <input id="amSmtpPort" class="inp" placeholder="SMTP 端口 (465)" />
            </div>
          </details>
        </div>

        <div class="cards-grid-2">
          <div class="bento-card">
            <strong style="font-size:15px;">📥 最近收件箱</strong>
            <div id="amMsgList" style="margin-top:10px;display:flex;flex-direction:column;gap:8px;"></div>
          </div>
          <div class="bento-card">
            <strong style="font-size:15px;">✍️ 一句话回信 / 待确认草稿</strong>
            <div id="amSelectedBox" style="margin-top:8px;"></div>
            <div id="amDraftsList" style="margin-top:12px;display:flex;flex-direction:column;gap:10px;"></div>
          </div>
        </div>
      `;

      function renderProviderGuide(pid) {
        const p = state.presets[pid] || state.presets.qq || {};
        container.querySelectorAll('#amProvPills .quick-pill').forEach((b) => {
          b.style.borderColor = b.dataset.pid === pid ? 'var(--primary)' : '';
          b.style.background = b.dataset.pid === pid ? 'var(--primary-soft)' : '';
        });
        container.querySelector('#amProvGuideText').textContent = `📌 如何拿到授权码：${p.guide || ''}`;
        if (pid !== 'custom') {
          container.querySelector('#amImapHost').value = p.imap_host || '';
          container.querySelector('#amImapPort').value = p.imap_port || 993;
          container.querySelector('#amSmtpHost').value = p.smtp_host || '';
          container.querySelector('#amSmtpPort').value = p.smtp_port || 465;
        }
      }

      async function reload() {
        const res = await ctx.api('/api/ext/ai_mailbox/overview');
        if (!res.ok) return;
        state.presets = res.presets || {};
        state.account = res.account || {};
        state.messages = res.messages || [];
        state.drafts = res.drafts || [];

        const pillsEl = container.querySelector('#amProvPills');
        pillsEl.innerHTML = Object.entries(state.presets).map(([pid, info]) =>
          `<button type="button" class="quick-pill" data-pid="${ctx.esc(pid)}">1 · ${ctx.esc(info.label)}</button>`
        ).join('');
        pillsEl.querySelectorAll('.quick-pill').forEach((b) => {
          b.addEventListener('click', () => {
            state.account.provider = b.dataset.pid;
            renderProviderGuide(b.dataset.pid);
          });
        });

        container.querySelector('#amEmailInp').value = state.account.email || '';
        container.querySelector('#amAuthInp').placeholder = state.account.has_secret ? '已加密保存授权码（留空不改）' : '第3步：粘贴 16 位邮箱授权码（非登录密码）';
        container.querySelector('#amImapHost').value = state.account.imap_host || '';
        container.querySelector('#amImapPort').value = state.account.imap_port || 993;
        container.querySelector('#amSmtpHost').value = state.account.smtp_host || '';
        container.querySelector('#amSmtpPort').value = state.account.smtp_port || 465;
        renderProviderGuide(state.account.provider || 'qq');

        const badge = container.querySelector('#amConnBadge');
        if (state.account.has_secret && state.account.email) {
          badge.className = 'badge-soft badge-green';
          badge.textContent = `已连接 · ${state.account.email}`;
        } else {
          badge.className = 'badge-soft badge-amber';
          badge.textContent = '待绑定授权码';
        }

        const msgEl = container.querySelector('#amMsgList');
        msgEl.innerHTML = state.messages.length ? state.messages.map((m) => `
          <div style="padding:10px 12px;border-radius:10px;border:1px solid ${m.id === state.activeMailId ? 'var(--primary)' : 'var(--hairline)'};background:#fff;cursor:pointer;" data-mid="${ctx.esc(m.id)}">
            <div style="display:flex;justify-content:space-between;gap:6px;">
              <strong style="font-size:13.5px;">${ctx.esc(m.subject)}</strong>
              <span class="badge-soft">${ctx.esc(m.tag)}</span>
            </div>
            <div class="muted" style="font-size:12px;margin-top:3px;">${ctx.esc(m.sender)} · ${ctx.esc(m.sender_email)}</div>
            <div style="font-size:12.5px;color:var(--text-2);margin-top:4px;">${ctx.esc(m.snippet)}</div>
          </div>
        `).join('') : '<div class="muted" style="padding:16px 0;">暂无已拉取邮件，绑定授权码后点右上角「拉取最新邮件」。</div>';

        msgEl.querySelectorAll('[data-mid]').forEach((card) => {
          card.addEventListener('click', () => {
            state.activeMailId = card.dataset.mid;
            reload();
          });
        });

        const activeMail = state.messages.find((x) => x.id === state.activeMailId) || state.messages[0];
        const selEl = container.querySelector('#amSelectedBox');
        selEl.innerHTML = `
          <form id="amReplyForm" style="display:flex;flex-direction:column;gap:8px;padding:10px;border-radius:10px;background:var(--bg);">
            ${activeMail
              ? `<div style="font-size:12.5px;">回复对象：<strong>${ctx.esc(activeMail.sender)} (${ctx.esc(activeMail.sender_email)})</strong> · 原题：${ctx.esc(activeMail.subject)}</div>`
              : `<input id="amToCustom" class="inp" placeholder="收件人邮箱（若尚未收信可直接填对方邮箱）" />`}
            <input id="amReplyInst" class="inp" placeholder="用一句话告诉AI怎么回，比如：告诉他周四前发修改版方案过去" required />
            <button type="submit" class="btn btn-primary btn-sm" style="align-self:flex-start;">✨ 先生成回信草稿（不自动发）</button>
          </form>
        `;
        selEl.querySelector('#amReplyForm').addEventListener('submit', async (e) => {
          e.preventDefault();
          const inst = selEl.querySelector('#amReplyInst').value.trim();
          const customTo = selEl.querySelector('#amToCustom') ? selEl.querySelector('#amToCustom').value.trim() : '';
          const r = await ctx.api('/api/ext/ai_mailbox/draft', {
            method: 'POST',
            body: { mail_id: activeMail ? activeMail.id : '', to_email: customTo, instruction: inst },
          });
          if (r.ok) {
            ctx.toast('回信草稿已写好，确认后再发');
            reload();
          } else {
            ctx.toast(r.error || '生成草稿失败');
          }
        });

        const drfEl = container.querySelector('#amDraftsList');
        drfEl.innerHTML = state.drafts.map((d) => `
          <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--hairline);background:#fff;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong style="font-size:13px;">To: ${ctx.esc(d.to_email)}</strong>
              <span class="badge-soft ${d.status === 'sent' ? 'badge-green' : 'badge-amber'}">${d.status === 'sent' ? '已发出' : '等你点头确认'}</span>
            </div>
            <div class="muted" style="font-size:12px;margin:4px 0;">主题：${ctx.esc(d.subject)}</div>
            <textarea class="textarea" rows="4" data-draft-body="${ctx.esc(d.id)}" ${d.status === 'sent' ? 'readonly' : ''} style="font-size:12.5px;">${ctx.esc(d.body_text)}</textarea>
            ${d.status === 'draft' ? `<div style="margin-top:8px;text-align:right;"><button type="button" class="btn btn-sm btn-primary" data-send-draft="${ctx.esc(d.id)}">✓ 确认发送邮件</button></div>` : ''}
          </div>
        `).join('') || '<div class="muted" style="font-size:12.5px;">暂无待发草稿</div>';

        drfEl.querySelectorAll('button[data-send-draft]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const did = btn.dataset.sendDraft;
            const bodyTxt = drfEl.querySelector(`textarea[data-draft-body="${did}"]`).value;
            btn.disabled = true;
            const r = await ctx.api('/api/ext/ai_mailbox/send', { method: 'POST', body: { id: did, body_text: bodyTxt } });
            btn.disabled = false;
            if (r.ok) {
              ctx.toast(r.message || '邮件已发送');
              reload();
            } else {
              ctx.toast(r.error || '发送失败');
            }
          });
        });
      }

      container.querySelector('#amToggleGuideBtn').addEventListener('click', () => {
        container.querySelector('#amGuideBox').classList.toggle('hidden');
      });

      container.querySelector('#amCfgForm').addEventListener('submit', async (e) => {
        e.preventDefault();
        const r = await ctx.api('/api/ext/ai_mailbox/config', {
          method: 'POST',
          body: {
            provider: state.account.provider || 'qq',
            email: container.querySelector('#amEmailInp').value.trim(),
            auth_code: container.querySelector('#amAuthInp').value.trim(),
            imap_host: container.querySelector('#amImapHost').value.trim(),
            imap_port: container.querySelector('#amImapPort').value.trim(),
            smtp_host: container.querySelector('#amSmtpHost').value.trim(),
            smtp_port: container.querySelector('#amSmtpPort').value.trim(),
          },
        });
        if (!r.ok) return ctx.toast(r.error || '保存失败');
        container.querySelector('#amAuthInp').value = '';
        ctx.toast('邮箱配置已加密保存，正在尝试拉取邮件...');
        const s = await ctx.api('/api/ext/ai_mailbox/sync', { method: 'POST', body: {} });
        if (s.ok) ctx.toast(`连接成功！已同步 ${s.synced} 封最新邮件`);
        else ctx.toast(s.error || '保存成功但连接未通，请核对授权码');
        reload();
      });

      container.querySelector('#amSyncBtn').addEventListener('click', async () => {
        const s = await ctx.api('/api/ext/ai_mailbox/sync', { method: 'POST', body: {} });
        if (s.ok) {
          ctx.toast(`已拉取 ${s.synced} 封邮件`);
          reload();
        } else {
          ctx.toast(s.error || '拉取失败');
        }
      });

      await reload();
    },
  };
})();
