/* AgentOffice Core · 100% Pure-Code 2.5D Apple Light Oak Pixel Office Engine
 * Same-source rendering for Stage (1x) + Digital Badge Portrait (3x)
 */
(function () {
  'use strict';

  const COLS = 48;
  const ROWS = 22;
  const TILE = 16;
  const PW = COLS * TILE; // 768
  const PH = ROWS * TILE; // 352

  const ZONES = {
    maker:    { c1: 1,  c2: 22, r1: 2,  r2: 10, label: '造物与工程工坊' },
    growth:   { c1: 25, c2: 46, r1: 2,  r2: 10, label: '自媒体与电商中心' },
    strategy: { c1: 1,  c2: 27, r1: 12, r2: 20, label: '策略与指挥厅' },
    lounge:   { c1: 29, c2: 46, r1: 12, r2: 20, label: '阳光茶水间' },
  };

  // Pre-allocated seat slots per zone (capacity = 8 each)
  const ZONE_SEATS = {
    maker: [
      { seat: [3, 3],  desk: [3, 4],  screens: 2 },
      { seat: [8, 3],  desk: [8, 4],  screens: 1 },
      { seat: [13, 3], desk: [13, 4], screens: 1 },
      { seat: [18, 3], desk: [18, 4], screens: 1 },
      { seat: [3, 7],  desk: [3, 8],  screens: 1 },
      { seat: [8, 7],  desk: [8, 8],  screens: 2 },
      { seat: [13, 7], desk: [13, 8], screens: 1 },
      { seat: [18, 7], desk: [18, 8], screens: 1 },
    ],
    growth: [
      { seat: [27, 3], desk: [27, 4], screens: 1 },
      { seat: [32, 3], desk: [32, 4], screens: 2 },
      { seat: [37, 3], desk: [37, 4], screens: 1 },
      { seat: [42, 3], desk: [42, 4], screens: 1 },
      { seat: [27, 7], desk: [27, 8], screens: 1 },
      { seat: [32, 7], desk: [32, 8], screens: 1 },
      { seat: [37, 7], desk: [37, 8], screens: 2 },
      { seat: [42, 7], desk: [42, 8], screens: 1 },
    ],
    strategy: [
      { seat: [4, 13],  desk: [4, 14],  screens: 2 },
      { seat: [10, 13], desk: [10, 14], screens: 1 },
      { seat: [16, 13], desk: [16, 14], screens: 1 },
      { seat: [22, 13], desk: [22, 14], screens: 2 },
      { seat: [10, 17], desk: [10, 18], screens: 1 },
      { seat: [15, 17], desk: [15, 18], screens: 1 },
      { seat: [20, 17], desk: [20, 18], screens: 1 },
      { seat: [25, 17], desk: [25, 18], screens: 1 },
    ],
  };

  // Owner golden desk sits in strategy bottom-left
  const OWNER_SLOT = { seat: [4, 17], desk: [4, 18], screens: 2 };

  const LOUNGE_SPOTS = [
    [33, 15], [36, 15], [39, 15],
    [33, 18], [36, 18], [39, 18],
    [42, 16], [42, 18],
  ];

  const STATE_COLORS = {
    approval: '#FF9500',
    busy:     '#0071E3',
    recent:   '#34C759',
    standby:  '#AEAEB2',
  };

  const HUMAN_ST_META = {
    office:  { label: '在办公室', dot: '#16A34A', ring: 'rgba(245, 158, 11, 0.7)' },
    remote:  { label: '远程连线', dot: '#0284C7', ring: 'rgba(56, 189, 248, 0.7)' },
    web:     { label: '网页/手机', dot: '#6366F1', ring: 'rgba(99, 102, 241, 0.6)' },
    meeting: { label: '开会中',   dot: '#E11D48', ring: 'rgba(244, 63, 94, 0.7)' },
    focus:   { label: '深度专注', dot: '#CA8A04', ring: 'rgba(234, 179, 8, 0.7)' },
    out:     { label: '外出出勤', dot: '#D97706', ring: 'rgba(245, 158, 11, 0.6)' },
    away:    { label: '离线休息', dot: '#6E6E73', ring: 'rgba(142, 142, 147, 0.4)' },
  };

  function pxRect(ctx, x, y, w, h, color) {
    ctx.fillStyle = color;
    ctx.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h));
  }

  /**
   * Same-source 16x22 pixel character renderer (used at 1x on map and 3x inside digital badge)
   */
  function drawPixelCharacter(ctx, ox, oy, s, genes, opts = {}) {
    const g = Object.assign(
      {
        skin: '#FCE0C8',
        hair: '#1E293B',
        hairHi: '#475569',
        hairStyle: 'side_part_neat',
        outfit: 'hoodie',
        shirt: '#2563EB',
        accent: '#FFFFFF',
        pants: '#334155',
        shoes: '#111827',
        accessory: '',
      },
      genes || {}
    );

    const p = (x, y, w, h, c) => pxRect(ctx, ox + x * s, oy + y * s, w * s, h * s, c);
    const bob = opts.walking ? (Math.floor(opts.tick / 6) % 2 === 0 ? 0 : -1) : 0;
    const by = bob;

    // Shadow
    if (!opts.portrait) {
      p(3, 20, 10, 2, 'rgba(15, 23, 42, 0.16)');
    }

    // Legs & shoes (skip below waist in portrait mode)
    if (!opts.portrait) {
      const step = opts.walking ? (Math.floor(opts.tick / 6) % 2 === 0 ? 1 : -1) : 0;
      if (opts.seated) {
        p(5, 16, 2, 3, g.pants);
        p(9, 16, 2, 3, g.pants);
        p(5, 19, 2, 1, g.shoes);
        p(9, 19, 2, 1, g.shoes);
      } else {
        p(5, 15 + (step > 0 ? 0 : 1), 2, 4, g.pants);
        p(9, 15 + (step < 0 ? 0 : 1), 2, 4, g.pants);
        p(5, 19 + (step > 0 ? 0 : 1), 2, 1, g.shoes);
        p(9, 19 + (step < 0 ? 0 : 1), 2, 1, g.shoes);
      }
    }

    // Torso / Outfit
    p(4, 10 + by, 8, 6, g.shirt);
    // Collar / Tie / Accent
    if (g.outfit === 'finance_suit' || g.outfit === 'hr_suit' || g.outfit === 'exec_blazer') {
      p(7, 10 + by, 2, 4, g.accent);
      p(6, 10 + by, 1, 2, '#FFFFFF');
      p(9, 10 + by, 1, 2, '#FFFFFF');
    } else if (g.outfit === 'apron' || g.outfit === 'cashier_vest' || g.outfit === 'tech_vest') {
      p(5, 11 + by, 6, 4, g.accent);
    } else if (g.outfit === 'hoodie' || g.outfit === 'street_hoodie') {
      p(6, 10 + by, 4, 2, g.accent);
    } else {
      p(7, 10 + by, 2, 2, g.accent);
    }

    // Arms (typing wiggle if busy/seated)
    const armShift = opts.typing && Math.floor(opts.tick / 8) % 2 === 0 ? -1 : 0;
    p(3, 10 + by + armShift, 1, 5, g.shirt);
    p(12, 10 + by - armShift, 1, 5, g.shirt);
    p(3, 15 + by + armShift, 1, 1, g.skin);
    p(12, 15 + by - armShift, 1, 1, g.skin);

    // Carrying blue handoff folder!
    if (opts.carryingFolder) {
      p(12, 12 + by, 3, 4, '#0071E3');
      p(13, 13 + by, 1, 2, '#93C5FD');
    }

    // Head & Face
    p(4, 3 + by, 8, 7, g.skin);
    // Eyes
    p(5, 6 + by, 1, 2, '#1D1D1F');
    p(10, 6 + by, 1, 2, '#1D1D1F');
    // Rosy cheeks
    p(4, 8 + by, 1, 1, 'rgba(244, 114, 182, 0.35)');
    p(11, 8 + by, 1, 1, 'rgba(244, 114, 182, 0.35)');

    // Hair styles
    const hs = g.hairStyle || 'side_part_neat';
    p(4, 2 + by, 8, 2, g.hair);
    p(5, 2 + by, 4, 1, g.hairHi || g.hair);
    if (hs === 'long_hr' || hs === 'art_wave') {
      p(3, 3 + by, 1, 7, g.hair);
      p(12, 3 + by, 1, 7, g.hair);
    } else if (hs === 'exec_chignon' || hs === 'low_bun') {
      p(3, 3 + by, 1, 4, g.hair);
      p(12, 3 + by, 1, 4, g.hair);
      p(6, 1 + by, 4, 1, g.hair);
    } else if (hs === 'spiky_tuft' || hs === 'messy_dev') {
      p(4, 1 + by, 2, 1, g.hair);
      p(8, 1 + by, 2, 1, g.hair);
      p(3, 3 + by, 1, 2, g.hair);
      p(12, 3 + by, 1, 2, g.hair);
    } else if (hs === 'beret_bob') {
      p(4, 1 + by, 8, 2, '#E05A47');
      p(3, 3 + by, 1, 5, g.hair);
      p(12, 3 + by, 1, 5, g.hair);
    } else if (hs === 'cap_back') {
      p(4, 1 + by, 8, 2, '#EA580C');
      p(11, 2 + by, 3, 1, '#C2410C');
    } else {
      p(3, 3 + by, 1, 3, g.hair);
      p(12, 3 + by, 1, 3, g.hair);
    }

    // Accessories
    if (g.accessory && g.accessory.includes('glasses')) {
      p(4, 6 + by, 3, 2, 'rgba(15, 23, 42, 0.25)');
      p(9, 6 + by, 3, 2, 'rgba(15, 23, 42, 0.25)');
      p(7, 6 + by, 2, 1, '#475569');
    } else if (g.accessory === 'goggles') {
      p(4, 3 + by, 3, 2, '#38BDF8');
      p(9, 3 + by, 3, 2, '#38BDF8');
      p(7, 3 + by, 2, 1, '#334155');
    } else if (g.accessory === 'headset') {
      p(3, 4 + by, 1, 4, '#5B4CE2');
      p(12, 4 + by, 1, 4, '#5B4CE2');
    } else if (g.accessory === 'earpiece') {
      p(12, 7 + by, 1, 2, '#0071E3');
    }
  }

  function renderPortrait(canvas, genes) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    ctx.imageSmoothingEnabled = false;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const s = Math.max(2, Math.floor(canvas.width / 16));
    drawPixelCharacter(ctx, 0, 2, s, genes, { portrait: true, tick: 0 });
  }

  function wrapLines(ctx, text, maxW, maxLines = 2) {
    const chars = Array.from(String(text || ''));
    const lines = [];
    let cur = '';
    for (let i = 0; i < chars.length; i++) {
      const test = cur + chars[i];
      if (ctx.measureText(test).width > maxW && cur) {
        lines.push(cur);
        cur = chars[i];
        if (lines.length >= maxLines) break;
      } else {
        cur = test;
      }
    }
    if (cur && lines.length < maxLines) lines.push(cur);
    if (lines.length === maxLines && chars.join('') !== lines.join('')) {
      let last = lines[maxLines - 1];
      while (last.length > 1 && ctx.measureText(last + '…').width > maxW) {
        last = last.slice(0, -1);
      }
      lines[maxLines - 1] = last + '…';
    }
    return lines;
  }

  function buildWalkGrid() {
    const blocked = Array.from({ length: ROWS }, () => Array(COLS).fill(false));
    for (let c = 0; c < COLS; c++) {
      blocked[0][c] = true;
      blocked[ROWS - 1][c] = true;
    }
    for (let r = 0; r < ROWS; r++) {
      blocked[r][0] = true;
      blocked[r][COLS - 1] = true;
    }
    // Partition dividers with doorways
    for (let r = 1; r <= 10; r++) {
      if (r !== 5 && r !== 6) blocked[r][23] = true;
    }
    for (let r = 12; r <= 20; r++) {
      if (r !== 15 && r !== 16) blocked[r][28] = true;
    }
    for (let c = 1; c < COLS - 1; c++) {
      if (c !== 11 && c !== 12 && c !== 35 && c !== 36) blocked[11][c] = true;
    }
    // Mark desks
    Object.values(ZONE_SEATS).forEach(arr => {
      arr.forEach(s => { blocked[s.desk[1]][s.desk[0]] = true; });
    });
    blocked[OWNER_SLOT.desk[1]][OWNER_SLOT.desk[0]] = true;
    return blocked;
  }

  function bfsPath(blocked, start, goal) {
    const key = (c, r) => `${c},${r}`;
    const q = [[start[0], start[1]]];
    const parent = new Map();
    parent.set(key(start[0], start[1]), null);
    const dirs = [[1,0],[-1,0],[0,1],[0,-1]];
    while (q.length) {
      const [c, r] = q.shift();
      if (c === goal[0] && r === goal[1]) {
        const path = [];
        let cur = key(c, r);
        while (cur) {
          const [cc, rr] = cur.split(',').map(Number);
          path.unshift([cc, rr]);
          cur = parent.get(cur);
        }
        return path;
      }
      for (const [dc, dr] of dirs) {
        const nc = c + dc, nr = r + dr;
        if (nc < 1 || nc >= COLS - 1 || nr < 1 || nr >= ROWS - 1) continue;
        const k = key(nc, nr);
        if (parent.has(k)) continue;
        if (blocked[nr][nc] && !(nc === goal[0] && nr === goal[1])) continue;
        parent.set(k, key(c, r));
        q.push([nc, nr]);
      }
    }
    return [start, goal];
  }

  class PixelOfficeStage {
    constructor(canvas, opts = {}) {
      this.canvas = canvas;
      this.ctx = canvas.getContext('2d');
      this.onSelect = opts.onSelect || (() => {});
      this.zoneFilter = 'overview';
      this.snapshot = null;
      this.actors = new Map();
      this.blocked = buildWalkGrid();
      this.tick = 0;
      this.hoverAlias = '';
      this.selectedId = '';
      this.loungeTurnIdx = 0;
      this.loungeTimer = 0;
      this._raf = null;
      this._hitBoxes = [];
      this._bindEvents();
    }

    _bindEvents() {
      this.canvas.addEventListener('click', (e) => {
        const rect = this.canvas.getBoundingClientRect();
        const x = ((e.clientX - rect.left) / rect.width) * this.canvas.width;
        const y = ((e.clientY - rect.top) / rect.height) * this.canvas.height;
        for (let i = this._hitBoxes.length - 1; i >= 0; i--) {
          const b = this._hitBoxes[i];
          if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
            this.selectedId = b.actor.id || b.actor.username || '';
            this.onSelect(b.actor);
            return;
          }
        }
      });

      this.canvas.addEventListener('mousemove', (e) => {
        const rect = this.canvas.getBoundingClientRect();
        const x = ((e.clientX - rect.left) / rect.width) * this.canvas.width;
        const y = ((e.clientY - rect.top) / rect.height) * this.canvas.height;
        let hit = '';
        for (let i = this._hitBoxes.length - 1; i >= 0; i--) {
          const b = this._hitBoxes[i];
          if (x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h) {
            hit = b.actor.alias || '';
            break;
          }
        }
        this.hoverAlias = hit;
        this.canvas.style.cursor = hit ? 'pointer' : 'default';
      });
    }

    setZone(zone) {
      this.zoneFilter = zone || 'overview';
    }

    updateSnapshot(snap) {
      this.snapshot = snap;
      if (!snap) return;

      const loungeChat = snap.latest_lounge;
      const loungeAliases = new Set(
        loungeChat && Array.isArray(loungeChat.participants)
          ? loungeChat.participants.map(p => p.alias)
          : []
      );
      const handoffTargetByFrom = new Map();
      (snap.active_handoffs || []).forEach(h => {
        handoffTargetByFrom.set(h.to_alias, h);
      });

      const nextIds = new Set();

      // Owner human actor
      (snap.humans || []).forEach((h) => {
        const id = 'human:' + h.username;
        nextIds.add(id);
        let act = this.actors.get(id);
        if (!act) {
          act = {
            id,
            kind: 'human',
            username: h.username,
            alias: h.display_name || '主理人',
            role: '工作室主理人',
            presence_status: h.presence_status || 'office',
            presence_label: h.presence_label || '在办公室',
            c: OWNER_SLOT.seat[0],
            r: OWNER_SLOT.seat[1],
            home: OWNER_SLOT.seat,
            desk: OWNER_SLOT.desk,
            genes: { skin: '#FDE5CD', hair: '#111827', hairStyle: 'messy_dev', outfit: 'hoodie', shirt: '#1D1D1F', accent: '#FFFFFF' },
            path: [],
            pathIdx: 0,
            bubble: '',
          };
          this.actors.set(id, act);
        } else {
          act.alias = h.display_name || '主理人';
          act.presence_status = h.presence_status || 'office';
          act.presence_label = h.presence_label || '在办公室';
        }
      });

      // Digital Employees
      (snap.employees || []).forEach((emp, idx) => {
        const id = emp.id;
        nextIds.add(id);
        const zone = ZONE_SEATS[emp.seat_zone] ? emp.seat_zone : 'strategy';
        const slots = ZONE_SEATS[zone];
        const sidx = (emp.seat_slot_index >= 0 && emp.seat_slot_index < slots.length) ? emp.seat_slot_index : (idx % slots.length);
        const slot = slots[sidx];

        let targetSpot = slot.seat;
        let inLounge = false;
        let carryingFolder = emp.state === 'approval' || emp.state === 'busy';

        if (emp.state === 'standby' && loungeAliases.has(emp.alias)) {
          const lIdx = Array.from(loungeAliases).indexOf(emp.alias);
          targetSpot = LOUNGE_SPOTS[lIdx % LOUNGE_SPOTS.length];
          inLounge = true;
        }

        let act = this.actors.get(id);
        if (!act) {
          act = {
            id,
            kind: 'agent',
            alias: emp.alias,
            real_name: emp.real_name,
            title: emp.title,
            department: emp.department,
            badge_icon: emp.badge_icon,
            duties: emp.duties,
            memory_count: emp.memory_count,
            state: emp.state,
            state_label: emp.state_label,
            c: slot.seat[0],
            r: slot.seat[1],
            home: slot.seat,
            desk: slot.desk,
            genes: emp.avatar_genes || {},
            path: [],
            pathIdx: 0,
            inLounge,
            carryingFolder,
            bubble: '',
          };
          this.actors.set(id, act);
        } else {
          Object.assign(act, {
            alias: emp.alias,
            real_name: emp.real_name,
            title: emp.title,
            department: emp.department,
            badge_icon: emp.badge_icon,
            duties: emp.duties,
            memory_count: emp.memory_count,
            state: emp.state,
            state_label: emp.state_label,
            home: slot.seat,
            desk: slot.desk,
            genes: emp.avatar_genes || {},
            inLounge,
            carryingFolder,
          });
        }

        const curCell = [Math.round(act.c), Math.round(act.r)];
        if (curCell[0] !== targetSpot[0] || curCell[1] !== targetSpot[1]) {
          if (!act.path.length || act.goalKey !== targetSpot.join(',')) {
            act.path = bfsPath(this.blocked, curCell, targetSpot);
            act.pathIdx = 1;
            act.goalKey = targetSpot.join(',');
          }
        }
      });

      for (const k of Array.from(this.actors.keys())) {
        if (!nextIds.has(k)) this.actors.delete(k);
      }
    }

    start() {
      if (this._raf) return;
      const loop = () => {
        this._step();
        this._draw();
        this._raf = requestAnimationFrame(loop);
      };
      this._raf = requestAnimationFrame(loop);
    }

    stop() {
      if (this._raf) {
        cancelAnimationFrame(this._raf);
        this._raf = null;
      }
    }

    _step() {
      this.tick += 1;
      this.actors.forEach((act) => {
        if (act.path && act.pathIdx < act.path.length) {
          const [tc, tr] = act.path[act.pathIdx];
          const dx = tc - act.c;
          const dy = tr - act.r;
          const dist = Math.hypot(dx, dy);
          if (dist < 0.09) {
            act.c = tc;
            act.r = tr;
            act.pathIdx += 1;
            if (act.pathIdx >= act.path.length) act.path = [];
          } else {
            act.c += (dx / dist) * 0.16;
            act.r += (dy / dist) * 0.16;
          }
        }
      });

      // Rotate lounge dialogue turn bubbles
      const dlg = this.snapshot && this.snapshot.latest_lounge;
      if (dlg && Array.isArray(dlg.turns) && dlg.turns.length) {
        this.loungeTimer += 1;
        if (this.loungeTimer > 190) {
          this.loungeTimer = 0;
          this.loungeTurnIdx = (this.loungeTurnIdx + 1) % dlg.turns.length;
        }
      }
    }

    _draw() {
      const parent = this.canvas.parentElement;
      const cssW = parent ? parent.clientWidth : 960;
      const cssH = parent ? parent.clientHeight : 440;
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const targetW = Math.max(320, Math.floor(cssW * dpr));
      const targetH = Math.max(200, Math.floor(cssH * dpr));
      if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
        this.canvas.width = targetW;
        this.canvas.height = targetH;
      }

      const ctx = this.ctx;
      ctx.imageSmoothingEnabled = false;
      ctx.fillStyle = '#E8E6DF';
      ctx.fillRect(0, 0, targetW, targetH);

      // Compute camera viewport rect in pixel-world coordinates
      let vx = 0, vy = 0, vw = PW, vh = PH;
      if (this.zoneFilter !== 'overview' && ZONES[this.zoneFilter]) {
        const z = ZONES[this.zoneFilter];
        vx = Math.max(0, (z.c1 - 1) * TILE);
        vy = Math.max(0, (z.r1 - 1.5) * TILE);
        vw = (z.c2 - z.c1 + 2) * TILE;
        vh = (z.r2 - z.r1 + 3) * TILE;
      }

      const scale = Math.min(targetW / vw, targetH / vh);
      const offX = Math.floor((targetW - vw * scale) / 2);
      const offY = Math.floor((targetH - vh * scale) / 2);

      ctx.save();
      ctx.translate(offX, offY);
      ctx.scale(scale, scale);
      ctx.translate(-vx, -vy);

      this._drawFloorAndWalls(ctx);
      this._drawFurniture(ctx);
      this._drawActorsZSorted(ctx, scale, offX, offY, vx, vy);
      this._drawZoneLabels(ctx);

      ctx.restore();
    }

    _drawFloorAndWalls(ctx) {
      // Base light oak floor
      for (let r = 0; r < ROWS; r++) {
        for (let c = 0; c < COLS; c++) {
          let col = (c + r) % 2 === 0 ? '#EFE8DA' : '#EAE2D2';
          if (c >= 29 && r >= 12) col = (c + r) % 2 === 0 ? '#E2EFE4' : '#DCEAD9'; // Lounge soft sage
          if (r <= 1) col = '#D9D6CE'; // Top studio wall
          pxRect(ctx, c * TILE, r * TILE, TILE, TILE, col);
        }
      }

      // Lounge cozy green rug
      pxRect(ctx, 32 * TILE, 14 * TILE, 10 * TILE, 5 * TILE, '#BBD6B8');
      pxRect(ctx, 32 * TILE + 4, 14 * TILE + 4, 10 * TILE - 8, 5 * TILE - 8, '#CBE2C8');

      // Windows on top wall
      [4, 12, 28, 38].forEach(wc => {
        pxRect(ctx, wc * TILE, 6, 4 * TILE, 18, '#B8DCFF');
        pxRect(ctx, wc * TILE + 2, 8, 4 * TILE - 4, 14, '#DCEEFF');
      });

      // Frosted glass partitions
      pxRect(ctx, 23 * TILE + 5, 2 * TILE, 6, 9 * TILE, 'rgba(148, 163, 184, 0.45)');
      pxRect(ctx, 23 * TILE + 5, 5 * TILE, 6, 2 * TILE, '#EFE8DA'); // door

      pxRect(ctx, 28 * TILE + 5, 12 * TILE, 6, 9 * TILE, 'rgba(148, 163, 184, 0.45)');
      pxRect(ctx, 28 * TILE + 5, 15 * TILE, 6, 2 * TILE, '#EFE8DA');

      pxRect(ctx, 1 * TILE, 11 * TILE + 5, (COLS - 2) * TILE, 6, 'rgba(148, 163, 184, 0.45)');
      pxRect(ctx, 11 * TILE, 11 * TILE + 5, 2 * TILE, 6, '#EFE8DA');
      pxRect(ctx, 35 * TILE, 11 * TILE + 5, 2 * TILE, 6, '#EFE8DA');
    }

    _drawFurniture(ctx) {
      // Draw desks in each zone
      Object.entries(ZONE_SEATS).forEach(([z, list]) => {
        list.forEach(s => this._drawDesk(ctx, s.desk[0], s.desk[1], s.screens, false));
      });
      // Golden owner desk
      this._drawDesk(ctx, OWNER_SLOT.desk[0], OWNER_SLOT.desk[1], 2, true);

      // Maker zone 3D printer station & electronics bench
      pxRect(ctx, 20 * TILE, 3 * TILE, 26, 22, '#334155');
      pxRect(ctx, 20 * TILE + 4, 3 * TILE + 4, 18, 12, '#0EA5E9');
      // Growth zone photo studio lamp & whiteboard
      pxRect(ctx, 44 * TILE, 3 * TILE, 18, 20, '#F8FAFC');
      pxRect(ctx, 44 * TILE + 3, 3 * TILE + 3, 12, 12, '#FDE047');
      // Lounge coffee bar, water kettle & sofa
      pxRect(ctx, 30 * TILE, 13 * TILE, 34, 16, '#78350F');
      pxRect(ctx, 30 * TILE + 6, 13 * TILE + 3, 10, 10, '#1E293B'); // Espresso machine
      pxRect(ctx, 42 * TILE, 14 * TILE, 32, 16, '#E07A5F'); // Sofa
      // Potted plants
      [[1, 9], [21, 9], [45, 9], [1, 19], [44, 19]].forEach(([pc, pr]) => {
        pxRect(ctx, pc * TILE + 4, pr * TILE + 8, 8, 7, '#B45309');
        pxRect(ctx, pc * TILE + 2, pr * TILE + 2, 12, 7, '#2E8555');
      });
    }

    _drawDesk(ctx, dc, dr, screens, isGolden) {
      const x = dc * TILE - 4;
      const y = dr * TILE;
      pxRect(ctx, x, y, 24, 12, isGolden ? '#FDE68A' : '#E5D3B3');
      pxRect(ctx, x, y + 10, 24, 3, isGolden ? '#D97706' : '#C4A77D');
      // Monitor(s)
      if (screens >= 2) {
        pxRect(ctx, x + 2, y - 5, 9, 6, '#1E293B');
        pxRect(ctx, x + 3, y - 4, 7, 4, '#38BDF8');
        pxRect(ctx, x + 13, y - 5, 9, 6, '#1E293B');
        pxRect(ctx, x + 14, y - 4, 7, 4, '#60A5FA');
      } else {
        pxRect(ctx, x + 7, y - 5, 10, 6, '#1E293B');
        pxRect(ctx, x + 8, y - 4, 8, 4, '#38BDF8');
      }
    }

    _drawActorsZSorted(ctx, scale, offX, offY, vx, vy) {
      const sorted = Array.from(this.actors.values()).sort((a, b) => a.r - b.r);
      this._hitBoxes = [];

      const dlg = this.snapshot && this.snapshot.latest_lounge;
      const activeTurn = (dlg && dlg.turns && dlg.turns[this.loungeTurnIdx]) || null;

      sorted.forEach((act) => {
        const px = act.c * TILE;
        const py = act.r * TILE - 6;
        const walking = act.path && act.path.length > 0;
        const seated = !walking && act.c === act.home[0] && act.r === act.home[1];
        const typing = seated && (act.state === 'busy' || act.kind === 'human');

        drawPixelCharacter(ctx, px, py, 1, act.genes, {
          walking,
          seated,
          typing,
          carryingFolder: !!act.carryingFolder,
          tick: this.tick,
        });

        // Status dot & label pill below feet
        const isSel = this.selectedId === act.id || this.hoverAlias === act.alias;
        const badgeColor = act.kind === 'human'
          ? (HUMAN_ST_META[act.presence_status] || HUMAN_ST_META.office).dot
          : (STATE_COLORS[act.state] || STATE_COLORS.standby);

        ctx.font = 'bold 8px -apple-system, "PingFang SC", sans-serif';
        const lbl = act.alias;
        const lw = Math.ceil(ctx.measureText(lbl).width) + 12;
        const lx = Math.round(px + 8 - lw / 2);
        const ly = Math.round(py + 21);

        ctx.fillStyle = isSel ? '#1D1D1F' : 'rgba(255,255,255,0.92)';
        ctx.fillRect(lx, ly, lw, 10);
        ctx.strokeStyle = isSel ? '#0071E3' : 'rgba(0,0,0,0.14)';
        ctx.lineWidth = 0.7;
        ctx.strokeRect(lx, ly, lw, 10);

        ctx.fillStyle = badgeColor;
        ctx.fillRect(lx + 2, ly + 3, 4, 4);

        ctx.fillStyle = isSel ? '#FFFFFF' : '#1D1D1F';
        ctx.fillText(lbl, lx + 8, ly + 8);

        // Save screen-space hitbox for click/hover
        const sx = (px - vx) * scale + offX - 6;
        const sy = (py - vy) * scale + offY - 6;
        this._hitBoxes.push({
          x: sx,
          y: sy,
          w: 28 * scale,
          h: 36 * scale,
          actor: act,
        });

        // Draw lounge speech bubble only after arriving in lounge; approval badge on desk
        let bubbleText = '';
        if (act.inLounge && !walking && activeTurn && activeTurn.alias === act.alias) {
          bubbleText = activeTurn.text;
        } else if (act.state === 'approval' && !walking) {
          bubbleText = '待主理人拍板';
        }
        if (bubbleText) {
          ctx.font = '8px -apple-system, "PingFang SC", sans-serif';
          const lines = wrapLines(ctx, bubbleText, 92, 2);
          const bw = Math.min(104, Math.max(...lines.map(l => ctx.measureText(l).width)) + 10);
          const bh = lines.length * 10 + 6;
          const bx = Math.max(4, Math.min(PW - bw - 4, Math.round(px + 8 - bw / 2)));
          const by = Math.max(4, Math.round(py - bh - 4));
          ctx.fillStyle = 'rgba(255, 255, 255, 0.96)';
          ctx.fillRect(bx, by, bw, bh);
          ctx.strokeStyle = act.state === 'approval' ? '#FF9500' : 'rgba(0,0,0,0.18)';
          ctx.lineWidth = 0.8;
          ctx.strokeRect(bx, by, bw, bh);
          ctx.fillStyle = '#1D1D1F';
          lines.forEach((ln, idx) => ctx.fillText(ln, bx + 5, by + 11 + idx * 10));
        }
      });
    }

    _drawZoneLabels(ctx) {
      ctx.font = 'bold 9px -apple-system, "PingFang SC", sans-serif';
      Object.values(ZONES).forEach(z => {
        const tx = z.c1 * TILE + 2;
        const ty = z.r1 * TILE + 8;
        const w = ctx.measureText(z.label).width + 10;
        ctx.fillStyle = 'rgba(255,255,255,0.82)';
        ctx.fillRect(tx, ty - 8, w, 12);
        ctx.fillStyle = '#515154';
        ctx.fillText(z.label, tx + 5, ty + 1);
      });
    }
  }

  window.AOC_PIXEL_OFFICE = {
    PixelOfficeStage,
    renderPortrait,
    HUMAN_ST_META,
  };
})();
