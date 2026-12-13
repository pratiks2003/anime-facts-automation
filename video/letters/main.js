/* Ties the letter form, Kon's ending and the checks together. See engine.js for CONFIG. */
'use strict';
(function () {
  const C = window.CONFIG, stage = $('stage');
  window.BUILD_ERRORS = [];
  let F = null;
  // web fonts load only when something uses them: load every face now, before any text is measured
  const faces = ['600 20px Hand', '400 20px Marker', '400 20px Mincho', '700 20px Mincho', '500 20px Ui', '700 20px Ui', '400 20px Type'];
  window.ready = Promise.all(faces.map(f => document.fonts.load(f, 'Aa秘願'))).then(() => document.fonts.ready).then(() => {
    if (!FORMS[C.form]) throw new Error(`unknown form ${C.form}`);
    F = FORMS[C.form](stage, C);
    const imgs = [...document.images].filter(i => i.src);
    // the hook clip's frames, decoded up front: every recorded frame is drawn the same way each time
    window.HOOK = (C.hook || []).map(src => { const i = new Image(); i.src = src; return i; });
    return Promise.all(imgs.concat(window.HOOK).map(i => i.decode().catch(() => window.BUILD_ERRORS.push(`picture did not load: ${i.src.slice(-60)}`))));
  }).then(() => {
    window.INTRO = F.intro;
    window.TOTAL = C.take - KON.start + KON.END;
    window.draw(0);
    return true;
  }).catch(e => { window.BUILD_ERRORS.push(String(e && e.stack || e)); return false; });
  let snap = null;
  window.setSnapshot = url => { snap = url; };
  window.draw = (t, opts = {}) => {
    if (!F) return;
    const u = t - (C.take - KON.start);
    // the reveal (the letter taken out of its container while the narrator speaks) places the page itself
    if (!REVEAL.draw(t, C, $('reveal'), stage)) stage.style.opacity = u >= KON.start && snap ? 0 : 1;   // not visibility: rows set their own visibility
    if (u < KON.start + .05) F.draw(Math.min(t, C.take));
    $('night').innerHTML = u >= KON.start - .02 ? KON.night(u, C) : '';
    $('front').innerHTML = u >= 0 && !opts.noKon ? KON.front(u, C, snap) : '';
  };
  // the cover: the title screen's picture with the title big (REVEAL.poster); the next draw(t) puts everything back
  window.drawPoster = () => { if (!F || !(C.pics || []).length) return false; REVEAL.poster(C, $('reveal'), stage); $('night').innerHTML = ''; $('front').innerHTML = ''; return true; };
  // the reveal places the page (scale + position), so the checks measure the page exactly as frame t shows it
  window.audit = t => { const r = []; if (F) { REVEAL.draw(t, C, $('reveal'), stage); F.draw(t); F.audit(t, r); } else r.push('form did not build'); return r; };
  window.pictureUpscale = () => F ? Math.max(1, ...F.pictures.map(P => P.upscale())) : 99;
  window.layoutInfo = () => F ? { size: F.writer.size, rows: F.writer.rows.length, lineH: F.writer.lineH, view: F.writer.o.box.h, total: F.writer.total } : null;
})();
