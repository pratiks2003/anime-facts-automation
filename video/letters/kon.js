/* Kon, the masked fox courier: the ending of every Unsent Reel (owner-approved, 12 Dec 2026).
 *
 * Clock u = seconds since Kon starts walking in; the Reel's own clock is t = u + (take - 2.0).
 *   0.2-2.0  he walks in over the finished, signed letter (the letter page stays live underneath)
 *   2.0-2.5  he takes it: the whole Reel (a snapshot of its last frame) shrinks into his hand
 *   2.5-2.88 it folds in thirds          2.85-3.1 envelope, the seal stamps, his eyes flash
 *   3.22-3.84 the satchel flap opens, the envelope goes in, the flap closes
 *   3.95-     he walks off; the name on the wall shows only where his lantern light falls and fades behind him
 * Everything is a pure function of u (the lantern pendulum is integrated once, up front). */
'use strict';
const KON = (() => {
  const GROUND = 850, S = 0.62, FEET = GROUND - 166 * S, END = 7.6;
  const ez = eio, nz = (t, s) => Math.sin(t * 1.7 + s) * .5 + Math.sin(t * 3.1 + s * 2.3) * .3 + Math.sin(t * 5.3 + s * .7) * .2;
  function X(u) { if (u < 2.0) return -110 + 220 * eo(seg(u, .2, 2.0)); if (u < 3.95) return 110; const f = seg(u, 3.95, 7.4); return 110 + 560 * (f < .15 ? f * f / .3 : f - .075) / .925; }
  function walk(u) { return u < 1.4 ? 1 : u < 2.0 ? 1 - seg(u, 1.4, 2.0) : u < 3.95 ? 0 : cl((u - 3.95) / .3); }
  function headTurn(u) { if (u < 1.8) return 1; if (u < 3.0) return 1 - ez(seg(u, 1.8, 2.15)); return ez(seg(u, 3.6, 3.95)); }
  const DT = 1 / 480, PT = [];
  (function () { let th = 0, w = 0; const N = Math.ceil((END + 1) / DT) + 2;
    for (let i = 0; i < N; i++) { const u = i * DT, a = (X(u + DT) - 2 * X(u) + X(u - DT)) / (DT * DT);
      const step = Math.sin(X(u) * .24) * walk(u) * 2.2, acc = -26 * th - 2.2 * w - a * .0042 + step; w += acc * DT; th += w * DT; PT.push(th); } })();
  const theta = u => PT[Math.max(0, Math.min(PT.length - 1, Math.round(u / DT)))];
  function lanternW(u) { const x = X(u), w = walk(u), p = x * .12, bob = -Math.abs(Math.sin(p)) * 7 * w + Math.sin(u * 2.1) * 1.5 * (1 - w), th = theta(u);
    return [x + (96 + 30 * Math.sin(th)) * S, FEET + (-34 + 30 * Math.cos(th) + bob) * S + 14 * S]; }
  const EMB = [...Array(26)].map((_, i) => ({ x: (i * 97.3) % 560 - 10, y: (i * 211.7) % 900 + 40, r: 1 + (i % 3) * .8, sp: 14 + (i % 5) * 7, ph: i * 1.3 }));
  const PAP = [...Array(6)].map((_, i) => ({ x: 60 + i * 85, y: -60 - i * 140, sp: 38 + i * 6, ph: i * 2.1 }));

  const tail = (u, w) => { const a = Math.sin(u * 2.6) * 7 + Math.sin(u * 6.1) * 3 * w + (w > 0 ? 10 : 0);
    return `<g transform="rotate(${a} -48 118)"><path d="M-48 132 C-118 146 -182 104 -176 18 C-160 60 -118 88 -60 96 Z" fill="#d86a26"/>
      <path d="M-176 18 C-186 52 -176 76 -150 84 C-150 58 -160 36 -176 18 Z" fill="#f3e9da"/></g>`; };
  const cloakD = (u, w) => { const f = i => Math.sin(u * 3.2 + i * 1.1) * 3 + Math.sin(u * 7 + i * 2) * 2 * w, d = w * 26 + Math.sin(u * 1.3) * 4;
    return `M-70 -200 C-102 -120 ${-124 - d * .6} 0 ${-112 - d} ${150 + f(0)} L${-62 - d * .6} ${136 + f(1)} L${-30 - d * .35} ${156 + f(2)} L${0 - d * .2} ${138 + f(3)} L${30 - d * .1} ${158 + f(4)} L62 ${138 + f(5)} L${108 + d * .15} ${152 + f(6)} C${120 + d * .1} 0 100 -120 70 -200 Z`; };
  const boots = (u, w) => { const p = X(u) * .12; let o = '';
    [[0, -20], [Math.PI, 22]].forEach(([q, bx]) => { const s = Math.sin(p + q) * w, lift = Math.max(0, Math.cos(p + q)) * 9 * w;
      o += `<path d="M${bx + s * 24 - 14} ${163 - lift} q2 -14 16 -14 q14 0 16 10 l0 4 z" fill="#140f17"/>`; }); return o; };
  function head(u, h, e) {
    const mx = h * 15, sx = 1 - Math.abs(h) * .16, blink = (u > 1.2 && u < 1.32) ? .12 : 1, flare = seg(u, 3.0, 3.12) * (1 - seg(u, 3.12, 3.5)) * .8;
    const eye = 'M-30 -236 Q-18 -244 -8 -236 Q-18 -232 -30 -236 Z M30 -236 Q18 -244 8 -236 Q18 -232 30 -236 Z';
    return `<g transform="rotate(${h * 4 + Math.sin(u * 1.1) * 1.2} 0 -230)">
      <path d="M-74 -196 C-80 -270 -40 -312 ${h * 6} -312 C40 -312 80 -270 74 -196 C60 -170 30 -160 0 -160 C-30 -160 -60 -170 -74 -196 Z" fill="#241c2a"/>
      <path d="M-50 -204 C-56 -256 -28 -282 ${h * 5} -282 C28 -282 56 -256 50 -204 C40 -186 20 -180 0 -180 C-20 -180 -40 -186 -50 -204 Z" fill="#06040a"/>
      <g transform="translate(${mx} 0) translate(0 -240) scale(${sx} 1) translate(0 240)">
       <path d="M-40 -246 L-46 -284 L-20 -262 Z M40 -246 L46 -284 L20 -262 Z" fill="#efe8dc"/>
       <path d="M-42 -248 C-40 -270 40 -270 42 -248 C44 -226 30 -206 ${h * 6} -196 C-30 -206 -44 -226 -42 -248 Z" fill="url(#kmk)"/>
       <path d="M-34 -222 C-24 -214 -16 -214 -10 -220 M34 -222 C24 -214 16 -214 10 -220 M-6 -258 Q0 -248 6 -258" fill="none" stroke="#c8243a" stroke-width="3.5"/>
       <path d="M${-4 + h * 6} -206 L${4 + h * 6} -206 L${h * 6} -200 Z" fill="#0a070b"/>
       <g transform="translate(${h * 4} -236) scale(1 ${blink}) translate(0 236)" stroke="none">
        <path d="${eye}" fill="#ffb24a" filter="url(#kgl)" opacity="${.35 + .65 * e}"/><path d="${eye}" fill="#fff4d6" opacity="${e * .9}"/>
        ${flare > 0 ? `<ellipse cx="-19" cy="-237" rx="${70 * flare}" ry="2" fill="#ffd28a" opacity="${flare}"/><ellipse cx="19" cy="-237" rx="${70 * flare}" ry="2" fill="#ffd28a" opacity="${flare}"/>` : ''}
       </g></g></g>`;
  }
  function envelope(u, to, sealChar) {
    if (!(u > 2.85 && u < 3.76)) return '';
    const q = ez(seg(u, 3.3, 3.74)), m = 1 - q, ex = m * m * (-6) + 2 * m * q * (-112) + q * q * (-70), y = m * m * (-80) + 2 * m * q * (-100) + q * q * 26;
    const stamp = seg(u, 2.97, 3.09), sc = stamp <= 0 ? 0 : 1 + 1.6 * (1 - eo(stamp));
    return `<g transform="translate(${ex} ${y}) rotate(${-2 - 22 * q}) scale(${1 - .6 * q})" opacity="${seg(u, 2.85, 2.93)}">
      <path d="M-12 40 q-6 -20 4 -34 l22 0 q6 16 0 34 z" fill="#1a1420"/>
      <rect x="-58" y="-38" width="116" height="74" rx="2" fill="#efe4cf"/><path d="M-58 -38 L0 4 L58 -38" fill="none" stroke="#bfae92" stroke-width="2"/>
      <text x="-46" y="27" font-family="Hand" font-weight="600" font-size="16" fill="#5a4636" stroke="none">To: ${esc(to)}</text>
      ${sc > 0 ? `<g transform="translate(0 4) scale(${sc})" opacity="${cl(stamp * 3)}"><circle r="15" fill="#b82033" stroke-width="2"/><text y="6" text-anchor="middle" font-family="Mincho" font-weight="700" font-size="16" fill="#f6e7d6" stroke="none">${esc(sealChar)}</text></g>` : ''}
      ${u > 3.07 && u < 3.41 ? `<circle cy="4" r="${(u - 3.07) * 160}" fill="none" stroke="#ffcf8a" stroke-width="2" opacity="${1 - (u - 3.07) / .34}"/>` : ''}
    </g>`;
  }
  function reelCard(u, snap) {
    if (!snap || u < 2.0 || u >= 2.95) return '';
    const k = ez(seg(u, 2.0, 2.5)), tx = 110 - 6 * S, ty = FEET - 81 * S;
    const sc = 1 - k * (1 - 116 * S / 540), cx = 270 + (tx - 270) * k, cy = 480 + (ty - 480) * k, rot = -6 * Math.sin(Math.PI * k);
    const fb = ez(seg(u, 2.5, 2.72)), ft = ez(seg(u, 2.66, 2.88));      // bottom third folds up, then the top third down
    const img = `<image href="${snap}" width="540" height="960"/>`;
    const backside = `<rect width="540" height="960" fill="#e9dcc3"/><rect width="540" height="960" fill="none" stroke="#cdbb9b" stroke-width="10"/>`;
    const panel = (y0, y1, crease, f) => { const c = Math.cos(Math.PI * f), sh = .45 * Math.sin(Math.PI * f);
      return `<g transform="translate(0 ${crease}) scale(1 ${c}) translate(0 ${-crease})"><clipPath id="kp${y0}"><rect y="${y0}" width="540" height="${y1 - y0}"/></clipPath><g clip-path="url(#kp${y0})">${c >= 0 ? img : backside}<rect width="540" height="960" fill="#000" opacity="${sh}"/></g></g>`; };
    return `<g transform="translate(${cx} ${cy}) rotate(${rot}) scale(${sc}) translate(-270 -480)" opacity="${1 - seg(u, 2.86, 2.95)}">
      <clipPath id="kpm"><rect y="320" width="540" height="320"/></clipPath>
      ${fb > 0 || ft > 0 ? `<g clip-path="url(#kpm)">${img}</g>` : img}
      ${ft > 0 ? panel(0, 320, 320, ft) : ''}${fb > 0 ? panel(640, 960, 640, fb) : ''}
      ${k > 0 ? `<rect x="0" y="${ft > .5 ? 320 : 0}" width="540" height="${(ft > .5 ? 320 : 960) - (fb > .5 && ft <= .5 ? 320 : 0)}" fill="none" stroke="#efe4cf" stroke-width="${6 / sc}"/>` : ''}
    </g>`;
  }
  const DEFS = `<defs>
    <linearGradient id="ksky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0b0a14"/><stop offset=".6" stop-color="#1a1220"/><stop offset="1" stop-color="#120c10"/></linearGradient>
    <radialGradient id="kM"><stop offset="0" stop-color="#fff"/><stop offset=".55" stop-color="#fff" stop-opacity=".85"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
    <radialGradient id="kL"><stop offset="0" stop-color="#ffe3a0" stop-opacity=".95"/><stop offset=".25" stop-color="#ffa63e" stop-opacity=".45"/><stop offset="1" stop-color="#ff6a10" stop-opacity="0"/></radialGradient>
    <radialGradient id="kLc"><stop offset="0" stop-color="#ffb860" stop-opacity=".75"/><stop offset=".55" stop-color="#ff8a2a" stop-opacity=".18"/><stop offset="1" stop-color="#ff8a2a" stop-opacity="0"/></radialGradient>
    <linearGradient id="kcc" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2d2334"/><stop offset="1" stop-color="#110d15"/></linearGradient>
    <linearGradient id="kmk" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fbf7ef"/><stop offset="1" stop-color="#d9cfc0"/></linearGradient>
    <radialGradient id="kvg" cx=".5" cy=".5" r=".75"><stop offset=".55" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".75"/></radialGradient>
    <filter id="kgl" x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation="5"/></filter>
    <filter id="kfg" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="26"/></filter>
    <filter id="ksb" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="9"/></filter></defs>`;

  // behind the letter: the night street and the name on the wall
  function night(u, cfg) {
    const flick = .88 + .08 * nz(u * 3, 1) + .04 * Math.sin(u * 23), [WX] = lanternW(u), x = X(u);
    const cam = 1 + .05 * seg(u, 0, END), shx = nz(u * .6, 4) * 2, shy = nz(u * .5, 9) * 2;
    let o = DEFS + `<g transform="translate(${270 + shx} ${600 + shy}) scale(${cam}) translate(-270 -600)">
      <rect x="-60" y="-60" width="660" height="1080" fill="url(#ksky)"/>
      <circle cx="420" cy="170" r="34" fill="#efe3cc" opacity=".22" filter="url(#ksb)"/><circle cx="420" cy="170" r="120" fill="#e9dcc4" opacity=".07" filter="url(#kfg)"/>
      <g transform="translate(${-u * 6} 0)" fill="#17121d">`;
    for (let i = -1; i < 8; i++) { const bx = i * 120, by = 520 + ((i * 37) % 50);
      o += `<path d="M${bx - 10} ${by} L${bx + 20} ${by - 34} L${bx + 100} ${by - 34} L${bx + 130} ${by} Z"/><rect x="${bx + 6}" y="${by}" width="108" height="400"/>`;
      if (i % 2 === 0) o += `<rect x="${bx + 40}" y="${by + 30}" width="16" height="22" fill="#5a3a22" opacity="${.35 + .15 * Math.sin(u * 2 + i)}"/>`; }
    o += `</g><g transform="translate(${-u * 14} 0)"><path d="M-80 300 Q120 350 300 310 T700 320" stroke="#24191f" stroke-width="2" fill="none"/>`;
    [[-20, 316], [110, 335], [240, 318], [380, 312], [520, 322], [650, 320]].forEach(([a, b], i) => { const sw = Math.sin(u * 1.4 + i) * 3;
      o += `<g transform="rotate(${sw} ${a} ${b})"><ellipse cx="${a}" cy="${b + 22}" rx="13" ry="18" fill="#7a1f24" opacity=".75"/><ellipse cx="${a}" cy="${b + 22}" rx="30" ry="30" fill="#ff5a2a" opacity=".06"/></g>`; });
    o += `</g><rect x="-60" y="${GROUND - 4}" width="660" height="400" fill="#0f0b0e"/>
      <ellipse cx="${WX}" cy="${GROUND + 8}" rx="${130 * flick}" ry="26" fill="#ff9a40" opacity="${.3 * flick}" filter="url(#kfg)"/>
      <ellipse cx="${x - 8}" cy="${GROUND + 10}" rx="70" ry="10" fill="#000" opacity=".55" filter="url(#ksb)"/>`;
    if (u > 4.0) {   // the name: visible only where the lantern light falls, fading ~2 s behind him, gone when he leaves
      let m = ''; const TEXTY = FEET + 16;
      for (let tau = Math.max(4.0, u - 2.2); tau <= u; tau += 1 / 60) { const [ax, ay] = lanternW(tau), a = .12 * Math.pow(1 - (u - tau) / 2.2, 1.2);
        m += `<circle cx="${ax}" cy="${ay - 10}" r="58" fill="url(#kM)" opacity="${a}"/>`; }
      const fade = 1 - seg(u, 6.5, 7.1);
      o += `<mask id="krv" maskUnits="userSpaceOnUse" x="-100" y="0" width="800" height="1000"><g opacity="${fade}">${m}</g></mask>
        <g mask="url(#krv)">
         <text x="330" y="${TEXTY + 2}" text-anchor="middle" font-family="Mincho" font-size="46" letter-spacing="18" fill="none" stroke="#ffae55" stroke-width="3" filter="url(#kgl)" opacity=".55">${esc(cfg.brand)}</text>
         <text x="330" y="${TEXTY + 2}" text-anchor="middle" font-family="Mincho" font-size="46" letter-spacing="18" fill="#f2e3c6">${esc(cfg.brand)}</text>
         <text x="330" y="${TEXTY + 26}" text-anchor="middle" font-family="Mincho" font-size="11" letter-spacing="2.5" fill="#cdb894">${esc(cfg.tagline)}</text>
        </g>`;
    }
    if (cfg.kon && u > 4.2) {   // Kon's own line, in his hand, above the name while he walks off; gone with the name
      const words = String(cfg.kon).split(/\s+/), rows = [''];
      words.forEach(w => { const r = rows[rows.length - 1]; if ((r + ' ' + w).trim().length > 32 && r) rows.push(w); else rows[rows.length - 1] = (r + ' ' + w).trim(); });
      const a = seg(u, 4.2, 4.9) * (1 - seg(u, 6.5, 7.1)), y0 = 440 - (rows.length - 1) * 30;
      rows.slice(0, 3).forEach((r, i) => {
        o += `<text x="270" y="${y0 + i * 30}" text-anchor="middle" font-family="Hand" font-weight="600" font-size="25" fill="#f2e3c6" opacity="${(a * .92).toFixed(3)}" style="paint-order:stroke" stroke="rgba(0,0,0,.6)" stroke-width="3">${esc(r)}</text>`;
      });
      o += `<text x="270" y="${y0 + Math.min(3, rows.length) * 30 + 2}" text-anchor="middle" font-family="Hand" font-size="17" fill="#cdb894" opacity="${(a * .8).toFixed(3)}">— Kon</text>`;
    }
    return o + '</g>';
  }
  // in front of the letter: Kon, the folding letter, his light, embers, fog
  function front(u, cfg, snap) {
    const w = walk(u), h = headTurn(u), x = X(u), p = x * .12, th = theta(u);
    const bob = -Math.abs(Math.sin(p)) * 7 * w + Math.sin(u * 2.1) * 1.5 * (1 - w), lean = w * 3.5;
    const e = u > 3.0 && u < 3.2 ? 1 : .7 + .06 * Math.sin(u * 9), flick = .88 + .08 * nz(u * 3, 1) + .04 * Math.sin(u * 23);
    const shake = u > 3.07 && u < 3.3 ? Math.sin(u * 90) * 4 * (1 - seg(u, 3.07, 3.3)) : 0;
    const hx = 96, hy = -34, lx = hx + Math.sin(th) * 30, ly = hy + Math.cos(th) * 30, WX = x + lx * S, WY = FEET + (ly + bob) * S;
    const cam = 1 + .05 * seg(u, 0, END), shx = nz(u * .6, 4) * 2, shy = nz(u * .5, 9) * 2, dark = seg(u, 2.0, 2.6);
    const flap = -38 * ez(seg(u, 3.22, 3.42)) * (1 - ez(seg(u, 3.68, 3.84)));
    let o = DEFS + `<clipPath id="kck"><path d="${cloakD(u, w)}"/><path d="M-74 -196 C-80 -270 -40 -312 0 -312 C40 -312 80 -270 74 -196 C60 -170 30 -160 0 -160 C-30 -160 -60 -170 -74 -196 Z"/></clipPath>
      <g transform="translate(${270 + shx * dark} ${600 + shy * dark}) scale(${1 + (cam - 1) * dark}) translate(-270 -600)">
      <g transform="translate(${x} ${FEET + bob * S + shake * .3}) scale(${S}) rotate(${lean} 0 160)" stroke="#09060a" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">
       ${tail(u, w)}${boots(u, w)}
       <path d="${cloakD(u, w)}" fill="url(#kcc)"/>
       <path d="M-10 -170 C-14 -80 -10 40 ${-6 - w * 8} 150" fill="none" stroke="#0a070c" stroke-width="2" opacity=".7"/>
       <path d="M-60 -120 C-84 -20 ${-92 - w * 14} 60 ${-80 - w * 18} 140 L${-58 - w * 12} 138 C-66 60 -62 -30 -48 -120 Z" fill="#0c090f" opacity=".55" stroke="none"/>
       <path d="M40 -110 C58 -20 64 60 60 136 L76 140 C80 60 74 -30 56 -120 Z" fill="#0c090f" opacity=".45" stroke="none"/>
       ${envelope(u, cfg.to, cfg.seal_char)}
       <path d="M50 -150 L-60 10" stroke="#4e321b" stroke-width="9"/>
       <g transform="rotate(${Math.sin(p) * 3 * w} 50 -150)"><path d="M-96 -4 h52 v40 q0 8 -8 8 h-36 q-8 0 -8 -8 z" fill="#5e3a1a"/>
        <g transform="rotate(${flap} -96 -4)"><path d="M-96 -4 h52 v12 h-52 z" fill="#6e4520" stroke-width="2"/><circle cx="-70" cy="4" r="5" fill="#b82033" stroke-width="1.6"/></g></g>
       ${head(u, h, e)}
       <path d="M60 -130 C90 -100 ${hx + 4} ${hy + 30} ${hx} ${hy}" fill="none" stroke="#1a1420" stroke-width="22"/>
       <g clip-path="url(#kck)" stroke="none"><circle cx="${lx}" cy="${ly}" r="190" fill="url(#kLc)" opacity="${flick}"/></g>
       <g transform="rotate(${th * 57.3} ${hx} ${hy})">
        <line x1="${hx}" y1="${hy}" x2="${hx}" y2="${hy + 22}" stroke-width="3"/>
        <rect x="${hx - 16}" y="${hy + 22}" width="32" height="44" rx="6" fill="#ffcf6a" opacity="${.6 + .4 * flick}"/>
        <path d="M${hx} ${hy + 56} q-7 -10 0 -24 q7 14 0 24" fill="#fff6d8" stroke="none" opacity="${flick}"/>
        <rect x="${hx - 20}" y="${hy + 18}" width="40" height="8" rx="3" fill="#3a2a1a"/><rect x="${hx - 20}" y="${hy + 62}" width="40" height="8" rx="3" fill="#3a2a1a"/>
        <line x1="${hx - 8}" y1="${hy + 26}" x2="${hx - 8}" y2="${hy + 62}" stroke-width="2"/><line x1="${hx + 8}" y1="${hy + 26}" x2="${hx + 8}" y2="${hy + 62}" stroke-width="2"/>
       </g></g>
      ${reelCard(u, snap)}
      <circle cx="${WX}" cy="${WY + 14 * S}" r="${105 * flick}" fill="url(#kL)" opacity="${.85 * flick}" style="mix-blend-mode:screen"/>`;
    EMB.forEach(m => { const yy = ((m.y - u * m.sp) % 960 + 960) % 960, xx = m.x + Math.sin(u * 1.2 + m.ph) * 12, near = Math.max(0, 1 - Math.hypot(xx - WX, yy - WY) / 420);
      o += `<circle cx="${xx}" cy="${yy}" r="${m.r}" fill="#ffb25a" opacity="${(.15 + .6 * near) * (.6 + .4 * Math.sin(u * 4 + m.ph)) * (.35 + .65 * dark)}"/>`; });
    PAP.forEach(m => { const yy = m.y + u * m.sp, xx = m.x + Math.sin(u * .9 + m.ph) * 30, r = Math.sin(u * 1.7 + m.ph) * 40;
      if (u > 2.4 && yy > -40 && yy < GROUND) o += `<rect x="${xx - 9}" y="${yy - 6}" width="18" height="12" fill="#e8dcc6" opacity=".35" transform="rotate(${r} ${xx} ${yy}) scale(1 ${.4 + .6 * Math.abs(Math.cos(u * 2 + m.ph))})" transform-origin="${xx} ${yy}"/>`; });
    [[100, 700, 260, .22, 9], [430, 740, 300, .2, -7], [260, 820, 340, .28, 5]].forEach(([a, b, r, op, sp], i) => {
      o += `<ellipse cx="${((a + u * sp * 3) % 760 + 760) % 760 - 110}" cy="${b + Math.sin(u * .7 + i) * 8}" rx="${r}" ry="${r * .25}" fill="#3a3040" opacity="${(op + seg(u, 5.6, 6.4) * .15) * seg(u, 2.0, 2.7)}" filter="url(#kfg)"/>`; });
    return o + `</g><rect width="540" height="960" fill="url(#kvg)" opacity="${dark}"/>`;
  }
  return { END, night, front, start: 2.0 };
})();
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
