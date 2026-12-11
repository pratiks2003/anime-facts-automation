/* More forms (owner, 12 Dec: "create all these as well, top notch"). Same contract as forms.js:
 *   FORMS[name](stage, C) -> { intro, draw(t), audit(t, report), pictures: [Pictures], writer }
 * Every layout keeps words inside SAFE and away from faces: the picture is a sharp band above (or below) the letter,
 * or fills the screen when it is tall enough (Pictures decides per picture). */
'use strict';

/* ------------------------------------------------------------------ shared geometry
 * L0: the letter at the bottom, a big picture above.  L1: the letter at the top, picture below.  L2: a thin cinematic
 * strip of picture and a tall letter, narrower and off-centre. Seeded jitter so no two Reels share exact dimensions. */
function geo(L, R, o = {}) {
  const w0 = o.w || 470;
  if (L === 1) {
    const h = o.topH || 330, y = 104 + Math.round(R() * 8);
    return { sheet: { x: Math.round((W - w0) / 2 + (R() - .5) * 12), y, w: w0, h }, band: { y: y + h + 24, h: 296 }, target: { x: .5, y: .72 } };
  }
  const top = L === 2 ? 322 + Math.round(R() * 16) : (o.top || 452) + Math.round(R() * 22);
  const w = L === 2 ? w0 - 40 : w0;
  const x = L === 2 ? (R() < .5 ? 26 : 62) : Math.round((W - w) / 2 + (R() - .5) * 10);
  return { sheet: { x, y: top, w, h: SAFE.y1 - top - (o.bottomGap || 6) }, band: { y: 100, h: top - 116 }, target: { x: .5, y: .26 } };
}
function bandPictures(stage, C, g) {
  const pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, g.target);
  pics.opts.band = g.band; pics.setCuts(cutsFor(C));
  return pics;
}
function titleFor(stage, C, L) { return shadowTitle(stage, C, L === 1 ? 64 : 70); }
function svg(parent, cls, w, h, inner, vb) {
  const d = el('div', cls, parent); d.innerHTML = `<svg width="${w}" height="${h}" viewBox="${vb || `0 0 ${w} ${h}`}">${inner}</svg>`; return d;
}
function stampAt(parent, text, cls) { const d = el('div', 'stamp ' + (cls || ''), parent); d.textContent = text; return d; }
function slam(d, t, a, rot) {   // a stamp hitting the page at time a
  const k = seg(t, a, a + .14);
  d.style.opacity = k > 0 ? 1 : 0;
  d.style.transform = `rotate(${rot || -8}deg) scale(${k > 0 ? 1 + 1.4 * (1 - eo(k)) : 0})`;
}
function auditAll(t, r, writers, pics) { writers.forEach((w, i) => auditCommon(t, r, w, i === 0 ? pics : [])); }
function speaking(C, t) { for (const l of C.lines) for (const w of l.words) if (t >= w.s - .02 && t <= w.e + .04) return true; return false; }
function lineEnd(l) { return l.words[l.words.length - 1].e; }
function clock(sec) { sec = Math.max(0, Math.floor(sec)); return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`; }
function dialog(stage, b, head, sub, buttons, cls) {   // the phone's own "are you sure?" box; the last button is the one pressed
  const d = el('div', 'dlg' + (cls ? ' ' + cls : ''), stage); box(d, b);
  d.innerHTML = `<div class="dh"></div><div class="ds"></div><div class="db">${buttons.map(x => `<span>${esc(x)}</span>`).join('')}</div>`;
  d.querySelector('.dh').textContent = head; d.querySelector('.ds').textContent = sub || '';
  return d;
}
function showDialog(d, t, a, press) {
  const k = seg(t, a, a + .28);
  d.style.opacity = k > 0 ? eo(k) : 0; d.style.transform = `scale(${lerp(.86, 1, back(k))})`;
  const bs = d.querySelectorAll('.db span'); bs.forEach((s, i) => s.classList.toggle('on', i === bs.length - 1 && t >= press));
}
function fitText(text, font, size, min, width) { let s = size; while (s > min && textWidth(`${font.replace('$', s)}`, text) > width) s -= 1; return s; }

Object.assign(LAYOUTS, {
  diary: 3, sticky: 3, postcard: 3, book: 3, classnote: 3, plane: 3, crane: 3,
  tanabata: 3, window: 3, sand: 3,
  voicemail: 3, search: 3, notes: 3, chat: 3,
  typewriter: 3, cassette: 3, wanted: 3,
});

Object.assign(FORMS, {
  /* ---------------------------------------------------------------- a diary page: date, pressed flower, a tear */
  diary(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 340 });
    stage.classList.add('desk');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const P = el('div', 'diary', stage); box(P, g.sheet);
    P.style.transform = `rotate(${(R() - .5) * 2.2}deg)`;
    const date = el('div', 'diary-date', P); date.textContent = C.date || '';
    const ink = ['#24305e', '#2b2540', '#3d2a1c'][Math.floor(R() * 3)];
    const wb = { x: 0, y: 34, w: g.sheet.w, h: g.sheet.h - 34 };
    const writer = new Writer(P, { box: wb, mode: 'hand', family: 'Hand', weight: 600, size: 42, minSize: 33, lh: 1.14, color: ink, pad: [26, 8], indent: 14 });
    writer.layout(C.lines, C.signature, C.sign_at);
    writer.inner.style.backgroundImage = `repeating-linear-gradient(transparent 0 ${writer.lineH - 1}px, rgba(90,120,170,.28) ${writer.lineH - 1}px ${writer.lineH}px)`;
    writer.inner.style.backgroundPosition = `0 ${8 + Math.round(writer.lineH * .1)}px`; writer.inner.style.height = Math.max(wb.h, writer.total + 40) + 'px';
    const flower = svg(P, 'flower', 70, 90, `<g opacity=".8"><path d="M35 88 C33 60 36 40 35 20" stroke="#6f7f4a" stroke-width="2.5" fill="none"/>${[0, 72, 144, 216, 288].map(a => `<ellipse cx="35" cy="14" rx="7" ry="13" fill="#c9708a" transform="rotate(${a} 35 22)" opacity=".85"/>`).join('')}<circle cx="35" cy="22" r="5" fill="#e8c35a"/><path d="M35 60 q-14 -6 -18 -16 q12 2 18 12" fill="#7d8f52"/></g>`);
    Object.assign(flower.style, { right: '8px', bottom: '6px', transform: `rotate(${-14 + R() * 10}deg)` });
    const tear = el('div', 'tear', P);
    const pen = penDot(stage, ink);
    const [sa] = C.sign_at;
    return {
      intro: .5, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .45));
        P.style.transformOrigin = '0 50%'; P.style.transform = `perspective(900px) rotateY(${lerp(-70, 0, k)}deg) rotate(${(L === 2 ? .8 : -.6)}deg)`;
        P.style.opacity = lerp(.2, 1, k);
        writer.draw(t); placePen(pen, writer, { x: g.sheet.x + wb.x, y: g.sheet.y + wb.y }, t);
        const sig = writer.sig;
        if (sig) { const q = eo(seg(t, sa - .2, sa + .8)); tear.style.opacity = q * .55; tear.style.left = Math.max(20, sig.x - 70) + 'px';
          tear.style.top = (wb.y + sig.y - writer.scrollAt(t) - 10) + 'px'; tear.style.transform = `scale(${lerp(.3, 1, q)})`; }
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- sticky notes slapped on one by one */
  sticky(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 340, top: 440 });
    stage.classList.add(L === 1 ? 'fridge' : 'desk');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const colors = ['#fff27a', '#ffc2d4', '#b9f3c9', '#bfe3ff', '#ffd59a'];
    const a = g.sheet, slotH = Math.floor((a.h - 14) / 2);
    const notes = C.lines.map((line, i) => {
      const n = el('div', 'sticky', stage);
      const w = a.w - 26 - Math.round(R() * 20), x = a.x + 6 + Math.round(R() * 18), y = a.y + (i % 2) * (slotH + 14);
      box(n, { x, y, w, h: slotH });
      n.style.background = colors[(i + Math.floor(R() * 5)) % colors.length];
      n.style.zIndex = 10 + i;
      const last = i === C.lines.length - 1;
      const writer = new Writer(n, { box: { x: 0, y: 6, w, h: slotH - 10 }, mode: 'hand', family: 'Marker', weight: 400, size: 27, minSize: 18, lh: 1.22,
        color: '#262019', pad: [16, 6], fit: 1 });
      writer.layout([line], last ? C.signature : null, last ? C.sign_at : null);
      return { n, writer, rot: (R() - .5) * 7, at: Math.max(0, line.words[0].s - .3) };
    });
    return {
      intro: .4, pictures: [pics], writer: notes[0].writer,
      draw(t) {
        pics.draw(t);
        notes.forEach(o => {
          const k = seg(t, o.at, o.at + .22);
          o.n.style.opacity = k > 0 ? 1 : 0;
          o.n.style.transform = `rotate(${o.rot}deg) scale(${k > 0 ? lerp(1.3, 1, back(k)) : 1})`;
          o.writer.draw(t);
        });
      },
      audit(t, r) { auditAll(t, r, notes.filter(o => t >= o.at).map(o => o.writer).slice(-2), [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a postcard: the picture is its front, the words its back */
  postcard(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 330 });
    stage.classList.add('desk', 'postcard-stage');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const P = el('div', 'postcard', stage); box(P, g.sheet);
    const split = Math.round(g.sheet.w * .64);
    el('div', 'pc-divider', P).style.left = split + 'px';
    const stampBox = el('div', 'pc-stamp', P); stampBox.innerHTML = `<span>${esc(C.seal_char || '秘')}</span>`;
    const addr = el('div', 'pc-addr', P); addr.style.left = (split + 14) + 'px'; addr.innerHTML = `<div>To:</div><div class="nm"></div><i></i><i></i><i></i>`;
    addr.querySelector('.nm').textContent = C.to || '';
    const postmark = stampAt(P, `UNSENT · ${C.date || ''}`, 'postmark');
    const wb = { x: 0, y: 0, w: split, h: g.sheet.h };
    const writer = new Writer(P, { box: wb, mode: 'hand', family: 'Hand', weight: 600, size: 36, minSize: 28, lh: 1.12, color: '#22304f', pad: [20, 14] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const pen = penDot(stage, '#22304f');
    const [, sb] = C.sign_at;
    return {
      intro: .55, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eio(seg(t, 0, .5));
        P.style.transform = `perspective(1000px) rotateX(${lerp(80, 0, k)}deg) rotate(${(L === 2 ? 1.2 : -.8)}deg)`; P.style.opacity = lerp(.3, 1, k);
        writer.draw(t); placePen(pen, writer, g.sheet, t);
        Object.assign(postmark.style, { left: (g.sheet.w - 150) + 'px', top: '18px' }); slam(postmark, t, sb + .05, -14);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a note hidden in a book: it slides out and unfolds */
  book(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 340, w: 480 });
    stage.classList.add('desk');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const B = el('div', 'book', stage); box(B, { x: g.sheet.x - 6, y: g.sheet.y + 26, w: g.sheet.w + 12, h: g.sheet.h - 20 });
    el('div', 'pg l', B); el('div', 'pg r', B); el('div', 'gutter', B);
    const N = el('div', 'booknote', stage);
    const nb = { x: g.sheet.x + 26, y: g.sheet.y, w: g.sheet.w - 52, h: g.sheet.h - 4 };
    const writer = new Writer(N, { box: { x: 0, y: 0, w: nb.w, h: nb.h }, mode: 'hand', family: 'Hand', weight: 600, size: 38, minSize: 29, lh: 1.13, color: '#2b2540', pad: [20, 14] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const pen = penDot(stage, '#2b2540');
    return {
      intro: .9, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const slide = eo(seg(t, .05, .45)), open = eio(seg(t, .45, .85));
        const h = lerp(46, nb.h, open);
        box(N, { x: nb.x, y: nb.y + lerp(nb.h * .55, 0, slide) + (nb.h - h) * (1 - open) * .5, w: nb.w, h });
        N.style.opacity = slide > 0 ? 1 : 0; N.style.transform = `rotate(${lerp(-4, (L === 2 ? 1 : -1), slide)}deg)`;
        N.classList.toggle('folded', open < 1);
        writer.inner.style.translate = `0 ${-(nb.h - h) * .5}px`;
        writer.draw(t); placePen(pen, writer, nb, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a folded class note, doodles in the margin */
  classnote(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 340 });
    stage.classList.add('school');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const P = el('div', 'classnote', stage); box(P, g.sheet);
    const writer = new Writer(P, { box: { x: 0, y: 14, w: g.sheet.w, h: g.sheet.h - 14 }, mode: 'hand', family: 'Hand', weight: 600, size: 40, minSize: 31, lh: 1.12,
      color: '#34343c', pad: [22, 6], indent: 30 });
    writer.layout(C.lines, C.signature, C.sign_at);
    writer.inner.style.backgroundImage = `repeating-linear-gradient(transparent 0 ${writer.lineH - 1}px, rgba(80,130,200,.35) ${writer.lineH - 1}px ${writer.lineH}px)`;
    writer.inner.style.backgroundPosition = `0 ${6 + Math.round(writer.lineH * .1)}px`; writer.inner.style.height = Math.max(g.sheet.h, writer.total + 40) + 'px';
    el('div', 'margin', P);
    const doodles = svg(P, 'doodles', 40, 200, `<g fill="none" stroke="#5a6fb0" stroke-width="2" opacity=".75"><path d="M20 20 l4 9 9 1 -7 6 2 9 -8 -5 -8 5 2 -9 -7 -6 9 -1z"/><path d="M20 92 c-10 -12 -22 2 0 18 c22 -16 10 -30 0 -18z" stroke="#d05a7a"/><path d="M8 160 q12 -18 24 0 q-12 18 -24 0" /></g>`);
    Object.assign(doodles.style, { left: '2px', top: '40px' });
    const pen = penDot(stage, '#34343c');
    return {
      intro: .7, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eio(seg(t, 0, .6));
        P.style.transform = `rotate(${lerp(45, L === 2 ? 1.2 : -.8, k)}deg) scale(${lerp(.18, 1, k)})`; P.style.opacity = lerp(.6, 1, k);
        P.style.borderRadius = `${lerp(12, 2, k)}px`;
        writer.draw(t); placePen(pen, writer, g.sheet, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a paper plane flies in and unfolds */
  plane(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 330 });
    stage.classList.add('sky');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const P = el('div', 'plane-sheet', stage); box(P, g.sheet);
    const plane = svg(stage, 'plane', 120, 80, `<path d="M4 40 L116 6 L70 74 L56 48 Z" fill="#fbfbf6" stroke="#9aa3b5" stroke-width="2"/><path d="M116 6 L56 48 L46 70 Z" fill="#dfe3ea" stroke="#9aa3b5" stroke-width="2"/>`);
    const writer = new Writer(P, { box: { x: 0, y: 0, w: g.sheet.w, h: g.sheet.h }, mode: 'hand', family: 'Hand', weight: 600, size: 40, minSize: 31, lh: 1.13, color: '#2a3550', pad: [22, 14] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const pen = penDot(stage, '#2a3550');
    const cx = g.sheet.x + g.sheet.w / 2, cy = g.sheet.y + g.sheet.h / 2;
    return {
      intro: .95, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const fly = seg(t, 0, .55), k = eo(fly);
        const px = lerp(-140, cx - 60, k), py = lerp(cy - 260, cy - 40, k) + Math.sin(fly * Math.PI) * -60;
        plane.style.transform = `translate(${px}px, ${py}px) rotate(${lerp(-18, 8, k)}deg) scale(${lerp(.8, 1.1, k)})`;
        plane.style.opacity = t < .6 ? 1 : 1 - seg(t, .6, .72);
        const open = eio(seg(t, .55, .95));
        P.style.opacity = t >= .55 ? 1 : 0;
        P.style.transform = `scale(${lerp(.22, 1, open)}, ${lerp(.12, 1, open)}) rotate(${lerp(10, L === 2 ? 1 : -.6, open)}deg)`;
        P.style.setProperty('--crease', (1 - open * .6).toFixed(2));
        writer.draw(t); placePen(pen, writer, g.sheet, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- an origami crane unfolds: the words were inside */
  crane(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 340, w: 460 });
    stage.classList.add('washi');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const hue = [['#f6d9e1', '#e9a8bb'], ['#dce9f6', '#9fbfe0'], ['#f4ead2', '#dcc08a']][Math.floor(R() * 3)];
    const P = el('div', 'crane-sheet', stage); box(P, g.sheet);
    P.style.background = `repeating-linear-gradient(45deg, transparent 0 46px, rgba(0,0,0,.035) 46px 47px), repeating-linear-gradient(-45deg, transparent 0 46px, rgba(0,0,0,.035) 46px 47px), radial-gradient(circle at 30% 20%, ${hue[0]}, ${hue[1]})`;
    const crane = svg(stage, 'crane', 150, 120, `<g stroke="#8a4a5e" stroke-width="1.5" stroke-linejoin="round"><path d="M75 60 L20 20 L70 70 Z" fill="${hue[1]}"/><path d="M75 60 L135 12 L82 70 Z" fill="${hue[0]}"/><path d="M70 70 L82 70 L76 110 Z" fill="${hue[1]}"/><path d="M76 66 L18 78 L12 64 Z" fill="${hue[0]}"/><path d="M80 66 L132 82 L138 70 Z" fill="${hue[0]}"/></g>`);
    const writer = new Writer(P, { box: { x: 0, y: 0, w: g.sheet.w, h: g.sheet.h }, mode: 'hand', family: 'Hand', weight: 600, size: 40, minSize: 31, lh: 1.13, color: '#3a2230', pad: [24, 16] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const pen = penDot(stage, '#3a2230');
    const cx = g.sheet.x + g.sheet.w / 2, cy = g.sheet.y + g.sheet.h / 2;
    return {
      intro: .95, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const hover = Math.sin(t * 3) * 5, gone = seg(t, .35, .7);
        crane.style.transform = `translate(${cx - 75}px, ${cy - 60 + hover}px) rotate(${gone * 90}deg) scale(${lerp(1, .4, gone)})`;
        crane.style.opacity = 1 - gone;
        const open = eio(seg(t, .4, .92));
        P.style.opacity = t >= .4 ? 1 : 0;
        P.style.transform = `rotate(${lerp(45, L === 2 ? 1.2 : -.6, open)}deg) scale(${lerp(.15, 1, open)})`;
        writer.draw(t); placePen(pen, writer, g.sheet, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- tanabata: a wish strip on bamboo under the stars */
  tanabata(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 340, w: 380 });
    stage.classList.add('stars');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, strip = { x: s.x, y: s.y + 26, w: s.w, h: s.h - 26 };
    const paper = ['#f6c7d3', '#c9e4f7', '#fbe7a6', '#cfeccf', '#e2d1f4'][Math.floor(R() * 5)];
    const leaves = Array.from({ length: 9 }, (_, i) => { const x = 20 + i * 60 + R() * 30, up = R() < .5;
      return `<path d="M${x} 30 q${18 + R() * 10} ${up ? -26 : 22} ${52 + R() * 20} ${up ? -14 : 16} q-${30} ${up ? 2 : -4} -${52 + R() * 20} ${up ? 14 : -16}z" fill="${['#4f8a3c', '#3d7330', '#6aa34d'][i % 3]}"/>`; }).join('');
    const branch = svg(stage, 'bamboo', W, 60, `<path d="M-10 32 Q270 22 560 36" stroke="#7aa35a" stroke-width="7" fill="none"/><path d="M-10 32 Q270 22 560 36" stroke="#a9cf86" stroke-width="2" fill="none" transform="translate(0,-2)"/>${leaves}`);
    Object.assign(branch.style, { left: 0, top: (s.y - 30) + 'px' });
    [[10, 0], [W - 50, 1]].forEach(([gx, i]) => { const d = el('div', 'tanzaku ghost', stage); box(d, { x: gx, y: s.y - 4 + i * 10, w: 38, h: 150 + i * 30 });
      d.style.background = ['#f6c7d3', '#c9e4f7', '#fbe7a6', '#cfeccf', '#e2d1f4'][Math.floor(R() * 5)]; d.style.transform = `rotate(${(R() - .5) * 6}deg)`; });
    const string = el('div', 'tz-string', stage); box(string, { x: s.x + s.w / 2 - 1, y: s.y, w: 2, h: 30 });
    const P = el('div', 'tanzaku', stage); box(P, strip); P.style.background = `linear-gradient(90deg, rgba(0,0,0,.05), transparent 8%, transparent 92%, rgba(0,0,0,.05)), ${paper}`;
    el('div', 'tz-hole', P);
    const writer = new Writer(P, { box: { x: 0, y: 14, w: strip.w, h: strip.h - 14 }, mode: 'brush', family: 'Mincho', weight: 700, size: 29, minSize: 22, lh: 1.4, color: '#2a1c14', pad: [26, 14] });
    writer.layout(C.lines, C.signature, C.sign_at);
    return {
      intro: .6, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const drop = eo(seg(t, 0, .5)), sway = Math.sin(t * 1.25) * .8 * (1 - .4 * seg(t, 0, 2)) + Math.sin(t * .4) * .3;
        P.style.transformOrigin = `50% -26px`; P.style.transform = `translateY(${lerp(-strip.h * .5, 0, drop)}px) rotate(${sway}deg)`;
        P.style.opacity = drop; string.style.opacity = drop;
        branch.style.transform = `translateY(${Math.sin(t * 1.25) * 1.5}px)`;
        writer.draw(t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- written with a finger on a fogged, rainy window */
  window(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 350 });
    stage.classList.add('rain');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'fog', stage); box(P, s);
    const streaks = Array.from({ length: 7 }, () => { const d = el('div', 'streak', P); const o = { d, x: 10 + R() * (s.w - 20), at: .6 + R() * 6, len: 60 + R() * 160 }; d.style.left = o.x + 'px'; return o; });
    const writer = new Writer(P, { box: { x: 0, y: 0, w: s.w, h: s.h }, mode: 'hand', family: 'Hand', weight: 700, size: 44, minSize: 34, lh: 1.12, color: 'rgba(255,255,255,.9)', pad: [26, 16] });
    writer.layout(C.lines, C.signature, C.sign_at); writer.root.classList.add('finger');
    const drops = Array.from({ length: 30 }, () => { const d = el('div', 'drop', P); const z = 4 + R() * 9; box(d, { x: R() * s.w, y: 0, w: z, h: z * 1.15 });
      return { d, y0: R() * s.h, v: R() < .3 ? 30 + R() * 60 : 0, z }; });
    const pen = penDot(stage, 'rgba(255,255,255,.95)');
    const [sa] = C.sign_at;
    return {
      intro: .5, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        P.style.opacity = eo(seg(t, 0, .45));
        drops.forEach(o => { o.d.style.top = ((o.y0 + t * o.v) % (s.h + 30) - 15) + 'px'; });
        streaks.forEach(o => { o.d.style.top = '0px'; o.d.style.height = (o.len * eio(seg(t, o.at, o.at + 1.4))) + 'px'; o.d.style.transform = `translateY(${(o.at * 37) % (s.h * .5)}px)`; });
        writer.draw(t); placePen(pen, writer, s, t);
        writer.root.style.opacity = 1 - .12 * seg(t, sa + .6, sa + 2.5);   // the fog slowly takes the words back
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- written in the sand; the sea comes close and stops */
  sand(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 350 });
    stage.classList.add('beach');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'sand', stage); box(P, s);
    const wet = el('div', 'wet', P), surf = el('div', 'surf', P);
    const SEA = 58, wb = { x: 0, y: 0, w: s.w, h: s.h - SEA - 4 };
    const writer = new Writer(P, { box: wb, mode: 'hand', family: 'Hand', weight: 700, size: 44, minSize: 33, lh: 1.1, color: '#7a5a36', pad: [24, 12] });
    writer.layout(C.lines, C.signature, C.sign_at); writer.root.classList.add('carved');
    const shells = svg(P, 'shells', 60, 30, `<path d="M8 24 q8 -20 16 0z" fill="#f3d9d0" stroke="#c99" /><circle cx="44" cy="20" r="5" fill="#efe2c8" stroke="#bfa57a"/>`);
    Object.assign(shells.style, { right: '10px', bottom: (SEA + 6) + 'px' });
    const stick = penDot(stage, '#5b4025');
    const [sa] = C.sign_at;
    return {
      intro: .45, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        P.style.opacity = eo(seg(t, 0, .4));
        const big = Math.sin(Math.PI * seg(t, sa + .2, sa + 2.2));          // the one wave that reaches the words, and stops
        const h = SEA + 7 * Math.sin(t * 1.3) + 34 * big;
        surf.style.height = h + 'px'; wet.style.height = (SEA + 34 * seg(t, sa + .2, sa + 1.2)) + 'px';
        writer.draw(t); placePen(stick, writer, s, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a voicemail never sent: waveform + transcript */
  voicemail(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 380, top: 410 });
    stage.classList.add('desk-dark');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'vm', stage); box(P, s);
    const head = el('div', 'vm-head', P); head.innerHTML = `<b>Voicemail</b><span></span>`; head.querySelector('span').textContent = `to ${C.to || ''}`;
    const wave = el('div', 'vm-wave', P), N = 40, bw = (s.w - 44) / N;
    const bars = Array.from({ length: N }, (_, i) => { const b = el('i', '', wave); b.style.left = (i * bw) + 'px'; b.style.width = Math.max(3, bw - 4) + 'px'; return b; });
    const time = el('div', 'vm-time', P); time.innerHTML = `<span class="a"></span><span class="b"></span>`;
    el('div', 'vm-label', P).textContent = 'TRANSCRIPT';
    const wy = 168;
    const writer = new Writer(P, { box: { x: 0, y: wy, w: s.w, h: s.h - wy - 6 }, mode: 'brush', family: 'Ui', weight: 500, size: 24, minSize: 19, lh: 1.38, color: '#dcdce4', pad: [22, 6] });
    writer.layout(C.lines, null, null);
    const [sa, sb] = C.sign_at, w0 = C.lines[0] ? C.lines[0].words[0].s : 0, len = Math.max(1, sa - w0);
    const dlg = dialog(stage, { x: s.x + 30, y: s.y + Math.round(s.h / 2) - 80, w: s.w - 60, h: 160 }, 'Delete this voicemail?', 'It was never sent.', ['Delete', 'Keep']);
    return {
      intro: .45, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .35)); P.style.transform = `translateY(${lerp(30, 0, k)}px)`; P.style.opacity = k;
        const p = seg(t, w0, sa), live = speaking(C, t);
        bars.forEach((b, i) => {
          const n = Math.abs(Math.sin(i * 12.9898 + Math.floor(t * 14) * 78.233) * 43758.5453) % 1;
          const h = live && i / N <= p + .02 ? 10 + n * 48 : i / N <= p ? 6 + n * 10 : 4 + n * 4;
          b.style.height = h + 'px'; b.style.top = (32 - h / 2) + 'px'; b.style.background = i / N <= p ? '#0a84ff' : '#4a4a54';
        });
        time.querySelector('.a').textContent = clock(Math.min(t, sa) - w0); time.querySelector('.b').textContent = '-' + clock(len - (Math.min(t, sa) - w0));
        writer.draw(t);
        showDialog(dlg, t, sa, sb);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- typed into a search bar, kept in the history */
  search(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 370, top: 430 });
    stage.classList.add('desk-dark');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'srch', stage); box(P, s);
    const bar = el('div', 'sbar', P); bar.innerHTML = `<i class="mag"></i><span class="q"></span><b class="caret"></b>`;
    const q = bar.querySelector('.q'), caret = bar.querySelector('.caret');
    el('div', 'lbl', P).textContent = 'RECENT SEARCHES';
    // the history shows each line once it has been typed: same words, revealed at the end of the line
    const hist = C.lines.map(l => { const e = lineEnd(l) + .05; return Object.assign({}, l, { words: l.words.map((w, i) => ({ w: w.w, s: e + i * .004, e: e + .12 + i * .004 })) }); });
    const writer = new Writer(P, { box: { x: 0, y: 100, w: s.w, h: s.h - 106 }, mode: 'brush', family: 'Ui', weight: 500, size: 23, minSize: 19, lh: 1.42, color: '#202124', pad: [20, 6], indent: 34 });
    writer.layout(hist, null, null);
    const avail = s.w - 32 - 64, font = '500 21px Ui';
    const [sa, sb] = C.sign_at;
    const dlg = dialog(stage, { x: s.x + 30, y: s.y + Math.round(s.h / 2) - 70, w: s.w - 60, h: 160 }, 'Clear search history?', 'This can’t be undone.', ['Clear', 'Cancel'], 'light');
    return {
      intro: .4, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .35)); P.style.transform = `translateY(${lerp(30, 0, k)}px)`; P.style.opacity = k;
        const line = C.lines.find(l => t >= l.words[0].s - .1 && t <= lineEnd(l) + .05);
        let txt = '';
        if (line) line.words.forEach((w, i) => { const kk = seg(t, w.s, Math.max(w.s + .06, w.e)); if (kk > 0) txt += (i ? ' ' : '') + w.w.slice(0, Math.round(w.w.length * kk)); });
        while (txt.length > 1 && textWidth(font, '…' + txt) > avail) txt = txt.slice(1);
        q.textContent = line && textWidth(font, txt) >= avail - 30 ? '…' + txt : txt;
        caret.style.opacity = t < sa && Math.floor(t * 3) % 2 ? .2 : t < sa ? 1 : 0;
        writer.draw(t);
        showDialog(dlg, t, sa, sb);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a note kept in the Notes app, never shared */
  notes(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 380, top: 420 });
    stage.classList.add('desk');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'notes', stage); box(P, s);
    el('div', 'nt-bar', P).innerHTML = `<span>‹ Notes</span><span>Done</span>`;
    el('div', 'nt-date', P).textContent = C.date || '';
    const head = el('div', 'nt-title', P); head.textContent = `To ${C.to || ''}`;
    const writer = new Writer(P, { box: { x: 0, y: 100, w: s.w, h: s.h - 100 - 36 }, mode: 'type', family: 'Ui', weight: 450, size: 24, minSize: 19, lh: 1.42, color: '#1c1c1e', pad: [22, 4] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const foot = el('div', 'nt-foot', P); foot.innerHTML = `<i class="lock"></i>Not shared · kept in Notes`;
    const cur = penDot(stage, '#e0a800', true);
    const [, sb] = C.sign_at;
    return {
      intro: .35, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .3)); P.style.transform = `translateY(${lerp(24, 0, k)}px)`; P.style.opacity = k;
        writer.draw(t); placePen(cur, writer, { x: s.x, y: s.y + 100 }, t);
        foot.style.opacity = eo(seg(t, sb, sb + .3));
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a chat (messenger, or a game's party chat): never delivered */
  chat(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 390, top: 420 }), game = L === 1;
    stage.classList.add(game ? 'void' : 'desk-dark');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', game ? 'chat game' : 'chat', stage); box(P, s);
    const head = el('div', 'ch-head', P);
    head.innerHTML = game ? `[WHISPER] → <span></span><small>party chat</small>` : `<span></span><small>last seen a long time ago</small>`;
    head.querySelector('span').textContent = C.to || '';
    const vb = { x: 0, y: 58, w: s.w, h: s.h - 58 - 52 };
    const view = el('div', 'ch-view', P); box(view, vb);
    const inner = el('div', 'ch-inner', view);
    el('div', 'ch-input', P).textContent = game ? 'Press Enter to send' : 'Message';
    const maxW = Math.round(vb.w * .8);
    const bubs = C.lines.map(line => {
      const b = el('div', 'bub', inner);
      const w = new Writer(b, { box: { x: 0, y: 0, w: maxW, h: 4000 }, mode: 'type', family: game ? 'Type' : 'Ui', weight: game ? 400 : 500, size: 23, minSize: 19, lh: 1.32,
        color: game ? '#f6edd0' : '#fff', pad: [16, 9] });
      w.layout([line], null, null);
      const bw = Math.min(maxW, Math.ceil(Math.max(...w.rows.map(r => r.full))) + 36);
      w.o.box = { x: 0, y: 0, w: bw, h: w.total + 6 }; box(w.root, w.o.box);
      return { b, w, bw, a: line.words[0].s - .12, y: 0 };
    });
    const status = el('div', 'ch-status', inner); status.innerHTML = `<b>!</b> Not delivered`;
    const [sa] = C.sign_at;
    let scroll = 0;
    const F = {
      intro: .4, pictures: [pics], writer: bubs[0] ? bubs[0].w : null,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .35)); P.style.transform = `translateY(${lerp(30, 0, k)}px)`; P.style.opacity = k;
        let y = 12;
        bubs.forEach(o => {
          const on = t >= o.a;
          o.b.style.opacity = on ? eo(seg(t, o.a, o.a + .15)) : 0;
          if (!on) return;
          o.w.draw(t);
          const rows = Math.max(1, o.w.rows.filter(r => t >= r.a - .05).length);
          const h = o.w.o.pad[1] * 2 + rows * o.w.lineH + 2;
          box(o.b, { x: vb.w - o.bw - 12, y, w: o.bw, h }); o.y = y; y += h + 10;
        });
        status.style.opacity = t >= sa ? eo(seg(t, sa, sa + .25)) : 0;
        box(status, { x: 0, y: y - 4, w: vb.w - 16, h: 22 });
        if (t >= sa) y += 26;
        scroll = Math.max(0, y - vb.h);
        inner.style.transform = `translateY(${-scroll}px)`;
      },
      audit(t, r) {
        const shown = bubs.filter(o => t >= o.a && o.y - scroll >= -2);
        if (!shown.length) auditCommon(t, r, null, [pics]); else auditAll(t, r, shown.map(o => o.w), [pics]);
      },
    };
    return F;
  },

  /* ---------------------------------------------------------------- an old typewriter; stamped NOT SENT */
  typewriter(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 330, bottomGap: 78 });
    if (L === 1) { g.band.y += 80; g.band.h -= 44; }
    stage.classList.add('desk');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'tw-paper', stage); box(P, s);
    const writer = new Writer(P, { box: { x: 0, y: 0, w: s.w, h: s.h }, mode: 'type', family: 'Type', weight: 400, size: 26, minSize: 20, lh: 1.38, color: '#1d1b18', pad: [26, 18] });
    writer.layout(C.lines, C.signature, C.sign_at); writer.root.classList.add('inked');
    const M = el('div', 'tw-machine', stage); box(M, { x: s.x - 22, y: s.y + s.h - 6, w: s.w + 44, h: 84 });
    el('div', 'platen', M); const guide = el('div', 'guide', M); const lever = el('div', 'lever', M); el('div', 'keys', M);
    const stamp = stampAt(P, 'NOT SENT', 'big');
    const [, sb] = C.sign_at;
    const starts = writer.rows.map(r => r.a);
    let lastX = writer.o.pad[0];
    return {
      intro: .5, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .45)); P.style.clipPath = `inset(${(1 - k) * 100}% -20px -20px -20px)`;
        writer.draw(t);
        if (writer.pen) lastX = writer.pen.x;
        guide.style.left = (22 + lastX - 6) + 'px';
        const a = starts.filter(x => x <= t).pop();
        lever.style.transform = `rotate(${a != null ? -22 * Math.sin(Math.PI * seg(t, a - .2, a + .05)) : 0}deg)`;
        Object.assign(stamp.style, { left: (s.w - 236) + 'px', top: '22px' }); slam(stamp, t, sb + .05, -9);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a cassette recorded and never given: reels turn while it is said */
  cassette(stage, C) {
    const R = rng(C.seed), L = C.layout % 3, g = geo(L, R, { topH: 400, top: 400 });
    stage.classList.add('desk-dark');
    const pics = bandPictures(stage, C, g); titleFor(stage, C, L);
    const s = g.sheet, P = el('div', 'cas-wrap', stage); box(P, s);
    const cb = { x: Math.round((s.w - 268) / 2), y: 14, w: 268, h: 156 };
    const cas = el('div', 'cas', P); box(cas, cb);
    const label = el('div', 'cas-label', cas), lt = el('div', 'lt', label);
    lt.textContent = `To: ${C.to || ''}`; lt.style.fontSize = fitText(lt.textContent, '700 $px Hand', 30, 18, 210) + 'px';
    label.style.transform = `rotate(${(R() - .5) * 1.5}deg)`;
    const win = el('div', 'cas-win', cas);
    const reels = [el('div', 'reel l', win), el('div', 'reel r', win)];
    el('div', 'cas-foot', cas);
    const rec = el('div', 'cas-rec', P); box(rec, { x: 22, y: cb.y + cb.h + 8, w: s.w - 44, h: 22 });
    const wy = cb.y + cb.h + 36;
    const writer = new Writer(P, { box: { x: 0, y: wy, w: s.w, h: s.h - wy - 6 }, mode: 'brush', family: 'Ui', weight: 500, size: 24, minSize: 19, lh: 1.38, color: '#ece6da', pad: [22, 6] });
    writer.layout(C.lines, null, null);
    const [sa] = C.sign_at, w0 = C.lines[0] ? C.lines[0].words[0].s - .3 : 0;
    return {
      intro: .6, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .45)); P.style.opacity = k; cas.style.transform = `translateY(${lerp(-24, 0, k)}px)`;
        const run = Math.max(0, Math.min(t, sa) - w0), p = seg(t, w0, sa);
        reels.forEach((d, i) => { d.style.transform = `rotate(${-run * 260}deg)`; d.style.setProperty('--pack', (i ? lerp(3, 13, p) : lerp(13, 3, p)).toFixed(1) + 'px'); });
        rec.innerHTML = t < sa ? `<span class="dot" style="opacity:${Math.floor(t * 2) % 2 ? .25 : 1}"></span>REC ${clock(run)}` : `<span class="sq"></span>STOPPED · never given`;
        rec.classList.toggle('stopped', t >= sa);
        writer.draw(t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a wanted poster: the picture in its frame, the message scribbled below */
  wanted(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    stage.classList.add(L === 1 ? 'board' : 'desk');
    titleFor(stage, C, 1);
    const pb = [{ x: 34, y: 100, w: 472, h: 674 }, { x: 46, y: 104, w: 448, h: 666 }, { x: 28, y: 98, w: 484, h: 676 }][L];
    const Pst = el('div', 'wanted' + (L === 2 ? ' torn' : ''), stage); box(Pst, pb);
    const tilt = (R() - .5) * (L === 1 ? 2.4 : 1.4);
    el('div', 'wt-head', Pst).textContent = 'WANTED';
    const fr = [{ x: 40, y: 84, w: pb.w - 80, h: 262 }, { x: 80, y: 84, w: pb.w - 160, h: 282 }, { x: 24, y: 82, w: pb.w - 48, h: 286 }][L];
    const frame = el('div', 'wt-frame', Pst); box(frame, fr);
    const pics = new Pictures(Pst, C.pics, fr, { x: .5, y: .42 }); pics.setCuts(cutsFor(C));
    const name = el('div', 'wt-name', Pst), ny = fr.y + fr.h + 14;
    name.textContent = String(C.to || '').toUpperCase(); name.style.top = ny + 'px';
    name.style.fontSize = fitText(name.textContent, '700 $px Mincho', 30, 16, pb.w - 40) + 'px';
    const reward = el('div', 'wt-reward', Pst); reward.textContent = 'REWARD: ONE LETTER, NEVER SENT'; reward.style.top = (ny + 40) + 'px';
    const wy = ny + 64;
    const writer = new Writer(Pst, { box: { x: 0, y: wy, w: pb.w, h: pb.h - wy - 10 }, mode: 'hand', family: 'Hand', weight: 700, size: 36, minSize: 27, lh: 1.1, color: '#3b2614', pad: [30, 6] });
    writer.layout(C.lines, C.signature, C.sign_at);
    if (L === 1) [[12, 12], [pb.w - 28, 12], [12, pb.h - 28], [pb.w - 28, pb.h - 28]].forEach(([x, y]) => box(el('div', 'pin', Pst), { x, y, w: 16, h: 16 }));
    const stamp = stampAt(Pst, 'UNSENT', 'big');
    const pen = penDot(stage, '#3b2614');
    const [, sb] = C.sign_at;
    return {
      intro: .55, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = seg(t, 0, .3);
        Pst.style.transform = `rotate(${tilt}deg) scale(${k > 0 ? lerp(1.18, 1, back(k)) : 1.18})`; Pst.style.opacity = k > 0 ? 1 : 0;
        writer.draw(t); placePen(pen, writer, { x: pb.x, y: pb.y + wy }, t);
        Object.assign(stamp.style, { left: '28px', top: (pb.h - 92) + 'px' }); slam(stamp, t, sb + .05, -12);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },
});
