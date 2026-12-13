/* The reveal (owner, 12 Dec): while the narrator says whose letter this is, the letter is taken out of its container,
 * opened, and grows into the page where the writing starts. Deterministic like everything else: drawn from t alone.
 *
 * CONFIG.reveal = the second the letter's first word starts (0 = no reveal). The reveal fills [0, reveal]:
 *   enter (the container arrives) -> open (flap, cork, cap, screen, cover...) -> out (the letter comes out and opens)
 *   -> zoom (the letter grows into the form's page, which takes over).
 * Every form maps to one container kind; the "To:" line on the container is the letter's addressee. */
'use strict';

const REVEAL = (function () {
  const KIND = {
    letter: 'envelope', postcard: 'envelope', diary: 'book', book: 'book', bottle: 'bottle', scroll: 'tube',
    tanabata: 'tube', ema: 'hang', classnote: 'folded', sticky: 'folded', wanted: 'folded', plane: 'folded',
    crane: 'folded', typewriter: 'folded', phone: 'device', chat: 'device', search: 'device', notes: 'device',
    voicemail: 'device', system: 'holo', cassette: 'device', window: 'glow', sand: 'glow'
  };
  const CX = 270, CY = 500;
  const ease = x => (x = cl(x), x < .5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2);
  const out3 = x => 1 - Math.pow(1 - cl(x), 3);
  const seg = (p, a, b) => cl((p - a) / (b - a));

  /** phases in 0..1 of the reveal, with the zoom kept short and fixed so a long opening line does not drag it */
  function phases(t, R) {
    const zoom = Math.min(.9, R * .22), enter = Math.min(.9, R * .2);
    const body = R - zoom - enter;
    return {
      enter: out3(t / enter), open: ease((t - enter) / (body * .45)), out: ease((t - enter - body * .45) / (body * .55)),
      zoom: ease((t - (R - zoom)) / zoom), wob: t
    };
  }

  function paper(x, y, w, h, extra = '') {
    let lines = '';
    for (let yy = y + 26; yy < y + h - 12; yy += 18) lines += `<line x1="${x + 16}" y1="${yy}" x2="${x + w - 16}" y2="${yy}" stroke="#c9bba0" stroke-width="1" opacity=".55"/>`;
    return `<g ${extra}><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="2" fill="#f6eedd"/>${lines}</g>`;
  }
  function roll(x, y, len, r, vertical) {   // a rolled sheet: a cylinder with shaded ends
    return vertical
      ? `<rect x="${x - r}" y="${y}" width="${2 * r}" height="${len}" fill="url(#rvRoll)"/><ellipse cx="${x}" cy="${y}" rx="${r}" ry="${r * .35}" fill="#e7dcc4"/>`
      : `<rect x="${x}" y="${y - r}" width="${len}" height="${2 * r}" fill="url(#rvRollH)"/><ellipse cx="${x + len}" cy="${y}" rx="${r * .35}" ry="${r}" fill="#e7dcc4"/>`;
  }
  /** a sheet unrolling sideways from its middle: two rolls part and the paper shows between them */
  function unroll(cx, cy, w, h, k) {
    const half = 20 + (w / 2 - 20) * k, r = 13 * (1 - k * .55);
    return paper(cx - half, cy - h / 2, half * 2, h) +
      `<rect x="${cx - half - r}" y="${cy - h / 2 - 4}" width="${2 * r}" height="${h + 8}" rx="${r}" fill="url(#rvRollV)"/>` +
      `<rect x="${cx + half - r}" y="${cy - h / 2 - 4}" width="${2 * r}" height="${h + 8}" rx="${r}" fill="url(#rvRollV)"/>`;
  }
  const to = C => C.to ? `To: ${esc(C.to)}` : '';

  /* each kind returns { svg, target: the page rect the zoom starts from } */
  const DRAW = {
    envelope(P, C) {
      const y = 410 + (1 - P.enter) * 140, x = 110, w = 320, h = 200;
      const flap = 1 - 2 * P.open;   // 1 closed, -1 open (flipped up behind)
      const py = y + 20 - P.out * 150, pw = 270, ph = 180;   // stays under the anime's name
      const flapPts = `${x},${y} ${x + w},${y} ${CX},${y + 118 * flap}`;
      const seal = P.open < .35 ? `<g opacity="${1 - P.open / .35}"><circle cx="${CX}" cy="${y + 112}" r="21" fill="#a3182b"/><circle cx="${CX}" cy="${y + 112}" r="15" fill="none" stroke="#c8414f" stroke-width="2"/><text x="${CX}" y="${y + 119}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="18" fill="#f3dfcf">${esc(C.seal_char || '秘')}</text></g>` : '';
      const back = `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="4" fill="#cdb894"/>`;
      const front = `<path d="M${x} ${y + 40} L${CX} ${y + 128} L${x + w} ${y + 40} L${x + w} ${y + h} L${x} ${y + h} Z" fill="#e9dcc0"/>` +
        `<path d="M${x} ${y + h} L${CX} ${y + 112} L${x + w} ${y + h}" fill="none" stroke="#d3c3a2" stroke-width="2"/>` +
        `<text x="${x + 26}" y="${y + h - 26}" font-family="Hand" font-weight="600" font-size="26" fill="#4a3a2c">${to(C)}</text>`;
      const flapSvg = `<polygon points="${flapPts}" fill="${flap > 0 ? '#e2d3b4' : '#bfa985'}"/>`;
      const sheet = P.open > .6 ? paper(CX - pw / 2, py, pw, ph) : '';
      const svg = flap < 0 ? back + flapSvg + sheet + front : back + sheet + front + flapSvg + seal;
      return { svg, target: { x: CX - pw / 2, y: py, w: pw } };
    },
    bottle(P, C) {
      const bob = Math.sin(P.wob * 2.2) * 6 * (1 - P.zoom);
      const y = CY + 40 + (1 - P.enter) * 140 + bob;
      const cork = P.open > 0 ? `<g transform="translate(${400 + P.open * 70} ${y - 60 - P.open * 150}) rotate(${P.open * 220})" opacity="${1 - P.open}"><rect x="-14" y="-12" width="28" height="24" rx="5" fill="#a5774a"/></g>`
        : `<rect x="386" y="${y - 72}" width="28" height="24" rx="5" fill="#a5774a" transform="rotate(-24 400 ${y - 60})"/>`;
      const glass = `<g transform="rotate(-24 ${CX} ${y})"><rect x="${CX - 170}" y="${y - 62}" width="250" height="124" rx="58" fill="rgba(170,215,205,.22)" stroke="rgba(210,240,235,.55)" stroke-width="3"/>` +
        `<rect x="${CX + 70}" y="${y - 26}" width="74" height="52" rx="14" fill="rgba(170,215,205,.22)" stroke="rgba(210,240,235,.55)" stroke-width="3"/>` +
        `<path d="M${CX - 140} ${y - 40} Q${CX - 60} ${y - 58} ${CX + 40} ${y - 44}" stroke="rgba(255,255,255,.5)" stroke-width="5" fill="none" stroke-linecap="round"/>` +
        (P.out < .3 ? roll(CX - 120 + P.out / .3 * 260, y, 150, 17, false) : '') + `</g>`;
      // out of the neck it turns upright as a closed scroll, rises to the middle, then unrolls
      const m = seg(P.out, .3, .5), k = seg(P.out, .5, 1);
      const nx = CX + 150 * Math.cos(-24 * Math.PI / 180), ny = y + 150 * Math.sin(-24 * Math.PI / 180);
      const sx = nx + (CX - nx) * ease(m), sy = ny + (y - 230 - ny) * ease(m);
      const sheet = P.out >= .3 ? unroll(sx, sy, 280, 190 * (.55 + .45 * Math.max(m, k > 0 ? 1 : 0)), k) : '';
      return { svg: glass + cork + sheet, target: { x: CX - 140, y: y - 230 - 95, w: 280 } };
    },
    tube(P, C) {
      const y = 430 + (1 - P.enter) * 140, cap = P.open;
      const case_ = `<rect x="${CX - 46}" y="${y}" width="92" height="300" rx="10" fill="#5a2f22"/><rect x="${CX - 46}" y="${y + 40}" width="92" height="10" fill="#c2913f"/><rect x="${CX - 46}" y="${y + 250}" width="92" height="10" fill="#c2913f"/>` +
        `<text x="${CX}" y="${y + 160}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="34" fill="#e9c98b" writing-mode="tb">${esc(C.seal_char || '秘')}</text>`;
      const capSvg = `<g transform="translate(${cap * 90} ${-cap * 70}) rotate(${cap * 25} ${CX} ${y})" opacity="${1 - cap}"><rect x="${CX - 52}" y="${y - 30}" width="104" height="44" rx="10" fill="#6b3a2a"/><rect x="${CX - 52}" y="${y - 4}" width="104" height="8" fill="#c2913f"/></g>`;
      const rise = ease(seg(P.out, 0, .5)), k = seg(P.out, .5, 1);
      const sy = y + 110 - rise * 140;                       // the scroll's centre: inside the case, then up to just under the name
      const scroll = P.out > 0 ? unroll(CX, sy, 300, 200, k) : '';
      const caseFade = 1 - seg(P.out, .45, .8);
      return { svg: scroll + `<g opacity="${caseFade}">${case_}</g>` + (cap < 1 ? capSvg : ''), target: { x: CX - 150, y: sy - 100, w: 300 } };
    },
    device(P, C) {
      const y = 290 + (1 - P.enter) * 140, x = CX - 120, w = 240, h = 460;   // under the name and episode tag
      const lit = P.open, slide = P.out;
      // never a black slab on a dark night: a glow behind it, a lit rim and a dim lock screen before it wakes
      const glow = `<ellipse cx="${CX}" cy="${y + h / 2}" rx="230" ry="320" fill="url(#rvGlow)" opacity=".8"/>`;
      const screen = `<rect x="${x + 10}" y="${y + 12}" width="${w - 20}" height="${h - 24}" rx="26" fill="#10131f"/>` +
        `<rect x="${x + 10}" y="${y + 12}" width="${w - 20}" height="${h - 24}" rx="26" fill="url(#rvScreen)" opacity="${(.3 + .7 * lit).toFixed(3)}"/>` +
        `<path d="M${x + 14} ${y + 40} L${x + w - 60} ${y + 16} L${x + w - 14} ${y + 16} L${x + 14} ${y + 200} Z" fill="#fff" opacity="${(.06 * (1 - lit)).toFixed(3)}"/>`;
      const clock = `<text x="${CX}" y="${y + 120 - slide * 40}" text-anchor="middle" font-family="Ui" font-weight="300" font-size="58" fill="#fff" opacity="${lit * (1 - slide)}">23:47</text>`;
      const note = `<g opacity="${lit}" transform="translate(0 ${-slide * 150})"><rect x="${x + 24}" y="${y + 200}" width="${w - 48}" height="76" rx="16" fill="rgba(255,255,255,.18)"/>` +
        `<text x="${x + 40}" y="${y + 230}" font-family="Ui" font-weight="700" font-size="15" fill="#fff">Draft · not sent</text>` +
        `<text x="${x + 40}" y="${y + 256}" font-family="Ui" font-size="15" fill="rgba(255,255,255,.85)">${to(C)}</text></g>`;
      const swipe = `<rect x="${CX - 40}" y="${y + h - 34}" width="80" height="5" rx="3" fill="#fff" opacity="${lit * (1 - slide) * .8}"/>`;
      const body = `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="36" fill="#1d1d24" stroke="#6a6a78" stroke-width="2.5"/>`;
      return { svg: glow + body + screen + clock + note + swipe, target: { x: x + 10, y: y + 12, w: w - 20 } };
    },
    holo(P, C) {   // a system window flickering into being
      const on = P.open * (P.open < 1 ? (Math.sin(P.wob * 40) > -.3 ? 1 : .35) : 1), y = 330, w = 330 * (.2 + .8 * out3(P.enter)), h = 220;
      const frame = `<rect x="${CX - w / 2}" y="${y}" width="${w}" height="${h}" fill="rgba(40,120,255,.14)" stroke="#6fb4ff" stroke-width="2" opacity="${.3 + .7 * on}"/>` +
        `<text x="${CX}" y="${y + 70}" text-anchor="middle" font-family="Ui" font-weight="700" font-size="20" letter-spacing="3" fill="#bfe0ff" opacity="${on}">NEW MESSAGE</text>` +
        `<text x="${CX}" y="${y + 110}" text-anchor="middle" font-family="Ui" font-size="17" fill="#9fcaff" opacity="${on}">${to(C)}</text>` +
        `<rect x="${CX - 70}" y="${y + 146}" width="140" height="38" rx="4" fill="none" stroke="#6fb4ff" opacity="${on * (1 - P.out)}"/><text x="${CX}" y="${y + 171}" text-anchor="middle" font-family="Ui" font-weight="700" font-size="15" fill="#cfe6ff" opacity="${on * (1 - P.out)}">OPEN</text>`;
      return { svg: frame, target: { x: CX - w / 2, y, w } };
    },
    book(P, C) {
      const y = 320 + (1 - P.enter) * 140, x = CX - 10, w = 190, h = 270;
      const c = Math.cos(P.open * Math.PI);   // cover: 1 closed over the pages, -1 opened to the left
      const pages = `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#efe5cf"/>` + paper(x + 8, y + 8, w - 16, h - 16);
      const leftPages = P.open > .5 ? `<rect x="${x - w - 6}" y="${y - 4}" width="${w + 6}" height="${h + 8}" rx="3" fill="#4a221d"/>` + paper(x - w + 2, y + 6, w - 10, h - 12)
        + `<rect x="${x - 3}" y="${y}" width="6" height="${h}" fill="rgba(0,0,0,.18)"/>` : '';
      const cover = c < 0 ? '' : `<rect x="${x}" y="${y - 4}" width="${Math.abs(w * c)}" height="${h + 8}" rx="3" fill="#5b2b25"/>` +
        (c > .4 ? `<text x="${x + w * c / 2}" y="${y + h / 2}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="30" fill="#d8b46a" opacity="${c}">${esc(C.seal_char || '秘')}</text>` : '');
      return { svg: leftPages + pages + cover, target: { x: x + 8, y: y + 8, w: w - 16 } };
    },
    folded(P, C) {
      const y = 380 + (1 - P.enter) * 140, w = 240, s = 120;   // a sheet folded in three
      const top = Math.cos((1 - P.open) * Math.PI), bot = Math.cos((1 - P.out) * Math.PI);   // -1 folded .. 1 open
      const mid = paper(CX - w / 2, y, w, s);
      const tf = `<rect x="${CX - w / 2}" y="${top >= 0 ? y - s * top : y}" width="${w}" height="${Math.abs(s * top)}" fill="${top >= 0 ? '#f6eedd' : '#e6dac2'}"/>`;
      const bf = `<rect x="${CX - w / 2}" y="${bot >= 0 ? y + s : y + s + s * bot}" width="${w}" height="${Math.abs(s * bot)}" fill="${bot >= 0 ? '#f6eedd' : '#ded1b6'}"/>`;
      const label = top < 0 ? `<text x="${CX}" y="${y + s / 2 + 8}" text-anchor="middle" font-family="Hand" font-weight="600" font-size="26" fill="#4a3a2c" opacity="${-top}">${to(C)}</text>` : '';
      const creases = `<line x1="${CX - w / 2}" y1="${y}" x2="${CX + w / 2}" y2="${y}" stroke="#cdbd9c" stroke-width="1.5"/>` +
        `<line x1="${CX - w / 2}" y1="${y + s}" x2="${CX + w / 2}" y2="${y + s}" stroke="#cdbd9c" stroke-width="1.5"/>`;
      const shadow = `<rect x="${CX - w / 2 + 6}" y="${y - s * Math.max(0, top) + 10}" width="${w}" height="${s * (1 + Math.max(0, top) + Math.max(0, bot))}" fill="rgba(0,0,0,.35)" rx="2"/>`;
      return { svg: shadow + mid + tf + bf + creases + label, target: { x: CX - w / 2, y: y - s * Math.max(0, top), w } };
    },
    hang(P, C) {
      const sw = Math.sin(P.wob * 3) * 8 * Math.exp(-P.wob * .5) * (1 - P.zoom), y = 350 + (1 - P.enter) * -50;   // a short drop: it never crosses the name
      const plank = `<g transform="rotate(${sw} ${CX} ${y - 120})"><line x1="${CX}" y1="${y - 70}" x2="${CX}" y2="${y}" stroke="#d8c08a" stroke-width="2"/>` +
        `<path d="M${CX - 130} ${y + 40} L${CX} ${y} L${CX + 130} ${y + 40} L${CX + 130} ${y + 230} L${CX - 130} ${y + 230} Z" fill="#c8995b" stroke="#8e6232" stroke-width="3"/>` +
        `<text x="${CX}" y="${y + 150}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="56" fill="#7a2a1c" opacity="${1 - P.out}">${esc(C.ema_kanji || '願')}</text></g>`;
      return { svg: plank, target: { x: CX - 130, y: y + 20, w: 260 } };
    },
    glow(P, C) {
      const r = 40 + 260 * P.open, y = 430;
      const svg = `<circle cx="${CX}" cy="${y}" r="${r}" fill="url(#rvGlow)" opacity="${P.enter}"/>` +
        `<text x="${CX}" y="${y + 8}" text-anchor="middle" font-family="Hand" font-weight="600" font-size="30" fill="#f4e6c8" opacity="${P.open * (1 - P.out)}">${to(C)}</text>`;
      return { svg, target: { x: CX - 170, y: y - 150, w: 340 } };
    }
  };

  const DEFS = `<defs>
    <radialGradient id="rvBg" cx="50%" cy="45%" r="70%"><stop offset="0" stop-color="#2a2026"/><stop offset=".7" stop-color="#120d12"/><stop offset="1" stop-color="#070507"/></radialGradient>
    <radialGradient id="rvGlow"><stop offset="0" stop-color="#ffe2a8" stop-opacity=".55"/><stop offset="1" stop-color="#ffb35c" stop-opacity="0"/></radialGradient>
    <linearGradient id="rvScreen" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3a3f7a"/><stop offset=".6" stop-color="#7a4a8a"/><stop offset="1" stop-color="#d07a6a"/></linearGradient>
    <linearGradient id="rvRoll" x1="0" x2="1"><stop offset="0" stop-color="#cdbf9f"/><stop offset=".5" stop-color="#f8f0de"/><stop offset="1" stop-color="#bfae8a"/></linearGradient>
    <linearGradient id="rvRollV" x1="0" x2="1"><stop offset="0" stop-color="#c9b994"/><stop offset=".5" stop-color="#faf3e2"/><stop offset="1" stop-color="#b8a682"/></linearGradient>
    <filter id="rvBlur" x="-10%" y="-10%" width="120%" height="120%"><feGaussianBlur stdDeviation="12"/></filter>
    <linearGradient id="rvShade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#07050a" stop-opacity=".78"/><stop offset=".22" stop-color="#07050a" stop-opacity=".5"/><stop offset=".4" stop-color="#07050a" stop-opacity=".08"/><stop offset=".75" stop-color="#07050a" stop-opacity=".1"/><stop offset="1" stop-color="#07050a" stop-opacity=".6"/></linearGradient>
    <linearGradient id="rvRollH" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#cdbf9f"/><stop offset=".5" stop-color="#f8f0de"/><stop offset="1" stop-color="#bfae8a"/></linearGradient>
  </defs>`;

  /* the first screen says which anime this is (owner, 12 Dec: "we dont know which anime we are talking about... the
   * anime title which they use in poster we can add it in the first screen"): the show's name big, the hook under it,
   * over a soft copy of the letter's first picture. It fades as the letter grows into the page. */
  function nameLines(name, size, max) {
    const font = s => `700 ${s}px Mincho`, words = name.split(/\s+/);
    const wide = (txt, s) => textWidth(font(s), txt) + txt.length * s * .12;
    while (size > 24 && wide(name, size) > max && (words.length < 2 || size > 40)) size -= 2;
    if (wide(name, size) <= max || words.length < 2) return { lines: [name], size };
    let best = null;   // two balanced lines
    for (let i = 1; i < words.length; i++) {
      const a = words.slice(0, i).join(' '), b = words.slice(i).join(' ');
      const m = Math.max(wide(a, size), wide(b, size));
      if (!best || m < best.m) best = { m, lines: [a, b] };
    }
    while (size > 22 && best.m > max) { size -= 2; best.m = Math.max(...best.lines.map(l => wide(l, size))); }
    return { lines: best.lines, size };
  }
  /* owner, 12 Dec: "at least one clip of the anime at the start to hook the users". The clip (video/letters/hook.py)
   * plays on the canvas under this layer; the still and the dark backdrop fade in as it ends. Returns the clip's
   * share of the screen at t (1 = only the clip). */
  /* the clip's own length, at most 60% of the opening: the container comes in after it (it hid the clip) */
  function hookEnd(R) {
    const H = window.HOOK || [];
    return document.getElementById('hook') && H.length ? Math.min(H.length / 30, R * .6) : 0;
  }
  function hookClip(t, R) {
    const cv = document.getElementById('hook'), H = window.HOOK || [];
    if (!cv) return 0;
    const end = hookEnd(R), a = !H.length || t >= R ? 0 : t < end ? 1 : 1 - Math.min(1, (t - end) / .35);
    cv.style.opacity = a;
    if (a > 0) {
      const img = H[Math.min(H.length - 1, Math.floor(t * 30))], ctx = cv.getContext('2d');
      if (img && img.naturalWidth) ctx.drawImage(img, 0, 0, 540, 960);
    }
    return a;
  }
  function cover(C, fade, clip = 0) {
    if (fade <= 0) return '';
    // the first line's picture, unless its face is unknown and a later line's is known (test Reel 12 Dec: a picture
    // with no face point was zoomed on its middle: only robes)
    const known = P => P && P.focus && !(P.focus[0] === .5 && P.focus[1] === .4);
    const order = (C.lines || []).map(l => C.pics[l.pic]).filter(Boolean);
    const first = order.find(known) || order[0] || C.pics[0];
    // owner, 12 Dec: not a black screen: the show's own picture, sharp, with the name and episode over it
    const fx = first && first.focus ? first.focus[0] : .5, fy = first && first.focus ? first.focus[1] : .4;
    const align = `x${fx < .38 ? 'Min' : fx > .62 ? 'Max' : 'Mid'}Y${fy < .38 ? 'Min' : fy > .62 ? 'Max' : 'Mid'}`;
    // Test Reel, 12 Dec: the envelope sat on Maomao's face. With the picture's size known, its face (focus point) is put
    // at y=300: under the name and episode, above where the container appears (~400)
    let img = `<image href="${first ? esc(first.src) : ''}" x="0" y="0" width="540" height="960" preserveAspectRatio="${align} slice" opacity="${fade.toFixed(3)}"/>`;
    if (first && first.w > 0 && first.h > 0) {
      // a wide picture filled to the screen height cannot move up: zoom in (at most 1.6x) until the face can reach y=300
      // (test Reel 12 Dec, second time: the ema hung over Maomao's mouth)
      const base = Math.max(540 / first.w, 960 / first.h);
      const sc = known(first) ? Math.max(base * 1.04, Math.min(base * 1.6, 680 / (Math.max(.15, 1 - fy) * first.h))) : base * 1.04;
      const iw = first.w * sc, ih = first.h * sc;
      const ix = Math.min(0, Math.max(540 - iw, 270 - fx * iw)), iy = Math.min(0, Math.max(960 - ih, 300 - fy * ih));
      img = `<image href="${esc(first.src)}" x="${ix.toFixed(1)}" y="${iy.toFixed(1)}" width="${iw.toFixed(1)}" height="${ih.toFixed(1)}" preserveAspectRatio="none" opacity="${fade.toFixed(3)}"/>`;
    }
    if (clip > 0) img = img.replace(/opacity="([0-9.]+)"/, (m, o) => `opacity="${(o * (1 - clip)).toFixed(3)}"`);
    let out = first ? img +
      `<rect width="540" height="960" fill="url(#rvShade)" opacity="${fade.toFixed(3)}"/>` : '';
    const name = (C.anime || '').trim().toUpperCase();
    if (name) {
      const { lines, size } = nameLines(name, 52, 470);
      lines.forEach((l, i) => {
        out += `<text x="${CX}" y="${118 + size + i * size * 1.08}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="${size}" letter-spacing="${(size * .12).toFixed(1)}" fill="#fff6e6" opacity="${fade.toFixed(3)}" style="paint-order:stroke" stroke="rgba(0,0,0,.55)" stroke-width="4">${esc(l)}</text>`;
      });
      const y = 118 + size + (lines.length - 1) * size * 1.08 + 44;
      if (C.episode) {   // "EPISODE 7": this Reel is about the newest episode
        const label = esc(String(C.episode).toUpperCase()), w = textWidth('700 17px Mincho', label) + label.length * 2.4 + 34;
        out += `<g opacity="${fade.toFixed(3)}"><rect x="${(CX - w / 2).toFixed(1)}" y="${(y + 22).toFixed(1)}" width="${w.toFixed(1)}" height="32" rx="16" fill="#b3202f"/>` +
          `<text x="${CX}" y="${(y + 44).toFixed(1)}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="17" letter-spacing="2.4" fill="#fff6e6">${label}</text></g>`;
      }
      if (C.title) out += `<text x="${CX}" y="${y}" text-anchor="middle" font-family="Hand" font-weight="700" font-size="27" fill="#f2d9a6" opacity="${fade.toFixed(3)}" style="paint-order:stroke" stroke="rgba(0,0,0,.5)" stroke-width="3">${esc(C.title)}</text>`;
    }
    return out;
  }

  /* The Reel's cover (Instagram cover_url, YouTube thumbnail). Owner, 13 Dec: "we are not setting a cover": the cover was
   * the signed letter, a wall of small text that reads as no cover at all. Now: the picture the title screen opens on,
   * full bleed, with the title big in the middle third (Instagram's grid shows only the middle of a 9:16 cover) and
   * the show under it. */
  function poster(C, layer, stage) {
    const cv = document.getElementById('hook'); if (cv) cv.style.opacity = 0;
    stage.style.opacity = 0; stage.style.transform = ''; stage.style.boxShadow = '';
    // the title screen's picture, filled to the screen without the title screen's extra zoom: the whole face, high
    const P = (() => { const order = (C.lines || []).map(l => C.pics[l.pic]).filter(Boolean);
      const known = q => q && q.focus && !(q.focus[0] === .5 && q.focus[1] === .4);
      return order.find(known) || order[0] || C.pics[0]; })();
    let pic = '';
    if (P && P.w > 0 && P.h > 0) {
      const fx = P.focus ? P.focus[0] : .5, fy = P.focus ? P.focus[1] : .4, sc = Math.max(540 / P.w, 960 / P.h);
      const iw = P.w * sc, ih = P.h * sc;
      const ix = Math.min(0, Math.max(540 - iw, 270 - fx * iw)), iy = Math.min(0, Math.max(960 - ih, 340 - fy * ih));
      pic = `<image href="${esc(P.src)}" x="${ix.toFixed(1)}" y="${iy.toFixed(1)}" width="${iw.toFixed(1)}" height="${ih.toFixed(1)}" preserveAspectRatio="none"/>`;
    } else if (P) pic = `<image href="${esc(P.src)}" x="0" y="0" width="540" height="960" preserveAspectRatio="xMidYMin slice"/>`;
    const font = sz => `700 ${sz}px Hand`, max = 470;
    const wrap = (txt, sz) => {
      const out = []; let cur = '';
      txt.split(/\s+/).forEach(w => { const t = cur ? cur + ' ' + w : w; if (cur && textWidth(font(sz), t) > max) { out.push(cur); cur = w; } else cur = t; });
      if (cur) out.push(cur);
      return out;
    };
    const title = String(C.title || '').trim();
    let size = 50, lines = wrap(title, size);
    while (size > 30 && (lines.length > 3 || lines.some(l => textWidth(font(size), l) > max))) { size -= 2; lines = wrap(title, size); }
    const lh = size * 1.12, top = 680 - (lines.length * lh) / 2;   // under most faces, inside the grid crop (to y 818)
    let out = DEFS + `<rect width="540" height="960" fill="#07050a"/>` + pic +
      `<defs><linearGradient id="psShade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#07050a" stop-opacity="0"/>` +
      `<stop offset=".5" stop-color="#07050a" stop-opacity=".12"/><stop offset=".66" stop-color="#07050a" stop-opacity=".72"/>` +
      `<stop offset="1" stop-color="#07050a" stop-opacity=".9"/></linearGradient></defs>` +
      `<rect width="540" height="960" fill="url(#psShade)"/>`;
    lines.forEach((l, i) => {
      out += `<text x="${CX}" y="${(top + (i + 1) * lh - size * .25).toFixed(1)}" text-anchor="middle" font-family="Hand" font-weight="700" font-size="${size}" fill="#fff6e6" style="paint-order:stroke" stroke="rgba(0,0,0,.6)" stroke-width="5">${esc(l)}</text>`;
    });
    let y = top + lines.length * lh + 34;
    const name = (C.anime || '').trim().toUpperCase();
    if (name) {
      const nl = nameLines(name, 24, 440);
      nl.lines.forEach((l, i) => {
        out += `<text x="${CX}" y="${(y + i * nl.size * 1.1).toFixed(1)}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="${nl.size}" letter-spacing="${(nl.size * .12).toFixed(1)}" fill="#f2d9a6" style="paint-order:stroke" stroke="rgba(0,0,0,.55)" stroke-width="3">${esc(l)}</text>`;
      });
      y += (nl.lines.length - 1) * nl.size * 1.1 + 18;
    }
    if (C.episode) {
      const label = esc(String(C.episode).toUpperCase()), w = textWidth('700 17px Mincho', label) + label.length * 2.4 + 34;
      out += `<rect x="${(CX - w / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="32" rx="16" fill="#b3202f"/>` +
        `<text x="${CX}" y="${(y + 22).toFixed(1)}" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="17" letter-spacing="2.4" fill="#fff6e6">${label}</text>`;
    }
    layer.innerHTML = out;
  }

  function motes(t, seed) {
    const R = rng(seed + 7); let s = '';
    for (let i = 0; i < 16; i++) {
      const x = R() * 540, y = ((R() * 960 - t * (8 + R() * 14)) % 960 + 960) % 960, r = .8 + R() * 1.6;
      s += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" fill="#ffd9a0" opacity="${(.15 + R() * .3).toFixed(2)}"/>`;
    }
    return s;
  }

  /** draws the reveal at t into `layer` and places the page (stage) for the zoom; returns false once it is over */
  function draw(t, C, layer, stage) {
    const R = C.reveal || 0;
    if (!R || t >= R) {
      const cv = document.getElementById('hook'); if (cv) cv.style.opacity = 0;
      if (layer.innerHTML) { layer.innerHTML = ''; stage.style.transform = ''; stage.style.boxShadow = ''; }
      return false;
    }
    const h0 = hookEnd(R), P = phases(Math.max(0, t - h0), R - h0), kind = DRAW[KIND[C.form] || 'envelope'];
    // every container hangs 100 px lower than it draws itself: the band under the name is for the face (test Reel 12 Dec:
    // the ema sat on Maomao's mouth); the page still grows out of where the container really is
    const DROP = 100, drawn = kind(P, C), svg = `<g transform="translate(0 ${DROP})">${drawn.svg}</g>`;
    const target = { ...drawn.target, y: drawn.target.y + DROP };
    // the page starts as the letter that came out and grows to the full screen
    const s0 = target.w / W, z = P.zoom, s = s0 + (1 - s0) * z;
    const cx0 = target.x + target.w / 2, cy0 = target.y + H * s0 / 2;
    const cx = cx0 + (W / 2 - cx0) * z, cy = cy0 + (H / 2 - cy0) * z;
    stage.style.transformOrigin = '0 0';
    stage.style.transform = `translate(${(cx - W * s / 2).toFixed(2)}px, ${(cy - H * s / 2).toFixed(2)}px) scale(${s.toFixed(4)})`;
    stage.style.opacity = z <= 0 ? 0 : Math.min(1, z * 5).toFixed(3);   // the page sits above the scene (page.html)
    stage.style.boxShadow = z > 0 && z < 1 ? '0 20px 60px rgba(0,0,0,.7)' : '';
    const clip = hookClip(t, R);
    layer.innerHTML = DEFS + `<rect width="540" height="960" fill="url(#rvBg)" opacity="${(1 - clip).toFixed(3)}"/>${cover(C, 1 - z, clip)}${motes(t, C.seed || 1)}<g opacity="${t < h0 ? 0 : 1}">${svg}</g>`;
    return true;
  }
  return { draw, poster, KIND };
})();
