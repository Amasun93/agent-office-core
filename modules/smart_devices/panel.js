(function () {
  window.AOC_PLUGINS = window.AOC_PLUGINS || {};
  window.AOC_PLUGINS.smart_devices = {
    async mount(container, ctx) {
      let curTab = 'mijia';
      let pollTimer = null;

      container.innerHTML = `
        <div class="bento-card" style="margin-bottom:14px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
            <div>
              <h2 style="margin:0;font-size:17px;">🏠 智能设备中心</h2>
              <p class="muted" style="margin:4px 0 0;font-size:12.5px;">支持米家手机扫码联动、3D 打印机实时盯盘，以及 ESP32 / 鸿蒙自研智能硬件控制。</p>
            </div>
            <div class="seg-group" id="sdTabSeg">
              <button type="button" class="seg-btn active" data-tab="mijia">📱 米家扫码联动</button>
              <button type="button" class="seg-btn" data-tab="printers">🖨️ 3D 打印机接入</button>
              <button type="button" class="seg-btn" data-tab="custom">🔌 自研硬件开关</button>
            </div>
          </div>
        </div>

        <div id="sdPaneMijia"></div>
        <div id="sdPanePrinters" class="hidden"></div>
        <div id="sdPaneCustom" class="hidden"></div>
      `;

      async function reload() {
        const res = await ctx.api('/api/ext/smart_devices/overview');
        if (!res.ok) return;
        renderMijia(res.mijia || {});
        renderPrinters(res.printers || []);
        renderCustom(res.custom_devices || []);
      }

      function renderMijia(mj) {
        const el = container.querySelector('#sdPaneMijia');
        const cfg = mj.config || {};
        const deps = mj.deps || {};
        const devs = mj.devices || [];

        el.innerHTML = `
          <div class="bento-card" style="margin-bottom:14px;border:1px solid #bfdbfe;background:#f8fbff;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;">
              <div>
                <strong style="font-size:15px;">📱 米家生态扫码接入引导</strong>
                <div class="muted" style="font-size:12.5px;margin-top:2px;">不用填小米账号密码，用手机米家 App 扫一下二维码即可安全同步家里/工作室设备。</div>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap;">
                <button type="button" class="btn btn-sm btn-primary" id="sdQrBtn">📷 生成米家登录二维码</button>
                <button type="button" class="btn btn-sm ${cfg.demo_mode ? 'btn-primary' : 'btn-tonal'}" id="sdDemoBtn">${cfg.demo_mode ? '✓ 体验模式已开启' : '🎮 先开体验模式试玩'}</button>
              </div>
            </div>
            <div id="sdQrArea" class="hidden" style="margin-top:10px;padding:12px;border-radius:12px;background:#fff;border:1px solid var(--hairline);display:flex;gap:14px;align-items:center;flex-wrap:wrap;"></div>
            ${!deps.ready ? `
              <div style="margin-top:10px;padding:10px 12px;border-radius:10px;background:#fff;border:1px solid var(--hairline);font-size:12.5px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;">
                <span>💡 提示：真实扫码依赖轻量开源库 <code>mijiaAPI</code> 和 <code>qrcode</code>，可点右边按钮一键自动安装（或先开体验模式看效果）。</span>
                <button type="button" class="btn btn-sm btn-tonal" id="sdInstallMijiaBtn">⚡ 一键安装米家扫码组件</button>
              </div>
            ` : ''}
            <label style="display:inline-flex;align-items:center;gap:8px;margin-top:12px;font-size:13px;cursor:pointer;">
              <input type="checkbox" id="sdLinkSwitch" ${cfg.link_printer_purifier !== false ? 'checked' : ''} />
              <span>🔗 <strong>3D 打印机一开打，自动帮我打开米家空气净化器</strong>（减少室内打印气味）</span>
            </label>
          </div>

          <div class="cards-grid-3">
            ${devs.length ? devs.map((d) => `
              <div class="bento-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <span style="font-size:22px;">${ctx.esc(d.icon || '🧩')}</span>
                  <span class="badge-soft ${d.is_on ? 'badge-green' : ''}">${d.is_on ? '运行中' : '待机'}</span>
                </div>
                <strong style="display:block;margin-top:8px;font-size:15px;">${ctx.esc(d.name)}</strong>
                <div class="muted" style="font-size:12px;margin:4px 0 10px;">${ctx.esc(d.metric || '')}</div>
                <div style="display:flex;gap:8px;">
                  <button type="button" class="btn btn-sm btn-primary" data-mj-ctl="${ctx.esc(d.did)}" data-on="1">打开</button>
                  <button type="button" class="btn btn-sm btn-tonal" data-mj-ctl="${ctx.esc(d.did)}" data-on="0">关闭</button>
                </div>
              </div>
            `).join('') : '<div class="bento-card muted" style="grid-column:1/-1;text-align:center;padding:24px;">点上方「生成米家登录二维码」扫码，或点「先开体验模式试玩」立即预览设备卡片。</div>'}
          </div>
        `;

        el.querySelector('#sdDemoBtn').addEventListener('click', async () => {
          await ctx.api('/api/ext/smart_devices/mijia/demo', { method: 'POST', body: { enabled: !cfg.demo_mode } });
          reload();
        });
        el.querySelector('#sdLinkSwitch').addEventListener('change', async (e) => {
          await ctx.api('/api/ext/smart_devices/mijia/demo', { method: 'POST', body: { enabled: !!cfg.demo_mode, link_printer_purifier: e.target.checked } });
          ctx.toast('联动开关已保存');
        });
        const instBtn = el.querySelector('#sdInstallMijiaBtn');
        if (instBtn) {
          instBtn.addEventListener('click', async () => {
            instBtn.disabled = true;
            instBtn.textContent = '安装中...';
            const r = await ctx.api('/api/ext/smart_devices/mijia/install-deps', { method: 'POST', body: {} });
            instBtn.disabled = false;
            if (r.ok) {
              ctx.toast('米家扫码组件安装完成！现在可点生成二维码');
              reload();
            } else {
              ctx.toast(r.error || '安装失败，可先体验模式或手动 pip install mijiaAPI qrcode');
              instBtn.textContent = '⚡ 一键安装米家扫码组件';
            }
          });
        }
        el.querySelector('#sdQrBtn').addEventListener('click', async () => {
          const r = await ctx.api('/api/ext/smart_devices/mijia/qr-start', { method: 'POST', body: {} });
          const qa = el.querySelector('#sdQrArea');
          if (!r.ok) {
            qa.classList.remove('hidden');
            qa.innerHTML = `<div style="color:var(--red);font-size:13px;">${ctx.esc(r.error || '无法生成二维码')}</div>`;
            return;
          }
          qa.classList.remove('hidden');
          qa.innerHTML = `
            <img src="data:image/png;base64,${r.qr_png_b64}" alt="米家扫码" style="width:180px;height:180px;border-radius:8px;border:1px solid var(--hairline);" />
            <div style="flex:1;min-width:200px;">
              <strong>请打开手机「米家 App」→ 右上角 + → 扫一扫</strong>
              <p class="muted" id="sdQrMsg" style="font-size:12.5px;margin:6px 0;">${ctx.esc(r.message)}</p>
              ${r.login_url ? `<div class="muted" style="font-size:11px;word-break:break-all;">授权链接：${ctx.esc(r.login_url)}</div>` : ''}
            </div>
          `;
          if (pollTimer) clearInterval(pollTimer);
          pollTimer = setInterval(async () => {
            const p = await ctx.api('/api/ext/smart_devices/mijia/qr-poll');
            const mEl = container.querySelector('#sdQrMsg');
            if (mEl && p.message) mEl.textContent = p.message;
            if (p.status === 'success' || p.status === 'error' || p.status === 'timeout') {
              clearInterval(pollTimer);
              if (p.status === 'success') {
                ctx.toast('米家扫码登录成功！');
                reload();
              }
            }
          }, 2500);
        });
        el.querySelectorAll('button[data-mj-ctl]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const r = await ctx.api('/api/ext/smart_devices/mijia/control', {
              method: 'POST',
              body: { did: btn.dataset.mjCtl, on: btn.dataset.on === '1' },
            });
            if (r.ok) {
              ctx.toast(r.message || '已执行');
              reload();
            }
          });
        });
      }

      function renderPrinters(printers) {
        const el = container.querySelector('#sdPanePrinters');
        el.innerHTML = `
          <div class="bento-card" style="margin-bottom:14px;border:1px solid #bfdbfe;background:#f8fbff;">
            <strong style="font-size:15px;">🖨️ 3 步把 3D 打印机接进工作台（拓竹 / Klipper / OctoPrint 全支持）</strong>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin:10px 0 12px;font-size:12.5px;">
              <div style="padding:10px;border-radius:10px;background:#fff;border:1px solid var(--hairline);"><strong>第 1 步 · 拓竹 A1/P1/X1：</strong>点打印机屏幕【设置 → 局域网仅本地控制(LAN Mode)】打开，抄下 IP 和 8 位访问码。</div>
              <div style="padding:10px;border-radius:10px;background:#fff;border:1px solid var(--hairline);"><strong>第 2 步 · Klipper/Voron/K1：</strong>只要在同一个局域网，填打印机 IP 就能直接读到热床和喷嘴温度。</div>
              <div style="padding:10px;border-radius:10px;background:#fff;border:1px solid var(--hairline);"><strong>第 3 步 · 云端服务器用户：</strong>如果工作台跑在腾讯云而打印机在家，可用家里 Mac mini 定时向本台推送进度。</div>
            </div>
            <form id="sdAddPrtForm" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px;">
              <input id="prName" class="inp" placeholder="设备名字（如 拓竹A1）" value="工作室 拓竹A1" required />
              <select id="prProto" class="inp">
                <option value="bambu_lan">拓竹 Bambu 局域网直连</option>
                <option value="moonraker">Klipper / Moonraker</option>
                <option value="octoprint">OctoPrint</option>
                <option value="webhook">云端桥接上报 (Webhook)</option>
              </select>
              <input id="prIp" class="inp" placeholder="局域网 IP（如 192.168.1.88）" />
              <input id="prSn" class="inp" placeholder="拓竹序列号 SN（Klipper可留空）" />
              <input id="prCode" class="inp" placeholder="8位访问码 / API Key" />
              <button type="submit" class="btn btn-primary">+ 添加打印机</button>
            </form>
          </div>

          <div class="cards-grid-2">
            ${printers.length ? printers.map((p) => `
              <div class="bento-card">
                <div style="display:flex;justify-content:space-between;align-items:center;">
                  <strong style="font-size:15.5px;">🖨️ ${ctx.esc(p.name)}</strong>
                  <span class="badge-soft ${p.status === 'printing' ? 'badge-blue' : ''}">${ctx.esc(p.status)} · ${p.progress_pct}%</span>
                </div>
                <div class="muted" style="font-size:12px;margin:6px 0;">IP：${ctx.esc(p.host_ip || 'Webhook 推送模式')} · 喷嘴 ${p.nozzle_temp}°C / 热床 ${p.bed_temp}°C</div>
                ${p.current_file ? `<div style="font-size:12.5px;margin-bottom:6px;">正在打：${ctx.esc(p.current_file)} ${p.layer_info ? '(' + ctx.esc(p.layer_info) + '层)' : ''}</div>` : ''}
                ${p.last_error ? `<div style="font-size:12px;color:var(--red);margin-bottom:8px;">${ctx.esc(p.last_error)}</div>` : ''}
                <div style="display:flex;gap:8px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-primary" data-prt-ref="${ctx.esc(p.id)}">🔄 立即读取实况</button>
                  <button type="button" class="btn btn-sm btn-tonal" data-prt-ask="${ctx.esc(p.name)}">🧱 问阿模耗材/切片建议</button>
                </div>
              </div>
            `).join('') : '<div class="bento-card muted" style="grid-column:1/-1;text-align:center;padding:24px;">还没有添加 3D 打印机，在上面填好 IP 和访问码点「添加打印机」即可。</div>'}
          </div>
        `;

        el.querySelector('#sdAddPrtForm').addEventListener('submit', async (e) => {
          e.preventDefault();
          const r = await ctx.api('/api/ext/smart_devices/printers/add', {
            method: 'POST',
            body: {
              name: el.querySelector('#prName').value.trim(),
              protocol: el.querySelector('#prProto').value,
              host_ip: el.querySelector('#prIp').value.trim(),
              serial_no: el.querySelector('#prSn').value.trim(),
              access_code: el.querySelector('#prCode').value.trim(),
            },
          });
          if (r.ok) {
            ctx.toast('打印机已添加');
            reload();
          }
        });
        el.querySelectorAll('button[data-prt-ref]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            btn.disabled = true;
            const r = await ctx.api('/api/ext/smart_devices/printers/refresh', { method: 'POST', body: { id: btn.dataset.prtRef } });
            btn.disabled = false;
            ctx.toast(r.ok ? '已刷新打印机最新状态' : (r.error || '暂时连不上'));
            reload();
          });
        });
        el.querySelectorAll('button[data-prt-ask]').forEach((btn) => {
          btn.addEventListener('click', () => {
            ctx.askAgent('阿模', `我正在用 ${btn.dataset.prtAsk} 打车内用的 3D 打印配件，帮我确认一下 ASA/PETG 参数建议`);
          });
        });
      }

      function renderCustom(list) {
        const el = container.querySelector('#sdPaneCustom');
        el.innerHTML = `
          <div class="bento-card" style="margin-bottom:14px;">
            <strong style="font-size:15px;">🔌 自研 ESP32 / 鸿蒙硬件 / HTTP 开关</strong>
            <p class="muted" style="font-size:12.5px;margin:4px 0 10px;">如果你和阿嵌、阿鸿一起做了车载测试台、继电器灯光开关，登记设备控制地址即可在工作台一键触发。</p>
            <form id="sdCustomForm" style="display:flex;gap:8px;flex-wrap:wrap;">
              <input id="cdName" class="inp" style="flex:1;min-width:160px;" placeholder="硬件名字（如：工作台测试继电器）" required />
              <input id="cdUrl" class="inp" style="flex:2;min-width:220px;" placeholder="触发控制地址（如 http://192.168.1.90/toggle，选填）" />
              <button type="submit" class="btn btn-primary">+ 登记设备</button>
            </form>
          </div>
          <div class="cards-grid-3">
            ${list.length ? list.map((d) => `
              <div class="bento-card">
                <strong>${ctx.esc(d.name)}</strong>
                <div class="muted" style="font-size:12px;margin:4px 0 10px;">状态：${ctx.esc(d.last_state)}</div>
                <button type="button" class="btn btn-sm btn-primary" data-cd-trig="${ctx.esc(d.id)}">⚡ 一键触发</button>
              </div>
            `).join('') : '<div class="bento-card muted" style="grid-column:1/-1;text-align:center;padding:24px;">暂无自研联网硬件</div>'}
          </div>
        `;
        el.querySelector('#sdCustomForm').addEventListener('submit', async (e) => {
          e.preventDefault();
          const r = await ctx.api('/api/ext/smart_devices/custom/add', {
            method: 'POST',
            body: { name: el.querySelector('#cdName').value.trim(), endpoint_url: el.querySelector('#cdUrl').value.trim() },
          });
          if (r.ok) {
            ctx.toast('硬件已登记');
            reload();
          }
        });
        el.querySelectorAll('button[data-cd-trig]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const r = await ctx.api('/api/ext/smart_devices/custom/trigger', { method: 'POST', body: { id: btn.dataset.cdTrig } });
            ctx.toast(r.ok ? '触发成功' : (r.error || '触发失败'));
            reload();
          });
        });
      }

      container.querySelectorAll('#sdTabSeg .seg-btn').forEach((btn) => {
        btn.addEventListener('click', () => {
          container.querySelectorAll('#sdTabSeg .seg-btn').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          curTab = btn.dataset.tab;
          container.querySelector('#sdPaneMijia').classList.toggle('hidden', curTab !== 'mijia');
          container.querySelector('#sdPanePrinters').classList.toggle('hidden', curTab !== 'printers');
          container.querySelector('#sdPaneCustom').classList.toggle('hidden', curTab !== 'custom');
        });
      });

      await reload();
    },
  };
})();
