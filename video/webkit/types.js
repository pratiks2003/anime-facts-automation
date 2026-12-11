// Senpai Secrets scene types (video/webkit/types.js), loaded after house.js. A scene type is a finished, safe design:
// the Edit Director agent picks one and fills a short brief - House.use('board', {...}) - and the type owns the layout
// (both halves filled from the first frame, the caption band and Senpai's corner kept clear, no text over faces) and
// the motion (flips, stamps, strings, counters, slams). The agent can add its own House code after House.use, or skip
// types and write a whole scene itself. House.catalogue() lists every type with its fields and limits.
// Every "at" accepts a spoken word ("natasha", "kief#2") or seconds. A brief that breaks a limit fails with a plain
// message naming the field, so the agent can fix it.
(function () {
  const H = window.House, S = H.scene, W = 1080, G = 30;
  const types = {}, catalogue = [], pending = [];
  const stage = () => document.getElementById('stage');
  const px = (v) => v + 'px';
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const ease = H.ease;
  const div = (cls, parent) => { const d = document.createElement('div'); d.className = cls; (parent || stage()).appendChild(d); return d; };
  const place = (d, r) => { Object.assign(d.style, { left: px(r.x), top: px(r.y), width: px(r.w), height: px(r.h) }); return d; };
  const inset = (r, a, b = a) => ({ x: r.x + a, y: r.y + b, w: Math.max(0, r.w - 2 * a), h: Math.max(0, r.h - 2 * b) });
  const rows = (r, n, gap = 16) => { const h = (r.h - gap * (n - 1)) / n; return Array.from({ length: n }, (_, i) => ({ x: r.x, y: r.y + i * (h + gap), w: r.w, h })); };
  const cols = (r, n, gap = 24) => { const w = (r.w - gap * (n - 1)) / n; return Array.from({ length: n }, (_, i) => ({ x: r.x + i * (w + gap), y: r.y, w, h: r.h })); };
  const fail = (ty, msg) => { throw new Error(`House.use('${ty}'): ${msg}`); };

  // fonts load lazily: ask for them now, so they are ready before the first frame builds the scene
  try { for (const f of ['100px Anton', '800 100px Poppins', '100px Marker']) document.fonts.load(f); } catch (e) { /* older engines */ }

  // ------------------------------------------------------------------ the free screen
  // up = above the captions, dn = below. In the zone that holds Senpai's corner, `main` is the biggest rectangle clear
  // of it and `side` the strip beside it. A = the bigger main area (the hero), B = the other one.
  function zones() {
    const b = S.band, E = H.eyesBox();
    const mk = (z) => {
      if (z.h < 60) return { zone: z, main: null, side: null };
      const ex0 = Math.max(z.x, E.x), ex1 = Math.min(z.x + z.w, E.x + E.w), ey0 = Math.max(z.y, E.y), ey1 = Math.min(z.y + z.h, E.y + E.h);
      if (ex1 <= ex0 || ey1 <= ey0) return { zone: z, main: z, side: null };
      const eLeft = E.x <= z.x + 1;
      const cx0 = eLeft ? ex1 + G : z.x, cx1 = eLeft ? z.x + z.w : ex0 - G;
      const above = { y0: z.y, y1: ey0 - G }, below = { y0: ey1 + G, y1: z.y + z.h };
      const rr = above.y1 - above.y0 >= below.y1 - below.y0 ? above : below;
      const rowsR = { x: z.x, y: rr.y0, w: z.w, h: rr.y1 - rr.y0 }, colsR = { x: cx0, y: z.y, w: cx1 - cx0, h: z.h };
      let main, side;
      if (rowsR.h >= 300 && rowsR.w * rowsR.h >= 0.9 * colsR.w * colsR.h) {
        main = rowsR; const y0 = rr === above ? ey0 : z.y, y1 = rr === above ? z.y + z.h : ey1;
        side = { x: cx0, y: y0, w: cx1 - cx0, h: y1 - y0 };
      } else {
        main = colsR; const x0 = eLeft ? z.x : ex0, x1 = eLeft ? ex1 : z.x + z.w;
        side = { x: x0, y: rr.y0, w: x1 - x0, h: rr.y1 - rr.y0 };
      }
      if (side.w < 250 || side.h < 200) side = null;
      return { zone: z, main, side };
    };
    const up = mk({ x: 40, y: 40, w: 1000, h: b.top - 70 }), dn = mk({ x: 40, y: b.bottom + 30, w: 1000, h: 1880 - b.bottom - 30 });
    const area = (r) => (r ? r.w * r.h : 0), aUp = area(up.main) >= area(dn.main);
    const [a, bb] = aUp ? [up, dn] : [dn, up];
    return { up, dn, A: a.main, As: a.side, B: bb.main, Bs: bb.side, aIsUp: aUp };
  }
  // n boxes: the first is the hero (A), the rest share B and the side strips (the biggest box is split when needed)
  function spread(n, Z) {
    const out = [Z.A]; if (n <= 1) return out;
    let pool = [Z.B, Z.Bs, Z.As].filter(Boolean).slice(0, n - 1);
    while (pool.length < n - 1) {
      pool.sort((p, q) => q.w * q.h - p.w * p.h); const big = pool.shift();
      pool.push(...H.grid(2, big, G));
    }
    return out.concat(pool);
  }

  // ------------------------------------------------------------------ brief checks
  const str = (ty, o, k, max, optional, path) => {
    const v = o ? o[k] : undefined, name = path || k;
    if (v === undefined || v === null || v === '') { if (optional) return ''; fail(ty, `"${name}" is required`); }
    const s = String(v).trim();
    if (s.length > max) fail(ty, `"${name}" is ${s.length} characters, at most ${max}: "${s}"`);
    return s;
  };
  const list = (ty, o, k, min, max) => {
    const v = o ? o[k] : undefined;
    if (!Array.isArray(v) || v.length < min || v.length > max) fail(ty, `"${k}" must be a list of ${min} to ${max} items`);
    return v;
  };
  const pic = (ty, id, path) => { if (!id || !S.pics[id]) fail(ty, `"${path}" must be one of the pictures (${Object.keys(S.pics).join(', ')}), got "${id}"`); return id; };
  const num = (ty, o, k, lo, hi, dflt, path) => {
    const v = o ? o[k] : undefined;
    if (v === undefined || v === null || v === '') { if (dflt !== undefined) return dflt; fail(ty, `"${path || k}" is required`); }
    const n = Number(v); if (!isFinite(n) || n < lo || n > hi) fail(ty, `"${path || k}" must be a number from ${lo} to ${hi}`);
    return n;
  };
  const when = (x, dflt) => (x === undefined || x === null || x === '' ? dflt : H.at(x));

  // ------------------------------------------------------------------ text that always fits (or a clear error)
  function measure(content, cls, size) {
    const d = div('text ' + cls); d.style.fontSize = px(size); d.style.visibility = 'hidden'; d.textContent = content;
    const r = { w: d.offsetWidth, h: d.offsetHeight }; d.remove(); return r;
  }
  function wrapText(s, n) {
    if (n === 1) return s;
    if (s.includes('\n')) return null;  // the writer chose the line breaks
    const words = s.split(/\s+/); if (words.length < n) return null;
    const target = s.length / n, lines = []; let cur = '';
    for (const w of words) {
      if (cur && cur.length + 1 + w.length > target * 1.12 && lines.length < n - 1) { lines.push(cur); cur = w; } else cur = cur ? cur + ' ' + w : w;
    }
    lines.push(cur); return lines.join('\n');
  }
  // text centred in r, as big as fits (up to o.max), wrapped to at most o.lines lines; under 54 px is an error
  function plan(content, r, o = {}) {
    const cls = o.cls || 'impact', maxLines = o.lines || 2, maxSize = o.max || 150;
    let best = null;
    for (let n = 1; n <= maxLines; n++) {
      const c = wrapText(content, n); if (c === null) continue;
      const m = measure(c, cls, 100), size = Math.floor(Math.min(maxSize, 100 * Math.min(r.w / Math.max(1, m.w), r.h / Math.max(1, m.h)) * 0.94));
      if (!best || size > best.size + 3) best = { c, size };
    }
    // check at the real size (padding and borders do not scale): step down until it truly fits
    if (best) { let m = measure(best.c, cls, best.size); while (best.size >= 54 && (m.w > r.w || m.h > r.h)) { best.size -= 2; m = measure(best.c, cls, best.size); } best.m = m; }
    return best;
  }
  function fit(ty, content, r, o = {}) {
    const cls = o.cls || 'impact', best = plan(content, r, o);
    if (!best || best.size < 54) fail(ty, `the text "${content}" does not fit its space at a readable size (it would be ${best ? best.size : 0}px, at least 54px): make it shorter`);
    const cx = o.align === 'left' ? null : r.x + r.w / 2;
    const d = H.text(best.c, { style: cls, x: cx === null ? r.x : cx, y: r.y + r.h / 2, size: best.size, at: o.at || 0, until: o.until, how: o.how || 'pop',
      color: o.color, maxWidth: r.w, maxHeight: r.h, rotate: o.rotate || 0, dur: o.dur });
    if (o.align === 'left') { d.style.left = px(r.x + d.offsetWidth / 2); }
    if (parseFloat(d.style.fontSize) < 54) fail(ty, `the text "${content}" is too long for its space: make it shorter`);
    return d;
  }
  // a dark (or paper/glass) panel with text inside: a zone never looks empty
  function panel(r, kind = 'dark', o = {}) { const d = place(div('card ' + kind), r); if (o.at !== undefined) H.show(d, { at: o.at, how: o.how || 'fade' }); return d; }

  // ------------------------------------------------------------------ photos and what goes on them
  function photo(ty, id, r, o = {}) {
    return H.photo(id, { box: r, frame: o.frame || 'panel', fit: 'cover', at: o.at || 0, until: o.until, how: o.how || 'cut', zoom: o.zoom, rotate: o.rotate });
  }
  const focusOf = (ph) => JSON.parse(ph.dataset.focus || '[0.5,0.4]');
  function setPic(ph, id) {
    const p = S.pics[id], im = ph.querySelector('.img'), f = p.focus || [0.5, 0.4];
    if (ph.dataset.pic === id) return;
    im.style.backgroundImage = `url("${p.src}")`; im.style.backgroundPosition = `${f[0] * 100}% ${f[1] * 100}%`;
    ph.dataset.pic = id; ph.dataset.focus = JSON.stringify(f);
  }
  // where the face is on a photo (the same estimate the kit's checker uses)
  function faceRect(ph, f) {
    const b = H.box(ph); f = f || focusOf(ph);
    return { x: b.x + b.w * f[0] - b.w * 0.16, y: b.y + b.h * f[1] - b.h * 0.14, w: b.w * 0.32, h: b.h * 0.28 };
  }
  const overlap = (a, b) => Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
  // the first candidate box (inside the photo) whose text fits at a readable size without touching the face
  // texts and stamps already on screen (labels, stamps, bubbles): a new one never lands on them
  function taken() {
    return [...stage().querySelectorAll('.text, .stamp')].map((e) => { const r = e.getBoundingClientRect(); return { x: r.left - 10, y: r.top - 10, w: r.width + 20, h: r.height + 20 }; })
      .filter((r) => r.w > 22 && r.h > 22);
  }
  function clearSpot(ph, f, cands, content, o) {
    const face = faceRect(ph, f), fa = face.w * face.h, busy = taken();
    for (const r of cands) {
      const best = plan(content, r, o); if (!best || best.size < 54) continue;
      const m = best.m, real = { x: r.x + (r.w - m.w) / 2, y: r.y + (r.h - m.h) / 2, w: m.w, h: m.h };
      if (overlap(real, face) <= 0.05 * fa && !busy.some((q) => overlap(real, q) > 0)) return { r, best };
    }
    return null;
  }
  // a label strip inside the photo, away from the face (top or bottom strip, else a corner)
  function labelOn(ty, ph, text, o = {}) {
    const b = H.box(ph), f = o.focus || focusOf(ph), hh = Math.min(104, Math.max(84, b.h * 0.17)), w2 = b.w * 0.62;
    const opt = { cls: o.cls || 'label', lines: 1, max: o.max || 66, at: o.at || 0, until: o.until, how: o.how || 'type' };
    const prefer = o.prefer === 'bottom' ? ['bottom', 'top'] : o.prefer === 'top' ? ['top', 'bottom'] : f[1] >= 0.3 ? ['top', 'bottom'] : ['bottom', 'top'];
    const strip = (k) => ({ x: b.x + 12, y: k === 'top' ? b.y + 12 : b.y + b.h - hh - 12, w: b.w - 24, h: hh });
    const corner = (k, right) => ({ x: right ? b.x + b.w - w2 - 12 : b.x + 12, y: k === 'top' ? b.y + 12 : b.y + b.h - hh - 12, w: w2, h: hh });
    const cands = [...prefer.map(strip), ...prefer.flatMap((k) => [corner(k, f[0] < 0.5), corner(k, f[0] >= 0.5)])];
    const got = clearSpot(ph, f, cands, text, opt);
    if (!got) fail(ty, `the label "${text}" has no room away from the face on picture ${ph.dataset.pic} in this layout: make it shorter or leave it out`);
    return fit(ty, text, got.r, opt);
  }

  // a rubber stamp on the photo: on the clothes or background, never on the face, never out of the photo
  function stampOn(ty, ph, text, at, o = {}) {
    const b = H.box(ph), f = o.focus || focusOf(ph), face = faceRect(ph, f), fa = face.w * face.h, busy = taken();
    const probe = (size) => { const d = div('stamp'); d.style.fontSize = px(size); d.style.visibility = 'hidden'; d.textContent = text;
      const r = { w: d.offsetWidth * 1.08, h: d.offsetHeight * 1.18 }; d.remove(); return r; };  // a little extra for the tilt
    const spots = [[0.5, 0.84], [0.5, 0.16], [0.25, 0.84], [0.75, 0.84], [0.25, 0.16], [0.75, 0.16], [0.2, 0.5], [0.8, 0.5]];
    for (let size = Math.min(o.max || 104, 120); size >= 54; size -= 6) {
      const m = probe(size); if (m.w > b.w - 16 || m.h > b.h - 16) continue;
      for (const [sx, sy] of spots) {
        const cx = clamp(b.x + b.w * sx, b.x + m.w / 2 + 8, b.x + b.w - m.w / 2 - 8), cy = clamp(b.y + b.h * sy, b.y + m.h / 2 + 8, b.y + b.h - m.h / 2 - 8);
        const sr = { x: cx - m.w / 2, y: cy - m.h / 2, w: m.w, h: m.h };
        if (overlap(sr, face) <= 0.05 * fa && !busy.some((q) => overlap(sr, q) > 0))
          return H.stamp(text, { x: cx, y: cy, size, at, rotate: o.rotate === undefined ? -8 : o.rotate, color: o.color });
      }
    }
    fail(ty, `the stamp "${text}" has no room away from the face and the other words on picture ${ph.dataset.pic} in this layout: make it shorter or leave it out`);
  }

  // the card is face-down (a dark blurred shape and "?") until t0, then flips over to show its picture
  function hiddenCard(ph, t0, dur = 0.42) {
    const im = ph.querySelector('.img'), q = div('qmark', ph); q.textContent = '?';
    const base = ph.style.transform || '';
    H.track((t) => {
      const p = (t - t0) / dur, before = p < 0.5;
      im.style.filter = before ? 'brightness(0.35) saturate(0.3) blur(9px)' : '';
      q.style.opacity = before ? 1 : 0;
      const sx = p <= 0 || p >= 1 ? 1 : Math.max(0.02, Math.abs(Math.cos(Math.PI * p)));
      ph.style.transform = `${base} scaleX(${sx})`.trim(); ph.dataset.moving = p > 0 && p < 1 ? '1' : '';
    });
  }
  // the card flips over at t0 and shows another picture on its back
  function flipTo(ph, id, t0, dur = 0.42) {
    const base = ph.style.transform || '', first = ph.dataset.pic;
    H.track((t) => {
      const p = (t - t0) / dur; setPic(ph, p < 0.5 ? first : id);
      const sx = p <= 0 || p >= 1 ? 1 : Math.max(0.02, Math.abs(Math.cos(Math.PI * p)));
      ph.style.transform = `${base} scaleX(${sx})`.trim(); ph.dataset.moving = p > 0 && p < 1 ? '1' : '';
    });
  }
  // the photo shown changes over time: [{t, pic}] (a quick flash-cut between them)
  function sequence(ph, steps) {
    steps = steps.slice().sort((a, b) => a.t - b.t);
    H.track((t) => { let cur = steps[0].pic; for (const s of steps) if (t >= s.t) cur = s.pic; setPic(ph, cur); });
  }
  // the card being talked about stays lit, the others dim; at `all` everything lights up together
  function spotlight(els, times, all) {
    els.forEach((el, i) => H.track((t) => {
      let active = 0; times.forEach((r, k) => { if (t >= r - 0.15) active = k; });
      const lit = t >= all || active === i, k = clamp((t - (times[active] - 0.15)) / 0.3);
      el.style.filter = lit ? '' : `brightness(${0.5 + 0.5 * (1 - k)})`;
    }));
  }
  // a number that counts to its value
  function counter(d, value, t0, dur, fmt) {
    const content = d.textContent;
    H.track((t) => { const p = ease.out((t - t0) / dur); d.textContent = t < t0 ? fmt(0) : fmt(value * p); });
    return content;
  }
  const commas = (v, dec) => { const s = dec ? v.toFixed(1) : String(Math.round(v)); const [i, f] = s.split('.'); return i.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (f ? '.' + f : ''); };
  // a bar that fills to value% from t0
  function bar(r, value, t0, o = {}) {
    const b = place(div('bar' + (o.cls ? ' ' + o.cls : '')), r), i = document.createElement('i'); b.appendChild(i);
    if (o.color) i.style.background = o.color;
    if (o.from === 'right') { i.style.marginLeft = 'auto'; }
    H.track((t) => { i.style.width = (clamp(value / 100) * 100 * ease.out((t - t0) / (o.dur || 0.8))) + '%'; });
    return b;
  }
  function speedLines(r, t0, dur = 0.45) {
    const svgNS = 'http://www.w3.org/2000/svg', s = document.createElementNS(svgNS, 'svg');
    s.setAttribute('class', 'speed'); s.setAttribute('width', r.w); s.setAttribute('height', r.h);
    Object.assign(s.style, { left: px(r.x), top: px(r.y), position: 'absolute' });
    const cx = r.w / 2, cy = r.h / 2, R = Math.hypot(cx, cy);
    for (let i = 0; i < 46; i++) {
      const a = (i / 46) * Math.PI * 2 + H.noise(i) * 0.1, r0 = R * (0.62 + 0.2 * H.noise(i + 9)), w = 3 + 9 * H.noise(i + 3);
      const p = document.createElementNS(svgNS, 'path');
      p.setAttribute('d', `M${cx + Math.cos(a) * r0},${cy + Math.sin(a) * r0} L${cx + Math.cos(a) * R * 1.05},${cy + Math.sin(a) * R * 1.05}`);
      p.setAttribute('stroke', '#fff'); p.setAttribute('stroke-width', w); p.setAttribute('stroke-linecap', 'round'); s.appendChild(p);
    }
    stage().appendChild(s);
    H.track((t) => { const p = (t - t0) / dur; s.style.opacity = p < 0 || p > 1 ? 0 : 0.85 * (1 - p); });
  }
  const hit = (at, amount = 0.06) => { H.punch({ at, amount }); H.shake({ at, amount: 14 }); };

  // ------------------------------------------------------------------ registry
  function def(name, meta, fn) { types[name] = fn; catalogue.push({ type: name, ...meta }); }
  H.zones = zones;
  H.catalogue = () => catalogue;
  H.use = function (name, brief) {
    const fn = types[name];
    if (!fn) throw new Error(`House.use: unknown scene type "${name}" (types: ${Object.keys(types).join(', ')})`);
    if (!brief || typeof brief !== 'object') throw new Error(`House.use('${name}'): needs a brief object`);
    pending.push(() => fn(brief, zones(), name));
    H.usedTypes = (H.usedTypes || []).concat(name);
  };
  // types build on the first frame, after the fonts have loaded (so text is measured right); a brief that fails
  // reports a page error that names the field
  const seek0 = H.seek;
  H.seek = function (t) {
    while (pending.length) {
      const job = pending.shift();
      try { job(); } catch (e) { console.error(String(e && e.message || e)); }
    }
    return seek0.call(this, t);
  };

  // =================================================================== THE TYPES
  def('board', {
    good_for: 'twists, conspiracies, who used whom: an evidence board; "?" cards flip over on their words and red string links them to the main card',
    fields: 'cards: 2-4 [{pic, reveal: word, hidden?: a pic shown first (the card then flips to pic), label?: <=14 chars, stamp?: <=10 chars, stamp_at?: word}] - card 1 is the big one; flash_at?: word (red flash + shake)',
    example: { cards: [{ hidden: 'p1', pic: 'p2', reveal: 'natasha', label: 'SAME GIRL', stamp: 'ASSASSIN', stamp_at: 'assassin' }, { pic: 'p3', reveal: 'varge', label: 'USED', stamp: 'SOURCE' }], flash_at: 'natasha' },
  }, (b, Z, ty) => {
    H.background('board');
    const cards = list(ty, b, 'cards', 2, 4), boxes = spread(cards.length, Z);
    const els = cards.map((c, i) => {
      const id = pic(ty, c.pic, `cards[${i}].pic`), first = c.hidden ? pic(ty, c.hidden, `cards[${i}].hidden`) : id;
      const t0 = H.at(c.reveal), ph = photo(ty, first, inset(boxes[i], 14), { rotate: i ? (i % 2 ? -2 : 2) : 0 });
      if (c.hidden) flipTo(ph, id, t0); else hiddenCard(ph, t0);
      const f = S.pics[id].focus || [0.5, 0.4];
      if (c.label) labelOn(ty, ph, str(ty, c, 'label', 14, true, `cards[${i}].label`), { at: c.reveal, focus: f });
      if (c.stamp) stampOn(ty, ph, str(ty, c, 'stamp', 10, true, `cards[${i}].stamp`), when(c.stamp_at, t0 + 0.3), { focus: f, rotate: [-8, 7, -5, 6][i] });
      H.punch({ at: t0, amount: 0.05 });
      return ph;
    });
    els.slice(1).forEach((e, k) => H.string(els[0], e, { at: cards[k + 1].reveal, dur: 0.5 }));
    const times = cards.map((c) => H.at(c.reveal));
    spotlight(els, times, Math.max(...times) + 1.2);
    if (b.flash_at !== undefined) { H.flash({ at: b.flash_at, color: '#ff2a4a', strength: 0.45 }); H.shake({ at: b.flash_at, amount: 16 }); }
  });

  def('mask', {
    good_for: '"X was really Y" reveals: the first face cracks and breaks apart to show the second',
    fields: 'from: {pic, label?: <=14}, to: {pic, label?: <=14}, crack: word, reveal: word (0.3-2.5 s after crack), ask: <=24 (shown before the reveal), answer: <=24 (after)',
    example: { from: { pic: 'p1', label: 'THE GIRL WE SAVED' }, to: { pic: 'p2', label: 'NATASHA' }, crack: 'learns', reveal: 'natasha', ask: 'WHO IS SHE REALLY?', answer: 'AN ASSASSIN' },
  }, (b, Z, ty) => {
    H.background('dark');
    const from = b.from || {}, to = b.to || {}; pic(ty, from.pic, 'from.pic'); pic(ty, to.pic, 'to.pic');
    const tc = H.at(b.crack), tr = H.at(b.reveal);
    if (tr - tc < 0.3 || tr - tc > 2.5) fail(ty, '"reveal" must come 0.3 to 2.5 s after "crack"');
    const r = inset(Z.A, 10);
    const under = photo(ty, to.pic, r, { at: tr, how: 'fade' });
    const top = photo(ty, from.pic, r), im = top.querySelector('.img');
    // the crack: a jagged line that grows down the card
    const svgNS = 'http://www.w3.org/2000/svg', s = document.createElementNS(svgNS, 'svg'); s.setAttribute('width', r.w); s.setAttribute('height', r.h);
    Object.assign(s.style, { position: 'absolute', left: 0, top: 0 });
    let d = `M${r.w * 0.52},0`; const pts = [];
    for (let i = 1; i <= 9; i++) { const x = r.w * (0.5 + (H.noise(i + 40) - 0.5) * 0.16), y = r.h * i / 9; pts.push([x, y]); d += ` L${x.toFixed(1)},${y.toFixed(1)}`; }
    const path = document.createElementNS(svgNS, 'path'); path.setAttribute('d', d); path.setAttribute('fill', 'none'); path.setAttribute('stroke', '#fff');
    path.setAttribute('stroke-width', 7); path.setAttribute('style', 'filter: drop-shadow(0 0 6px #000)'); s.appendChild(path); top.appendChild(s);
    const L = path.getTotalLength(); path.style.strokeDasharray = L;
    // the two halves that fall away
    const poly = (side) => side < 0 ? `polygon(0 0, 52% 0, ${pts.map(([x, y]) => `${(100 * x / r.w).toFixed(1)}% ${(100 * y / r.h).toFixed(1)}%`).join(', ')}, 0 100%)`
      : `polygon(52% 0, 100% 0, 100% 100%, ${pts.slice().reverse().map(([x, y]) => `${(100 * x / r.w).toFixed(1)}% ${(100 * y / r.h).toFixed(1)}%`).join(', ')})`;
    const halves = [-1, 1].map((side) => { const h = div('half', top); h.style.backgroundImage = im.style.backgroundImage; h.style.backgroundPosition = im.style.backgroundPosition; h.style.clipPath = poly(side); return [h, side]; });
    H.track((t) => {
      path.style.strokeDashoffset = L * (1 - ease.out((t - tc) / 0.35)); s.style.opacity = t >= tc && t < tr ? 1 : 0;
      const p = (t - tr) / 0.7, broken = t >= tr;
      im.style.visibility = broken ? 'hidden' : '';
      for (const [h, side] of halves) {
        h.style.display = broken ? 'block' : 'none';
        h.style.transform = `translate(${side * 520 * ease.in(p)}px, ${260 * ease.in(p)}px) rotate(${side * 22 * ease.in(p)}deg)`;
        h.style.opacity = 1 - clamp(p);
      }
      top.style.visibility = p >= 1 ? 'hidden' : ''; top.dataset.moving = broken && p < 1 ? '1' : '';
    });
    H.shake({ at: tc, amount: 10 }); H.flash({ at: tr, color: '#fff', strength: 0.7 }); H.punch({ at: tr, amount: 0.07 });
    if (from.label) labelOn(ty, top, str(ty, from, 'label', 14, true, 'from.label'), { until: tr });
    if (to.label) labelOn(ty, under, str(ty, to, 'label', 14, true, 'to.label'), { at: tr + 0.3, focus: S.pics[to.pic].focus });
    if (Z.B) {
      panel(Z.B, 'dark');
      fit(ty, str(ty, b, 'ask', 24), inset(Z.B, 30), { lines: 3, until: tr });
      fit(ty, str(ty, b, 'answer', 24), inset(Z.B, 30), { lines: 3, at: tr + 0.15, color: '#ff3b4e' });
    }
  });

  def('redacted', {
    good_for: 'secrets, cover-ups, "what they did not tell you": a classified file whose blacked-out words are uncovered as they are said',
    fields: 'title: <=16, lines: 2-5 lines of <=22 chars, hide: 1-4 [{word: a word that is in lines, at: word}], pic, stamp?: <=12, stamp_at?: word',
    example: { title: 'CASE FILE 11', lines: ['KIEF IS NATASHA', 'SHE USED VARGE', 'SHE PLANNED THE INN'], hide: [{ word: 'NATASHA', at: 'natasha' }, { word: 'VARGE', at: 'varge' }], pic: 'p2', stamp: 'TOP SECRET' },
  }, (b, Z, ty) => {
    H.background('dark');
    const title = str(ty, b, 'title', 16), lines = list(ty, b, 'lines', 2, 5).map((l, i) => str(ty, { l }, 'l', 22, false, `lines[${i}]`));
    const hide = list(ty, b, 'hide', 1, 4); pic(ty, b.pic, 'pic');
    const doc = inset(Z.A, 6); panel(doc, 'paper');
    const inner = inset(doc, 40, 34), th = Math.min(150, inner.h * 0.22);
    fit(ty, title, { x: inner.x, y: inner.y, w: inner.w, h: th }, { cls: 'head', lines: 1, max: 110, how: 'cut' });
    const area = { x: inner.x, y: inner.y + th + 20, w: inner.w, h: inner.h - th - 20 }, rr = rows(area, lines.length, 10);
    let size = 999;
    for (let i = 0; i < lines.length; i++) { const m = measure(lines[i], 'ink', 100); size = Math.min(size, Math.floor(100 * Math.min(rr[i].w / m.w, rr[i].h / m.h) * 0.92)); }
    size = Math.min(size, 86);
    if (size < 54) fail(ty, `the lines do not fit at a readable size (${size}px): use fewer or shorter lines`);
    const spans = [];
    lines.forEach((l, i) => {
      const d = div('text ink', stage()); d.style.fontSize = px(size); d.style.whiteSpace = 'pre'; d.style.textAlign = 'left';
      for (const [k, w] of l.split(' ').entries()) { const sp = document.createElement('span'); sp.textContent = (k ? ' ' : '') + w; sp.dataset.w = w.replace(/[^A-Za-z0-9']/g, '').toLowerCase(); d.appendChild(sp); spans.push(sp); }
      d.style.left = px(rr[i].x); d.style.top = px(rr[i].y + (rr[i].h - d.offsetHeight) / 2);
    });
    hide.forEach((h, k) => {
      const w = str(ty, h, 'word', 22, false, `hide[${k}].word`).replace(/[^A-Za-z0-9']/g, '').toLowerCase();
      const sp = spans.find((s) => s.dataset.w === w); if (!sp) fail(ty, `hide[${k}].word "${h.word}" is not a word of the lines`);
      const sr = sp.getBoundingClientRect(), lead = sp.textContent.startsWith(' ') ? size * 0.28 : 0;
      const bar_ = place(div('redbar'), { x: sr.left + lead - 6, y: sr.top + 4, w: sr.width - lead + 12, h: sr.height - 8 });
      const t0 = H.at(h.at); bar_.style.transformOrigin = 'right center';
      H.track((t) => { bar_.style.transform = `scaleX(${1 - ease.out((t - t0) / 0.35)})`; });
      H.punch({ at: t0, amount: 0.03 });
    });
    if (Z.B) {
      const ph = photo(ty, b.pic, inset(Z.B, 10), { zoom: 1.06 });
      if (b.stamp) stampOn(ty, ph, str(ty, b, 'stamp', 12, true), when(b.stamp_at, 0.4));
    }
  });

  def('dossier', {
    good_for: 'introducing a character: a profile file that types out who they are, with a meter and a verdict',
    fields: 'pic, name: <=14, rows: 2-4 [{k: <=8, v: <=14, at: word}], meter?: {label: <=10, value: 0-100, at: word}, verdict?: {text: <=10, at: word}',
    example: { pic: 'p2', name: 'NATASHA', rows: [{ k: 'ROLE', v: 'ASSASSIN', at: 'assassin' }, { k: 'COVER', v: 'KIEF', at: 'kief' }], meter: { label: 'DANGER', value: 92, at: 'arranged' }, verdict: { text: 'LIAR', at: 'used' } },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const name = str(ty, b, 'name', 14), rws = list(ty, b, 'rows', 2, 4);
    const A = Z.A; let phR, nameR;
    if (A.w >= 800) { phR = { x: A.x, y: A.y, w: A.w * 0.5, h: A.h }; nameR = { x: A.x + A.w * 0.5 + 24, y: A.y, w: A.w * 0.5 - 24, h: A.h }; }
    else { phR = { x: A.x, y: A.y, w: A.w, h: A.h * 0.72 }; nameR = { x: A.x, y: A.y + A.h * 0.72 + 16, w: A.w, h: A.h * 0.28 - 16 }; }
    const ph = photo(ty, b.pic, phR, { zoom: 1.05 });
    if (A.w >= 800) { panel(nameR, 'paper'); const nr = rows(inset(nameR, 22), 3, 10);
      fit(ty, 'FILE', nr[0], { cls: 'label', lines: 1, max: 60, how: 'cut' }); fit(ty, name, { x: nr[1].x, y: nr[1].y, w: nr[1].w, h: nr[1].h + nr[2].h }, { cls: 'head', lines: 2, max: 130, how: 'type' }); }
    else { panel(nameR, 'paper'); fit(ty, name, inset(nameR, 18), { cls: 'head', lines: 1, max: 120, how: 'type' }); }
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'paper');
      const n = rws.length + (b.meter ? 1 : 0), rr = rows(inset(card, 34, 26), n, 12);
      rws.forEach((r, i) => {
        const k = str(ty, r, 'k', 8, false, `rows[${i}].k`) + ': ', v = str(ty, r, 'v', 14, false, `rows[${i}].v`), full = plan(k + v, rr[i], { cls: 'ink', lines: 1, max: 76 });
        if (!full || full.size < 54) fail(ty, `rows[${i}] "${k}${v}" does not fit at a readable size: make it shorter`);
        const kw = measure(k, 'ink', full.size).w, vw = measure(v, 'ink', full.size).w, x0 = rr[i].x + (rr[i].w - full.m.w) / 2, cy = rr[i].y + rr[i].h / 2;
        H.text(k, { style: 'ink', x: x0 + kw / 2, y: cy, size: full.size, how: 'cut', maxWidth: rr[i].w, color: '#7a6f66' });
        H.text(v, { style: 'ink', x: x0 + kw + vw / 2, y: cy, size: full.size, at: r.at, how: 'type', maxWidth: rr[i].w });
      });
      if (b.meter) {
        const m = b.meter, r = rr[n - 1], t0 = H.at(m.at), v = num(ty, m, 'value', 0, 100, undefined, 'meter.value');
        const lab = { x: r.x, y: r.y, w: r.w * 0.5, h: r.h };
        fit(ty, str(ty, m, 'label', 10, false, 'meter.label'), lab, { cls: 'ink', lines: 1, max: 70, how: 'cut' });
        bar({ x: r.x + r.w * 0.53, y: r.y + r.h * 0.22, w: r.w * 0.47, h: r.h * 0.56 }, v, t0, { color: v > 66 ? '#e0182d' : v > 33 ? '#ff9a2e' : '#2ebd6b' });
      }
    }
    if (b.verdict) stampOn(ty, ph, str(ty, b.verdict, 'text', 10, false, 'verdict.text'), H.at(b.verdict.at));
  });

  def('timeline', {
    good_for: 'how things happened, in order: each event takes the screen on its word, with its date or episode and a progress strip',
    fields: 'events: 2-5 [{pic, when: <=10 (e.g. "EP 3"), text: <=22, at: word}] (the first shows from the start), twist_at?: word (red glitch)',
    example: { events: [{ pic: 'p1', when: 'EP 9', text: 'SAVED AT THE INN', at: 'saved' }, { pic: 'p2', when: 'EP 11', text: 'SHE WAS THE ASSASSIN', at: 'natasha' }], twist_at: 'natasha' },
  }, (b, Z, ty) => {
    H.background('dark');
    const ev = list(ty, b, 'events', 2, 5); ev.forEach((e, i) => pic(ty, e.pic, `events[${i}].pic`));
    const ts = ev.map((e, i) => (i === 0 ? 0 : H.at(e.at)));
    const ph = photo(ty, ev[0].pic, inset(Z.A, 8), { zoom: 1.04 });
    sequence(ph, ev.map((e, i) => ({ t: ts[i], pic: e.pic })));
    ts.forEach((t, i) => { if (i) { H.flash({ at: t, color: '#fff', strength: 0.35, dur: 0.18 }); H.punch({ at: t, amount: 0.04 }); } });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark');
      const inner = inset(card, 30, 24), stripH = 70;
      const strip = { x: inner.x, y: inner.y, w: inner.w, h: stripH };
      place(div('tl-line'), { x: strip.x + 20, y: strip.y + stripH / 2 - 4, w: strip.w - 40, h: 8 });
      ev.forEach((e, i) => {
        const x = strip.x + 20 + (strip.w - 40) * (ev.length === 1 ? 0.5 : i / (ev.length - 1));
        const dot = place(div('tl-dot'), { x: x - 22, y: strip.y + stripH / 2 - 22, w: 44, h: 44 });
        H.track((t) => { dot.classList.toggle('on', t >= ts[i]); });
      });
      const body = { x: inner.x, y: inner.y + stripH + 20, w: inner.w, h: inner.h - stripH - 20 }, [r1, r2] = [{ ...body, h: body.h * 0.4 }, { ...body, y: body.y + body.h * 0.42, h: body.h * 0.58 }];
      ev.forEach((e, i) => {
        const until = i + 1 < ev.length ? ts[i + 1] : undefined;
        fit(ty, str(ty, e, 'when', 10, false, `events[${i}].when`), r1, { cls: 'chip', lines: 1, max: 80, at: ts[i], until, how: 'pop' });
        fit(ty, str(ty, e, 'text', 22, false, `events[${i}].text`), r2, { lines: 2, max: 110, at: ts[i] + 0.1, until, how: 'type' });
      });
    }
    if (b.twist_at !== undefined) { H.flash({ at: b.twist_at, color: '#ff2a4a', strength: 0.5 }); H.shake({ at: b.twist_at, amount: 18 }); }
  });

  def('web', {
    good_for: 'who is connected to whom: one character in the middle, the others joined by labelled lines as they are named',
    fields: 'center: {pic, name: <=12}, people: 1-4 [{pic, name: <=12, link: <=9 (e.g. "USED", "LOVES"), at: word}]',
    example: { center: { pic: 'p2', name: 'NATASHA' }, people: [{ pic: 'p3', name: 'VARGE', link: 'USED', at: 'varge' }, { pic: 'p4', name: 'SEITZ', link: 'WORKS FOR', at: 'seitz' }] },
  }, (b, Z, ty) => {
    H.background('board');
    const c = b.center || {}; pic(ty, c.pic, 'center.pic'); const ppl = list(ty, b, 'people', 1, 4);
    const boxes = spread(ppl.length + 1, Z);
    // everyone has a card from the start; the people are face-down "?" circles until they are named
    const node = (id, r, name, at, path) => {
      panel(r, 'dark'); r = inset(r, 12);
      const nameH = Math.max(84, Math.min(96, r.h * 0.24)), cr = { x: r.x, y: r.y, w: r.w, h: r.h - nameH - 8 };
      const ph = photo(ty, id, cr, { frame: 'circle' });
      if (at) hiddenCard(ph, at);
      fit(ty, name, { x: r.x, y: r.y + r.h - nameH, w: r.w, h: nameH }, { cls: 'label', lines: 1, max: 62, at, how: 'type' });
      return ph;
    };
    const mid = node(c.pic, inset(boxes[0], 6), str(ty, c, 'name', 12, false, 'center.name'), 0);
    ppl.forEach((p, i) => {
      pic(ty, p.pic, `people[${i}].pic`); const t0 = H.at(p.at), r = inset(boxes[i + 1], 6);
      const linkH = Math.max(84, Math.min(96, r.h * 0.2)), lr = { x: r.x, y: r.y, w: r.w, h: linkH };
      const ph = node(p.pic, { x: r.x, y: r.y + linkH + 6, w: r.w, h: r.h - linkH - 6 }, str(ty, p, 'name', 12, false, `people[${i}].name`), t0);
      fit(ty, str(ty, p, 'link', 9, false, `people[${i}].link`), lr, { cls: 'chip', lines: 1, max: 62, at: t0 + 0.3, how: 'pop' });
      H.string(mid, ph, { at: t0, dur: 0.5 });
      H.punch({ at: t0, amount: 0.04 });
    });
  });

  def('versus', {
    good_for: 'comparisons and match-ups: two fighters side by side, stat bars that race, a winner stamp',
    fields: 'left: {pic, name: <=10}, right: {pic, name: <=10}, stats: 1-3 [{label: <=10, left: 0-100, right: 0-100, at: word}], winner?: {side: "left"|"right", text: <=10, at: word}',
    example: { left: { pic: 'p1', name: 'ARS' }, right: { pic: 'p2', name: 'NATASHA' }, stats: [{ label: 'CUNNING', left: 70, right: 95, at: 'used' }], winner: { side: 'right', text: 'WINS', at: 'arranged' } },
  }, (b, Z, ty) => {
    H.background('dark');
    const L = b.left || {}, R = b.right || {}; pic(ty, L.pic, 'left.pic'); pic(ty, R.pic, 'right.pic');
    const [lb, rb] = H.grid(2, Z.A, 40);
    const lp = photo(ty, L.pic, lb, { how: 'slide-left', rotate: -1.5 }), rp = photo(ty, R.pic, rb, { how: 'slide-right', rotate: 1.5 });
    labelOn(ty, lp, str(ty, L, 'name', 10, false, 'left.name'), { at: 0.3 }); labelOn(ty, rp, str(ty, R, 'name', 10, false, 'right.name'), { at: 0.3 });
    const gapX = (lb.x + lb.w + rb.x) / 2, gy = (Math.min(lb.y, rb.y) + Math.max(lb.y + lb.h, rb.y + rb.h)) / 2;
    H.text('VS', { style: 'impact', x: gapX, y: gy, size: 120, color: '#ffd84a', at: 0.25, how: 'pop' });
    H.punch({ at: 0.25, amount: 0.06 });
    const st = list(ty, b, 'stats', 1, 3);
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark');
      const rr = rows(inset(card, 30, 24), st.length, 18);
      st.forEach((s, i) => {
        const r = rr[i], t0 = H.at(s.at), lh = Math.max(80, Math.min(96, r.h * 0.45));
        fit(ty, str(ty, s, 'label', 10, false, `stats[${i}].label`), { x: r.x, y: r.y, w: r.w, h: lh }, { cls: 'label', lines: 1, max: 62, at: t0, how: 'cut' });
        const by = r.y + lh + 10, bh = Math.min(70, r.h - lh - 14), half = (r.w - 30) / 2;
        bar({ x: r.x, y: by, w: half, h: bh }, num(ty, s, 'left', 0, 100, undefined, `stats[${i}].left`), t0, { from: 'right', color: '#4aa3ff' });
        bar({ x: r.x + half + 30, y: by, w: half, h: bh }, num(ty, s, 'right', 0, 100, undefined, `stats[${i}].right`), t0, { color: '#ff3b6a' });
      });
    }
    if (b.winner) {
      const side = b.winner.side === 'left' ? 'left' : b.winner.side === 'right' ? 'right' : fail(ty, 'winner.side must be "left" or "right"');
      const t0 = H.at(b.winner.at), win = side === 'left' ? lp : rp, lose = side === 'left' ? rp : lp;
      stampOn(ty, win, str(ty, b.winner, 'text', 10, false, 'winner.text'), t0, { color: '#ffd84a' });
      H.track((t) => { lose.style.filter = t >= t0 ? `grayscale(${clamp((t - t0) / 0.4)}) brightness(${1 - 0.4 * clamp((t - t0) / 0.4)})` : ''; });
      H.shake({ at: t0, amount: 14 });
    }
  });

  def('before_after', {
    good_for: 'change over time - power-ups, time skips, new looks, "then vs now": a slider wipes from the old picture to the new one',
    fields: 'before: {pic, label: <=10}, after: {pic, label: <=10}, wipe: word, headline: <=20, change?: <=16 (e.g. "LV 1 -> LV 99")',
    example: { before: { pic: 'p1', label: 'EP 1' }, after: { pic: 'p2', label: 'EP 11' }, wipe: 'natasha', headline: 'SAME PERSON', change: 'MAID -> ASSASSIN' },
  }, (b, Z, ty) => {
    H.background('dark');
    const bf = b.before || {}, af = b.after || {}; pic(ty, bf.pic, 'before.pic'); pic(ty, af.pic, 'after.pic');
    const t0 = H.at(b.wipe), dur = 0.8, r = inset(Z.A, 8);
    const p0 = photo(ty, bf.pic, r), p1 = photo(ty, af.pic, r), im1 = p1.querySelector('.img');
    const handle = place(div('wipe-bar'), { x: r.x, y: r.y - 6, w: 12, h: r.h + 12 });
    H.track((t) => {
      const p = ease.smooth((t - t0) / dur);
      p1.style.visibility = t >= t0 ? '' : 'hidden'; p0.style.visibility = p >= 1 ? 'hidden' : '';
      im1.style.clipPath = `inset(0 ${100 - 100 * p}% 0 0)`;
      p1.dataset.moving = p > 0 && p < 1 ? '1' : '';
      handle.style.left = px(r.x + r.w * p - 6); handle.style.opacity = p > 0 && p < 1 ? 1 : 0;
    });
    labelOn(ty, p0, str(ty, bf, 'label', 10, false, 'before.label'), { until: t0, how: 'cut' });
    labelOn(ty, p1, str(ty, af, 'label', 10, false, 'after.label'), { at: t0 + dur, how: 'pop', focus: S.pics[af.pic].focus });
    H.punch({ at: t0 + dur, amount: 0.05 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24);
      const ch = str(ty, b, 'change', 16, true), hl = str(ty, b, 'headline', 20);
      if (ch) { const [r1, r2] = [{ ...inner, h: inner.h * 0.58 }, { ...inner, y: inner.y + inner.h * 0.62, h: inner.h * 0.38 }];
        fit(ty, hl, r1, { lines: 2, max: 130, how: 'cut' }); fit(ty, ch, r2, { cls: 'chip', lines: 1, max: 80, at: t0 + dur, how: 'pop' }); }
      else fit(ty, hl, inner, { lines: 2, max: 140, how: 'cut' });
    }
  });

  def('ranking', {
    good_for: 'top-N lists: each entry takes the screen with its rank, counting down to #1',
    fields: 'title: <=20, items: 3-5 [{pic, name: <=12, at: word}] in the order they are revealed - the last one is #1',
    example: { title: 'MOST DANGEROUS', items: [{ pic: 'p3', name: 'VARGE', at: 'varge' }, { pic: 'p4', name: 'SEITZ', at: 'seitz' }, { pic: 'p2', name: 'NATASHA', at: 'natasha' }] },
  }, (b, Z, ty) => {
    H.background('dark');
    const its = list(ty, b, 'items', 3, 5), n = its.length; its.forEach((it, i) => pic(ty, it.pic, `items[${i}].pic`));
    const ts = its.map((it, i) => (i === 0 ? 0 : H.at(it.at)));
    const ph = photo(ty, its[0].pic, inset(Z.A, 8)); sequence(ph, its.map((it, i) => ({ t: ts[i], pic: it.pic })));
    const bx = H.box(ph);
    its.forEach((it, i) => {
      const until = i + 1 < n ? ts[i + 1] : undefined, rank = '#' + (n - i);
      H.text(rank, { style: 'num', x: bx.x + 110, y: bx.y + 90, size: i === n - 1 ? 150 : 120, color: i === n - 1 ? '#ffd84a' : '#fff', at: ts[i], until, how: 'pop' });
      if (i) { H.punch({ at: ts[i], amount: 0.05 }); H.flash({ at: ts[i], strength: i === n - 1 ? 0.7 : 0.3, color: i === n - 1 ? '#ffd84a' : '#fff' }); }
    });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24);
      const [r1, r2] = [{ ...inner, h: inner.h * 0.36 }, { ...inner, y: inner.y + inner.h * 0.42, h: inner.h * 0.58 }];
      fit(ty, str(ty, b, 'title', 20), r1, { cls: 'chip', lines: 1, max: 80, how: 'cut' });
      its.forEach((it, i) => fit(ty, str(ty, it, 'name', 12, false, `items[${i}].name`), r2, { lines: 1, max: 140, at: ts[i] + 0.1, until: i + 1 < n ? ts[i + 1] : undefined, how: 'pop', color: i === n - 1 ? '#ffd84a' : undefined }));
    }
  });

  def('manga', {
    good_for: 'action and drama told like a manga page: panels slam in on their words, with speech bubbles and sound effects',
    fields: 'panels: 2-4 [{pic, at: word, bubble?: <=18, sfx?: <=8}] (the first panel shows from the start)',
    example: { panels: [{ pic: 'p1', at: 'learns', bubble: 'KIEF...?' }, { pic: 'p2', at: 'natasha', sfx: 'DON!' }, { pic: 'p3', at: 'used', bubble: 'SHE USED ME' }] },
  }, (b, Z, ty) => {
    H.background('manga');
    const ps = list(ty, b, 'panels', 2, 4); ps.forEach((p, i) => pic(ty, p.pic, `panels[${i}].pic`));
    const raw = Z.B ? spread(ps.length, Z) : H.grid(ps.length, Z.A, 24);
    if (raw.length < ps.length) fail(ty, 'this layout has room for fewer panels: use 2 or 3');
    // panel 1 opens the page in the big area; of the rest, panels with words get the widest boxes
    const need = (p) => (p.bubble ? 2 : 0) + (p.sfx ? 1 : 0), rest = raw.slice(1).sort((a, b) => b.w - a.w);
    const order = ps.map((p, i) => i).slice(1).sort((a, b) => need(ps[b]) - need(ps[a]) || a - b);
    const boxes = [raw[0]]; order.forEach((pi, k) => { boxes[pi] = rest[k]; });
    ps.forEach((p, i) => {
      const r = inset(boxes[i], 6), t0 = i === 0 ? 0 : H.at(p.at);
      place(div('card white'), r);  // the panel frames are drawn from the start, like a real page
      // a later panel waits as a dark, blurred teaser of its own picture, and slams into focus on its word
      const ph = photo(ty, p.pic, inset(r, 8), { at: 0, how: 'cut', rotate: [0, -1.2, 1.2, -0.8][i] });
      if (i) {
        const im = ph.querySelector('.img'), base = ph.style.transform || '';
        H.track((t) => {
          const k = (t - t0) / 0.18;
          im.style.filter = t < t0 ? 'brightness(0.3) saturate(0.2) blur(10px)' : '';
          ph.style.transform = k >= 0 && k < 1 ? `${base} scale(${1.08 - 0.08 * k})`.trim() : base;
          ph.dataset.moving = k >= 0 && k < 1 ? '1' : '';
        });
      }
      if (i) H.shake({ at: t0 + 0.12, amount: 10 });
      const f = S.pics[p.pic].focus || [0.5, 0.4], br = inset(r, 8), right = f[0] < 0.5;
      const boxes4 = (w, h) => { const xs = [right ? br.x + br.w - w - 12 : br.x + 12, right ? br.x + 12 : br.x + br.w - w - 12], ys = [br.y + 12, br.y + br.h - h - 12];
        return [[xs[0], ys[0]], [xs[1], ys[0]], [xs[0], ys[1]], [xs[1], ys[1]]].map(([x, y]) => ({ x, y, w, h })); };
      if (p.bubble) {
        const text = str(ty, p, 'bubble', 18, true, `panels[${i}].bubble`), o2 = { cls: 'bubble', lines: 3, max: 70, at: t0 + 0.3, how: 'pop' };
        const cands = [...boxes4(br.w * 0.62, Math.min(br.h * 0.42, 280)), ...boxes4(br.w - 24, Math.min(br.h * 0.32, 220))];
        const got = clearSpot(ph, f, cands, text, o2);
        if (!got) fail(ty, `panels[${i}].bubble "${text}" has no room away from the face in this panel: make it shorter or leave it out`);
        fit(ty, text, got.r, o2);
      }
      if (p.sfx) {
        const text = str(ty, p, 'sfx', 8, true, `panels[${i}].sfx`), o2 = { lines: 1, max: 150, at: t0 + 0.12, how: 'pop', color: '#ffd84a', rotate: right ? -10 : 10 };
        const got = clearSpot(ph, f, [...boxes4(br.w * 0.5, Math.min(br.h * 0.3, 190)).reverse(), ...boxes4(br.w - 20, Math.min(br.h * 0.24, 160)).reverse()], text, o2);
        if (!got) fail(ty, `panels[${i}].sfx "${text}" has no room away from the face in this panel: make it shorter or leave it out`);
        fit(ty, text, got.r, o2);
      }
      void ph;
    });
  });

  def('chat', {
    good_for: 'conversations, confessions, schemes: a phone chat where messages pop in on their words, with the sender on screen',
    fields: 'a: {pic, name: <=10}, b: {pic, name: <=10}, messages: 2-6 [{from: "a"|"b", text: <=20, at: word}], reaction?: {pic, at: word}',
    example: { a: { pic: 'p2', name: 'NATASHA' }, b: { pic: 'p3', name: 'VARGE' }, messages: [{ from: 'b', text: 'who are you??', at: 'learns' }, { from: 'a', text: 'your friend :)', at: 'used' }] },
  }, (b, Z, ty) => {
    H.background('dark');
    const A_ = b.a || {}, B_ = b.b || {}; pic(ty, A_.pic, 'a.pic'); pic(ty, B_.pic, 'b.pic');
    const ms = list(ty, b, 'messages', 2, 6), ts = ms.map((m) => H.at(m.at));
    const phone = inset(Z.A, 6); panel(phone, 'phone');
    const head = { x: phone.x + 24, y: phone.y + 18, w: phone.w - 48, h: 96 };
    fit(ty, str(ty, B_, 'name', 10, false, 'b.name'), { x: head.x + 110, y: head.y, w: head.w - 110, h: head.h }, { cls: 'label', lines: 1, max: 60, how: 'cut' });
    H.photo(B_.pic, { box: { x: head.x, y: head.y, w: 96, h: 96 }, frame: 'circle', at: 0, how: 'cut' });
    const area = { x: phone.x + 28, y: head.y + head.h + 24, w: phone.w - 56, h: phone.h - head.h - 66 }, rowH = 140;
    const fitN = Math.max(1, Math.floor(area.h / rowH));
    ms.forEach((m, i) => {
      const from = m.from === 'a' ? 'a' : m.from === 'b' ? 'b' : fail(ty, `messages[${i}].from must be "a" or "b"`);
      const text = str(ty, m, 'text', 20, false, `messages[${i}].text`), maxW = area.w * 0.78;
      const msz = measure(text, 'msg-' + from, 56), size = Math.floor(Math.min(74, 56 * maxW / msz.w));
      if (size < 54) fail(ty, `messages[${i}].text is too long for the chat: make it shorter`);
      const d = H.text(text, { style: 'msg-' + from, x: 540, y: 0, size, at: ts[i], how: 'pop', maxWidth: maxW });
      const w = d.offsetWidth, x = from === 'a' ? area.x + area.w - w / 2 : area.x + w / 2;
      d.style.left = px(x);
      H.track((t) => { // newest at the bottom; older ones move up and leave
        let k = 0; for (let j = i + 1; j < ms.length; j++) if (t >= ts[j]) k++;
        const slot = Math.min(ms.filter((_, j) => t >= ts[j]).length, fitN) - 1 - k;
        d.style.top = px(area.y + Math.max(0, slot) * rowH + rowH / 2);
        if (k >= fitN) d.style.opacity = 0;
      });
      const dots = place(div('typing ' + from), { x: from === 'a' ? area.x + area.w - 150 : area.x, y: area.y + area.h - 70, w: 150, h: 64 });
      H.track((t) => { dots.style.opacity = t >= ts[i] - 0.45 && t < ts[i] ? 1 : 0; });
    });
    if (Z.B) {
      const steps = [{ t: 0, pic: B_.pic }, ...ms.map((m, i) => ({ t: ts[i], pic: m.from === 'a' ? A_.pic : B_.pic }))];
      if (b.reaction) { pic(ty, b.reaction.pic, 'reaction.pic'); steps.push({ t: H.at(b.reaction.at), pic: b.reaction.pic }); }
      const ph = photo(ty, B_.pic, inset(Z.B, 8)); sequence(ph, steps);
    }
  });

  def('wanted', {
    good_for: 'villains, bounties, "most dangerous": a wanted poster whose reward counts up, then a stamp',
    fields: 'pic, header?: <=10 (default "WANTED"), reward: {value: number, prefix?: <=3, suffix?: <=8, at: word}, crime: <=22, stamp?: {text: <=10, at: word}',
    example: { pic: 'p2', reward: { value: 5000000, suffix: ' GOLD', at: 'assassin' }, crime: 'PLANNED THE INN ATTACK', stamp: { text: 'CAUGHT', at: 'learns' } },
  }, (b, Z, ty) => {
    H.background('board');
    pic(ty, b.pic, 'pic'); const header = str(ty, b, 'header', 10, true) || 'WANTED';
    const poster = inset(Z.A, 6); panel(poster, 'poster'); const inner = inset(poster, 34, 26);
    const hh = Math.min(170, inner.h * 0.24);
    fit(ty, header, { ...inner, h: hh }, { cls: 'head', lines: 1, max: 150, how: 'cut' });
    const ph = photo(ty, b.pic, { x: inner.x + inner.w * 0.08, y: inner.y + hh + 14, w: inner.w * 0.84, h: inner.h - hh - 14 }, { frame: 'plain', zoom: 1.04 });
    ph.querySelector('.img').style.filter = 'sepia(0.45) contrast(1.05)';
    const rw = b.reward || {}, v = num(ty, rw, 'value', 1, 1e12, undefined, 'reward.value'), t0 = H.at(rw.at);
    const pre = str(ty, rw, 'prefix', 3, true, 'reward.prefix'), suf0 = str(ty, rw, 'suffix', 8, true, 'reward.suffix'), suf = /^[A-Za-z]/.test(suf0) ? ' ' + suf0 : suf0;
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner2 = inset(card, 30, 24);
      const [r1, r2] = [{ ...inner2, h: inner2.h * 0.46 }, { ...inner2, y: inner2.y + inner2.h * 0.5, h: inner2.h * 0.5 }];
      const fmt = (x) => pre + commas(x) + suf;
      const d = fit(ty, fmt(v), r1, { cls: 'num', lines: 1, max: 150, how: 'cut', color: '#ffd84a' });
      counter(d, v, t0, 1.2, fmt);
      fit(ty, str(ty, b, 'crime', 22), r2, { cls: 'label', lines: 3, max: 66, at: t0 + 0.4, how: 'type' });
    }
    if (b.stamp) { stampOn(ty, ph, str(ty, b.stamp, 'text', 10, false, 'stamp.text'), H.at(b.stamp.at)); }
  });

  def('still', {
    good_for: 'emotional, quiet moments (a death, a goodbye, a confession): one picture, a slow push-in, one soft word; no effects',
    fields: 'pic, word?: <=14, word_at?: word, tone?: "cold"|"warm"|"none"',
    example: { pic: 'p1', word: 'GOODBYE', word_at: 'later', tone: 'cold' },
  }, (b, Z, ty) => {
    pic(ty, b.pic, 'pic'); H.background('blur', { pic: b.pic });
    const ph = photo(ty, b.pic, inset(Z.A, 4), { frame: 'plain', zoom: 1.1, how: 'fade' });
    const tone = b.tone === 'warm' ? 'sepia(0.25) saturate(1.1)' : b.tone === 'cold' ? 'saturate(0.7) hue-rotate(-8deg) brightness(0.95)' : '';
    ph.querySelector('.img').style.filter = tone;
    if (b.word && Z.B) fit(ty, str(ty, b, 'word', 14, true), inset(Z.B, 40), { cls: 'soft', lines: 2, max: 120, at: when(b.word_at, 0.6), how: 'fade', dur: 0.9 });
  });

  def('quote', {
    good_for: 'a line a character said that hits hard: their face, and the words typing out as they are spoken',
    fields: 'pic, quote: <=70, by: <=16, at?: word (start), end?: word (typing finishes)',
    example: { pic: 'p2', quote: 'I was never the one you saved.', by: 'NATASHA', at: 'learns' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const q = str(ty, b, 'quote', 70), by = str(ty, b, 'by', 16);
    photo(ty, b.pic, inset(Z.A, 8), { frame: 'plain', zoom: 1.08 });
    const t0 = when(b.at, 0.2), t1 = when(b.end, t0 + Math.min(2.4, q.length * 0.055));
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 36, 26);
      const byH = Math.max(90, inner.h * 0.2), [r1, r2] = [{ ...inner, h: inner.h - byH - 12 }, { ...inner, y: inner.y + inner.h - byH, h: byH }];
      fit(ty, `"${q}"`, r1, { cls: 'quote', lines: 4, max: 96, at: t0, how: 'type', dur: Math.max(0.4, t1 - t0) });
      fit(ty, '- ' + by, r2, { cls: 'label', lines: 1, max: 60, at: t1, how: 'fade' });
    }
  });

  def('news', {
    good_for: 'announcements: new season, release date, movie, record - the key visual, a headline, a date and a countdown',
    fields: 'pic, headline: <=16, date: <=18, count?: {value: integer, unit: <=8, at: word}, stamp?: {text: <=12, at: word}',
    example: { pic: 'p1', headline: 'SEASON 2', date: 'JAN 10, 2027', count: { value: 30, unit: 'DAYS', at: 'later' }, stamp: { text: 'CONFIRMED', at: 'season' } },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic');
    const ph = photo(ty, b.pic, inset(Z.A, 8), { frame: 'plain', zoom: 1.05 });
    if (b.stamp) stampOn(ty, ph, str(ty, b.stamp, 'text', 12, false, 'stamp.text'), H.at(b.stamp.at), { color: '#ffd84a' });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 22);
      const c = b.count, n = c ? 3 : 2, rr = rows(inner, n, 14);
      fit(ty, str(ty, b, 'headline', 16), rr[0], { lines: 1, max: 140, how: 'pop' });
      fit(ty, str(ty, b, 'date', 18), rr[1], { cls: 'chip', lines: 1, max: 80, at: 0.3, how: 'pop' });
      if (c) {
        const v = Math.round(num(ty, c, 'value', 0, 100000, undefined, 'count.value')), unit = str(ty, c, 'unit', 8, false, 'count.unit'), t0 = H.at(c.at);
        const fmt = (x) => `${Math.round(x)} ${unit}`, d = fit(ty, fmt(v + 9), rr[2], { cls: 'num', lines: 1, max: 130, at: t0, how: 'cut', color: '#ffd84a' });
        H.track((t) => { d.textContent = fmt(t < t0 ? v + 9 : v + 9 - 9 * ease.out((t - t0) / 1.0)); });
      }
    }
  });

  def('power', {
    good_for: 'how strong someone is: a power gauge that climbs level by level to where they reach',
    fields: 'pic, name?: <=12, levels: 3-5 labels of <=10 chars (weakest first), reach: the level they reach (its label), at: word',
    example: { pic: 'p2', name: 'NATASHA', levels: ['GUARD', 'KNIGHT', 'ASSASSIN', 'LEGEND'], reach: 'ASSASSIN', at: 'assassin' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const lv = list(ty, b, 'levels', 3, 5).map((l, i) => str(ty, { l }, 'l', 10, false, `levels[${i}]`));
    const k = lv.indexOf(String(b.reach || '').trim()); if (k < 0) fail(ty, `"reach" must be one of the levels (${lv.join(', ')})`);
    const need = lv.length * 84 + 100, swap = Z.B && Z.B.h < need && Z.A.h >= need;  // the gauge takes the zone it fits in
    const PZ = swap ? Z.B : Z.A, GZ = swap ? Z.A : Z.B;
    const t0 = H.at(b.at), ph = photo(ty, b.pic, inset(PZ, 8), { zoom: 1.05 });
    if (b.name) labelOn(ty, ph, str(ty, b, 'name', 12, true), { at: 0.2 });
    if (GZ) {
      const card = inset(GZ, 6); panel(card, 'dark'); const inner = inset(card, 30, 20);
      const rr = rows(inner, lv.length, 10).reverse();  // weakest at the bottom
      if (rr[0].h < 64) fail(ty, 'too many levels for this space: use 3 or 4');
      lv.forEach((l, i) => {
        const r = rr[i], seg = place(div('lvl'), r), on = t0 + 0.25 * i;
        fit(ty, l, inset(r, 16, 4), { cls: 'label', lines: 1, max: 64, how: 'cut' });
        H.track((t) => { seg.classList.toggle('on', i <= k && t >= on); seg.classList.toggle('top', i === k && t >= on); });
        if (i === k) { H.punch({ at: on, amount: 0.06 }); H.flash({ at: on, color: '#ffd84a', strength: 0.4 }); }
      });
    }
  });

  def('map', {
    good_for: 'journeys and places: a route draws from place to place on an old map, with each place shown as it is reached',
    fields: 'places: 2-5 [{name: <=12, pic?: picture of the place or who is there, at: word}] (the first place needs a pic), title?: <=16',
    example: { title: 'THE RETURN TRIP', places: [{ name: 'THE INN', pic: 'p4', at: 'inn' }, { name: 'CAPITAL', pic: 'p1', at: 'return' }] },
  }, (b, Z, ty) => {
    H.background('dark');
    const pl = list(ty, b, 'places', 2, 5); if (!pl[0].pic) fail(ty, 'places[0].pic is required');
    const ts = pl.map((p, i) => (i === 0 ? 0 : H.at(p.at)));
    const mapR = inset(Z.A, 6); panel(mapR, 'map'); const inner = inset(mapR, 60, 50);
    const top = b.title ? 110 : 0;
    if (b.title) fit(ty, str(ty, b, 'title', 16, true), { ...inner, h: 100 }, { cls: 'head', lines: 1, max: 90, how: 'cut' });
    const area = { x: inner.x, y: inner.y + top, w: inner.w, h: inner.h - top }, rr = rows(area, pl.length, 0);
    const pts = pl.map((p, i) => ({ x: area.x + area.w * (i % 2 ? 0.72 : 0.28), y: rr[i].y + rr[i].h * 0.5 }));
    pl.forEach((p, i) => {
      const nm = str(ty, p, 'name', 12, false, `places[${i}].name`), pt = pts[i];
      const dot = place(div('mapdot'), { x: pt.x - 20, y: pt.y - 20, w: 40, h: 40 }); H.show(dot, { at: ts[i], how: 'pop' });
      const lw = area.w * 0.5, lx = i % 2 ? area.x + area.w - lw : area.x;
      fit(ty, nm, { x: lx, y: pt.y + 18, w: lw, h: Math.min(84, rr[i].h * 0.5) }, { cls: 'hand', lines: 1, max: 70, at: ts[i] + 0.1, how: 'write' });
      if (i) H._draw(`M${pts[i - 1].x},${pts[i - 1].y} Q${(pts[i - 1].x + pt.x) / 2},${Math.min(pts[i - 1].y, pt.y) - 40} ${pt.x},${pt.y}`, { at: ts[i] - 0.5, dur: 0.6, color: '#b3121f', width: 9 });
    });
    if (Z.B) {
      const ph = photo(ty, pic(ty, pl[0].pic, 'places[0].pic'), inset(Z.B, 8), { zoom: 1.05 });
      const steps = []; pl.forEach((p, i) => { if (p.pic) steps.push({ t: ts[i], pic: pic(ty, p.pic, `places[${i}].pic`) }); });
      sequence(ph, steps);
    }
  });

  def('action', {
    good_for: 'fights and fast action: impact frames cut on each hit with speed lines, a flash, a shake and a big sound word',
    fields: 'hits: 2-5 [{pic, at: word, sfx: <=8}] (the first shows from the start)',
    example: { hits: [{ pic: 'p3', at: 'blinds', sfx: 'BANG!' }, { pic: 'p1', at: 'pulls', sfx: 'WHAM!' }] },
  }, (b, Z, ty) => {
    H.background('dark');
    const hs = list(ty, b, 'hits', 2, 5); hs.forEach((h, i) => pic(ty, h.pic, `hits[${i}].pic`));
    const ts = hs.map((h, i) => (i === 0 ? 0 : H.at(h.at)));
    const r = inset(Z.A, 8), ph = photo(ty, hs[0].pic, r, { frame: 'plain', zoom: 1.06 }); sequence(ph, hs.map((h, i) => ({ t: ts[i], pic: h.pic })));
    ts.forEach((t, i) => { speedLines(r, t); if (i) { hit(t, 0.08); H.flash({ at: t, strength: 0.75, dur: 0.15 }); } });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'action'); const inner = inset(card, 40, 30);
      hs.forEach((h, i) => fit(ty, str(ty, h, 'sfx', 8, false, `hits[${i}].sfx`), inner, { lines: 1, max: 190, at: ts[i] + 0.05, until: i + 1 < hs.length ? ts[i + 1] : undefined, how: 'pop', color: ['#ffd84a', '#ff3b4e', '#5fd7ff', '#fff'][i % 4], rotate: i % 2 ? 6 : -6 }));
    }
  });

  def('guess', {
    good_for: '"guess who" hooks and reveals: a black silhouette, a hint, a 3-2-1 countdown, then the reveal',
    fields: 'pic, hint?: <=24, reveal: word, name: <=14, countdown?: true|false (default true)',
    example: { pic: 'p2', hint: 'SHE WAS THERE ALL ALONG', reveal: 'natasha', name: 'NATASHA' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const tr = H.at(b.reveal), name = str(ty, b, 'name', 14), hint = str(ty, b, 'hint', 24, true) || 'WHO IS THIS?';
    const ph = photo(ty, b.pic, inset(Z.A, 8), { frame: 'plain' }), im = ph.querySelector('.img');
    H.track((t) => { const p = clamp((t - tr) / 0.35); im.style.filter = p >= 1 ? '' : `brightness(${p}) drop-shadow(0 0 0 #000)`; ph.classList.toggle('shadow', p < 1); });
    H.flash({ at: tr, strength: 0.8 }); H.punch({ at: tr, amount: 0.07 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24);
      const cd = b.countdown !== false && tr >= 2.0;
      fit(ty, hint, inner, { lines: 3, max: 120, until: cd ? tr - 1.5 : tr, how: 'pop' });
      if (cd) [3, 2, 1].forEach((n, i) => fit(ty, String(n), inner, { cls: 'num', lines: 1, max: 260, at: tr - 1.5 + 0.5 * i, until: tr - 1.0 + 0.5 * i, how: 'pop', color: '#ffd84a' }));
      fit(ty, name, inner, { lines: 2, max: 150, at: tr, how: 'pop', color: '#ff3b4e' });
    }
  });

  def('poll', {
    good_for: 'questions to the viewers (comments): two options side by side, A or B, with a ticking timer',
    fields: 'question: <=24, a: {pic, label: <=10}, b: {pic, label: <=10}, cta?: <=22 (default "COMMENT A OR B")',
    example: { question: 'WHO DID YOU SUSPECT?', a: { pic: 'p2', label: 'KIEF' }, b: { pic: 'p3', label: 'VARGE' } },
  }, (b, Z, ty) => {
    H.background('dark');
    const a = b.a || {}, bb = b.b || {}; pic(ty, a.pic, 'a.pic'); pic(ty, bb.pic, 'b.pic');
    const [l, r] = H.grid(2, Z.A, 36);
    [[a, l, 'A', 'a'], [bb, r, 'B', 'b']].forEach(([o, box, letter, k], i) => {
      const ph = photo(ty, o.pic, box, { how: i ? 'slide-right' : 'slide-left' });
      labelOn(ty, ph, `${letter}: ${str(ty, o, 'label', 10, false, k + '.label')}`, { at: 0.3, how: 'pop', cls: 'chip' });
    });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24);
      const [r1, r2] = [{ ...inner, h: inner.h * 0.55 }, { ...inner, y: inner.y + inner.h * 0.6, h: inner.h * 0.4 }];
      fit(ty, str(ty, b, 'question', 24), r1, { lines: 2, max: 120, how: 'pop' });
      fit(ty, str(ty, b, 'cta', 22, true) || 'COMMENT A OR B', r2, { cls: 'chip', lines: 1, max: 74, at: 0.6, how: 'pop' });
      const ring = place(div('ring'), { x: card.x + card.w - 110, y: card.y + 20, w: 84, h: 84 });
      H.track((t) => { ring.style.setProperty('--p', String(clamp(1 - t / H.duration))); });
    }
  });

  def('truefalse', {
    good_for: 'myths, rumours and fan theories: a claim, TRUE / FALSE buttons, and the verdict slams on its word',
    fields: 'pic, claim: <=26, verdict: true|false, at: word',
    example: { pic: 'p1', claim: 'KIEF WAS JUST A MAID', verdict: false, at: 'assassin' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); if (typeof b.verdict !== 'boolean') fail(ty, '"verdict" must be true or false');
    const t0 = H.at(b.at), ph = photo(ty, b.pic, inset(Z.A, 8));
    labelOn(ty, ph, str(ty, b, 'claim', 26), { how: 'type', at: 0.1 });
    stampOn(ty, ph, b.verdict ? 'TRUE' : 'FALSE', t0, { color: b.verdict ? '#2ebd6b' : '#e0182d' });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const [l, r] = cols(inset(card, 40, 40), 2, 40);
      [['TRUE', l, true], ['FALSE', r, false]].forEach(([word, box, val]) => {
        const btn = place(div('btn ' + (val ? 'yes' : 'no')), box);
        fit(ty, word, inset(box, 20), { lines: 1, max: 120, how: 'cut' });
        H.track((t) => { const p = clamp((t - t0) / 0.25), right = val === b.verdict;
          btn.style.transform = `scale(${right ? 1 + 0.08 * p : 1 - 0.1 * p})`; btn.style.opacity = right ? 1 : 1 - 0.6 * p; btn.classList.toggle('lit', right && p > 0); });
      });
    }
    H.shake({ at: t0, amount: 16 });
  });

  def('clue', {
    good_for: 'foreshadowing and hidden details: a circle finds a small detail in the picture, and a magnified view shows it',
    fields: 'pic, spot: [x, y] (0-1, where the detail is in the picture - never the face), note: <=22, at: word, zoom?: 2-4',
    example: { pic: 'p4', spot: [0.8, 0.7], note: 'THE SAME DAGGER', at: 'arranged', zoom: 2.5 },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const P = S.pics[b.pic], sp = b.spot;
    if (!Array.isArray(sp) || sp.length !== 2 || sp.some((v) => !(v >= 0 && v <= 1))) fail(ty, '"spot" must be [x, y] with numbers from 0 to 1');
    const f = P.focus || [0.5, 0.4]; if (Math.abs(sp[0] - f[0]) < 0.18 && Math.abs(sp[1] - f[1]) < 0.16) fail(ty, '"spot" is on the face: pick a detail away from the face');
    const t0 = H.at(b.at), zoom = num(ty, b, 'zoom', 2, 4, 2.5), r = inset(Z.A, 8), ph = photo(ty, b.pic, r);
    const s = Math.max(r.w / P.w, r.h / P.h), rad = Math.min(r.w, r.h) * 0.14;
    const at_ = (g) => { const ox = (r.w - P.w * s) * g[0], oy = (r.h - P.h * s) * g[1]; return { ox, oy, X: r.x + ox + sp[0] * P.w * s, Y: r.y + oy + sp[1] * P.h * s }; };
    const inside = (q) => q.X >= r.x + rad && q.X <= r.x + r.w - rad && q.Y >= r.y + rad && q.Y <= r.y + r.h - rad;
    let q = at_(f);
    if (!inside(q)) {  // this crop hides the detail: frame the picture on the detail instead (the face may leave the frame)
      const g = [clamp(sp[0]), clamp(sp[1])]; q = at_(g);
      const im = ph.querySelector('.img'); im.style.backgroundPosition = `${g[0] * 100}% ${g[1] * 100}%`;
      const fx = (q.ox + f[0] * P.w * s) / r.w, fy = (q.oy + f[1] * P.h * s) / r.h;
      ph.dataset.focus = JSON.stringify(fx > 0.05 && fx < 0.95 && fy > 0.05 && fy < 0.95 ? [fx, fy] : [-5, -5]);
      if (!inside(q)) fail(ty, '"spot" is at the very edge of the picture: pick a detail nearer the middle');
    }
    const { X, Y } = q;
    H.circle({ x: X - rad, y: Y - rad + rad * 0.12, w: rad * 2, h: rad * 2 }, { at: t0, color: '#ffd84a', width: 10 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark');
      const noteH = Math.max(100, card.h * 0.22), zr = { x: card.x + 20, y: card.y + 20, w: card.w - 40, h: card.h - noteH - 50 };
      const q = fit(ty, '?', zr, { cls: 'num', lines: 1, max: 200, until: t0, how: 'cut' }); void q;
      const zp = photo(ty, b.pic, zr, { at: t0 + 0.3, how: 'pop', frame: 'panel' }), zi = zp.querySelector('.img');
      const zs = s * zoom; zi.style.backgroundSize = `${P.w * zs}px ${P.h * zs}px`;
      zi.style.backgroundPosition = `${zr.w / 2 - sp[0] * P.w * zs}px ${zr.h / 2 - sp[1] * P.h * zs}px`;
      zp.dataset.focus = JSON.stringify([-5, -5]);  // a magnified detail, no face in it
      fit(ty, str(ty, b, 'note', 22), { x: card.x + 20, y: zr.y + zr.h + 10, w: card.w - 40, h: card.h - zr.h - 40 }, { cls: 'chip', lines: 1, max: 76, at: t0 + 0.6, how: 'type' });
    }
  });

  def('status', {
    good_for: 'isekai and fantasy power: a game status window - level, bars, skills, and a LEVEL UP pop',
    fields: 'pic, name: <=12, job?: <=12, level?: {from: int, to: int, at: word}, bars: 1-3 [{label: <=4, value: 0-100, at: word}], skills?: 0-3 [{text: <=16, at: word}], popup?: {text: <=12, at: word}',
    example: { pic: 'p1', name: 'ARS', job: 'APPRAISER', level: { from: 12, to: 40, at: 'learns' }, bars: [{ label: 'HP', value: 80, at: 0 }, { label: 'INT', value: 99, at: 'learns' }], skills: [{ text: 'APPRAISAL', at: 'learns' }], popup: { text: 'LEVEL UP!', at: 'learns' } },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const name = str(ty, b, 'name', 12), job = str(ty, b, 'job', 12, true);
    const bars = list(ty, b, 'bars', 1, 3), skills = b.skills ? list(ty, b, 'skills', 0, 3) : [];
    const win = inset(Z.A, 6); panel(win, 'glass'); const inner = inset(win, 26, 22);
    let phR, txt; if (inner.w >= 760) { phR = { ...inner, w: inner.w * 0.46 }; txt = { x: inner.x + inner.w * 0.5, y: inner.y, w: inner.w * 0.5, h: inner.h }; }
    else { phR = { ...inner, h: inner.h * 0.62 }; txt = { x: inner.x, y: inner.y + inner.h * 0.66, w: inner.w, h: inner.h * 0.34 }; }
    photo(ty, b.pic, phR, { frame: 'plain' });
    const lv = b.level, n = 1 + (job ? 1 : 0) + (lv ? 1 : 0), tr = rows(txt, n, 10);
    fit(ty, name, tr[0], { cls: 'game', lines: 1, max: 100, how: 'type' });
    if (job) fit(ty, job, tr[1], { cls: 'game', lines: 1, max: 70, how: 'type', at: 0.2 });
    if (lv) {
      const from = Math.round(num(ty, lv, 'from', 0, 9999, undefined, 'level.from')), to = Math.round(num(ty, lv, 'to', 0, 9999, undefined, 'level.to')), t0 = H.at(lv.at);
      const d = fit(ty, `LV ${Math.max(from, to)}`, tr[n - 1], { cls: 'game', lines: 1, max: 100, how: 'cut' });
      H.track((t) => { d.textContent = 'LV ' + Math.round(t < t0 ? from : from + (to - from) * ease.out((t - t0) / 0.9)); });
      H.flash({ at: t0, color: '#5fd7ff', strength: 0.45 });
    }
    if (Z.B) {
      const card = inset(Z.B, 6), body = panel(card, 'glass'); const inner2 = inset(card, 30, 22);
      const rr = rows(inner2, bars.length + skills.length, 12); if (rr[0].h < 60) fail(ty, 'too many bars and skills for this space');
      const rowsEls = [];
      bars.forEach((x, i) => { const r = rr[i], t0 = when(x.at, 0);
        rowsEls.push(fit(ty, str(ty, x, 'label', 4, false, `bars[${i}].label`), { ...r, w: r.w * 0.24 }, { cls: 'game', lines: 1, max: 70, how: 'cut' }));
        rowsEls.push(bar({ x: r.x + r.w * 0.27, y: r.y + r.h * 0.2, w: r.w * 0.73, h: r.h * 0.6 }, num(ty, x, 'value', 0, 100, undefined, `bars[${i}].value`), t0, { cls: 'game', color: ['#2ebd6b', '#4aa3ff', '#ffd84a'][i] })); });
      skills.forEach((s, i) => rowsEls.push(fit(ty, '◆ ' + str(ty, s, 'text', 16, false, `skills[${i}].text`), rr[bars.length + i], { cls: 'game', lines: 1, max: 72, at: s.at, how: 'type' })));
      if (b.popup) {
        const t0 = H.at(b.popup.at), pt = str(ty, b.popup, 'text', 12, false, 'popup.text');
        fit(ty, pt, inset(card, 30), { lines: 1, max: 150, at: t0, until: t0 + 1.1, how: 'pop', color: '#ffd84a' });
        H.track((t) => { const on = t >= t0 && t < t0 + 1.1; for (const e of rowsEls) e.style.visibility = on ? 'hidden' : ''; });
        H.punch({ at: t0, amount: 0.07 });
      }
      void body;
    }
  });

  def('tier', {
    good_for: 'tier lists and rankings by group: S/A/B rows, characters drop into their row on their word',
    fields: 'tiers: 2-4 labels of <=3 chars (best first, e.g. ["S","A","B"]), items: 1-6 [{pic, tier: one of tiers, at: word}]',
    example: { tiers: ['S', 'A', 'B'], items: [{ pic: 'p2', tier: 'S', at: 'natasha' }, { pic: 'p3', tier: 'B', at: 'varge' }] },
  }, (b, Z, ty) => {
    H.background('dark');
    const tiers = list(ty, b, 'tiers', 2, 4).map((t, i) => str(ty, { t }, 't', 3, false, `tiers[${i}]`)), its = list(ty, b, 'items', 1, 6);
    const nA = Z.B ? Math.ceil(tiers.length / 2) : tiers.length;
    const rowBoxes = [...rows(Z.A, nA, 18), ...(Z.B ? rows(Z.B, tiers.length - nA, 18) : [])];
    const colors = ['#ff5a6e', '#ffaa4a', '#ffe14a', '#6ee07a'];
    tiers.forEach((t, i) => {
      const r = rowBoxes[i], lab = { x: r.x, y: r.y, w: 150, h: r.h };
      const d = place(div('card tierlab'), lab); d.style.background = colors[i];
      fit(ty, t, inset(lab, 14), { cls: 'head', lines: 1, max: 120, how: 'cut' });
      place(div('card tierrow'), { x: r.x + 160, y: r.y, w: r.w - 160, h: r.h });
      const mine = its.filter((x) => x.tier === t), per = Math.max(1, Math.floor((r.w - 170) / 300));
      if (mine.length > per) fail(ty, `tier "${t}" has room for ${per} item(s) in this layout`);
      mine.forEach((x, k) => { const j = its.indexOf(x); pic(ty, x.pic, `items[${j}].pic`);
        const w = (r.w - 170 - 16 * (per - 1)) / per;
        photo(ty, x.pic, { x: r.x + 170 + k * (w + 16), y: r.y + 8, w, h: r.h - 16 }, { at: H.at(x.at), how: 'drop' }); H.shake({ at: H.at(x.at) + 0.12, amount: 8 }); });
    });
    its.forEach((x, j) => { if (!tiers.includes(x.tier)) fail(ty, `items[${j}].tier "${x.tier}" is not one of the tiers`); });
  });

  def('family', {
    good_for: 'bloodlines and secret relatives: parents above, children below, joined by lines - and a hidden link that is revealed',
    fields: 'parents: 1-2 [{pic, name: <=12}], children: 1-3 [{pic, name: <=12, at: word}], secret?: {child: 1-3 (which child), text: <=12, at: word}',
    example: { parents: [{ pic: 'p1', name: 'THE DUKE' }], children: [{ pic: 'p2', name: 'NATASHA', at: 'natasha' }], secret: { child: 1, text: 'SECRET HEIR', at: 'assassin' } },
  }, (b, Z, ty) => {
    H.background('board');
    const ps = list(ty, b, 'parents', 1, 2), cs = list(ty, b, 'children', 1, 3);
    const sec = b.secret ? Math.round(num(ty, b.secret, 'child', 1, cs.length, undefined, 'secret.child')) - 1 : -1;
    const ts = b.secret ? H.at(b.secret.at) : Infinity;
    // children are face-down "?" circles until they are named, so the lower half is never empty
    const node = (o, r, at, path, child, i) => { pic(ty, o.pic, path + '.pic');
      panel(r, 'dark'); r = inset(r, 14);
      const nameH = Math.max(84, Math.min(96, r.h * 0.22)), nb = { x: r.x, y: r.y + r.h - nameH, w: r.w, h: nameH };
      const ph = photo(ty, o.pic, { x: r.x, y: r.y, w: r.w, h: r.h - nameH - 8 }, { frame: 'circle' });
      if (child) hiddenCard(ph, at);
      fit(ty, str(ty, o, 'name', 12, false, path + '.name'), nb, { cls: 'label', lines: 1, max: 62, at, until: i === sec ? ts : undefined, how: 'type' });
      if (i === sec) fit(ty, str(ty, b.secret, 'text', 12, false, 'secret.text'), nb, { cls: 'chip', lines: 1, max: 62, at: ts, how: 'pop' });
      return ph; };
    const top = H.grid(ps.length, Z.A, 40).map((r, i) => node(ps[i], inset(r, 6), 0, `parents[${i}]`, false, -1));
    const bot = Z.B ? H.grid(cs.length, Z.B, 30).map((r, i) => node(cs[i], inset(r, 6), H.at(cs[i].at), `children[${i}]`, true, i)) : [];
    bot.forEach((c, i) => H.string(top[0], c, { at: cs[i].at, color: '#e8e0d0' }));
    if (sec >= 0 && bot.length) { H.string(top[top.length - 1], bot[sec], { at: ts, color: '#e0182d', width: 8 }); H.shake({ at: ts, amount: 12 }); H.punch({ at: ts, amount: 0.05 }); }
  });

  def('breaking', {
    good_for: 'big news and shocking moments told like live TV: BREAKING NEWS bar, a headline, a scrolling ticker',
    fields: 'pic, headline: <=22, ticker: <=90, at?: word (the BREAKING bar slams in)',
    example: { pic: 'p2', headline: 'KIEF WAS AN ASSASSIN', ticker: 'INN ATTACK WAS PLANNED - VARGE USED FOR INFORMATION - ARS LEARNS THE TRUTH', at: 'learns' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const t0 = when(b.at, 0.2);
    const ph = photo(ty, b.pic, inset(Z.A, 8), { frame: 'plain', zoom: 1.05 }), bx = H.box(ph);
    const live = fit(ty, '● LIVE', { x: bx.x + 16, y: bx.y + 16, w: 270, h: 92 }, { cls: 'chip', lines: 1, max: 56, how: 'cut' });
    H.track((t) => { live.style.opacity = Math.floor(t * 2) % 2 ? 0.55 : 1; });
    const f = S.pics[b.pic].focus || [0.5, 0.4], barH = 96, by = f[1] <= 0.6 ? bx.y + bx.h - barH - 16 : bx.y + 110;
    fit(ty, 'BREAKING NEWS', { x: bx.x + 16, y: by, w: Math.min(bx.w - 32, 640), h: barH }, { cls: 'chip', lines: 1, max: 70, at: t0, how: 'pop' });
    H.punch({ at: t0, amount: 0.05 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24), tickH = 92;
      fit(ty, str(ty, b, 'headline', 22), { ...inner, h: inner.h - tickH - 20 }, { lines: 2, max: 130, at: t0 + 0.2, how: 'type' });
      const tk = place(div('ticker'), { x: card.x, y: card.y + card.h - tickH - 10, w: card.w, h: tickH });
      const s = document.createElement('span'); s.textContent = str(ty, b, 'ticker', 90) + '   •   '; tk.appendChild(s);
      const sw = s.offsetWidth || 2000;
      H.track((t) => { s.style.transform = `translateX(${card.w - ((t * 260) % (sw + card.w))}px)`; });
    }
  });

  def('bignumber', {
    good_for: 'one number that is the whole point ("500 YEARS", "3 TIMES", "#1"): it counts up big, with what it means',
    fields: 'pic, value: number, prefix?: <=3, suffix?: <=10, label: <=20, at: word, dur?: 0.5-3 seconds',
    example: { pic: 'p2', value: 3, suffix: ' TIMES', label: 'SHE FOOLED THEM', at: 'used' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const v = num(ty, b, 'value', -1e12, 1e12), t0 = H.at(b.at), dur = num(ty, b, 'dur', 0.5, 3, 1.2);
    const pre = str(ty, b, 'prefix', 3, true), suf0 = str(ty, b, 'suffix', 10, true), suf = /^[A-Za-z]/.test(suf0) ? ' ' + suf0 : suf0, dec = Math.round(v) !== v;
    photo(ty, b.pic, inset(Z.A, 8), { frame: 'plain', zoom: 1.06 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24);
      const [r1, r2] = [{ ...inner, h: inner.h * 0.66 }, { ...inner, y: inner.y + inner.h * 0.7, h: inner.h * 0.3 }];
      const fmt = (x) => pre + commas(x, dec) + suf, d = fit(ty, fmt(v), r1, { cls: 'num', lines: 1, max: 260, how: 'cut', color: '#ffd84a' });
      counter(d, v, t0, dur, fmt);
      fit(ty, str(ty, b, 'label', 20), r2, { cls: 'chip', lines: 2, max: 76, at: t0 + dur * 0.6, how: 'pop' });
      H.punch({ at: t0 + dur, amount: 0.06 });
    }
  });

  def('newspaper', {
    good_for: 'scandals and "the whole kingdom found out": a front page spins in and lands with the headline and the picture',
    fields: 'masthead: <=18 (paper name), headline: <=20, pic, sub: <=26, headline_at?: word',
    example: { masthead: 'THE ROYAL HERALD', headline: 'INN ATTACK PLANNED', pic: 'p4', sub: 'ASSASSIN HID AMONG THEM' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const paperR = inset(Z.A, 6), paper = panel(paperR, 'paper news');
    const inner = { x: 34, y: 26, w: paperR.w - 68, h: paperR.h - 52 };
    const mh = Math.min(96, inner.h * 0.15), hh = Math.min(170, inner.h * 0.26);
    const local = (r) => ({ x: paperR.x + r.x, y: paperR.y + r.y, w: r.w, h: r.h });
    const m = fit(ty, str(ty, b, 'masthead', 18), local({ ...inner, h: mh }), { cls: 'head', lines: 1, max: 80, how: 'cut' });
    const hl = fit(ty, str(ty, b, 'headline', 20), local({ x: inner.x, y: inner.y + mh + 10, w: inner.w, h: hh }), { cls: 'head', lines: 2, max: 140, at: when(b.headline_at, 0), how: 'cut' });
    const phR = local({ x: inner.x, y: inner.y + mh + hh + 20, w: inner.w, h: inner.h - mh - hh - 20 });
    const ph = photo(ty, b.pic, phR, { frame: 'plain' }); ph.querySelector('.img').style.filter = 'grayscale(1) contrast(1.15)';
    // everything on the page moves with it: move the elements into the paper
    for (const el of [m, hl, ph]) { paper.appendChild(el); el.style.left = px(parseFloat(el.style.left) - paperR.x); el.style.top = px(parseFloat(el.style.top) - paperR.y); }
    H.track((t) => { const p = ease.out(t / 0.6); paper.style.transform = `rotate(${(1 - p) * 540 - 2}deg) scale(${0.15 + 0.85 * p})`; paper.dataset.moving = p < 1 ? '1' : ''; });
    H.punch({ at: 0.6, amount: 0.05 });
    if (Z.B) { const card = inset(Z.B, 6); panel(card, 'dark'); fit(ty, str(ty, b, 'sub', 26), inset(card, 34, 26), { lines: 2, max: 120, at: 0.7, how: 'type' }); }
  });

  def('title', {
    good_for: 'opening a story like a film: a letterboxed shot, an episode/chapter kicker and the title',
    fields: 'pic, kicker: <=14 (e.g. "EPISODE 11"), title: <=22, at?: word',
    example: { pic: 'p4', kicker: 'EPISODE 11', title: 'THE INN ATTACK', at: 'inn' },
  }, (b, Z, ty) => {
    pic(ty, b.pic, 'pic'); H.background('blur', { pic: b.pic });
    const A = inset(Z.A, 4), lbH = Math.min(A.h, A.w / 1.9), lb = { x: A.x, y: A.y + (A.h - lbH) / 2, w: A.w, h: lbH };
    panel(A, 'black');
    photo(ty, b.pic, lb, { frame: 'plain', zoom: 1.1, how: 'fade' });
    if (Z.B) {
      const t0 = when(b.at, 0.3), card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 30, 24);
      const [r1, r2] = [{ ...inner, h: inner.h * 0.32 }, { ...inner, y: inner.y + inner.h * 0.38, h: inner.h * 0.62 }];
      fit(ty, str(ty, b, 'kicker', 14), r1, { cls: 'chip', lines: 1, max: 74, at: t0, how: 'type' });
      fit(ty, str(ty, b, 'title', 22), r2, { lines: 2, max: 140, at: t0 + 0.4, how: 'write' });
    }
  });

  def('comments', {
    good_for: 'answering the fans: REAL comments from our viewers (from get_audience_voice, quoted exactly, never invented) pop in under the picture',
    fields: 'pic, header?: <=14 (default "YOU SAID"), comments: 1-4 [{text: <=24, at: word}] - real viewer comments only, no usernames',
    example: { pic: 'p2', comments: [{ text: 'i KNEW kief was sus', at: 'learns' }] },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const cs = list(ty, b, 'comments', 1, 4), ts = cs.map((c) => H.at(c.at));
    photo(ty, b.pic, inset(Z.A, 8), { zoom: 1.04 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 26, 20), hh = 88;
      fit(ty, str(ty, b, 'header', 14, true) || 'YOU SAID', { ...inner, h: hh }, { cls: 'chip', lines: 1, max: 64, how: 'cut' });
      const area = { ...inner, y: inner.y + hh + 14, h: inner.h - hh - 14 }, fitN = Math.max(1, Math.floor(area.h / 170)), rr = rows(area, Math.min(fitN, cs.length), 12);
      cs.forEach((c, i) => {
        const d = fit(ty, '♥ ' + str(ty, c, 'text', 24, false, `comments[${i}].text`), rr[Math.min(i, rr.length - 1)], { cls: 'comment', lines: 2, max: 64, at: ts[i], how: 'pop' });
        H.track((t) => { let k = 0; for (let j = i + 1; j < cs.length; j++) if (t >= ts[j]) k++;
          const shown = cs.filter((_, j) => t >= ts[j]).length, slot = Math.min(shown, rr.length) - 1 - k;
          if (slot < 0) { d.style.visibility = 'hidden'; return; } d.style.visibility = ''; d.style.top = px(rr[slot].y + rr[slot].h / 2); });
      });
    }
  });

  def('notebook', {
    good_for: 'Senpai explaining or theorising: handwritten notes appear on lined paper next to a taped photo',
    fields: 'title: <=16, notes: 1-4 [{text: <=20, at: word}], pic, mark?: "underline"|"circle" (drawn on the last note)',
    example: { title: 'SENPAI NOTES', notes: [{ text: 'kief = natasha', at: 'natasha' }, { text: 'used varge', at: 'varge' }], pic: 'p2', mark: 'circle' },
  }, (b, Z, ty) => {
    H.background('dark');
    pic(ty, b.pic, 'pic'); const ns = list(ty, b, 'notes', 1, 4);
    const pg = inset(Z.A, 6); panel(pg, 'paper lines'); const inner = inset(pg, 40, 30), th = Math.min(120, inner.h * 0.2);
    fit(ty, str(ty, b, 'title', 16), { ...inner, h: th }, { cls: 'marker', lines: 1, max: 100, how: 'write' });
    const rr = rows({ ...inner, y: inner.y + th + 10, h: inner.h - th - 10 }, ns.length, 8);
    let last = null;
    ns.forEach((n, i) => { last = fit(ty, str(ty, n, 'text', 20, false, `notes[${i}].text`), rr[i], { cls: 'hand', lines: 1, max: 92, at: n.at, how: 'write' }); });
    if (b.mark && last) {
      const lt = H.at(ns[ns.length - 1].at) + 0.8, r = last.getBoundingClientRect(), box = { x: r.left - 34, y: r.top - 40, w: r.width + 68, h: r.height + 120 };
      if (b.mark === 'circle') H.circle(box, { at: lt, color: '#e0182d', width: 8 }); else H.underline(box, { at: lt, color: '#e0182d' });
    }
    if (Z.B) {
      const pr = inset(Z.B, 30), ph = photo(ty, b.pic, pr, { frame: 'plain', rotate: -2.5, how: 'drop', at: 0.1 });
      const tape = place(div('tape'), { x: pr.x + pr.w / 2 - 90, y: pr.y - 26, w: 180, h: 56 }); tape.style.transform = 'rotate(3deg)'; void ph;
    }
  });

  def('rewind', {
    good_for: '"wait, look again": VHS rewind back to an earlier moment that meant more than it seemed, then pause on it',
    fields: 'now: {pic}, then: {pic, label: <=16 (e.g. "EP 3")}, at: word (rewind starts), note?: <=22',
    example: { now: { pic: 'p2' }, then: { pic: 'p1', label: 'EP 9 - THE INN' }, at: 'later', note: 'SHE WAS ALREADY LYING' },
  }, (b, Z, ty) => {
    H.background('dark');
    const nw = b.now || {}, th = b.then || {}; pic(ty, nw.pic, 'now.pic'); pic(ty, th.pic, 'then.pic');
    const t0 = H.at(b.at), tp = t0 + 0.9, r = inset(Z.A, 8);
    const ph = photo(ty, nw.pic, r, { frame: 'plain' }), im = ph.querySelector('.img'); sequence(ph, [{ t: 0, pic: nw.pic }, { t: tp, pic: th.pic }]);
    const vhs = place(div('vhs'), r);
    H.track((t) => {
      const rw = t >= t0 && t < tp, paused = t >= tp;
      vhs.style.opacity = rw ? 1 : paused ? 0.45 : 0;
      im.style.filter = rw ? `blur(${2 + 2 * Math.sin(t * 40)}px) saturate(0.5) hue-rotate(${Math.sin(t * 25) * 20}deg)` : paused ? 'saturate(0.55) contrast(1.1)' : '';
      ph.style.transform = rw ? `translateX(${Math.sin(t * 61) * 8}px)` : '';
    });
    fit(ty, '◀◀ REWIND', { x: r.x + 20, y: r.y + 20, w: Math.min(440, r.w - 40), h: 84 }, { cls: 'osd', lines: 1, max: 64, at: t0, until: tp, how: 'cut' });
    fit(ty, '❚❚ PAUSE', { x: r.x + 20, y: r.y + 20, w: Math.min(380, r.w - 40), h: 84 }, { cls: 'osd', lines: 1, max: 64, at: tp, how: 'cut' });
    labelOn(ty, ph, str(ty, th, 'label', 16, false, 'then.label'), { at: tp + 0.1, focus: S.pics[th.pic].focus, cls: 'chip', prefer: 'bottom' });
    H.shake({ at: t0, amount: 8 });
    if (Z.B) {
      const card = inset(Z.B, 6); panel(card, 'dark'); const inner = inset(card, 34, 26);
      fit(ty, '▶ PLAY', inner, { cls: 'osd', lines: 1, max: 120, until: t0, how: 'cut' });
      const note = str(ty, b, 'note', 22, true);
      fit(ty, note || 'LOOK AGAIN', inner, { lines: 2, max: 130, at: tp + 0.2, how: 'type' });
      fit(ty, '◀◀', inner, { cls: 'osd', lines: 1, max: 200, at: t0, until: tp, how: 'cut' });
    }
  });
})();
