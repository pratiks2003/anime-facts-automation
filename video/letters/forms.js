/* The forms a letter can take. Each form builds its DOM in the stage and returns
 *   { intro, draw(t), audit(t, report), pictures: [Pictures], writer: Writer }
 * intro = seconds the form needs before the first word (the voice starts then). Every form has 3 layouts and small
 * seeded variations (tilt, paper, ink, size), so no two Reels share the same dimensions (owner, 12 Dec).
 * Words never go below SAFE.y1 (the platforms' caption area) or under the side buttons. */
'use strict';

function cutsFor(C, introPic) {
  const cuts = [{ t: 0, pic: introPic != null ? introPic : (C.lines[0] ? C.lines[0].pic : 0) }];
  C.lines.forEach(l => {
    if (l.pic != null && l.pic !== cuts[cuts.length - 1].pic) cuts.push({ t: Math.max(0, l.words[0].s - .25), pic: l.pic });
    // a person named inside the line: cut to them as the name is spoken (owner, 12 Dec: "shown when their name is said")
    (l.cuts || []).forEach(c => { const w = l.words[c.at]; if (w && c.pic !== cuts[cuts.length - 1].pic) cuts.push({ t: Math.max(0, w.s - .12), pic: c.pic }); });
  });
  return cuts;
}
function penDot(parent, color, cursor) {
  const d = el('div', cursor ? 'cursor' : 'nib', parent);
  if (!cursor) d.style.background = color; else d.style.background = color;
  return d;
}
function placePen(pen, writer, wbox, t) {
  const p = writer.pen;
  if (!p) { pen.style.opacity = 0; return; }
  pen.style.opacity = pen.classList.contains('cursor') ? (Math.floor(t * 3) % 2 ? .25 : 1) : 1;
  if (pen.classList.contains('cursor')) { pen.style.left = (wbox.x + p.x + 2) + 'px'; pen.style.top = (wbox.y + p.y + writer.lineH * .16) + 'px'; pen.style.height = (writer.lineH * .7) + 'px'; }
  else { pen.style.left = (wbox.x + p.x - 3) + 'px'; pen.style.top = (wbox.y + p.y - 3) + 'px'; }
}
function shadowTitle(stage, C, y) { return titleBlock(stage, C.title, y, '#fff7ea', '0 1px 2px rgba(0,0,0,.9), 0 0 14px rgba(0,0,0,.75)'); }
function lerpBox(b, dy) { return { x: b.x, y: b.y + dy, w: b.w, h: b.h }; }

/** layouts per form: the renderer tries others of the same form when one would show the pictures soft */
const LAYOUTS = { letter: 3, phone: 3, ema: 3, bottle: 3, system: 3, scroll: 3 };

const FORMS = {
  /* ---------------------------------------------------------------- paper letter, handwritten */
  letter(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    const tone = [['#f8f0e0', '#d9cdb6'], ['#fbfaf6', '#d6dbe6'], ['#f3ead8', '#d8c9ab']][Math.floor(R() * 3)];
    const ink = ['#2b2540', '#1d1d22', '#3d2a1c', '#1f2d4f'][Math.floor(R() * 4)];
    const tilt = (R() - .5) * 2.4, ruled = R() < .75;
    stage.classList.add('desk');
    let picBox, paper, target, titleY = 66, pics, card = null;
    if (L === 0) {        // photo pinned above the letter
      const ph = 270 + Math.round(R() * 26);   // the tape sits below the title
      card = el('div', 'photo', stage); picBox = { x: 40, y: 120, w: 460, h: ph }; box(card, { x: picBox.x - 9, y: picBox.y - 9, w: picBox.w + 18, h: picBox.h + 18 });
      card.style.transform = `rotate(${-1.5 + tilt * .5}deg)`; el('div', 'tape', card);
      pics = new Pictures(card, C.pics, { x: 9, y: 9, w: picBox.w, h: picBox.h }, { x: .5, y: .42 });
      paper = { x: 30, y: picBox.y + ph + 26, w: 480 }; paper.h = SAFE.y1 - paper.y;
    } else if (L === 1) { // the picture fills the screen, the letter lies over its lower part
      pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, { x: .5, y: .27 });
      const top = 452 + Math.round(R() * 30); paper = { x: 44, y: top, w: 452, h: SAFE.y1 - top };
      pics.opts.band = { y: 100, h: top - 116 };
      titleY = 70;
    } else {              // picture on top, the letter rises over the bottom
      pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: 560 }, { x: .5, y: .45 });
      const top = 500 + Math.round(R() * 24); paper = { x: 28, y: top, w: 466, h: SAFE.y1 - top };
      pics.opts.band = { y: 100, h: top - 116 };
      titleY = 70;
    }
    pics.setCuts(cutsFor(C));
    const title = L === 0 ? titleBlock(stage, C.title, titleY, '#efe4d2') : shadowTitle(stage, C, titleY);
    const P = el('div', 'paper', stage); box(P, paper);
    P.style.background = tone[0]; P.style.transform = `rotate(${(L === 1 ? -1.1 : .7) + tilt * .4}deg)`;
    const writer = new Writer(P, { box: { x: 0, y: 0, w: paper.w, h: paper.h }, mode: 'hand', family: 'Hand', weight: 600,
      size: 46, minSize: 36, lh: 1.12, color: ink, pad: [18, 12], indent: ruled ? 26 : 6 });
    writer.layout(C.lines, C.signature, C.sign_at);
    if (ruled) {
      writer.inner.style.backgroundImage = `repeating-linear-gradient(transparent 0 ${writer.lineH - 1}px, ${tone[1]} ${writer.lineH - 1}px ${writer.lineH}px)`;
      writer.inner.style.backgroundPosition = `0 ${12 + Math.round(writer.lineH * .1)}px`; writer.inner.style.height = Math.max(paper.h, writer.total + 40) + 'px';
      el('div', 'margin', P);
    }
    const pen = penDot(stage, ink);
    return {
      intro: .45, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .4));
        P.style.translate = `0 ${lerp(26, 0, k)}px`; P.style.opacity = lerp(.85, 1, k);
        if (card) card.style.translate = `0 ${lerp(-16, 0, k)}px`;
        writer.draw(t); placePen(pen, writer, paper, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- phone: a message typed and never sent */
  phone(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    let pics, panel, wbox, titleY = 70, avatarPic = C.avatar != null ? C.avatar : (C.lines[0] ? C.lines[0].pic : 0);
    const P = el('div', 'phone', stage);
    if (L === 1) {        // the whole chat on screen, the picture is a photo they once shared
      stage.classList.add('desk-dark');
      panel = { x: 28, y: 96, w: 484, h: SAFE.y1 - 96 }; box(P, panel);
      const ph = { x: 26, y: 92, w: 300, h: 290 };
      const bub = el('div', 'photo-bubble', P); box(bub, { x: ph.x - 6, y: ph.y - 6, w: ph.w + 12, h: ph.h + 12 });
      pics = new Pictures(bub, C.pics, { x: 6, y: 6, w: ph.w, h: ph.h }, { x: .5, y: .42 });
      wbox = { x: panel.x + 22, y: panel.y + 410, w: panel.w - 44, h: panel.h - 410 - 78 };
      titleY = 58;
    } else {
      pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, { x: .5, y: L === 0 ? .28 : .3 });
      const top = L === 0 ? 432 + Math.round(R() * 24) : 470;
      panel = { x: L === 2 ? 46 : 30, y: top, w: L === 2 ? 448 : 480, h: SAFE.y1 - top }; box(P, panel);
      pics.opts.band = { y: 100, h: top - 116 }; stage.classList.add('desk-dark');
      wbox = { x: panel.x + 22, y: panel.y + 84, w: panel.w - 44, h: panel.h - 84 - 70 };
    }
    pics.setCuts(cutsFor(C));
    const title = L === 1 ? titleBlock(stage, C.title, titleY, '#e9e9ee') : shadowTitle(stage, C, titleY);
    const head = el('div', 'phone-head', P);
    const ava = el('div', 'ava', head); const avaImg = el('img', '', ava); avaImg.src = (C.pics[avatarPic] || C.pics[0]).src;
    const nm = el('div', 'nm', head); nm.innerHTML = `${esc(C.to)}<small>${L === 1 ? 'last seen a long time ago' : 'draft'}</small>`;
    const bubble = el('div', 'draft', stage); box(bubble, { x: wbox.x - 10, y: wbox.y - 8, w: wbox.w + 20, h: wbox.h + 16 });
    const writer = new Writer(stage, { box: wbox, mode: 'type', family: 'Ui', weight: 500, size: 27, minSize: 22, lh: 1.32, color: '#f2f2f7', pad: [8, 6] });
    writer.layout(C.lines, null, null);
    const status = el('div', 'status', stage); box(status, { x: panel.x + 22, y: panel.y + panel.h - 54, w: panel.w - 110, h: 30 });
    const send = el('div', 'send', stage); box(send, { x: panel.x + panel.w - 70, y: panel.y + panel.h - 62, w: 46, h: 46 }); send.textContent = '↑';
    const cur = penDot(stage, '#0a84ff', true);
    const [sa, sb] = C.sign_at;
    return {
      intro: .4, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const k = eo(seg(t, 0, .35)); P.style.translate = `0 ${lerp(30, 0, k)}px`; bubble.style.opacity = writer.rows.length ? 1 : 0;
        writer.draw(t); placePen(cur, writer, wbox, t);
        const typing = t < sa && t > (C.lines[0] ? C.lines[0].words[0].s : 0);
        status.textContent = t >= sa ? 'Not sent · saved to drafts' : typing ? 'typing…' : '';
        status.style.color = t >= sa ? '#ff6b6b' : '#8e8e93';
        status.style.opacity = t >= sa ? eo(seg(t, sa, sa + .3)) : 1;
        send.style.background = t >= sa ? '#3a3a44' : (typing ? '#0a84ff' : '#3a3a44');
        send.style.transform = t >= sa && t < sb ? `translateX(${Math.sin((t - sa) * 40) * 4 * (1 - seg(t, sa, sb))}px)` : 'none';
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- ema: a wish plaque at a shrine */
  ema(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    // 0: plaque hangs centred over the full picture; 1: the picture is a wide still above a shrine rail, the plaque
    // hangs from the rail (landscape stills stay sharp); 2: plaque off to the right over the full picture
    let pics, rail = null;
    if (L === 1) {
      stage.classList.add('desk-dark');
      pics = new Pictures(stage, C.pics, { x: 0, y: 100, w: W, h: 330 }, { x: .5, y: .45 });
      titleBlock(stage, C.title, 66, '#efe4d2');
      rail = el('div', 'rail', stage); box(rail, { x: -10, y: 452, w: W + 20, h: 12 });
      [[30, 474], [W - 92, 470]].forEach(([bx, by]) => { const b = el('div', 'ema ghost', stage); box(b, { x: bx, y: by, w: 62, h: 70 }); el('div', 'wood', b); el('div', 'roof', b); });
    } else {
      pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, { x: .5, y: L === 2 ? .74 : .24 });
      shadowTitle(stage, C, 70);
    }
    pics.setCuts(cutsFor(C));
    // 2: the plaque hangs high from a nail under the title, the picture sits below it
    const w = L === 2 ? 360 + Math.round(R() * 20) : 370 + Math.round(R() * 30);
    const y = L === 1 ? 500 : L === 2 ? 150 : 466 + Math.round(R() * 8), h = L === 2 ? 320 : SAFE.y1 - y;
    const x = L === 1 ? (W - w) / 2 + Math.round((R() - .5) * 40) : L === 0 ? (W - w) / 2 : W - w - 40;
    const pin = { x: x + w / 2, y: L === 1 ? 458 : y - 48 };   // a nail (or the rail) the cord hangs from
    const cord = el('div', 'cord', stage);
    if (!rail) { const nail = el('div', 'nail', stage); box(nail, { x: pin.x - 5, y: pin.y - 5, w: 10, h: 10 }); }
    if (L === 0) { pics.opts.band = { y: 100, h: pin.y - 112 }; stage.classList.add('shrine'); }
    if (L === 2) { pics.opts.band = { y: y + h + 18, h: SAFE.y1 + 60 - (y + h + 18) }; stage.classList.add('shrine'); }
    const E = el('div', 'ema', stage); box(E, { x, y, w, h }); E.style.transformOrigin = `50% ${pin.y - y}px`;
    el('div', 'wood', E); el('div', 'roof', E); const kj = el('div', 'kanji', E); kj.textContent = C.ema_kanji || '願';
    const wb = { x: 26, y: 108, w: w - 52, h: h - 126 };
    const writer = new Writer(E, { box: wb, mode: 'hand', family: 'Marker', weight: 400, size: 30, minSize: 23, lh: 1.3, color: '#1d140c', pad: [6, 4], align: 'center' });
    writer.layout(C.lines, C.signature, C.sign_at);
    return {
      intro: .55, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const drop = back(seg(t, 0, .5)), sw = Math.sin(t * 1.6) * 1.6 * (1 + 1.5 * (1 - seg(t, .3, 1.6)));
        const dy = lerp(-140, 0, drop);
        E.style.transform = `translateY(${dy}px) rotate(${sw}deg)`;
        const top = y + dy;
        Object.assign(cord.style, { left: (pin.x - 1.5) + 'px', top: pin.y + 'px', height: Math.max(0, top + 2 - pin.y) + 'px', transform: `rotate(${-sw * .3}deg)`, transformOrigin: '50% 0' });
        writer.draw(t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a message in a bottle */
  bottle(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    const pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, { x: .5, y: .27 }); pics.setCuts(cutsFor(C));
    shadowTitle(stage, C, 70);
    const top = [462, 440, 486][L] + Math.round(R() * 12), pw = [468, 440, 480][L], px = (W - pw) / 2 + (L === 1 ? -8 : 0);
    const full = { x: px, y: top, w: pw, h: SAFE.y1 - top - 8 };
    pics.opts.band = { y: 100, h: top - 116 }; stage.classList.add('sea');
    const P = el('div', 'parch', stage), rodT = el('div', 'rod', stage), rodB = el('div', 'rod', stage);
    const bottle = el('div', 'bottle', stage); bottle.innerHTML = `<svg viewBox="-80 -170 160 340" width="120" height="255"><path d="M-26 -120 h52 v40 q40 20 40 70 v140 q0 26 -26 26 h-80 q-26 0 -26 -26 v-140 q0 -50 40 -70z" fill="rgba(170,225,210,.32)" stroke="rgba(235,255,248,.85)" stroke-width="4"/><rect x="-14" y="-62" width="28" height="150" rx="10" fill="#efe0bd"/><path d="M-30 -40 q10 -10 18 -2" stroke="rgba(255,255,255,.7)" stroke-width="4" fill="none"/><rect class="cork" x="-22" y="-152" width="44" height="36" rx="6" fill="#a8743f"/></svg>`;
    const cork = bottle.querySelector('.cork');
    const writer = new Writer(P, { box: { x: 0, y: 0, w: full.w, h: full.h }, mode: 'hand', family: 'Hand', weight: 600, size: 44, minSize: 34, lh: 1.14, color: '#3b2a1a', pad: [30, 16] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const pen = penDot(stage, '#3b2a1a');
    return {
      intro: .95, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const pop = seg(t, .2, .55), un = eio(seg(t, .45, .95)), gone = seg(t, .5, .9);
        bottle.style.transform = `translate(${W / 2 - 60 + (L === 2 ? 90 : 0)}px, ${full.y + 10 + Math.sin(t * 3) * 6}px) rotate(${-68 + Math.sin(t * 2.4) * 5}deg)`;
        bottle.style.opacity = 1 - gone;
        cork.setAttribute('transform', `translate(${pop * 70} ${-pop * 200 + pop * pop * 90}) rotate(${pop * 200})`);
        const h = Math.max(8, full.h * un), y = full.y + (full.h - h) / 2;
        box(P, { x: full.x, y, w: full.w, h }); P.style.opacity = t > .45 ? 1 : 0;
        writer.inner.style.translate = `0 ${-(full.h - h) / 2}px`;
        box(rodT, { x: full.x - 12, y: y - 13, w: full.w + 24, h: 24 }); box(rodB, { x: full.x - 12, y: y + h - 11, w: full.w + 24, h: 24 });
        rodT.style.opacity = rodB.style.opacity = t > .45 ? 1 : 0;
        writer.draw(t); placePen(pen, writer, full, t);
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a game-system window (hunters, isekai, games) */
  system(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    const winTop = L === 1 ? 112 : 440 + Math.round(R() * 20);
    const pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, { x: .5, y: L === 1 ? .68 : .27 }); pics.setCuts(cutsFor(C));
    shadowTitle(stage, C, L === 1 ? 64 : 70);
    const wb = { x: L === 2 ? 50 : 32, y: winTop, w: L === 2 ? 440 : 476, h: L === 1 ? 330 : SAFE.y1 - winTop };
    pics.opts.band = L === 1 ? { y: wb.y + wb.h + 22, h: 300 } : { y: 100, h: winTop - 116 }; stage.classList.add('void');
    const Wn = el('div', 'win', stage); box(Wn, wb);
    const hd = el('div', 'hd', Wn); hd.textContent = `UNSENT MESSAGE · TO: ${String(C.to || '').toUpperCase()}`;
    const body = { x: wb.x + 4, y: wb.y + 52, w: wb.w - 8, h: wb.h - 58 };
    const lines = C.lines.filter(l => l.kind !== 'system');
    const writer = new Writer(stage, { box: body, mode: 'type', family: 'Ui', weight: 500, size: 26, minSize: 21, lh: 1.42, color: '#eaf7ff', pad: [20, 10] });
    writer.layout(lines, null, null); writer.root.classList.add('glow');
    const cur = penDot(stage, '#9fe0ff', true);
    const popY = Math.round(wb.y + Math.min(wb.h, 330) / 2 - 66);   // over the window itself, never over the picture
    const pops = C.lines.filter(l => l.kind === 'system').map(l => { const d = el('div', 'win pop', stage); box(d, { x: 50, y: popY, w: 440, h: 132 });
      d.innerHTML = `<div class="hd">SYSTEM</div><div class="t1"></div>`; d.querySelector('.t1').textContent = l.text; return { l, d }; });
    const [sa, sb] = C.sign_at;
    const end = el('div', 'win pop', stage); box(end, { x: 50, y: popY, w: 440, h: 132 });
    end.innerHTML = `<div class="hd">SYSTEM</div><div class="t1">MESSAGE NOT SENT</div><div class="t2">RECIPIENT UNREACHABLE</div>`;
    return {
      intro: .5, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const open = eio(seg(t, .08, .42));
        Wn.style.transform = `scaleY(${Math.max(.02, open)}) scaleX(${lerp(.3, 1, eio(seg(t, 0, .25)))})`; Wn.style.opacity = t < .05 ? .7 : 1;
        writer.root.style.opacity = open >= 1 ? 1 : 0;
        writer.draw(t); placePen(cur, writer, body, t);
        pops.forEach(({ l, d }) => { const a = l.words[0].s - .05, b = l.words[l.words.length - 1].e + .7, on = t >= a && t < b;
          d.style.opacity = on ? eo(seg(t, a, a + .12)) * (1 - seg(t, b - .2, b)) : 0; d.style.transform = `scale(${lerp(.7, 1, back(seg(t, a, a + .3)))})`; });
        end.style.opacity = t >= sa ? eo(seg(t, sa, sa + .15)) : 0; end.style.transform = `scale(${lerp(.7, 1, back(seg(t, sa, sa + .3)))})`;
        end.querySelector('.t2').style.opacity = Math.floor(t * 2.5) % 2 ? 1 : .4;
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },

  /* ---------------------------------------------------------------- a hanging scroll, brush-written */
  scroll(stage, C) {
    const R = rng(C.seed), L = C.layout % 3;
    const pics = new Pictures(stage, C.pics, { x: 0, y: 0, w: W, h: H }, { x: .5, y: .27 }); pics.setCuts(cutsFor(C));
    shadowTitle(stage, C, 70);
    const w = [400, 380, 420][L] + Math.round(R() * 16), x = L === 0 ? (W - w) / 2 : L === 1 ? 40 : W - w - 56;
    const full = { x, y: 420 + Math.round(R() * 16), w };
    full.h = SAFE.y1 - full.y - 18;
    pics.opts.band = { y: 100, h: full.y - 116 }; stage.classList.add('washi');
    const P = el('div', 'scrollp', stage), top = el('div', 'roller', stage), bot = el('div', 'roller', stage);
    const writer = new Writer(P, { box: { x: 0, y: 0, w: full.w, h: full.h }, mode: 'brush', family: 'Mincho', weight: 700, size: 30, minSize: 23, lh: 1.36, color: '#1a1410', pad: [30, 18] });
    writer.layout(C.lines, C.signature, C.sign_at);
    const hanko = el('div', 'hanko', P); hanko.textContent = C.seal_char || '秘';
    const [sa, sb] = C.sign_at;
    return {
      intro: .8, pictures: [pics], writer,
      draw(t) {
        pics.draw(t);
        const un = eio(seg(t, .05, .7)), h = Math.max(6, full.h * un);
        box(P, { x: full.x, y: full.y, w: full.w, h });
        box(top, { x: full.x - 18, y: full.y - 14, w: full.w + 36, h: 20 }); box(bot, { x: full.x - 18, y: full.y + h - 6, w: full.w + 36, h: 22 });
        writer.draw(t);
        const sig = writer.sig, scroll = writer.scrollAt(t);
        if (sig) { const k = seg(t, sb, sb + .12); hanko.style.opacity = k > 0 ? 1 : 0; hanko.style.left = Math.max(10, sig.x - 56) + 'px';
          hanko.style.top = (sig.y - scroll - 4) + 'px'; hanko.style.transform = `scale(${k > 0 ? 1 + 1.2 * (1 - eo(k)) : 0}) rotate(-6deg)`; }
      },
      audit(t, r) { auditCommon(t, r, writer, [pics]); },
    };
  },
};
