/* Unsent letter engine: shared machinery for every form (see forms.js) and Kon's ending (kon.js).
 *
 * The page is driven frame by frame: window.draw(t) paints the state at t seconds, nothing depends on the previous
 * frame (seeking is exact, recording at any fps gives the same picture). Coordinates are CSS px on a 540x960 stage;
 * the recorder renders at device scale 2 = 1080x1920.
 *
 * CONFIG (window.CONFIG, written by video/letters/render.py):
 *   form, layout, seed, title, to, signature, seal, brand, tagline,
 *   pics: [{src, focus: [x, y] (0-1, the subject's centre), w, h}],
 *   lines: [{text, pic, kind, words: [{w, s, e}]}]   (times in seconds on the Reel's clock),
 *   sign_at: [a, b]   when the signature is written, take: when Kon takes the letter (Reel clock)
 */
'use strict';
const W = 540, H = 960;
// Instagram / YouTube / Facebook draw their own buttons and caption over the bottom and the right edge: words stay inside.
const SAFE = { x0: 26, x1: 484, y0: 60, y1: 776 };
const cl = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const seg = (t, a, b) => cl((t - a) / (b - a));
const lerp = (a, b, k) => a + (b - a) * k;
const eio = k => { k = cl(k); return k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2; };
const eo = k => { k = cl(k); return 1 - Math.pow(1 - k, 3); };
const ei = k => { k = cl(k); return k * k * k; };
const back = k => { k = cl(k); const c = 1.6; return 1 + (c + 1) * Math.pow(k - 1, 3) + c * Math.pow(k - 1, 2); };
const $ = id => document.getElementById(id);
function rng(seed) { let a = (seed >>> 0) || 1; return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
function el(tag, cls, parent, style) { const d = document.createElement(tag); if (cls) d.className = cls; if (style) Object.assign(d.style, style); if (parent) parent.appendChild(d); return d; }
function box(d, b) { Object.assign(d.style, { left: b.x + 'px', top: b.y + 'px', width: b.w + 'px', height: b.h + 'px' }); }

/* ------------------------------------------------------------------ pictures
 * Original pictures only (owner, 12 Dec): no filters, no tints, no blur. A frame shows each picture cropped to fit
 * with the subject placed where the layout wants it (focus -> target), and a slow push-in while it is on screen. */
class Pictures {
  /* frame: the box the layout gives pictures. opts.band = {y, h}: where a wide still goes when filling the frame would
   * enlarge it past SOFT (a 16:9 screenshot on a full 9:16 screen is ~2.7x and looks soft): it is then shown whole-width
   * as a sharp band there instead, over the form's own backdrop. Each picture decides for itself. */
  constructor(parent, pics, frame, target, opts = {}) {
    this.frame = frame; this.target = target || { x: .5, y: .45 }; this.pics = pics; this.opts = opts;
    this.root = el('div', 'pics' + (opts.cls ? ' ' + opts.cls : ''), parent); box(this.root, frame);
    this.root.style.overflow = 'visible';
    // a band leaves the backdrop around it: a soft, darkened copy of the same picture fills that space (owner, 12 Dec:
    // "so many empty spaces in the reel")
    this.bgs = pics.map(p => { const d = el('div', 'picbg', this.root); d.style.backgroundImage = `url("${p.src}")`; return d; });
    this.wraps = pics.map(() => el('div', 'pic', this.root));
    this.imgs = pics.map((p, i) => { const im = el('img', '', this.wraps[i]); im.src = p.src; im.decoding = 'sync'; return im; });
    this.boxes = [];
    this.cuts = [];
  }
  size(i) { const img = this.imgs[i], p = this.pics[i]; return [img.naturalWidth || p.w || 1080, img.naturalHeight || p.h || 1080]; }
  scaleIn(b, i) { const [nw, nh] = this.size(i); return Math.max(b.w / nw, b.h / nh) * 1.09 * 2; }
  boxOf(i) {      // the picture's own box inside the frame (relative to the frame)
    if (this.boxes[i]) return this.boxes[i];
    const f = this.frame, full = { x: 0, y: 0, w: f.w, h: f.h, band: false };
    let b = full;
    const band = this.opts.band;
    if (band && this.scaleIn(full, i) > Pictures.SOFT) {
      const [nw, nh] = this.size(i);
      const h = Math.round(Math.min(band.h || f.h, f.w * nh / nw));
      b = { x: 0, y: band.y - f.y + Math.round(((band.h || h) - h) / 2), w: f.w, h, band: true };
    }
    box(this.wraps[i], b);
    this.wraps[i].classList.toggle('band', b.band);
    // the blurred fill covers the whole screen whenever this picture does not (a band, or a frame smaller than the
    // screen): owner, 12 Dec, "so many empty spaces in the reel"
    b.fill = b.band || f.w < W - 2 || f.h < H - 2;
    if (b.fill) box(this.bgs[i], { x: -f.x, y: -f.y, w: W, h: H });
    return (this.boxes[i] = b);
  }
  upscale() { return Math.max(1, ...this.imgs.map((_, i) => this.scaleIn(this.boxOf(i), i))); }
  // how much of the frame is covered by pictures at time t (a band leaves the backdrop showing)
  banded(i) { return this.boxOf(i).band; }
  setCuts(cuts) { this.cuts = cuts.slice().sort((a, b) => a.t - b.t); }   // [{t, pic}]
  /* the camera on a still (owner, 12 Dec: "camera moving edits over the still, a cinematic effect"): each picture gets
   * its own move, a push-in, a pull-back, a pan or a tilt, eased and ending on the face (the picture's focus point).
   * The picture is never edited: only framed. Never an edge of the picture on screen. */
  place(i, k, move) {
    const img = this.imgs[i], p = this.pics[i], f = this.boxOf(i);
    const [nw, nh] = this.size(i);
    const e = .5 - Math.cos(Math.PI * cl(k)) / 2;                   // ease in and out, like a camera operator
    const M = Pictures.MOVES[move % Pictures.MOVES.length];
    const zoom = M.z[0] + (M.z[1] - M.z[0]) * e;
    const s = Math.max(f.w / nw, f.h / nh) * zoom, w = nw * s, h = nh * s;
    const fx = (p.focus ? p.focus[0] : .5) * w, fy = (p.focus ? p.focus[1] : .4) * h;
    const tx = f.band ? .5 : this.target.x, ty = f.band ? .5 : this.target.y;
    // on the subject, then shifted along the move by up to the slack the zoom leaves: x/y go from `from` to 0
    const sx = (w - f.w) * .5, sy = (h - f.h) * .5;
    let x = tx * f.w - fx + M.pan * sx * (1 - e), y = ty * f.h - fy + M.tilt * sy * (1 - e);
    x = cl(x, f.w - w, 0); y = cl(y, f.h - h, 0);                    // never show an edge of the picture
    Object.assign(img.style, { width: w + 'px', height: h + 'px', transform: `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)` });
  }
  draw(t) {
    const cuts = this.cuts.length ? this.cuts : [{ t: 0, pic: 0 }];
    let ci = 0; cuts.forEach((c, i) => { if (t >= c.t) ci = i; });
    const cur = cuts[ci], prev = ci > 0 ? cuts[ci - 1] : null, next = cuts[ci + 1];
    const fade = eio(seg(t, cur.t, cur.t + .5));
    this.imgs.forEach((img, i) => {
      let o = 0;
      if (i === cur.pic) o = prev && prev.pic !== cur.pic ? fade : 1;
      else if (prev && i === prev.pic) o = 1 - fade;
      this.wraps[i].style.opacity = o;
      this.bgs[i].style.opacity = this.boxOf(i).fill ? o : 0;
      if (o > 0) {
        const c = i === cur.pic ? cur : prev, end = (i === cur.pic ? (next ? next.t : c.t + 6) : cur.t + .5);
        const k = cl((t - c.t) / Math.max(2, end - c.t + .5));
        this.place(i, k, cuts.indexOf(c) + (this.seed || 0));
      }
    });
  }
}
Pictures.SOFT = 1.6;
// z: zoom at the start and end of the shot; pan / tilt: where the frame starts, in units of the slack (+1 one side)
Pictures.MOVES = [
  { z: [1.04, 1.2], pan: 0, tilt: 0 },        // push in on the face
  { z: [1.16, 1.16], pan: 1, tilt: 0 },       // pan across to the face
  { z: [1.22, 1.05], pan: 0, tilt: 0 },       // pull back from the face to the scene
  { z: [1.16, 1.16], pan: 0, tilt: -1 },      // tilt down onto the face
  { z: [1.08, 1.2], pan: -1, tilt: 0 },       // push in while drifting the other way
];

/* ------------------------------------------------------------------ text
 * Rows are wrapped from the real font metrics, then written exactly as the voice says them: every word is revealed
 * over its own spoken time (hand = ink drawn left to right, type = letters typed with a cursor, brush = characters
 * appear stroke by stroke). Scrolling is a function of time, so every frame is reproducible. */
const measurer = document.createElement('canvas').getContext('2d');
function textWidth(font, s) { measurer.font = font; return measurer.measureText(s).width; }

class Writer {
  constructor(parent, o) {
    this.o = Object.assign({ mode: 'hand', size: 40, lh: 1.18, color: '#222', weight: 600, family: 'Hand', align: 'left',
      pad: [10, 10], minSize: 30, maxRowsInView: 0 }, o);
    this.root = el('div', 'writer', parent); box(this.root, o.box);
    this.inner = el('div', 'inner', this.root);
    this.rows = []; this.events = [];
  }
  font(size) { return `${this.o.weight} ${size}px ${this.o.family}`; }
  wrap(words, size, width) {
    const rows = []; let cur = [];
    const f = this.font(size), space = textWidth(f, ' ');
    let wsum = 0;
    words.forEach(w => {
      const ww = textWidth(f, w.w);
      if (cur.length && wsum + space + ww > width) { rows.push(cur); cur = []; wsum = 0; }
      wsum += (cur.length ? space : 0) + ww; cur.push(w);
    });
    if (cur.length) rows.push(cur);
    return rows;
  }
  layout(lines, signature, signAt) {
    const o = this.o, b = o.box;
    // never under the side buttons: wherever the form put the paper, the text stops at SAFE.x1
    // a tilted paper reaches further right at one corner (Actions, 12 Dec: a 1.2 deg letter put a line under them)
    const r0 = this.root.getBoundingClientRect(), m = new DOMMatrix(getComputedStyle(this.root).transform);
    const th = Math.atan2(m.b, m.a), cx = r0.left + r0.width / 2;
    const reach = cx + (b.x + b.w - o.pad[0] - this.root.offsetWidth / 2) * Math.cos(th) + Math.abs(Math.sin(th)) * this.root.offsetHeight / 2;
    const over = Math.max(0, reach - (SAFE.x1 - 4));
    const width = b.w - o.pad[0] * 2 - (o.indent || 0) - (o.align === 'center' ? 0 : over);
    const view = b.h - o.pad[1] * 2;
    // biggest size that keeps the scrolling gentle: at most ~1.6 views of text, never under minSize
    let size = o.size;
    const count = s => lines.reduce((n, l) => n + this.wrap(l.words, s, width).length, 0) + (signature ? 1 : 0);
    while (size > o.minSize && count(size) * size * o.lh > view * (o.fit || 1.35)) size -= 1;   // fit 1 = never scroll
    // a single word wider than the box (a long name) shrinks the text instead of spilling out
    lines.forEach(l => l.words.forEach(w => { while (size > o.minSize * .8 && textWidth(this.font(size), w.w) > width) size -= 1; }));
    this.size = size; this.lineH = Math.round(size * o.lh);
    this.root.style.font = this.font(size); this.root.style.lineHeight = this.lineH + 'px'; this.root.style.color = o.color;
    let y = o.pad[1];
    const mk = (words, cls, a, b2) => {
      const txt = words.map(w => w.w).join(' ');
      const d = el('div', 'row' + (cls ? ' ' + cls : ''), this.inner);
      d.textContent = txt;
      const f = this.font(size), full = textWidth(f, txt);
      let x = o.pad[0] + (o.indent || 0);
      if (o.align === 'center') x = (b.w - full) / 2;
      // the signature sits at the right like every row stops: before the side buttons (Actions, 12 Dec: "— Nia" under them)
      if (cls === 'sig') x = Math.max(o.pad[0], b.w - o.pad[0] - over - full - 6);
      d.style.left = x + 'px'; d.style.top = y + 'px'; d.style.width = (full + 24) + 'px';
      // character offsets: where each word starts and ends in px (for the ink edge and the pen)
      const spans = []; let off = 0; const sp = textWidth(f, ' ');
      words.forEach((w, i) => { const ww = textWidth(f, w.w); spans.push({ x0: off, x1: off + ww, s: w.s, e: w.e, w: w.w }); off += ww + (i < words.length - 1 ? sp : 0); });
      if (o.mode === 'brush' || o.mode === 'type') {
        d.textContent = '';
        words.forEach((w, i) => { const s = el('span', 'w', d); s.textContent = w.w + (i < words.length - 1 ? ' ' : ''); });
      }
      const row = { d, y, x, full, spans, a, b: b2, txt, cls };
      this.rows.push(row); y += this.lineH;
      return row;
    };
    lines.forEach((l, li) => {
      this.wrap(l.words, size, width).forEach((ws, k) => {
        const row = mk(ws, [l.kind === 'ps' ? 'ps' : '', k === 0 ? 'first' : ''].filter(Boolean).join(' '), ws[0].s, ws[ws.length - 1].e);
        row.li = li;
      });
    });
    if (signature) {
      y += Math.round(this.lineH * .15);
      const a = signAt[0], b2 = signAt[1], parts = signature.split(' ');
      const n = parts.length, words = parts.map((w, i) => ({ w, s: a + (b2 - a) * i / n, e: a + (b2 - a) * (i + 1) / n }));
      this.sig = mk(words, 'sig', a, b2);
    }
    this.view = view; this.total = y + o.pad[1];
  }
  scrollAt(t) {
    // each row asks for the scroll that keeps it (plus a little air) inside the view, from just before it is written
    let s = 0;
    this.rows.forEach(r => {
      const want = Math.max(0, r.y + this.lineH + this.o.pad[1] - this.o.box.h + 4);
      if (want > s) { const k = eio(seg(t, r.a - .35, r.a + .15)); s = lerp(s, want, k); }
    });
    // Never let the inner content translate beyond its final page. This turns overflow into a bounded page
    // instead of letting later accumulated lines leak below the paper and platform safe area.
    const max = Math.max(0, this.total - this.o.box.h);
    return cl(s, 0, max);
  }
  revealed(row, t) {   // px of the row written by time t
    let px = 0;
    row.spans.forEach(sp => { const k = seg(t, sp.s, Math.max(sp.s + .06, sp.e)); if (k > 0) px = sp.x0 + (sp.x1 - sp.x0) * k; });
    return px;
  }
  draw(t) {
    const scroll = this.scrollAt(t);
    this.inner.style.transform = `translateY(${-scroll}px)`;
    // a row scrolled half out of the top fades away instead of being cut in half
    const fade = scroll > 1 ? `linear-gradient(transparent 0, transparent ${this.o.pad[1] * .3}px, #000 ${this.o.pad[1] + this.lineH * .9}px)` : 'none';
    this.root.style.maskImage = fade; this.root.style.webkitMaskImage = fade;
    let pen = null;
    this.rows.forEach(r => {
      const px = this.revealed(r, t), done = px >= r.full - .5;
      const top = r.y - scroll;
      r.d.style.visibility = top + this.lineH < -2 || top > this.o.box.h ? 'hidden' : 'visible';
      if (this.o.mode === 'hand') {
        r.d.style.clipPath = done ? 'none' : `inset(-12px ${Math.max(0, r.full + 24 - px)}px -14px -12px)`;
        if (px > 0 && !done) pen = { x: r.x + px, y: top + this.lineH * .62 };
      } else if (this.o.mode === 'type') {
        const spans = r.d.children;
        r.spans.forEach((sp, i) => {
          const k = seg(t, sp.s, Math.max(sp.s + .06, sp.e)), n = Math.round(sp.w.length * k);
          spans[i].textContent = k <= 0 ? '' : sp.w.slice(0, n) + (i < r.spans.length - 1 && k >= 1 ? ' ' : '');
        });
        if (px > 0 && !done) pen = { x: r.x + px, y: top, cursor: true };
      } else {   // brush: each word fades in from a soft blur while it is said
        const spans = r.d.children;
        r.spans.forEach((sp, i) => {
          const k = eo(seg(t, sp.s - .05, Math.max(sp.s + .25, sp.e)));
          spans[i].style.opacity = k; spans[i].style.filter = k >= 1 ? 'none' : `blur(${(1 - k) * 3}px)`;
        });
      }
    });
    this.pen = pen;
    return scroll;
  }
  // what is on screen at time t, for the checks
  audit(t, report) {
    const scroll = this.scrollAt(t), b = this.o.box;
    this.rows.forEach(r => {
      if (r.full > b.w - this.o.pad[0] + 2 && this.o.align !== 'center') report.push(`row wider than its box: "${r.txt.slice(0, 40)}"`);
      if (r.x < -1 || r.x + r.full > b.w + 1) report.push(`row outside its box: "${r.txt.slice(0, 40)}"`);
    });
    // the row being written must be fully inside the view
    this.rows.forEach(r => {
      if (t >= r.a && t <= r.b + .3) {
        const top = r.y - scroll;
        if (top < -1 || top + this.lineH > b.h + 1) report.push(`row being written is out of view at ${t.toFixed(2)}s: "${r.txt.slice(0, 30)}"`);
      }
    });
    if (this.size < this.o.minSize) report.push(`text too small (${this.size}px)`);
  }
}

/* ------------------------------------------------------------------ title (the hook on frame 0) */
function titleBlock(parent, text, y, color, shadow) {
  const d = el('div', 'title', parent);
  d.textContent = text || '';
  let size = 17; while (size > 11 && textWidth(`700 ${size}px Mincho`, text) + text.length * size * .28 > SAFE.x1 - SAFE.x0 - 10) size -= 1;
  Object.assign(d.style, { top: y + 'px', fontSize: size + 'px', color, textShadow: shadow || 'none' });
  return d;
}

/* ------------------------------------------------------------------ checks
 * window.audit() is run by the recorder at a few moments. Everything a viewer would call a mistake and that the page
 * itself can measure: words outside the safe area, rows out of their box, the row being spoken off screen, text too
 * small, pictures that did not load, fonts that did not load. */
function rectOf(d) { const r = d.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; }
function auditCommon(t, report, writer, picsList) {
  ['Hand', 'Marker', 'Mincho', 'Ui', 'Type'].forEach(f => { if (!document.fonts.check(`20px ${f}`)) report.push(`font ${f} did not load`); });
  (picsList || []).forEach(P => P.imgs.forEach((img, i) => { if (!img.complete || !img.naturalWidth) report.push(`picture ${i} did not load`); }));
  if (writer) {
    writer.audit(t, report);
    const vb = rectOf(writer.root);
    writer.rows.forEach(r => {
      if (r.d.style.visibility === 'hidden' || writer.revealed(r, t) <= 0) return;   // only words already on screen count
      const rr = rectOf(r.d);
      const top = Math.max(rr.y, vb.y), bottom = Math.min(rr.y + writer.lineH, vb.y + vb.h);
      if (bottom > top && (bottom > SAFE.y1 + 1 || top < SAFE.y0 - 1)) report.push(`words outside the safe area at y=${Math.round(top)}..${Math.round(bottom)}: "${r.txt.slice(0, 30)}"`);
      const right = Math.min(rr.x + r.full, vb.x + vb.w);
      if (right > SAFE.x1 + 1 && bottom > 430) report.push(`words under the side buttons: "${r.txt.slice(0, 30)}"`);
    });
  }
}
