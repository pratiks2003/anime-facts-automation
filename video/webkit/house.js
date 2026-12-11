// Senpai Secrets scene kit (video/webkit/house.js). The Edit Director agent writes a scene with it; the pipeline
// records the page frame by frame (video/web_scene.py), calling House.seek(t) for every frame (t = seconds from the
// start of the scene). Everything must be a pure function of t: no timers, no Date.now, no Math.random.
// The page gets window.SCENE = {duration, words:[{w,s,e}], band:{top,bottom}, eyes:"bottom-left"|..., pics:{id:{src,w,h,focus:[x,y],about}}}.
(function () {
  const W = 1080, H = 1920, SVGNS = 'http://www.w3.org/2000/svg';
  const S = window.SCENE || { duration: 5, words: [], band: { top: 1200, bottom: 1470 }, eyes: 'bottom-left', pics: {} };
  const tracks = [];
  const clamp = (x) => Math.min(1, Math.max(0, x));
  const ease = {
    linear: (x) => clamp(x), smooth: (x) => { x = clamp(x); return x * x * (3 - 2 * x); },
    out: (x) => { x = clamp(x); return 1 - Math.pow(1 - x, 3); }, in: (x) => { x = clamp(x); return x * x * x; },
    back: (x) => { x = clamp(x); const c = 1.7; return 1 + (c + 1) * Math.pow(x - 1, 3) + c * Math.pow(x - 1, 2); },
  };
  const norm = (w) => String(w).toLowerCase().replace(/[^a-z0-9']/g, '');
  const stage = () => document.getElementById('stage');
  const px = (v) => v + 'px';

  // ------------------------------------------------------------------ layout: slots from the caption band
  function regions() {
    const top = { x: 40, y: 40, w: W - 80, h: Math.max(0, S.band.top - 70) };
    const bot = { x: 40, y: S.band.bottom + 30, w: W - 80, h: Math.max(0, H - S.band.bottom - 70) };
    if (String(S.eyes).startsWith('bottom')) bot.h = Math.max(0, bot.h - 0);  // eyes sit in a corner: see lower-* slots
    return { top, bot };
  }
  function slots() {
    const { top, bot } = regions(), main = top.h >= bot.h ? top : bot, g = 30;
    const half = (r, side) => ({ x: side ? r.x + (r.w + g) / 2 : r.x, y: r.y, w: (r.w - g) / 2, h: r.h });
    const quart = (r, col, row) => ({ x: r.x + col * (r.w + g) / 2, y: r.y + row * (r.h + g) / 2, w: (r.w - g) / 2, h: (r.h - g) / 2 });
    const eyeSide = String(S.eyes).endsWith('left') ? 0 : 1, eyesLow = String(S.eyes).startsWith('bottom');
    const lowerFree = eyesLow ? { x: eyeSide ? bot.x : bot.x + 340, y: bot.y, w: bot.w - 340, h: bot.h } : bot;
    return {
      full: { x: 0, y: 0, w: W, h: H }, hero: main, upper: top, lower: lowerFree,
      center: { x: main.x + main.w * 0.12, y: main.y + main.h * 0.08, w: main.w * 0.76, h: main.h * 0.84 },
      left: half(main, 0), right: half(main, 1),
      'top-left': quart(main, 0, 0), 'top-right': quart(main, 1, 0), 'bottom-left': quart(main, 0, 1), 'bottom-right': quart(main, 1, 1),
      'upper-left': half(top, 0), 'upper-right': half(top, 1), 'lower-left': half(lowerFree, 0), 'lower-right': half(lowerFree, 1),
    };
  }
  function boxOf(o) {
    if (o.box) return o.box;
    if (o.slot) { const b = slots()[o.slot]; if (!b) throw new Error('House: unknown slot ' + o.slot + ' (use ' + Object.keys(slots()).join(', ') + ')'); return b; }
    if ('x' in o && 'w' in o) return { x: o.x, y: o.y, w: o.w, h: o.h };
    return slots().hero;
  }

  const House = {
    W, H, ease, scene: S, words: S.words || [], duration: S.duration || 5,
    // when a word is spoken: at('assassin'), at('kief#2') (2nd time), at('kief', 'end'); numbers pass through
    at(x, edge) {
      if (typeof x === 'number') return x;
      if (x === undefined || x === null) return 0;
      let [w, n] = String(x).split('#'); n = parseInt(n || '1', 10); let seen = 0;
      for (const o of this.words) if (norm(o.w) === norm(w) && ++seen === n) return edge === 'end' ? o.e : o.s;
      throw new Error('House.at: "' + x + '" is not a word of this scene\'s narration');
    },
    slot(name) { return boxOf({ slot: name }); },
    // n boxes that share an area evenly (rows x columns picked to fit): grid(3), grid(4, 'lower'), grid(2, {x,y,w,h})
    grid(n, area = 'hero', gap = 30) {
      const r = typeof area === 'string' ? boxOf({ slot: area }) : area;
      let best = null;
      for (let c = 1; c <= n; c++) { const rows = Math.ceil(n / c), w = (r.w - gap * (c - 1)) / c, h = (r.h - gap * (rows - 1)) / rows;
        const score = Math.min(w, h * 0.85); if (!best || score > best.s) best = { s: score, c, rows, w, h }; }
      const out = [];
      for (let i = 0; i < n; i++) { const row = Math.floor(i / best.c), col = i % best.c;
        const inRow = Math.min(best.c, n - row * best.c), off = (r.w - inRow * best.w - (inRow - 1) * gap) / 2;
        out.push({ x: r.x + off + col * (best.w + gap), y: r.y + row * (best.h + gap), w: best.w, h: best.h }); }
      return out;
    },
    slots() { return slots(); },
    track(fn) { tracks.push(fn); return fn; },
    noise(i) { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); },

    // ---------------------------------------------------------------- appear / disappear
    show(el, { at = 0, until, how = 'fade', dur } = {}) {
      const t0 = this.at(at), t1 = until === undefined ? Infinity : this.at(until);
      dur = dur || (how === 'cut' ? 0.001 : how === 'fade' ? 0.3 : 0.38);
      const base = el.style.transform || '';
      el.style.opacity = 0;
      return this.track((t) => {
        const p = (t - t0) / dur, out = clamp((t - t1) / 0.25);
        if (p < 0 || out >= 1) { el.style.opacity = 0; return; }
        let tr = '', op = 1;
        if (how === 'fade') op = ease.smooth(p);
        if (how === 'drop') { tr = `scale(${1.25 - 0.25 * ease.back(p)})`; op = clamp(p * 2.5); }
        if (how === 'pop') { tr = `scale(${0.2 + 0.8 * ease.back(p)})`; op = clamp(p * 3); }
        if (how === 'slide-left') tr = `translateX(${-1200 * (1 - ease.out(p))}px)`;
        if (how === 'slide-right') tr = `translateX(${1200 * (1 - ease.out(p))}px)`;
        if (how === 'slide-up') tr = `translateY(${900 * (1 - ease.out(p))}px)`;
        el.style.opacity = op * (1 - out);
        el.style.transform = `${tr} ${base}`.trim();
        el.dataset.moving = p < 1 || out > 0 ? '1' : '';
      });
    },
    hide(el, { at }) { const t1 = this.at(at); return this.track((t) => { if (t >= t1) el.style.visibility = 'hidden'; else el.style.visibility = ''; }); },

    // ---------------------------------------------------------------- backgrounds
    background(kind = 'dark', { pic, at = 0, until, how = 'cut' } = {}) {
      const d = document.createElement('div'); d.className = 'bg bg-' + kind;
      if (kind === 'picture' || kind === 'blur') {
        const p = S.pics[pic]; if (!p) throw new Error('House.background: unknown picture ' + pic);
        const im = document.createElement('img'); im.src = p.src;
        im.style.objectPosition = `${(p.focus || [0.5, 0.4])[0] * 100}% ${(p.focus || [0.5, 0.4])[1] * 100}%`; d.appendChild(im);
      }
      stage().prepend(d);
      if (at !== 0 || until !== undefined || how !== 'cut') this.show(d, { at, until, how });
      return d;
    },

    // ---------------------------------------------------------------- photos
    // photo(picId, {slot|box, frame:'plain'|'polaroid'|'circle'|'panel'|'torn', label, tag, fit:'auto'|'cover'|'contain',
    //               rotate, at, until, how, zoom, pin})
    photo(id, o = {}) {
      const p = S.pics[id]; if (!p) throw new Error('House.photo: unknown picture ' + id + ' (have ' + Object.keys(S.pics).join(', ') + ')');
      const frame = o.frame || 'plain', b = { ...boxOf(o) };
      const labelH = frame === 'polaroid' ? Math.max(70, b.h * 0.14) : 0;
      const imgArea = { w: frame === 'polaroid' ? b.w * 0.92 : b.w, h: b.h - labelH - (frame === 'polaroid' ? b.w * 0.04 : 0) };
      // 'auto': fill the box when the picture's shape is close, else shrink the box to the picture's shape (no bad crops)
      const pa = (p.w || 1) / (p.h || 1), ba = imgArea.w / Math.max(1, imgArea.h);
      let fit = o.fit || 'auto';
      if (frame === 'circle') fit = 'cover';
      if (fit === 'auto') fit = Math.abs(Math.log(pa / ba)) < 0.15 ? 'cover' : 'contain';
      if (fit === 'contain') {
        let w = imgArea.w, h = imgArea.w / pa; if (h > imgArea.h) { h = imgArea.h; w = h * pa; }
        const scaleW = (w + (b.w - imgArea.w)) / b.w;
        const nw = frame === 'polaroid' ? w / 0.92 : w, nh = h + labelH + (frame === 'polaroid' ? nw * 0.04 : 0);
        b.x += (b.w - nw) / 2; b.y += (b.h - nh) / 2; b.w = nw; b.h = nh; void scaleW;
      }
      if (frame === 'circle') { const s = Math.min(b.w, b.h); b.x += (b.w - s) / 2; b.y += (b.h - s) / 2; b.w = b.h = s; }
      const el = document.createElement('div'); el.className = 'photo ' + frame;
      Object.assign(el.style, { left: px(b.x), top: px(b.y), width: px(b.w), height: px(b.h) });
      if (o.rotate) el.style.transform = `rotate(${o.rotate}deg)`;
      const im = document.createElement('div'); im.className = 'img';
      const f = p.focus || [0.5, 0.4];
      Object.assign(im.style, { backgroundImage: `url("${p.src}")`, backgroundPosition: `${f[0] * 100}% ${f[1] * 100}%` });
      if (frame === 'polaroid') { im.style.height = px(b.h - labelH - b.w * 0.04); }
      el.appendChild(im);
      if (frame === 'polaroid' && o.label) { const s = document.createElement('div'); s.className = 'label'; s.textContent = o.label;
        s.style.fontSize = px(Math.min(56, labelH * 0.55)); s.style.height = px(labelH); s.style.lineHeight = px(labelH); el.appendChild(s); }
      if (o.tag) { const s = document.createElement('div'); s.className = 'tag'; s.textContent = o.tag; el.appendChild(s); }
      stage().appendChild(el);
      el.dataset.box = JSON.stringify(b); el.dataset.pic = id; el.dataset.focus = JSON.stringify(f);
      this.show(el, { at: o.at || 0, until: o.until, how: o.how || 'drop' });
      if (o.zoom) {  // slow push-in on the face while it is on screen
        const t0 = this.at(o.at || 0), t1 = o.until === undefined ? this.duration : this.at(o.until);
        im.style.transformOrigin = `${f[0] * 100}% ${f[1] * 100}%`;
        this.track((t) => { im.style.transform = `scale(${1 + (o.zoom - 1) * ease.smooth((t - t0) / Math.max(0.5, t1 - t0))})`; });
      }
      if (o.pin) this.pin(el, { at: o.at || 0 });
      return el;
    },
    box(el) { return JSON.parse(el.dataset.box || 'null') || { x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight }; },
    pinPoint(el) { if ('x' in el && !(el instanceof Element)) return el; const b = this.box(el); return { x: b.x + b.w / 2, y: b.y + 22 }; },
    pin(el, { at = 0 } = {}) {
      const p = this.pinPoint(el), d = document.createElement('div'); d.className = 'pin';
      d.style.left = px(p.x - 15); d.style.top = px(p.y - 15); stage().appendChild(d);
      const t0 = this.at(at) + 0.3; this._pins.push({ d, el: el instanceof Element ? el : null, t0 }); return d;
    },

    // ---------------------------------------------------------------- ink: strings, circles, arrows, underline
    _svg(back) {
      const key = back ? '_inkBack' : '_ink';
      if (!this[key] || !this[key].isConnected) { const s = document.createElementNS(SVGNS, 'svg'); s.setAttribute('class', back ? 'ink back' : 'ink');
        s.setAttribute('width', W); s.setAttribute('height', H); stage().appendChild(s); this[key] = s; }
      return this[key];
    },
    _draw(d, { at, dur = 0.6, color = '#ff46aa', width = 12, until, back = false } = {}) {
      const p = document.createElementNS(SVGNS, 'path'); p.setAttribute('d', d); p.setAttribute('fill', 'none');
      p.setAttribute('stroke', color); p.setAttribute('stroke-width', width); p.setAttribute('stroke-linecap', 'round');
      p.setAttribute('stroke-linejoin', 'round'); this._svg(back).appendChild(p);
      const L = p.getTotalLength(), t0 = this.at(at), t1 = until === undefined ? Infinity : this.at(until);
      p.style.strokeDasharray = L;
      this.track((t) => { p.style.strokeDashoffset = L * (1 - ease.smooth((t - t0) / dur)); p.style.opacity = t >= t0 && t < t1 ? 1 : 0; });
      return p;
    },
    // the middle of the side of a photo that faces a point (strings leave a card on the side facing the other card)
    edgePoint(el, toward) {
      const b = this.box(el), cx = b.x + b.w / 2, cy = b.y + b.h / 2, dx = toward.x - cx, dy = toward.y - cy;
      if (Math.abs(dx) / b.w > Math.abs(dy) / b.h) return { x: dx > 0 ? b.x + b.w - 8 : b.x + 8, y: cy };
      return { x: cx, y: dy > 0 ? b.y + b.h - 8 : b.y + 8 };
    },
    string(a, b, o = {}) {
      const isEl = (v) => v instanceof Element, ca = (v) => { const r = this.box(v); return { x: r.x + r.w / 2, y: r.y + r.h / 2 }; };
      let A = this.pinPoint(a), B = this.pinPoint(b);
      if (isEl(a) && isEl(b)) {  // pinned at the facing sides, with a pin at each end, so it is clear what links to what
        A = this.edgePoint(a, ca(b)); B = this.edgePoint(b, ca(a));
        for (const [pt, el] of [[A, a], [B, b]]) { const d = document.createElement('div'); d.className = 'pin'; d.style.left = px(pt.x - 15); d.style.top = px(pt.y - 15);
          stage().appendChild(d); this._pins.push({ d, el, t0: this.at(o.at || 0) }); }
      }
      const mx = (A.x + B.x) / 2, my = (A.y + B.y) / 2 + 30;
      return this._draw(`M${A.x},${A.y} Q${mx},${my} ${B.x},${B.y}`, { color: '#cd1622', width: 5, back: true, ...o });
    },
    circle(target, o = {}) {
      const b = target instanceof Element ? this.box(target) : target, pad = o.pad || 0.92;
      const c = { x: b.x + b.w / 2, y: b.y + b.h * 0.47, rx: b.w / 2 * pad, ry: b.h / 2 * pad * 0.88 };
      let d = '';
      for (let i = 0; i <= 220; i++) { const u = (i / 220) * Math.PI * 2 * 1.12 - 2.2, wob = 1 + 0.05 * Math.sin(u * 3.1);
        d += (i ? 'L' : 'M') + (c.x + c.rx * wob * Math.cos(u)).toFixed(1) + ',' + (c.y + c.ry * wob * Math.sin(u) - 70 * i / 220).toFixed(1); }
      return this._draw(d, { dur: 0.7, width: 13, ...o });
    },
    arrow(a, b, o = {}) {
      const A = this.pinPoint(a), B = 'x' in b && !(b instanceof Element) ? b : this.pinPoint(b);
      const ang = Math.atan2(B.y - A.y, B.x - A.x), h = 36;
      const d = `M${A.x},${A.y} Q${(A.x + B.x) / 2 + 30},${(A.y + B.y) / 2 - 30} ${B.x},${B.y} M${B.x - h * Math.cos(ang - 0.5)},${B.y - h * Math.sin(ang - 0.5)} L${B.x},${B.y} L${B.x - h * Math.cos(ang + 0.5)},${B.y - h * Math.sin(ang + 0.5)}`;
      return this._draw(d, { dur: 0.45, width: 11, ...o });
    },
    underline(target, o = {}) {
      const b = target instanceof Element ? this.box(target) : target;
      return this._draw(`M${b.x},${b.y + b.h + 10} Q${b.x + b.w / 2},${b.y + b.h + 26} ${b.x + b.w},${b.y + b.h + 6}`, { dur: 0.4, width: 10, ...o });
    },

    // ---------------------------------------------------------------- words on screen
    // text(content, {style:'marker'|'impact'|'label'|'typed', slot|box|x,y, size, color, rotate, at, until, how:'write'|'type'|'pop'|'fade'|'cut'|'scramble'})
    text(content, o = {}) {
      const d = document.createElement('div'); d.className = 'text ' + (o.style || 'marker'); d.textContent = content;
      d.style.fontSize = px(o.size || 64); if (o.color) d.style.color = o.color;
      let x, y, maxW = o.maxWidth || 1000, maxH = o.maxHeight || 1800;
      if ('x' in o) { x = o.x; y = o.y; } else { const b = boxOf(o); x = b.x + b.w / 2; y = b.y + b.h / 2; maxW = o.maxWidth || b.w; maxH = o.maxHeight || b.h; }
      d.style.left = px(x); d.style.top = px(y);
      const rot = o.rotate || 0;
      d.style.transform = `translate(-50%,-50%) rotate(${rot}deg)`;
      stage().appendChild(d);
      // never wider than its slot (or the screen): shrink the type until it fits
      const fit = Math.min(1, maxW / Math.max(1, d.offsetWidth), maxH / Math.max(1, d.offsetHeight));
      if (fit < 1) d.style.fontSize = px(Math.floor((o.size || 64) * fit * 0.97));
      x = Math.min(W - 20 - d.offsetWidth / 2, Math.max(20 + d.offsetWidth / 2, x)); d.style.left = px(x);
      const how = o.how || (o.style === 'marker' ? 'write' : o.style === 'typed' ? 'type' : 'pop');
      const t0 = this.at(o.at || 0), t1 = o.until === undefined ? Infinity : this.at(o.until);
      const dur = o.dur || (how === 'write' ? 0.7 : how === 'type' ? Math.min(1.4, content.length * 0.045) : how === 'scramble' ? 0.35 : 0.25);
      const glyphs = 'ABCDEFGHJKLMNPQRSTUVWXYZ#%&@';
      this.track((t) => {
        const p = (t - t0) / dur, gone = t >= t1;
        d.dataset.moving = p >= 0 && p < 1 && !gone ? '1' : '';  // still typing / writing / popping in
        d.style.opacity = p < 0 || gone ? 0 : 1;
        if (p < 0 || gone) return;
        if (how === 'write') d.style.clipPath = `inset(0 ${100 - ease.smooth(p) * 100}% 0 0)`;
        else if (how === 'type') d.textContent = content.slice(0, Math.ceil(content.length * clamp(p)));
        else if (how === 'scramble') d.textContent = p >= 1 ? content : content.split('').map((c, i) => (c === ' ' || i / content.length < p) ? c : glyphs[Math.floor(House.noise(i + Math.floor(t * 20)) * glyphs.length)]).join('');
        else if (how === 'pop') d.style.transform = `translate(-50%,-50%) rotate(${rot}deg) scale(${0.3 + 0.7 * ease.back(p)})`;
        else if (how === 'fade') d.style.opacity = ease.smooth(p);
      });
      return d;
    },
    // a rubber stamp slammed onto a photo (or x/y): returns the element
    stamp(content, o = {}) {
      const d = document.createElement('div'); d.className = 'stamp'; d.textContent = content; d.style.fontSize = px(o.size || 96);
      let x = o.x, y = o.y;
      if (o.on) { const b = this.box(o.on); x = b.x + b.w * (o.ox === undefined ? 0.5 : o.ox); y = b.y + b.h * (o.oy === undefined ? 0.72 : o.oy); }
      d.style.left = px(x); d.style.top = px(y);
      if (o.color) { d.style.color = o.color; d.style.borderColor = o.color; }
      stage().appendChild(d);
      const t0 = this.at(o.at || 0), t1 = o.until === undefined ? Infinity : this.at(o.until), rot = o.rotate === undefined ? -12 : o.rotate;
      this.shake({ at: t0 + 0.12, dur: 0.25, amount: 12 });
      this.track((t) => { const p = clamp((t - t0) / 0.16);
        d.style.opacity = t >= t0 && t < t1 ? 0.55 + 0.4 * p : 0;
        d.dataset.moving = p < 1 ? '1' : '';
        d.style.transform = `translate(-50%,-50%) rotate(${rot}deg) scale(${1.9 - 0.9 * p})`; });
      return d;
    },

    // ---------------------------------------------------------------- camera (the whole stage)
    _cam: [], _shakes: [], _punches: [], _pins: [],
    // keys: [{at, zoom, x, y}] - zoom about the screen point (x, y); default point = centre of the hero slot
    camera(keys) { const h = slots().hero; this._cam = keys.map((k) => ({ x: h.x + h.w / 2, y: h.y + h.h / 2, zoom: 1, ...k, t: this.at(k.at) })).sort((a, b) => a.t - b.t); return this; },
    shake({ at, dur = 0.3, amount = 12 }) { this._shakes.push({ t: this.at(at), dur, amount }); return this; },
    punch({ at, amount = 0.08, dur = 0.28 }) { this._punches.push({ t: this.at(at), amount, dur }); return this; },
    flash({ at, color = '#fff', dur = 0.25, strength = 0.8 }) {
      const d = document.createElement('div'); d.className = 'flash'; d.style.background = color; document.getElementById('viewport').appendChild(d);
      const t0 = this.at(at); return this.track((t) => { const p = (t - t0) / dur; d.style.opacity = p < 0 || p > 1 ? 0 : strength * (1 - p); });
    },
    _applyCamera(t) {
      const st = stage(); if (!st) return;
      let c = { x: W / 2, y: H / 2, zoom: 1 };
      const K = this._cam;
      if (K.length) {
        c = K[0];
        if (t >= K[K.length - 1].t) c = K[K.length - 1];
        else for (let i = 0; i < K.length - 1; i++) if (t >= K[i].t && t < K[i + 1].t) {
          const k = ease.smooth((t - K[i].t) / (K[i + 1].t - K[i].t));
          c = { x: K[i].x + (K[i + 1].x - K[i].x) * k, y: K[i].y + (K[i + 1].y - K[i].y) * k, zoom: K[i].zoom + (K[i + 1].zoom - K[i].zoom) * k }; break; }
      }
      let z = c.zoom;
      if (!this._calm) for (const p of this._punches) { const u = (t - p.t) / p.dur; if (u >= 0 && u < 1) z *= 1 + p.amount * Math.sin(Math.PI * u); }
      let jx = 0, jy = 0;
      if (!this._calm) for (const s of this._shakes) { const p = (t - s.t) / s.dur; if (p >= 0 && p < 1) { const a = s.amount * (1 - p); jx += a * Math.sin(t * 91.7); jy += a * Math.cos(t * 77.3); } }
      st.style.transform = `translate(${c.x - c.x * z + jx}px, ${c.y - c.y * z + jy}px) scale(${z})`;
    },


    // ---------------------------------------------------------------- self-check (the pipeline calls this after seek)
    // Measures what is on screen at time t and returns plain-language problems: things in the caption band or Senpai's
    // corner, faces covered, text too small or off screen, an unfinished (mostly empty) screen.
    eyesBox() {
      const e = String(S.eyes || 'bottom-left'), left = e.endsWith('left'), top = e.startsWith('top');
      return { x: left ? 0 : W - 380, y: top ? 100 : 1510, w: 380, h: 300 };
    },
    audit(t) {
      this._calm = true; this._applyCamera(t);
      try { return this._audit(t); } finally { this._calm = false; this._applyCamera(t); }
    },
    _audit(t) {
      const out = [], vis = [], band = { x: 0, y: S.band.top, w: W, h: S.band.bottom - S.band.top }, eyes = this.eyesBox();
      const area = (r) => Math.max(0, r.w) * Math.max(0, r.h);
      const inter = (a, b) => area({ w: Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x), h: Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y) });
      const shown = (el) => { for (let n = el; n && n.id !== 'stage'; n = n.parentElement) { const cs = getComputedStyle(n);
        if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) < 0.15) return false; } return true; };
      const name = (el) => el.classList.contains('photo') ? 'photo ' + el.dataset.pic : el.classList.contains('stamp') ? 'stamp "' + el.textContent + '"'
        : el.classList.contains('text') ? 'text "' + el.textContent.slice(0, 24) + '"' : el.classList.contains('card') ? 'panel' : (el.tagName || 'element').toLowerCase();
      const rectOf = (el) => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; };
      const items = [...document.querySelectorAll('#stage .photo, #stage .text, #stage .stamp, #stage .tag, #stage .card')].filter(shown);
      const moving = (el) => el.dataset.moving === '1' || (el.parentElement && el.parentElement.dataset.moving === '1');
      for (const el of items) {
        const r = rectOf(el); if (r.w < 2 || r.h < 2) continue; vis.push({ el, r });
        if (el.dataset.moving === '1' || (el.parentElement && el.parentElement.dataset.moving === '1')) continue;  // judged once it lands
        const n = name(el), b = inter(r, band), k = inter(r, eyes);
        if (b > 0.04 * area(r) && b > 1500 && !el.classList.contains('tag')) out.push(`${n} reaches into the caption band (y ${S.band.top}-${S.band.bottom})`);
        if (k > 0.04 * area(r) && k > 1500) out.push(`${n} is inside Senpai's ${S.eyes} corner (x ${eyes.x}-${eyes.x + eyes.w}, y ${eyes.y}-${eyes.y + eyes.h})`);
        const off = Math.max(0, -r.x, -r.y, r.x + r.w - W, r.y + r.h - H);
        if (off > 25) out.push(`${n} is cut off by the screen edge by ${Math.round(off)}px`);
        if (el.classList.contains('text') && parseFloat(getComputedStyle(el).fontSize) < 54 && el.textContent.trim().length > 2)
          out.push(`${n} is too small to read on a phone (${Math.round(parseFloat(getComputedStyle(el).fontSize))}px, use at least 54px)`);
      }
      const nPhotos = vis.filter((v) => v.el.classList.contains('photo')).length;
      if (nPhotos > 4) out.push(`${nPhotos} photos on screen at once (at most 4): each is too small to read`);
      // faces: a photo's face point covered by text, a stamp, ink, or a photo placed over it
      const photos = vis.filter((v) => v.el.classList.contains('photo'));
      const all = [...document.querySelectorAll('#stage *')];
      for (const ph of photos) {
        const im = ph.el.querySelector('.img'); if (!im) continue;
        const ir = rectOf(im), f = JSON.parse(ph.el.dataset.focus || '[0.5,0.4]');
        const face = { x: ir.x + ir.w * f[0] - ir.w * 0.16, y: ir.y + ir.h * f[1] - ir.h * 0.14, w: ir.w * 0.32, h: ir.h * 0.28 };
        for (const v of vis) {
          if (v.el === ph.el || ph.el.contains(v.el) || v.el.classList.contains('tag')) continue;
          if (v.el.classList.contains('card') || moving(v.el) || moving(ph.el)) continue;  // panels sit under photos; motion is judged once it lands
          const over = v.el.classList.contains('photo') ? all.indexOf(v.el) > all.indexOf(ph.el) : true;
          if (over && inter(v.r, face) > 0.18 * area(face)) out.push(`${name(v.el)} covers the face in photo ${ph.el.dataset.pic}`);
        }
        for (const p of document.querySelectorAll('#stage svg.ink:not(.back) path')) {
          if (parseFloat(getComputedStyle(p).opacity) < 0.15) continue;
          const L = p.getTotalLength(); let hits = 0;
          for (let i = 0; i <= 40; i++) { const q = p.getPointAtLength(L * i / 40);
            if (q.x > face.x && q.x < face.x + face.w && q.y > face.y && q.y < face.y + face.h) hits++; }
          if (hits >= 5) { out.push(`a drawn line (string/circle/arrow) crosses the face in photo ${ph.el.dataset.pic}`); break; }
        }
      }
      // an unfinished screen: share of the usable screen (outside band and corner) covered by photos or text
      let used = 0, total = 0; const half = { above: [0, 0], below: [0, 0] };
      for (let y = 20; y < H; y += 40) for (let x = 20; x < W; x += 40) {
        if (y >= S.band.top && y <= S.band.bottom) continue;
        if (x >= eyes.x && x <= eyes.x + eyes.w && y >= eyes.y && y <= eyes.y + eyes.h) continue;
        const hit = vis.some((v) => x >= v.r.x && x <= v.r.x + v.r.w && y >= v.r.y && y <= v.r.y + v.r.h), side = half[y < S.band.top ? 'above' : 'below'];
        total++; side[1]++; if (hit) { used++; side[0]++; }
      }
      const bgAny = [...document.querySelectorAll('#stage .bg-picture, #stage .bg-blur')].some(shown);
      if (!bgAny && t > 0.6) for (const [k, [u, n]] of Object.entries(half))
        if (n > 40 && u / n < 0.2) out.push(`the area ${k} the captions is empty (${Math.round(100 * u / n)}% used): put a photo, text or a picture background there`);
      const bgPic = [...document.querySelectorAll('#stage .bg-picture, #stage .bg-blur')].some(shown);
      if (!bgPic && !vis.length) out.push('the screen is empty: show something from the first frame (a photo or a picture background at 0)');
      else if (!bgPic && t > 0.6 && used / Math.max(1, total) < 0.4)
        out.push(`only ${Math.round(100 * used / Math.max(1, total))}% of the free screen is used: the frame looks empty (fill it: bigger photos, House.grid, a picture background)`);
      return [...new Set(out)];
    },

    // A text picture of the screen at time t (at rest, camera calm), for a designer who cannot see the frames:
    // 12 x 20 cells of 90 x 96 px. Letters = the element covering the cell centre (legend below), '=' caption band,
    // '@' Senpai's corner, '.' empty (',' empty but a picture/blur background is showing).
    map(t) {
      this._calm = true; this._applyCamera(t);
      try { return this._map(t); } finally { this._calm = false; this._applyCamera(t); }
    },
    _map(t) {
      const eyes = this.eyesBox(), CW = 90, CH = 96;
      const shown = (el) => { for (let n = el; n && n.id !== 'stage'; n = n.parentElement) { const cs = getComputedStyle(n);
        if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) < 0.15) return false; } return true; };
      const items = [...document.querySelectorAll('#stage .card, #stage .photo, #stage .text, #stage .stamp')].filter(shown).map((el) => {
        const r = el.getBoundingClientRect(); return { el, r: { x: r.left, y: r.top, w: r.width, h: r.height } };
      }).filter((v) => v.r.w >= 2 && v.r.h >= 2);
      const letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', legend = [];
      items.forEach((v, i) => {
        v.c = letters[i % 26]; const el = v.el, r = v.r;
        const what = el.classList.contains('card') ? 'panel' : el.classList.contains('photo') ? 'photo ' + el.dataset.pic : el.classList.contains('stamp') ? 'stamp "' + el.textContent.trim().slice(0, 20) + '"'
          : 'text "' + el.textContent.trim().slice(0, 24) + '"';
        legend.push(`${v.c} = ${what} (x ${Math.round(r.x)}-${Math.round(r.x + r.w)}, y ${Math.round(r.y)}-${Math.round(r.y + r.h)})`);
      });
      const bg = [...document.querySelectorAll('#stage .bg-picture, #stage .bg-blur')].some(shown);
      const rows = [];
      for (let ry = 0; ry < Math.ceil(H / CH); ry++) {
        let line = ''; const y = ry * CH + CH / 2;
        for (let cx = 0; cx < Math.ceil(W / CW); cx++) {
          const x = cx * CW + CW / 2;
          let ch = bg ? ',' : '.';
          for (const v of items) if (x >= v.r.x && x <= v.r.x + v.r.w && y >= v.r.y && y <= v.r.y + v.r.h) ch = v.c;  // topmost wins
          if (ch === '.' || ch === ',') {
            if (y >= S.band.top && y <= S.band.bottom) ch = '=';
            else if (x >= eyes.x && x <= eyes.x + eyes.w && y >= eyes.y && y <= eyes.y + eyes.h) ch = '@';
          }
          line += ch;
        }
        rows.push(String(ry * CH).padStart(4) + ' ' + line);
      }
      return `screen at t=${t.toFixed(2)}s (cells 90x96 px, y on the left):\n` + rows.join('\n') +
        '\n' + (legend.length ? legend.join('\n') : 'nothing on screen') + `\n= caption band, @ Senpai's corner, . empty${bg ? ", , empty over the background picture" : ''}`;
    },

    seek(t) {
      this.t = t; for (const f of tracks) f(t);
      for (const p of this._pins) {  // a pin lives and dies with its photo (after every track ran this frame)
        let on = t >= p.t0;
        for (let n = p.el; on && n && n.id !== 'stage'; n = n.parentElement) { const cs = n.style;
          if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity || '1') < 0.5) on = false; }
        p.d.style.opacity = on ? 1 : 0;
      }
      this._applyCamera(t);
    },
  };
  window.House = House;
})();
