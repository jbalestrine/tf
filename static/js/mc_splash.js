/* MasterChief web splash: canvas intros that play the Roku Studio splash style (once per session, once a day or every load).
   Include with <script src="/static/js/mc_splash.js" data-target="roku_web|masterchief" defer></script>.
   MCSplash.play(options) is also used by the Studio preview button; options: style (a scene or "random"), title, tagline,
   accent, background, speed (0.5-2), sound, effects (letterbox, vignette, grain, scanlines).
   "cinema" is a port of the Roku TV intro (roku/components/IntroSplash.xml) and uses the same timing. */
(function () {
  'use strict';
  var W = 1280, H = 720;
  var ASSETS = '/static/splash/';
  var GLYPHS = '#$%&*+<>/\\[]{}=?!^~ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789';
  var LOGO = { x: 490, y: 196, w: 300, h: 218 };
  var FONT = '"Segoe UI", Arial, sans-serif';

  function rnd(a, b) { return a + Math.random() * (b - a); }
  function jitter(amount) { return Math.round((Math.random() * 2 - 1) * amount); }
  function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
  function ease(p) { p = clamp(p, 0, 1); return 1 - Math.pow(1 - p, 3); }
  function easeInOut(p) { p = clamp(p, 0, 1); return p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; }
  function easeBack(p) { p = clamp(p, 0, 1); var c = 2.2; return 1 + (c + 1) * Math.pow(p - 1, 3) + c * Math.pow(p - 1, 2); }
  function glyph() { return GLYPHS.charAt(Math.floor(Math.random() * GLYPHS.length)); }
  function spaced(text) { return text.split('').map(function (c) { return c === ' ' ? '  ' : c; }).join(' '); }
  function canvas(w, h) { var c = document.createElement('canvas'); c.width = w; c.height = h; return c; }
  function rgba(hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + a + ')';
  }
  function tint(img, color) {
    if (!img) return null;
    var c = canvas(img.width, img.height), x = c.getContext('2d');
    x.drawImage(img, 0, 0);
    x.globalCompositeOperation = 'source-in';
    x.fillStyle = color;
    x.fillRect(0, 0, c.width, c.height);
    return c;
  }
  // Holds each value until the next step so glitches snap instead of gliding.
  function stepped(rest, list) {
    return function (t) {
      var v = rest;
      for (var i = 0; i < list.length && list[i].at <= t; i++) v = list[i].value;
      return v;
    };
  }
  // Linear keyframes; values are numbers or [x, y] pairs.
  function track(times, values) {
    return function (t) {
      if (t <= times[0]) return values[0];
      for (var i = 1; i < times.length; i++) {
        if (t > times[i]) continue;
        var span = times[i] - times[i - 1], p = span > 0 ? (t - times[i - 1]) / span : 1, a = values[i - 1], b = values[i];
        return typeof a === 'number' ? a + (b - a) * p : [a[0] + (b[0] - a[0]) * p, a[1] + (b[1] - a[1]) * p];
      }
      return values[values.length - 1];
    };
  }
  function setFont(ctx, text, size, maxWidth) {
    do {
      ctx.font = '800 ' + size + 'px ' + FONT;
      if (ctx.measureText(text).width <= maxWidth) break;
      size -= 2;
    } while (size > 14);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    return size;
  }
  // Centre x of each letter in a centred line, for letter-by-letter effects.
  function layout(ctx, text) {
    var left = W / 2 - ctx.measureText(text).width / 2, out = [];
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i), w = ctx.measureText(ch).width;
      out.push({ ch: ch, x: left + ctx.measureText(text.slice(0, i)).width + w / 2 });
    }
    return out;
  }
  function logoAt(ctx, img, x, y, scale) {
    if (!img) return;
    var w = LOGO.w * scale, h = LOGO.h * scale;
    ctx.drawImage(img, x - w / 2, y - h / 2, w, h);
  }
  function radial(ctx, x, y, r, color, alpha) {
    if (alpha <= 0) return;
    var g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, rgba(color, alpha));
    g.addColorStop(1, rgba(color, 0));
    ctx.fillStyle = g;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }
  function scanPattern(ctx) {
    var c = canvas(4, 3), x = c.getContext('2d');
    x.fillStyle = 'rgba(0,0,0,0.2)';
    x.fillRect(0, 0, 4, 1);
    return ctx.createPattern(c, 'repeat');
  }

  /* Cinema Glitch: the Roku TV intro. Logo slices tear apart, RGB ghosts split, the title decodes, then a second hit. */
  function cinema(S) {
    var L = LOGO, bands = 7, bandH = Math.ceil(L.h / bands), title = spaced(S.title), tag = spaced(S.tagline);
    var tear = [];
    for (var t0 = 0.25; t0 < 1.3; t0 += 0.06 + Math.random() * 0.04) tear.push(t0);
    var hit = [2.78, 2.84, 2.9];
    var bandX = [];
    for (var i = 0; i < bands; i++) {
      var steps = tear.map(function (at) { return { at: at, value: Math.random() < 0.25 ? 0 : jitter(40 + 200 * (1.3 - at)) }; });
      steps.push({ at: 1.3, value: 0 });
      hit.forEach(function (at) { steps.push({ at: at, value: Math.random() < 0.6 ? jitter(36) : 0 }); });
      steps.push({ at: 2.96, value: 0 });
      bandX.push(stepped(0, steps));
    }
    var flick = tear.map(function (at) { return { at: at, value: 0.3 + Math.random() * 0.7 }; });
    flick.push({ at: 1.3, value: 1 }, { at: 2.8, value: 0.6 }, { at: 2.86, value: 1 });
    var logoAlpha = stepped(0.55, flick);
    var levels = tear.map(function (at) { return { at: at, value: at < 0.57 ? 0.3 + Math.random() * 0.15 : Math.random() * 0.22 }; });
    levels.push({ at: 1.3, value: 0 }, { at: 2.78, value: 0.3 }, { at: 2.84, value: 0.15 }, { at: 2.94, value: 0 });
    var noiseLevel = stepped(0, levels);
    var moves = tear.map(function (at) { return { at: at, value: [-80 + jitter(80), -45 + jitter(45)] }; });
    moves.push({ at: 2.78, value: [-20, -10] }, { at: 2.84, value: [-130, -70] });
    var noiseMove = stepped([-80, -45], moves);
    var ghosts = [{ color: '#FF2A55', dir: -1 }, { color: '#00E5FF', dir: 1 }].map(function (g) {
      var times = [0, 0.24], spots = [[L.x, L.y], [L.x, L.y]];
      tear.forEach(function (at) { times.push(at); spots.push([L.x + g.dir * (6 + Math.floor(Math.random() * 22)), L.y + jitter(4)]); });
      times.push(1.3, 1.62, 2.78, 2.82, 2.96, 4.2);
      spots.push([L.x + g.dir * 18, L.y], [L.x, L.y], [L.x, L.y], [L.x + g.dir * 14, L.y], [L.x, L.y], [L.x, L.y]);
      return { img: tint(S.mask || S.logo, g.color), pos: track(times, spots), alpha: track([0, 0.24, 0.26, 1.3, 1.62, 2.77, 2.8, 2.96, 4.2], [0, 0, 0.7, 0.7, 0, 0, 0.6, 0, 0]) };
    });
    var flash = track([0, 1.29, 1.31, 1.5, 2.77, 2.79, 2.86, 4.2], [0, 0, 0.55, 0, 0, 0.14, 0, 0]);
    var glow = track([0, 1.29, 1.33, 2.0, 2.6, 3.2, 3.9, 4.2], [0, 0, 0.95, 0.3, 0.5, 0.3, 0, 0]);
    var beamTimes = [0, 0.04, 0.55, 0.6, 3.0, 3.04, 3.45, 3.5, 4.2];
    var beamY = track([0, 0.6, 3.0, 3.5, 4.2], [-10, 730, -10, 730, 730]);
    var beamA = track(beamTimes, [0, 0.85, 0.85, 0, 0, 0.5, 0.5, 0, 0]);
    var softA = track(beamTimes, [0, 0.22, 0.22, 0, 0, 0.14, 0.14, 0, 0]);
    var titleX = stepped(0, [{ at: 2.78, value: -14 }, { at: 2.84, value: 10 }, { at: 2.9, value: 0 }]);
    var tagA = track([0, 2.45, 2.85], [0, 0, 1]);
    var noise = canvas(360, 203), nctx = noise.getContext('2d'), noiseTick = -1, text = '', tick = -1, lines = null;

    function decode(t) {
      if (t < 1.4) return '';
      var revealed = Math.min(title.length, Math.floor((t - 1.4) / 1.0 * title.length));
      var glitching = t >= 2.78 && t < 2.94, out = '';
      for (var i = 0; i < title.length; i++) {
        var ch = title.charAt(i);
        out += ch !== ' ' && (i >= revealed || (glitching && Math.random() < 0.2)) ? glyph() : ch;
      }
      return out;
    }

    return {
      length: 4.2, bg: '#0D1117', sound: 'intro.wav',
      draw: function (ctx, t, view) {
        var n = noiseLevel(t);
        if (n > 0) {
          var bucket = Math.floor(t / 0.05);
          if (bucket !== noiseTick) {
            noiseTick = bucket;
            var img = nctx.createImageData(noise.width, noise.height), d = img.data;
            for (var p = 0; p < d.length; p += 4) { d[p] = d[p + 1] = d[p + 2] = Math.random() * 255 | 0; d[p + 3] = 255; }
            nctx.putImageData(img, 0, 0);
          }
          var at = noiseMove(t);
          ctx.globalAlpha = n;
          ctx.imageSmoothingEnabled = false;
          ctx.drawImage(noise, at[0] + view.x, at[1] + view.y, view.w + 160, view.h + 90);
          ctx.imageSmoothingEnabled = true;
          ctx.globalAlpha = 1;
        }
        radial(ctx, L.x + L.w / 2, L.y + L.h / 2, 230, S.accent, 0.9 * glow(t));
        ghosts.forEach(function (g) {
          var a = g.alpha(t);
          if (a <= 0 || !g.img) return;
          var pos = g.pos(t);
          ctx.globalAlpha = a;
          ctx.drawImage(g.img, pos[0], pos[1], L.w, L.h);
        });
        ctx.globalAlpha = 1;
        if (S.logo) {
          var s = t < 3.5 ? 1 : 1 + 0.22 * (t - 3.5) / 0.7, sy = S.logo.height / L.h;
          ctx.save();
          ctx.translate(L.x + L.w / 2, L.y + L.h / 2);
          ctx.scale(s, s);
          ctx.translate(-L.w / 2, -L.h / 2);
          ctx.globalAlpha = logoAlpha(t);
          for (var b = 0; b < bands; b++) {
            var y0 = b * bandH, h0 = Math.min(bandH, L.h - y0);
            if (h0 > 0) ctx.drawImage(S.logo, 0, y0 * sy, S.logo.width, h0 * sy, bandX[b](t), y0, L.w, h0);
          }
          ctx.restore();
        }
        var now = Math.floor(t / 0.045);
        if (now !== tick) { tick = now; text = t > 3.0 ? title : decode(t); }
        setFont(ctx, title, 40, 1220);
        ctx.fillStyle = '#FFFFFF';
        ctx.fillText(text, W / 2 + titleX(t), 446);
        if (tag) {
          setFont(ctx, tag, 22, 1220);
          ctx.globalAlpha = tagA(t);
          ctx.fillStyle = S.accent;
          ctx.fillText(tag, W / 2, 506);
          ctx.globalAlpha = 1;
        }
        var y = beamY(t);
        ctx.fillStyle = rgba(S.accent, softA(t));
        ctx.fillRect(view.x, y - 50, view.w, 46);
        ctx.fillStyle = 'rgba(255,255,255,' + beamA(t) + ')';
        ctx.fillRect(view.x, y, view.w, 3);
        lines = lines || scanPattern(ctx);
        ctx.fillStyle = lines;
        ctx.fillRect(view.x, view.y, view.w, view.h);
        ctx.fillStyle = 'rgba(255,255,255,' + flash(t) + ')';
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
    };
  }

  /* Hyperspace: a starfield jumps to warp, a white-out shockwave hits, and the logo slams in with chromatic ghosts. */
  function hyperspace(S) {
    var stars = [], prev = 0, title = spaced(S.title), tag = spaced(S.tagline), red = tint(S.mask || S.logo, '#FF2A55'), cyan = tint(S.mask || S.logo, '#00E5FF');
    for (var i = 0; i < 460; i++) stars.push({ x: rnd(-1, 1), y: rnd(-1, 1), z: rnd(0.05, 1), tinted: i % 4 === 0 });
    var flash = track([0, 1.5, 1.62, 2.0], [0, 0, 1, 0]);
    var cx = W / 2, cy = LOGO.y + LOGO.h / 2;

    function speed(t) { return t < 1.6 ? 0.12 + 2.8 * Math.pow(t / 1.6, 3) : 0.05; }

    return {
      length: 4.4, bg: '#03050B',
      draw: function (ctx, t, view) {
        var dt = clamp(t - prev, 0, 0.05), v = speed(t);
        prev = t;
        radial(ctx, cx, cy, 520, S.accent, t < 1.6 ? 0.35 * Math.pow(t / 1.6, 2) : 0.12);
        var shake = t > 1.6 && t < 2.1 ? 14 * (1 - (t - 1.6) / 0.5) : t < 1.6 ? 3 * t / 1.6 : 0;
        ctx.save();
        ctx.translate(jitter(shake), jitter(shake));
        ctx.lineCap = 'round';
        var spread = Math.max(view.w, view.h) * 0.5;
        stars.forEach(function (s) {
          s.z -= v * dt;
          if (s.z <= 0.02) { s.x = rnd(-1, 1); s.y = rnd(-1, 1); s.z = 1; return; }
          var tail = Math.min(1, s.z + v * 0.06 + 0.002);
          var x1 = cx + s.x * spread / s.z, y1 = cy + s.y * spread / s.z, x0 = cx + s.x * spread / tail, y0 = cy + s.y * spread / tail;
          var a = clamp((1 - s.z) * 1.4, 0, 1);
          ctx.strokeStyle = s.tinted ? rgba(S.accent, a) : 'rgba(255,255,255,' + a + ')';
          ctx.lineWidth = clamp(2.6 * (1 - s.z), 0.6, 3);
          ctx.beginPath();
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.stroke();
        });
        if (t > 1.6) {
          [0, 0.12].forEach(function (delay, k) {
            var p = (t - 1.6 - delay) / 1.0;
            if (p <= 0 || p >= 1) return;
            ctx.strokeStyle = k ? 'rgba(255,255,255,' + (1 - p) * 0.8 + ')' : rgba(S.accent, 1 - p);
            ctx.lineWidth = (k ? 4 : 16) * (1 - p) + 1;
            ctx.beginPath();
            ctx.arc(cx, cy, ease(p) * 900, 0, Math.PI * 2);
            ctx.stroke();
          });
          var p2 = (t - 1.6) / 0.5, scale = 3 - 2 * easeBack(p2), split = 46 * (1 - ease((t - 1.6) / 0.9)) + (t > 3.1 && t < 3.22 ? 12 : 0);
          ctx.globalAlpha = clamp(p2 * 3, 0, 1);
          radial(ctx, cx, cy, 260, S.accent, 0.5);
          ctx.globalCompositeOperation = 'lighter';
          if (split > 0.5) { logoAt(ctx, red, cx - split, cy, scale); logoAt(ctx, cyan, cx + split, cy, scale); }
          ctx.globalCompositeOperation = 'source-over';
          logoAt(ctx, S.logo, cx, cy, scale);
          ctx.globalAlpha = 1;
        }
        ctx.restore();
        setFont(ctx, title, 46, 1220);
        layout(ctx, title).forEach(function (l, i) {
          var p = (t - 2.05 - i * 0.03) / 0.35;
          if (p <= 0 || l.ch === ' ') return;
          var s = 2.4 - 1.4 * ease(p);
          ctx.save();
          ctx.globalAlpha = clamp(p * 1.5, 0, 1);
          ctx.translate(l.x, 470);
          ctx.scale(s, s);
          ctx.fillStyle = '#FFFFFF';
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 18 * (1 - ease(p)) + 6;
          ctx.fillText(l.ch, 0, -23);
          ctx.restore();
        });
        if (t > 2.7 && t < 3.5) {
          var fx = view.x - 300 + (t - 2.7) / 0.8 * (view.w + 600);
          ctx.globalCompositeOperation = 'lighter';
          var streak = ctx.createLinearGradient(fx - 420, 0, fx + 420, 0);
          streak.addColorStop(0, rgba(S.accent, 0));
          streak.addColorStop(0.5, rgba(S.accent, 0.7));
          streak.addColorStop(1, rgba(S.accent, 0));
          ctx.fillStyle = streak;
          ctx.fillRect(fx - 420, 468, 840, 4);
          radial(ctx, fx, 470, 70, '#FFFFFF', 0.6);
          ctx.globalCompositeOperation = 'source-over';
        }
        if (tag) {
          setFont(ctx, tag, 22, 1220);
          ctx.globalAlpha = clamp((t - 2.9) / 0.4, 0, 1);
          ctx.fillStyle = S.accent;
          ctx.fillText(tag, W / 2, 530);
          ctx.globalAlpha = 1;
        }
        ctx.fillStyle = 'rgba(255,255,255,' + flash(t) + ')';
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
    };
  }

  /* Digital Rain: falling code fills the screen, the logo is scanned in, and the title decodes letter by letter. */
  function matrix(S) {
    var size = 18, buffer = null, bctx, cols = [], prev = 0, acc = 0, title = spaced(S.title), tag = spaced(S.tagline), locks = [], tick = -1, noiseText = [];
    for (var i = 0; i < title.length; i++) locks.push(2.1 + i * 0.035 + rnd(0, 0.35));

    function setup(view) {
      buffer = canvas(Math.ceil(view.w), Math.ceil(view.h));
      bctx = buffer.getContext('2d');
      bctx.fillStyle = '#020604';
      bctx.fillRect(0, 0, buffer.width, buffer.height);
      bctx.font = '700 ' + size + 'px Consolas, "Courier New", monospace';
      bctx.textAlign = 'center';
      bctx.textBaseline = 'top';
      cols = [];
      for (var c = 0; c * size < buffer.width; c++) cols.push({ y: rnd(-30, 0), v: rnd(16, 34), last: '' });
    }

    function rain(t) {
      bctx.fillStyle = 'rgba(2,6,4,0.16)';
      bctx.fillRect(0, 0, buffer.width, buffer.height);
      cols.forEach(function (col, c) {
        var row = Math.floor(col.y);
        if (col.last) { bctx.fillStyle = S.accent; bctx.fillText(col.last, c * size + size / 2, (row - 1) * size); }
        col.last = glyph();
        bctx.fillStyle = '#E8FFF4';
        bctx.fillText(col.last, c * size + size / 2, row * size);
        col.y += col.v / 30;
        if (col.y * size > buffer.height && Math.random() > 0.9 && t < 3.2) { col.y = rnd(-8, 0); col.v = rnd(16, 34); }
      });
    }

    return {
      length: 4.6, bg: '#020604',
      draw: function (ctx, t, view) {
        if (!buffer || Math.abs(buffer.width - view.w) > 2 || Math.abs(buffer.height - view.h) > 2) setup(view);
        acc += clamp(t - prev, 0, 0.1);
        prev = t;
        // The rain advances at a fixed 30 steps a second so it looks the same at any frame rate.
        while (acc >= 1 / 30) { rain(t); acc -= 1 / 30; }
        ctx.drawImage(buffer, view.x, view.y);
        var focus = clamp((t - 1.3) / 0.8, 0, 1);
        if (focus > 0) {
          var dim = ctx.createRadialGradient(W / 2, 360, 60, W / 2, 360, 560);
          dim.addColorStop(0, 'rgba(0,0,0,' + 0.85 * focus + ')');
          dim.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = dim;
          ctx.fillRect(view.x, view.y, view.w, view.h);
        }
        var L = LOGO, reveal = ease((t - 1.6) / 0.9);
        if (S.logo && reveal > 0) {
          var hh = L.h * reveal, sy = S.logo.height / L.h;
          ctx.save();
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 24;
          ctx.drawImage(S.logo, 0, 0, S.logo.width, hh * sy, L.x, L.y, L.w, hh);
          ctx.restore();
          if (reveal < 1) {
            ctx.fillStyle = '#FFFFFF';
            ctx.shadowColor = S.accent;
            ctx.shadowBlur = 20;
            ctx.fillRect(L.x - 40, L.y + hh - 1, L.w + 80, 2);
            ctx.shadowBlur = 0;
          }
        }
        if (t > 1.9) {
          setFont(ctx, title, 40, 1220);
          var now = Math.floor(t / 0.06);
          if (now !== tick) { tick = now; noiseText = title.split('').map(function () { return glyph(); }); }
          layout(ctx, title).forEach(function (l, i) {
            if (l.ch === ' ') return;
            var locked = t >= locks[i], since = t - locks[i];
            ctx.save();
            ctx.fillStyle = locked ? '#FFFFFF' : S.accent;
            ctx.shadowColor = S.accent;
            ctx.shadowBlur = locked ? 26 * clamp(1 - since / 0.4, 0, 1) + 4 : 8;
            ctx.globalAlpha = locked ? 1 : 0.85;
            ctx.fillText(locked ? l.ch : noiseText[i], l.x, 446);
            ctx.restore();
          });
        }
        if (tag) {
          setFont(ctx, tag, 22, 1220);
          ctx.globalAlpha = clamp((t - 3.2) / 0.4, 0, 1);
          ctx.fillStyle = S.accent;
          ctx.fillText(tag, W / 2, 506);
          ctx.globalAlpha = 1;
        }
      }
    };
  }

  /* Neon Sign: the logo buzzes on like a neon tube, each letter flickers alight with sparks, and it reflects on the floor. */
  function neon(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), sparks = [], prev = 0, lit = [], wall = null;
    var logoOn = stepped(0, [{ at: 0.35, value: 1 }, { at: 0.42, value: 0 }, { at: 0.5, value: 1 }, { at: 0.56, value: 0 },
      { at: 0.8, value: 0.6 }, { at: 0.86, value: 0 }, { at: 1.0, value: 1 }, { at: 3.3, value: 0.25 }, { at: 3.36, value: 1 }]);
    var starts = [], faulty = -1;
    for (var i = 0; i < title.length; i++) {
      starts.push(1.25 + i * 0.06 + rnd(0, 0.14));
      if (title.charAt(i) !== ' ' && (faulty < 0 || Math.random() < 0.15)) faulty = i;
    }

    function letterOn(i, t) {
      var since = t - starts[i];
      if (since < 0) return 0;
      if (since < 0.16) return Math.floor(since * 45) % 2 ? 1 : 0.15;
      if (i === faulty && ((t > 3.45 && t < 3.52) || (t > 3.6 && t < 3.63))) return 0.2;
      return 1;
    }

    function brickWall() {
      var c = canvas(W, H), x = c.getContext('2d');
      x.fillStyle = '#0A0B10';
      x.fillRect(0, 0, W, H);
      x.strokeStyle = 'rgba(255,255,255,0.035)';
      x.lineWidth = 2;
      for (var row = 0; row * 36 < 600; row++) {
        x.beginPath();
        x.moveTo(0, row * 36);
        x.lineTo(W, row * 36);
        for (var col = (row % 2) * 40; col < W; col += 80) { x.moveTo(col, row * 36); x.lineTo(col, row * 36 + 36); }
        x.stroke();
      }
      var floor = x.createLinearGradient(0, 600, 0, H);
      floor.addColorStop(0, '#050608');
      floor.addColorStop(1, '#000000');
      x.fillStyle = floor;
      x.fillRect(0, 600, W, H - 600);
      return c;
    }

    function drawSign(ctx, t, fade) {
      var on = logoOn(t);
      if (S.logo) {
        ctx.save();
        ctx.globalAlpha = fade * (0.1 + 0.9 * on);
        if (on > 0) { ctx.shadowColor = S.accent; ctx.shadowBlur = 50 * on; ctx.drawImage(S.logo, LOGO.x, LOGO.y - 20, LOGO.w, LOGO.h); }
        ctx.drawImage(S.logo, LOGO.x, LOGO.y - 20, LOGO.w, LOGO.h);
        ctx.restore();
      }
      setFont(ctx, title, 44, 1200);
      ctx.lineWidth = 2.5;
      layout(ctx, title).forEach(function (l, i) {
        if (l.ch === ' ') return;
        var a = letterOn(i, t);
        ctx.save();
        ctx.globalAlpha = fade;
        if (a > 0.5) {
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 28 * a;
          ctx.strokeStyle = S.accent;
          ctx.strokeText(l.ch, l.x, 440);
          ctx.shadowBlur = 10;
          ctx.shadowColor = '#FFFFFF';
          ctx.fillStyle = '#F4FBFF';
          ctx.fillText(l.ch, l.x, 440);
        } else {
          ctx.strokeStyle = 'rgba(255,255,255,' + (0.08 + a * 0.3) + ')';
          ctx.strokeText(l.ch, l.x, 440);
        }
        ctx.restore();
      });
      if (tag) {
        var tagOn = t < 3.0 ? 0 : t < 3.12 ? (Math.floor(t * 40) % 2) : 1;
        setFont(ctx, tag, 22, 1200);
        ctx.save();
        ctx.globalAlpha = fade * (0.15 + 0.85 * tagOn);
        ctx.shadowColor = S.accent;
        ctx.shadowBlur = 16 * tagOn;
        ctx.fillStyle = tagOn ? S.accent : 'rgba(255,255,255,0.2)';
        ctx.fillText(tag, W / 2, 506);
        ctx.restore();
      }
    }

    return {
      length: 4.6, bg: '#0A0B10',
      draw: function (ctx, t, view) {
        var dt = clamp(t - prev, 0, 0.05);
        prev = t;
        wall = wall || brickWall();
        ctx.drawImage(wall, 0, 0);
        var count = 0;
        for (var i = 0; i < title.length; i++) {
          var on = letterOn(i, t) === 1;
          if (on && !lit[i] && title.charAt(i) !== ' ') {
            setFont(ctx, title, 44, 1200);
            var x = layout(ctx, title)[i].x;
            for (var k = 0; k < 7; k++) sparks.push({ x: x, y: 470, vx: rnd(-160, 160), vy: rnd(-260, -40), life: rnd(0.4, 0.8) });
          }
          lit[i] = on;
          if (on) count++;
        }
        radial(ctx, W / 2, 380, 640, S.accent, 0.22 * logoOn(t) + 0.2 * count / Math.max(1, title.replace(/ /g, '').length));
        drawSign(ctx, t, 1);
        ctx.save();
        ctx.beginPath();
        ctx.rect(view.x, 600, view.w, view.h);
        ctx.clip();
        ctx.translate(0, 1200);
        ctx.scale(1, -1);
        ctx.globalAlpha = 0.16;
        drawSign(ctx, t, 1);
        ctx.restore();
        ctx.globalCompositeOperation = 'lighter';
        sparks = sparks.filter(function (s) {
          s.life -= dt;
          s.vy += 900 * dt;
          s.x += s.vx * dt;
          s.y += s.vy * dt;
          if (s.life <= 0) return false;
          ctx.fillStyle = s.life > 0.3 ? '#FFFFFF' : S.accent;
          ctx.globalAlpha = clamp(s.life * 2, 0, 1);
          ctx.fillRect(s.x - 1.5, s.y - 1.5, 3, 3);
          return true;
        });
        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = 'source-over';
      }
    };
  }

  /* Particle Assembly: thousands of particles swirl in, assemble the logo and title, then burst apart. */
  function particles(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), cx = W / 2, cy = 360, list = [];
    var src = canvas(W, H), sctx = src.getContext('2d');
    if (S.logo) sctx.drawImage(S.logo, LOGO.x, LOGO.y, LOGO.w, LOGO.h);
    setFont(sctx, title, 44, 1200);
    sctx.fillStyle = '#FFFFFF';
    sctx.fillText(title, W / 2, 446);
    var data = sctx.getImageData(0, 0, W, H).data;
    for (var y = 0; y < H; y += 4) {
      for (var x = 0; x < W; x += 4) {
        var p = (y * W + x) * 4;
        if (data[p + 3] > 140) list.push({ tx: x, ty: y, color: 'rgb(' + data[p] + ',' + data[p + 1] + ',' + data[p + 2] + ')' });
      }
    }
    while (list.length > 3200) list.splice(Math.floor(Math.random() * list.length), 1);
    list.forEach(function (q) {
      q.a0 = rnd(0, Math.PI * 2);
      q.r0 = rnd(380, 820);
      q.delay = rnd(0, 0.7);
      q.spin = rnd(2.2, 4.2);
      var dx = q.tx - cx, dy = q.ty - cy, len = Math.sqrt(dx * dx + dy * dy) || 1;
      q.dx = dx / len;
      q.dy = dy / len;
      q.burst = rnd(500, 900);
    });

    return {
      length: 4.6, bg: '#05060A',
      draw: function (ctx, t) {
        radial(ctx, cx, cy, 600, S.accent, 0.14);
        var crisp = ease((t - 2.3) / 0.5), burst = clamp((t - 3.7) / 0.9, 0, 1);
        ctx.globalCompositeOperation = 'lighter';
        list.forEach(function (q) {
          var x, y, a;
          if (burst > 0) {
            var d = burst * burst * q.burst + burst * 80;
            x = q.tx + q.dx * d;
            y = q.ty + q.dy * d;
            a = 1 - burst;
          } else {
            var e = easeInOut((t - 0.15 - q.delay) / 1.6), ang = q.a0 + t * 0.5 + q.spin * e, r = q.r0 * (1 - e);
            x = (cx + Math.cos(ang) * r) * (1 - e) + q.tx * e;
            y = (cy + Math.sin(ang) * r * 0.6) * (1 - e) + q.ty * e;
            a = clamp(t / 0.4, 0, 1) * (1 - 0.65 * crisp);
          }
          ctx.globalAlpha = a;
          ctx.fillStyle = q.color;
          ctx.fillRect(x - 1.2, y - 1.2, 2.4, 2.4);
        });
        ctx.globalCompositeOperation = 'source-over';
        var solid = crisp * (1 - clamp(burst * 2.5, 0, 1));
        if (solid > 0) {
          ctx.globalAlpha = solid;
          if (S.logo) {
            ctx.save();
            ctx.shadowColor = S.accent;
            ctx.shadowBlur = 30;
            ctx.drawImage(S.logo, LOGO.x, LOGO.y, LOGO.w, LOGO.h);
            ctx.restore();
          }
          setFont(ctx, title, 44, 1200);
          ctx.fillStyle = '#FFFFFF';
          ctx.fillText(title, W / 2, 446);
          if (tag) {
            setFont(ctx, tag, 22, 1200);
            ctx.globalAlpha = solid * clamp((t - 2.7) / 0.4, 0, 1);
            ctx.fillStyle = S.accent;
            ctx.fillText(tag, W / 2, 512);
          }
          ctx.globalAlpha = 1;
        }
        if (t > 2.3 && t < 3.3) {
          var p = (t - 2.3) / 1.0;
          ctx.strokeStyle = rgba(S.accent, 1 - p);
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.ellipse(cx, cy, ease(p) * 700, ease(p) * 380, 0, 0, Math.PI * 2);
          ctx.stroke();
        }
      }
    };
  }

  function mix(a, b, p) {
    var x = parseInt(a.slice(1), 16), y = parseInt(b.slice(1), 16);
    p = clamp(p, 0, 1);
    function ch(shift) { return Math.round((x >> shift & 255) * (1 - p) + (y >> shift & 255) * p); }
    return 'rgb(' + ch(16) + ',' + ch(8) + ',' + ch(0) + ')';
  }
  function hex(n) { var s = ''; for (var i = 0; i < n; i++) s += '0123456789ABCDEF'.charAt(Math.random() * 16 | 0); return s; }
  function polyline(ctx, pts) {
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
  }
  // Jagged electric path between two points (midpoint displacement).
  function zigzag(x0, y0, x1, y1, rough, depth) {
    var pts = [[x0, y0], [x1, y1]];
    for (var k = 0; k < depth; k++) {
      var next = [];
      for (var j = 0; j < pts.length - 1; j++) {
        var a = pts[j], b = pts[j + 1];
        next.push(a, [(a[0] + b[0]) / 2 + jitter(rough), (a[1] + b[1]) / 2 + jitter(rough * 0.35)]);
      }
      next.push(pts[pts.length - 1]);
      pts = next;
      rough *= 0.55;
    }
    return pts;
  }
  function burstSparks(list, x, y, count, spread, up) {
    for (var k = 0; k < count; k++) {
      list.push({ x: x + jitter(spread), y: y, vx: rnd(-420, 420), vy: rnd(-up, -up * 0.25), life: rnd(0.4, 0.9) });
    }
  }
  function drawSparks(ctx, list, dt, gravity, hot, cool) {
    ctx.save();
    ctx.globalCompositeOperation = 'lighter';
    ctx.lineCap = 'round';
    ctx.lineWidth = 2;
    var alive = list.filter(function (s) {
      s.life -= dt;
      s.vy += gravity * dt;
      s.x += s.vx * dt;
      s.y += s.vy * dt;
      if (s.life <= 0) return false;
      ctx.globalAlpha = clamp(s.life * 2, 0, 1);
      ctx.strokeStyle = s.life > 0.35 ? hot : cool;
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(s.x - s.vx * 0.02, s.y - s.vy * 0.02);
      ctx.stroke();
      return true;
    });
    ctx.restore();
    return alive;
  }
  function tagline(ctx, S, tag, t, at, y) {
    if (!tag) return;
    setFont(ctx, tag, 22, 1220);
    ctx.save();
    ctx.globalAlpha = clamp((t - at) / 0.4, 0, 1);
    ctx.fillStyle = S.accent;
    ctx.shadowColor = S.accent;
    ctx.shadowBlur = 10;
    ctx.fillText(tag, W / 2, y);
    ctx.restore();
  }

  /* Lightning Strike: a storm rolls in, two warning bolts hit the horizon, then a direct strike charges the logo and arcs crawl across the title. */
  function lightning(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), cx = W / 2, cy = LOGO.y + LOGO.h / 2, prev = 0;
    var rain = [], clouds = [], arcs = [], arcTick = -1;
    for (var i = 0; i < 240; i++) rain.push({ x: rnd(-200, W + 200), y: rnd(-H, H), v: rnd(900, 1400), l: rnd(14, 32) });
    for (var c = 0; c < 7; c++) clouds.push({ x: rnd(-100, W + 100), y: rnd(-60, 110), r: rnd(220, 380), v: rnd(-14, 14) });
    function bolt(x0, x1, y1) {
      var main = zigzag(x0, -30, x1, y1, 170, 6), branches = [];
      for (var b = 0; b < 3; b++) {
        var from = main[8 + Math.floor(Math.random() * (main.length - 24))];
        branches.push(zigzag(from[0], from[1], from[0] + jitter(240), from[1] + rnd(90, 230), 60, 5));
      }
      return { main: main, branches: branches };
    }
    var strikes = [
      { at: 0.45, x0: rnd(140, 420), x1: rnd(60, 380), y1: rnd(560, 720), power: 0.55 },
      { at: 0.95, x0: rnd(860, 1160), x1: rnd(920, 1240), y1: rnd(560, 720), power: 0.65 },
      { at: 1.45, x0: rnd(520, 760), x1: cx, y1: cy, power: 1 }
    ];
    strikes.forEach(function (s) { s.shapes = [bolt(s.x0, s.x1, s.y1), bolt(s.x0, s.x1, s.y1)]; });
    function level(s, t) {
      var d = t - s.at;
      if (d < 0 || d > 0.34) return 0;
      var f = d < 0.06 ? 1 : d < 0.1 ? 0.25 : d < 0.17 ? 0.95 : 1 - (d - 0.17) / 0.17;
      return clamp(f, 0, 1) * s.power;
    }
    function drawBolt(ctx, shape, a, width) {
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.shadowColor = S.accent;
      ctx.shadowBlur = 30;
      ctx.strokeStyle = rgba(S.accent, 0.85 * a);
      ctx.lineWidth = 7 * width;
      polyline(ctx, shape.main); ctx.stroke();
      ctx.lineWidth = 3 * width;
      shape.branches.forEach(function (b) { polyline(ctx, b); ctx.stroke(); });
      ctx.shadowBlur = 6;
      ctx.strokeStyle = 'rgba(255,255,255,' + a + ')';
      ctx.lineWidth = 2.2 * width;
      polyline(ctx, shape.main); ctx.stroke();
      ctx.lineWidth = 1.1 * width;
      shape.branches.forEach(function (b) { polyline(ctx, b); ctx.stroke(); });
      ctx.restore();
    }

    return {
      length: 4.5, bg: '#04060C',
      draw: function (ctx, t, view) {
        var dt = clamp(t - prev, 0, 0.05), flash = 0;
        prev = t;
        strikes.forEach(function (s) { flash = Math.max(flash, level(s, t)); });
        clouds.forEach(function (cl) {
          cl.x += cl.v * dt;
          radial(ctx, cl.x, cl.y, cl.r, '#1A2236', 0.95);
          radial(ctx, cl.x, cl.y, cl.r, '#A9BCFF', 0.45 * flash);
        });
        ctx.save();
        ctx.strokeStyle = 'rgba(170,190,230,' + (0.22 + 0.45 * flash) + ')';
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        rain.forEach(function (r) {
          r.y += r.v * dt;
          r.x -= r.v * 0.18 * dt;
          if (r.y > view.y + view.h) { r.y = view.y - rnd(10, 300); r.x = rnd(view.x, view.x + view.w + 200); }
          ctx.moveTo(r.x, r.y);
          ctx.lineTo(r.x + r.l * 0.18, r.y - r.l);
        });
        ctx.stroke();
        ctx.restore();
        var since = t - 1.45, shake = since > 0 && since < 0.45 ? 14 * (1 - since / 0.45) : 0;
        ctx.save();
        ctx.translate(jitter(shake), jitter(shake));
        strikes.forEach(function (s) {
          var a = level(s, t);
          if (a > 0) drawBolt(ctx, s.shapes[Math.floor(t / 0.05) % 2], a, s.power);
        });
        if (since > 0) radial(ctx, cx, cy, 320, S.accent, 0.9 * clamp(1 - since / 0.8, 0, 1) + 0.22 + 0.06 * Math.sin(t * 18));
        if (S.logo) {
          ctx.save();
          if (since > 0) {
            ctx.shadowColor = S.accent;
            ctx.shadowBlur = 22 + 14 * Math.abs(Math.sin(t * 11));
            ctx.globalAlpha = 1;
          } else {
            ctx.globalAlpha = 0.35 * flash;
          }
          ctx.drawImage(S.logo, LOGO.x, LOGO.y, LOGO.w, LOGO.h);
          ctx.restore();
        }
        setFont(ctx, title, 44, 1220);
        var letters = layout(ctx, title);
        letters.forEach(function (l, i) {
          var p = t - 1.8 - i * 0.04;
          if (p <= 0 || l.ch === ' ') return;
          ctx.save();
          ctx.fillStyle = '#FFFFFF';
          ctx.shadowColor = p < 0.12 ? '#FFFFFF' : S.accent;
          ctx.shadowBlur = p < 0.12 ? 40 : 10;
          ctx.fillText(l.ch, l.x, 446);
          ctx.restore();
        });
        if (t > 2.4 && t < 3.7) {
          var bucket = Math.floor(t / 0.07);
          if (bucket !== arcTick) {
            arcTick = bucket;
            arcs = [];
            for (var k = 0; k < 2; k++) {
              var a0 = letters[Math.floor(Math.random() * letters.length)], a1 = letters[Math.floor(Math.random() * letters.length)];
              if (a0 && a1 && a0 !== a1 && Math.abs(a0.x - a1.x) < 260) arcs.push({ main: zigzag(a0.x, 446 + rnd(4, 40), a1.x, 446 + rnd(4, 40), 18, 4), branches: [] });
            }
          }
          arcs.forEach(function (arc) { drawBolt(ctx, arc, 0.8, 0.45); });
        }
        ctx.restore();
        tagline(ctx, S, tag, t, 2.9, 512);
        ctx.fillStyle = 'rgba(255,255,255,' + 0.5 * flash * flash + ')';
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
    };
  }

  /* Shattered Glass: glass shards fly in from every direction, lock together into a pane holding the logo, the cracks flash and heal, and a gleam sweeps across. */
  function shatter(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), box = { x: 300, y: 150, w: 680, h: 400 };
    var pane = canvas(W, H), p = pane.getContext('2d');
    var glass = p.createLinearGradient(box.x, box.y, box.x + box.w, box.y + box.h);
    glass.addColorStop(0, 'rgba(255,255,255,0.16)');
    glass.addColorStop(0.5, rgba(S.accent, 0.08));
    glass.addColorStop(1, 'rgba(255,255,255,0.04)');
    p.fillStyle = glass;
    p.fillRect(box.x, box.y, box.w, box.h);
    p.strokeStyle = 'rgba(255,255,255,0.45)';
    p.lineWidth = 2;
    p.strokeRect(box.x + 1, box.y + 1, box.w - 2, box.h - 2);
    if (S.logo) p.drawImage(S.logo, LOGO.x, box.y + 24, LOGO.w, LOGO.h);
    setFont(p, title, 40, box.w - 50);
    p.fillStyle = '#FFFFFF';
    p.shadowColor = S.accent;
    p.shadowBlur = 12;
    p.fillText(title, W / 2, box.y + 284);
    var cols = 8, rows = 5, grid = [], shards = [];
    for (var r = 0; r <= rows; r++) {
      grid.push([]);
      for (var c = 0; c <= cols; c++) {
        var inner = r > 0 && r < rows && c > 0 && c < cols;
        grid[r].push([box.x + c * box.w / cols + (inner ? jitter(30) : 0), box.y + r * box.h / rows + (inner ? jitter(22) : 0)]);
      }
    }
    function addShard(points) {
      var gx = (points[0][0] + points[1][0] + points[2][0]) / 3, gy = (points[0][1] + points[1][1] + points[2][1]) / 3;
      var dx = gx - W / 2, dy = gy - 350, len = Math.sqrt(dx * dx + dy * dy) || 1, dist = rnd(520, 900);
      shards.push({
        gx: gx, gy: gy, pts: points.map(function (q) { return [q[0] - gx, q[1] - gy]; }),
        ox: dx / len * dist + jitter(200), oy: dy / len * dist * 0.7 + jitter(160), rot: rnd(-3.5, 3.5), delay: rnd(0, 0.75)
      });
    }
    for (r = 0; r < rows; r++) {
      for (c = 0; c < cols; c++) {
        var a = grid[r][c], b = grid[r][c + 1], d = grid[r + 1][c], e = grid[r + 1][c + 1];
        if (Math.random() < 0.5) { addShard([a, b, e]); addShard([a, e, d]); } else { addShard([a, b, d]); addShard([b, e, d]); }
      }
    }
    function shape(ctx, s) {
      ctx.beginPath();
      ctx.moveTo(s.pts[0][0], s.pts[0][1]);
      ctx.lineTo(s.pts[1][0], s.pts[1][1]);
      ctx.lineTo(s.pts[2][0], s.pts[2][1]);
      ctx.closePath();
    }
    var impact = 1.85;

    return {
      length: 4.5, bg: '#06080D',
      draw: function (ctx, t, view) {
        radial(ctx, W / 2, 350, 560, S.accent, 0.18 + 0.4 * clamp(1 - Math.abs(t - impact) / 0.4, 0, 1));
        var since = t - impact, shake = since > 0 && since < 0.3 ? 10 * (1 - since / 0.3) : 0, crack = since > 0 ? clamp(1 - since / 0.9, 0, 1) : 0;
        var heal = clamp((t - 2.3) / 0.5, 0, 1);
        ctx.save();
        ctx.translate(jitter(shake), jitter(shake));
        if (heal < 1) {
          shards.forEach(function (s) {
            var k = ease((t - 0.15 - s.delay) / 0.95);
            if (k <= 0) return;
            ctx.save();
            ctx.globalAlpha = clamp(k * 3, 0, 1);
            ctx.translate(s.gx + s.ox * (1 - k), s.gy + s.oy * (1 - k));
            ctx.rotate(s.rot * (1 - k));
            var sc = 1 + 0.5 * (1 - k);
            ctx.scale(sc, sc);
            shape(ctx, s);
            ctx.save();
            ctx.clip();
            ctx.drawImage(pane, -s.gx, -s.gy);
            ctx.restore();
            ctx.lineWidth = 1.5;
            ctx.strokeStyle = k < 1 ? rgba(S.accent, 0.7 * (1 - k) + 0.25) : 'rgba(255,255,255,' + (0.15 + 0.85 * crack) + ')';
            if (crack > 0) { ctx.shadowColor = S.accent; ctx.shadowBlur = 16 * crack; }
            ctx.stroke();
            ctx.restore();
          });
        }
        if (heal > 0) {
          ctx.globalAlpha = heal;
          ctx.drawImage(pane, 0, 0);
          ctx.globalAlpha = 1;
        }
        var g = (t - 2.6) / 0.8;
        if (g > 0 && g < 1) {
          ctx.save();
          ctx.beginPath();
          ctx.rect(box.x, box.y, box.w, box.h);
          ctx.clip();
          ctx.globalCompositeOperation = 'lighter';
          var gx = box.x - 200 + g * (box.w + 400), gleam = ctx.createLinearGradient(gx - 120, 0, gx + 120, 0);
          gleam.addColorStop(0, 'rgba(255,255,255,0)');
          gleam.addColorStop(0.5, 'rgba(255,255,255,0.45)');
          gleam.addColorStop(1, 'rgba(255,255,255,0)');
          ctx.fillStyle = gleam;
          ctx.translate(gx, box.y + box.h / 2);
          ctx.rotate(0.35);
          ctx.translate(-gx, -(box.y + box.h / 2));
          ctx.fillRect(gx - 120, box.y - 300, 240, box.h + 600);
          ctx.restore();
        }
        ctx.restore();
        tagline(ctx, S, tag, t, 3.0, 582);
        ctx.fillStyle = 'rgba(255,255,255,' + 0.35 * clamp(1 - Math.abs(since) / 0.12, 0, 1) + ')';
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
    };
  }

  /* Black Hole: an accretion disk spins around a growing event horizon, everything collapses inward, then the logo erupts out and the title spirals into place. */
  function vortex(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), cx = W / 2, cy = LOGO.y + LOGO.h / 2, prev = 0, parts = [], burst = false, tilt = 0.32;
    for (var i = 0; i < 1300; i++) parts.push({ a: rnd(0, Math.PI * 2), r: rnd(110, 780), w: rnd(0.6, 1.4), v: 0, vx: 0, vy: 0 });
    var flash = track([0, 2.38, 2.46, 2.95, 4.6], [0, 0, 0.9, 0, 0]);
    function horizon(t) { return 100 * ease(t / 1.2) * (t < 2.15 ? 1 : 1 - ease((t - 2.15) / 0.28)); }
    function drawPart(ctx, q, x, y, a) {
      ctx.globalAlpha = a;
      ctx.strokeStyle = q.r < 210 ? '#FFFFFF' : q.r < 420 ? S.accent : rgba(S.accent, 0.55);
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(cx + Math.cos(q.a - 0.07) * q.r, cy + Math.sin(q.a - 0.07) * q.r * tilt);
      ctx.stroke();
    }

    return {
      length: 4.7, bg: '#020208',
      draw: function (ctx, t, view) {
        var dt = clamp(t - prev, 0, 0.05), hr = horizon(t);
        prev = t;
        radial(ctx, cx, cy, 640, S.accent, 0.12 + 0.25 * clamp(t / 2, 0, 1) * (t < 2.45 ? 1 : 0.4));
        if (t >= 2.45 && !burst) {
          burst = true;
          parts.forEach(function (q) { var sp = rnd(500, 1500); q.vx = Math.cos(q.a) * sp; q.vy = Math.sin(q.a) * sp * 0.45; q.x = cx + Math.cos(q.a) * q.r; q.y = cy + Math.sin(q.a) * q.r * tilt; });
        }
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.lineCap = 'round';
        ctx.lineWidth = 1.6;
        var front = [];
        parts.forEach(function (q) {
          if (burst) {
            q.x += q.vx * dt;
            q.y += q.vy * dt;
            var life = clamp(1 - (t - 2.45) / 1.3, 0, 1);
            if (life <= 0) return;
            ctx.globalAlpha = life;
            ctx.fillStyle = q.r < 300 ? '#FFFFFF' : S.accent;
            ctx.fillRect(q.x - 1.2, q.y - 1.2, 2.4, 2.4);
            return;
          }
          var pull = t > 2.15 ? 9 : 1;
          q.r -= dt * (30 + 6000 / q.r) * pull * q.w;
          if (q.r < hr + 6) {
            if (t < 2.0) q.r = rnd(560, 780);
            else q.r = Math.max(q.r, 2);
          }
          q.a += dt * 2600 / (q.r + 80) * q.w;
          var x = cx + Math.cos(q.a) * q.r, y = cy + Math.sin(q.a) * q.r * tilt, a = clamp(t / 0.5, 0, 1) * clamp(q.r / 120, 0.2, 1);
          if (Math.sin(q.a) < 0) drawPart(ctx, q, x, y, a);
          else front.push([q, x, y, a]);
        });
        ctx.restore();
        if (hr > 1) {
          ctx.save();
          ctx.fillStyle = '#000000';
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 40;
          ctx.beginPath();
          ctx.arc(cx, cy, hr, 0, Math.PI * 2);
          ctx.fill();
          ctx.lineWidth = 3;
          ctx.strokeStyle = '#FFFFFF';
          ctx.stroke();
          ctx.shadowBlur = 0;
          ctx.lineWidth = 1;
          ctx.strokeStyle = rgba(S.accent, 0.5);
          ctx.beginPath();
          ctx.arc(cx, cy, hr * 1.35 + 4 * Math.sin(t * 6), 0, Math.PI * 2);
          ctx.stroke();
          ctx.restore();
        }
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.lineCap = 'round';
        ctx.lineWidth = 1.6;
        front.forEach(function (f) { drawPart(ctx, f[0], f[1], f[2], f[3]); });
        ctx.restore();
        if (t > 2.45) {
          [0, 0.1].forEach(function (delay, k) {
            var p = (t - 2.45 - delay) / 0.9;
            if (p <= 0 || p >= 1) return;
            ctx.strokeStyle = k ? 'rgba(255,255,255,' + (1 - p) + ')' : rgba(S.accent, 1 - p);
            ctx.lineWidth = (k ? 3 : 14) * (1 - p) + 1;
            ctx.beginPath();
            ctx.ellipse(cx, cy, ease(p) * 900, ease(p) * 900 * 0.55, 0, 0, Math.PI * 2);
            ctx.stroke();
          });
          var e = easeBack((t - 2.45) / 0.6);
          if (S.logo) {
            ctx.save();
            ctx.translate(cx, cy);
            ctx.rotate((1 - clamp(e, 0, 1)) * -1.6);
            ctx.scale(Math.max(e, 0.01), Math.max(e, 0.01));
            ctx.shadowColor = S.accent;
            ctx.shadowBlur = 30;
            ctx.drawImage(S.logo, -LOGO.w / 2, -LOGO.h / 2, LOGO.w, LOGO.h);
            ctx.restore();
          }
        }
        setFont(ctx, title, 44, 1220);
        layout(ctx, title).forEach(function (l, i) {
          var p = ease((t - 2.75 - i * 0.025) / 0.6);
          if (p <= 0 || l.ch === ' ') return;
          var dx = l.x - cx, dy = 470 - cy, R = Math.sqrt(dx * dx + dy * dy) * p, th = Math.atan2(dy, dx) + (1 - p) * 3.2;
          ctx.save();
          ctx.globalAlpha = p;
          ctx.fillStyle = '#FFFFFF';
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 12;
          ctx.translate(cx + Math.cos(th) * R, cy + Math.sin(th) * R);
          ctx.rotate((1 - p) * 2);
          ctx.fillText(l.ch, 0, -22);
          ctx.restore();
        });
        tagline(ctx, S, tag, t, 3.5, 530);
        ctx.fillStyle = 'rgba(255,255,255,' + flash(t) + ')';
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
    };
  }

  /* Fire Forge: molten metal pours into the logo mould, three hammer blows throw sparks, and the title cools from white-hot. */
  function forge(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), L = LOGO, cx = W / 2, prev = 0, embers = [], sparks = [], hits = [1.55, 1.95, 2.35], fired = [];
    var hot = tint(S.mask || S.logo, '#FF8A1E'), white = tint(S.mask || S.logo, '#FFF1C9');
    function ember(anywhere) { return { x: rnd(0, W), y: anywhere ? rnd(0, H) : H + 10, v: rnd(40, 130), s: rnd(1, 3.2), ph: rnd(0, 6) }; }
    for (var i = 0; i < 140; i++) embers.push(ember(true));

    return {
      length: 4.6, bg: '#0A0503',
      draw: function (ctx, t, view) {
        var dt = clamp(t - prev, 0, 0.05), shake = 0, strike = 0;
        prev = t;
        var floor = ctx.createLinearGradient(0, view.y + view.h, 0, 360);
        floor.addColorStop(0, 'rgba(255,90,0,0.35)');
        floor.addColorStop(1, 'rgba(255,90,0,0)');
        ctx.fillStyle = floor;
        ctx.fillRect(view.x, 360, view.w, view.y + view.h - 360);
        hits.forEach(function (h, k) {
          if (t >= h && !fired[k]) { fired[k] = true; burstSparks(sparks, cx + rnd(-120, 120), L.y + L.h - 10, 46, 60, 900); }
          var d = t - h;
          if (d >= 0 && d < 0.18) { shake = Math.max(shake, 9 * (1 - d / 0.18)); strike = Math.max(strike, 1 - d / 0.18); }
        });
        var pour = clamp((t - 0.3) / 0.9, 0, 1), heat = t < 1.2 ? 1 : 1 - clamp((t - 1.2) / 1.7, 0, 1);
        radial(ctx, cx, L.y + L.h / 2, 340, '#FF6A00', 0.15 + 0.35 * heat * pour + 0.3 * strike);
        ctx.save();
        ctx.translate(jitter(shake), jitter(shake));
        if (S.logo && pour > 0) {
          var top = L.y + L.h * (1 - pour);
          ctx.save();
          ctx.beginPath();
          ctx.rect(L.x - 20, top, L.w + 40, L.h * pour + 20);
          ctx.clip();
          ctx.globalAlpha = 1 - heat;
          ctx.drawImage(S.logo, L.x, L.y, L.w, L.h);
          if (heat > 0 && hot) {
            ctx.globalAlpha = heat;
            ctx.shadowColor = '#FF6A00';
            ctx.shadowBlur = 40 * heat;
            ctx.drawImage(hot, L.x, L.y, L.w, L.h);
            ctx.shadowBlur = 0;
            ctx.globalAlpha = heat * heat * 0.85;
            ctx.drawImage(white, L.x, L.y, L.w, L.h);
          }
          ctx.restore();
          if (pour < 1) {
            ctx.save();
            ctx.fillStyle = '#FFE7A3';
            ctx.shadowColor = '#FF8A1E';
            ctx.shadowBlur = 24;
            ctx.fillRect(L.x - 10, top - 2, L.w + 20, 4);
            ctx.fillRect(cx - 5 + Math.sin(t * 30) * 2, view.y, 10, top - view.y);
            ctx.restore();
          }
        }
        radial(ctx, cx, L.y + L.h, 180, '#FFFFFF', 0.7 * strike);
        setFont(ctx, title, 44, 1220);
        layout(ctx, title).forEach(function (l, i) {
          var since = t - 2.25 - i * 0.05;
          if (since <= 0 || l.ch === ' ') return;
          var h = clamp(1 - since / 1.2, 0, 1);
          ctx.save();
          ctx.fillStyle = mix('#FFFFFF', '#FFC45A', h);
          ctx.shadowColor = h > 0.15 ? '#FF6A00' : S.accent;
          ctx.shadowBlur = 8 + 30 * h;
          ctx.fillText(l.ch, l.x, 446 + (since < 0.12 ? -8 * (1 - since / 0.12) : 0));
          ctx.restore();
        });
        ctx.restore();
        sparks = drawSparks(ctx, sparks, dt, 1500, '#FFE08A', '#FF6A00');
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        embers.forEach(function (e, k) {
          e.y -= e.v * dt;
          e.x += Math.sin(t * 2 + e.ph) * 24 * dt;
          if (e.y < view.y - 10) embers[k] = ember(false);
          ctx.globalAlpha = 0.45 + 0.45 * Math.sin(t * 9 + e.ph);
          ctx.fillStyle = e.s > 2.4 ? '#FFD27A' : '#FF7A1A';
          ctx.fillRect(e.x, e.y, e.s, e.s);
        });
        ctx.restore();
        tagline(ctx, S, tag, t, 3.3, 512);
      }
    };
  }

  /* Synthwave Grid: an 80s sunset rises behind neon mountains, the grid races in, and a chrome title drops with a lens-flare sparkle. */
  function synthwave(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), HZ = 440, stars = [], ridge = [], prev = 0, travel = 0, lines = null;
    var red = tint(S.mask || S.logo, '#FF2A8A'), cyan = tint(S.mask || S.logo, '#00E5FF');
    for (var i = 0; i < 110; i++) stars.push({ x: rnd(0, W), y: rnd(0, HZ - 60), s: rnd(0.6, 1.8), ph: rnd(0, 6) });
    for (var x = -200; x <= W + 200; x += 36) ridge.push([x, HZ - rnd(8, 70) * (0.35 + 0.65 * Math.abs(Math.sin(x / 190)))]);

    return {
      length: 4.7, bg: '#090320',
      draw: function (ctx, t, view) {
        var dt = clamp(t - prev, 0, 0.05), bottom = view.y + view.h;
        prev = t;
        var sky = ctx.createLinearGradient(0, view.y, 0, HZ);
        sky.addColorStop(0, '#090320');
        sky.addColorStop(1, '#45105E');
        ctx.fillStyle = sky;
        ctx.fillRect(view.x, view.y, view.w, HZ - view.y);
        stars.forEach(function (s) {
          ctx.fillStyle = 'rgba(255,255,255,' + (0.35 + 0.35 * Math.sin(t * 3 + s.ph)) + ')';
          ctx.fillRect(s.x, s.y, s.s, s.s);
        });
        var sy = HZ + 170 - 150 * ease(t / 1.6), R = 150;
        ctx.save();
        ctx.beginPath();
        ctx.rect(view.x, view.y, view.w, HZ - view.y);
        ctx.clip();
        radial(ctx, W / 2, sy, 420, '#FF2A8A', 0.35);
        var sun = ctx.createLinearGradient(0, sy - R, 0, sy + R);
        sun.addColorStop(0, '#FFE45C');
        sun.addColorStop(0.55, '#FF7A3D');
        sun.addColorStop(1, '#FF2A8A');
        ctx.fillStyle = sun;
        ctx.beginPath();
        ctx.arc(W / 2, sy, R, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#3A0D55';
        for (var k = 0; k < 8; k++) {
          var gy = sy + 8 + k * 19 + (t * 14) % 19;
          ctx.fillRect(W / 2 - R, gy, R * 2, 1.5 + k * 1.3);
        }
        ctx.restore();
        ctx.save();
        ctx.fillStyle = '#16072B';
        ctx.beginPath();
        ctx.moveTo(ridge[0][0], HZ);
        ridge.forEach(function (q) { ctx.lineTo(q[0], q[1]); });
        ctx.lineTo(ridge[ridge.length - 1][0], HZ);
        ctx.closePath();
        ctx.fill();
        ctx.strokeStyle = rgba(S.accent, 0.8);
        ctx.shadowColor = S.accent;
        ctx.shadowBlur = 12;
        ctx.lineWidth = 2;
        polyline(ctx, ridge);
        ctx.stroke();
        ctx.restore();
        ctx.fillStyle = '#07020F';
        ctx.fillRect(view.x, HZ, view.w, bottom - HZ);
        travel += dt * (0.6 + 4.5 * (1 - ease(t / 2.2)));
        ctx.save();
        ctx.strokeStyle = S.accent;
        ctx.shadowColor = S.accent;
        ctx.shadowBlur = 10;
        ctx.lineWidth = 2;
        ctx.globalAlpha = clamp(t / 0.6, 0, 1);
        ctx.beginPath();
        for (var v = -24; v <= 24; v++) { ctx.moveTo(W / 2, HZ); ctx.lineTo(W / 2 + v * 170, bottom + 200); }
        for (var j = 0; j < 16; j++) {
          var d = ((j + travel) % 16) / 16, y = HZ + (bottom + 40 - HZ) * Math.pow(d, 2.3);
          ctx.moveTo(view.x, y);
          ctx.lineTo(view.x + view.w, y);
        }
        ctx.stroke();
        ctx.restore();
        var haze = ctx.createLinearGradient(0, HZ - 10, 0, HZ + 50);
        haze.addColorStop(0, rgba(S.accent, 0));
        haze.addColorStop(0.3, rgba(S.accent, 0.45));
        haze.addColorStop(1, rgba(S.accent, 0));
        ctx.fillStyle = haze;
        ctx.fillRect(view.x, HZ - 10, view.w, 60);
        if (S.logo && t > 1.1) {
          var lp = clamp((t - 1.1) / 0.5, 0, 1), split = 30 * (1 - ease((t - 1.1) / 0.6));
          ctx.save();
          ctx.globalAlpha = lp;
          ctx.globalCompositeOperation = 'lighter';
          if (split > 0.5) { logoAt(ctx, red, W / 2 - split, 236, 0.74); logoAt(ctx, cyan, W / 2 + split, 236, 0.74); }
          ctx.globalCompositeOperation = 'source-over';
          ctx.shadowColor = '#FF2A8A';
          ctx.shadowBlur = 24;
          logoAt(ctx, S.logo, W / 2, 236, 0.74);
          ctx.restore();
        }
        if (t > 1.7) {
          var size = setFont(ctx, title, 54, 1180), drop = 1 - easeBack((t - 1.7) / 0.55);
          ctx.font = 'italic ' + ctx.font;
          ctx.save();
          ctx.translate(0, -260 * drop);
          var chrome = ctx.createLinearGradient(0, 452, 0, 452 + size);
          chrome.addColorStop(0, '#F4FBFF');
          chrome.addColorStop(0.46, '#8FB8E8');
          chrome.addColorStop(0.5, '#1C0F3A');
          chrome.addColorStop(0.56, '#FF7AD9');
          chrome.addColorStop(1, '#FFE6F7');
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 22;
          ctx.fillStyle = chrome;
          ctx.fillText(title, W / 2, 452);
          ctx.shadowBlur = 0;
          ctx.lineWidth = 1.5;
          ctx.strokeStyle = 'rgba(255,255,255,0.85)';
          ctx.strokeText(title, W / 2, 452);
          ctx.restore();
          var f = (t - 2.6) / 0.5;
          if (f > 0 && f < 1) {
            var fx = W / 2 + ctx.measureText(title).width / 2 - 10, fy = 458, s = Math.sin(f * Math.PI) * 60;
            ctx.save();
            ctx.globalCompositeOperation = 'lighter';
            ctx.strokeStyle = '#FFFFFF';
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.moveTo(fx - s, fy); ctx.lineTo(fx + s, fy);
            ctx.moveTo(fx, fy - s * 0.6); ctx.lineTo(fx, fy + s * 0.6);
            ctx.stroke();
            radial(ctx, fx, fy, s * 0.6 + 1, '#FFFFFF', 0.8);
            ctx.restore();
          }
        }
        tagline(ctx, S, tag, t, 2.9, 540);
        lines = lines || scanPattern(ctx);
        ctx.fillStyle = lines;
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
    };
  }

  /* Hologram: a projector beams up, the logo prints line by line as a flickering hologram, rings orbit it, data readouts scroll and the title types out. */
  function hologram(S) {
    var title = spaced(S.title), tag = spaced(S.tagline), cx = W / 2, L = LOGO, holo = tint(S.mask || S.logo, S.accent), glitchTick = -1, band = null, flick = 1;
    var words = ['SYNC', 'LOCK', 'LINK', 'OK', 'READY', 'BOOT', 'SCAN'], left = [], right = [];
    for (var i = 0; i < 12; i++) {
      left.push('0x' + hex(4) + '  ' + words[i % words.length]);
      right.push(hex(2) + ':' + hex(2) + ':' + hex(2) + '  ' + (Math.random() * 100).toFixed(1) + '%');
    }
    function readout(ctx, x, list, t, align) {
      var shown = Math.floor(clamp((t - 1.0) / 1.4, 0, 1) * list.length);
      if (!shown) return;
      ctx.save();
      ctx.font = '600 14px Consolas, "Courier New", monospace';
      ctx.textAlign = align;
      ctx.textBaseline = 'top';
      ctx.fillStyle = rgba(S.accent, 0.75);
      for (var k = 0; k < shown; k++) ctx.fillText(list[k], x, 200 + k * 22);
      ctx.strokeStyle = rgba(S.accent, 0.4);
      ctx.strokeRect(align === 'left' ? x - 14 : x - 230, 186, 244, 22 * list.length + 20);
      ctx.restore();
    }

    return {
      length: 4.5, bg: '#010A10',
      draw: function (ctx, t, view) {
        var glitch = t > 3.3 && t < 3.45;
        ctx.save();
        if (glitch) ctx.translate(jitter(18), 0);
        radial(ctx, cx, 640, 420, S.accent, 0.18);
        var beam = clamp((t - 0.3) / 0.4, 0, 1);
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        var cone = ctx.createLinearGradient(0, 640, 0, 150);
        cone.addColorStop(0, rgba(S.accent, 0.3 * beam));
        cone.addColorStop(1, rgba(S.accent, 0));
        ctx.fillStyle = cone;
        ctx.beginPath();
        ctx.moveTo(cx - 150, 640); ctx.lineTo(cx + 150, 640); ctx.lineTo(cx + 340, 150); ctx.lineTo(cx - 340, 150);
        ctx.closePath();
        ctx.fill();
        ctx.restore();
        ctx.save();
        ctx.strokeStyle = S.accent;
        ctx.shadowColor = S.accent;
        ctx.shadowBlur = 20;
        ctx.lineWidth = 3;
        ctx.fillStyle = rgba(S.accent, 0.18 + 0.1 * Math.sin(t * 8));
        ctx.beginPath();
        ctx.ellipse(cx, 640, 170, 26, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.restore();
        var bucket = Math.floor(t / 0.06);
        if (bucket !== glitchTick) {
          glitchTick = bucket;
          flick = 0.75 + Math.random() * 0.25;
          band = Math.random() < 0.35 ? { y: rnd(0, L.h - 24), h: rnd(6, 24), dx: jitter(26) } : null;
        }
        var build = clamp((t - 0.6) / 1.2, 0, 1);
        if (holo && build > 0) {
          var top = L.y + L.h * (1 - build), sy = holo.height / L.h;
          ctx.save();
          ctx.beginPath();
          ctx.rect(L.x - 40, top, L.w + 80, L.h * build);
          ctx.clip();
          ctx.globalAlpha = (glitch ? 0.4 : 0.85) * flick;
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 18;
          ctx.drawImage(holo, L.x, L.y, L.w, L.h);
          ctx.shadowBlur = 0;
          if (band) ctx.drawImage(holo, 0, band.y * sy, holo.width, band.h * sy, L.x + band.dx, L.y + band.y, L.w, band.h);
          ctx.fillStyle = 'rgba(1,10,16,0.35)';
          for (var y = L.y + (t * 40) % 4; y < L.y + L.h; y += 4) ctx.fillRect(L.x - 40, y, L.w + 80, 1.5);
          ctx.restore();
          if (build < 1) {
            ctx.save();
            ctx.fillStyle = '#FFFFFF';
            ctx.shadowColor = S.accent;
            ctx.shadowBlur = 18;
            ctx.fillRect(L.x - 50, top - 1, L.w + 100, 2);
            ctx.restore();
          }
        }
        if (t > 0.9) {
          ctx.save();
          ctx.globalAlpha = clamp((t - 0.9) / 0.4, 0, 1);
          ctx.strokeStyle = S.accent;
          ctx.lineWidth = 1.5;
          [[215, 240, 1], [305, 270, -1], [395, 240, 1]].forEach(function (ring) {
            ctx.setLineDash([16, 12]);
            ctx.lineDashOffset = t * 70 * ring[2];
            ctx.beginPath();
            ctx.ellipse(cx, ring[0], ring[1], 26, 0, 0, Math.PI * 2);
            ctx.stroke();
          });
          ctx.restore();
        }
        readout(ctx, 70, left, t, 'left');
        readout(ctx, W - 70, right, t, 'right');
        if (t > 1.9) {
          setFont(ctx, title, 42, 1220);
          var letters = layout(ctx, title), shown = Math.floor(clamp((t - 1.9) / 0.9, 0, 1) * letters.length);
          ctx.save();
          ctx.fillStyle = '#E6FDFF';
          ctx.shadowColor = S.accent;
          ctx.shadowBlur = 14;
          ctx.globalAlpha = flick;
          for (var k = 0; k < shown; k++) ctx.fillText(letters[k].ch, letters[k].x, 470);
          if (shown < letters.length || Math.floor(t * 3) % 2 === 0) {
            var cur = shown < letters.length ? letters[shown].x : letters[letters.length - 1].x + 26;
            ctx.fillStyle = S.accent;
            ctx.fillRect(cur - 10, 474, 20, 38);
          }
          ctx.restore();
        }
        ctx.restore();
        tagline(ctx, S, tag, t, 3.0, 530);
      }
    };
  }

  var SCENES = {
    cinema: cinema, hyperspace: hyperspace, matrix: matrix, neon: neon, particles: particles,
    lightning: lightning, shatter: shatter, vortex: vortex, forge: forge, synthwave: synthwave, hologram: hologram
  };
  // Older saved settings used plain CSS styles; map them onto the closest scene.
  var LEGACY = { glitch: 'cinema', fade: 'neon', zoom: 'hyperspace', slide: 'hyperspace', typewriter: 'matrix' };
  var assets = null;

  // Optional finishing layers drawn on top of any scene (Studio "Effects").
  function overlays(effects) {
    if (!effects.length) return null;
    var grain = canvas(320, 180), gctx = grain.getContext('2d'), grainTick = -1, lines = null;
    return function (ctx, t, view) {
      if (effects.indexOf('grain') >= 0) {
        var bucket = Math.floor(t / 0.05);
        if (bucket !== grainTick) {
          grainTick = bucket;
          var img = gctx.createImageData(grain.width, grain.height), d = img.data;
          for (var p = 0; p < d.length; p += 4) { d[p] = d[p + 1] = d[p + 2] = Math.random() * 255 | 0; d[p + 3] = 255; }
          gctx.putImageData(img, 0, 0);
        }
        ctx.globalAlpha = 0.07;
        ctx.drawImage(grain, view.x, view.y, view.w, view.h);
        ctx.globalAlpha = 1;
      }
      if (effects.indexOf('scanlines') >= 0) {
        lines = lines || scanPattern(ctx);
        ctx.fillStyle = lines;
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
      if (effects.indexOf('vignette') >= 0) {
        var cx = view.x + view.w / 2, cy = view.y + view.h / 2, r = Math.max(view.w, view.h) * 0.75;
        var v = ctx.createRadialGradient(cx, cy, r * 0.35, cx, cy, r);
        v.addColorStop(0, 'rgba(0,0,0,0)');
        v.addColorStop(1, 'rgba(0,0,0,0.85)');
        ctx.fillStyle = v;
        ctx.fillRect(view.x, view.y, view.w, view.h);
      }
      if (effects.indexOf('letterbox') >= 0) {
        // Cinema bars slide in and settle at a 2.39:1 frame.
        var bar = Math.max(0, (view.h - view.w / 2.39) / 2, H * 0.11) * ease(t / 0.6);
        ctx.fillStyle = '#000000';
        ctx.fillRect(view.x, view.y, view.w, bar);
        ctx.fillRect(view.x, view.y + view.h - bar, view.w, bar);
      }
    };
  }

  function loadImage(src) {
    return new Promise(function (resolve) {
      var img = new Image();
      img.onload = function () { resolve(img); };
      img.onerror = function () { resolve(null); };
      img.src = src;
    });
  }

  function loadAssets() {
    assets = assets || Promise.all([loadImage(ASSETS + 'intro_logo.png'), loadImage(ASSETS + 'intro_logo_mask.png')]);
    return assets;
  }

  function play(options) {
    options = options || {};
    var style = LEGACY[options.style] || options.style, names = Object.keys(SCENES);
    if (style === 'random') style = names[Math.floor(Math.random() * names.length)];
    if (!SCENES[style]) style = 'cinema';
    var accent = /^#[0-9a-f]{6}$/i.test(options.accent || '') ? options.accent : '#2196F3';
    var background = /^#[0-9a-f]{6}$/i.test(options.background || '') ? options.background : '';
    var speed = clamp(Number(options.speed) || 1, 0.5, 2);
    var effects = Array.isArray(options.effects) ? options.effects : [];
    var old = document.getElementById('mcSplash');
    if (old) old.remove();

    var overlay = document.createElement('div');
    overlay.id = 'mcSplash';
    overlay.setAttribute('role', 'presentation');
    overlay.style.cssText = 'position:fixed;inset:0;z-index:2147483000;background:#05060A;cursor:pointer;transition:opacity .3s';
    var view = document.createElement('canvas');
    view.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;display:block';
    var skip = document.createElement('div');
    skip.textContent = 'Click or press any key to skip';
    skip.style.cssText = 'position:absolute;right:20px;bottom:16px;font:12px ' + FONT + ';color:#8ea3c4;opacity:.8';
    overlay.append(view, skip);
    (document.body || document.documentElement).appendChild(overlay);

    var ctx = view.getContext('2d'), done = false, raf = 0, audio = null, started = null, scene = null, fx = null;
    function close() {
      if (done) return;
      done = true;
      cancelAnimationFrame(raf);
      document.removeEventListener('keydown', close, true);
      if (audio) audio.pause();
      overlay.style.opacity = '0';
      setTimeout(function () { overlay.remove(); }, 350);
    }

    function frame(now) {
      if (done) return;
      if (started === null) started = now;
      var t = (now - started) / 1000 * speed, ratio = Math.min(window.devicePixelRatio || 1, 2);
      var cw = Math.round(overlay.clientWidth * ratio), ch = Math.round(overlay.clientHeight * ratio);
      if (view.width !== cw || view.height !== ch) { view.width = cw; view.height = ch; }
      // Scenes draw in a 1280x720 design space scaled to fit; "area" is the full visible screen in those units.
      var k = Math.min(cw / W, ch / H), ox = (cw - W * k) / 2, oy = (ch - H * k) / 2;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = 'source-over';
      ctx.fillStyle = scene.bg;
      ctx.fillRect(0, 0, cw, ch);
      ctx.setTransform(k, 0, 0, k, ox, oy);
      ctx.save();
      scene.draw(ctx, Math.min(t, scene.length), { x: -ox / k, y: -oy / k, w: cw / k, h: ch / k });
      ctx.restore();
      if (fx) {
        ctx.save();
        fx(ctx, Math.min(t, scene.length), { x: -ox / k, y: -oy / k, w: cw / k, h: ch / k });
        ctx.restore();
      }
      view.style.opacity = String(clamp((scene.length - t) / (0.6 * speed), 0, 1));
      if (t >= scene.length) close();
      else raf = requestAnimationFrame(frame);
    }

    overlay.addEventListener('click', close);
    document.addEventListener('keydown', close, true);
    loadAssets().then(function (images) {
      if (done) return;
      scene = SCENES[style]({
        title: String(options.title || 'MasterChief Cinema').trim().toUpperCase(),
        tagline: String(options.tagline || '').trim().toUpperCase(),
        accent: accent, logo: images[0], mask: images[1]
      });
      if (background) scene.bg = background;
      fx = overlays(effects);
      overlay.style.background = scene.bg;
      if (scene.sound && options.sound !== false) {
        audio = new Audio(ASSETS + scene.sound);
        audio.volume = 0.8;
        audio.playbackRate = speed;
        // Browsers may block sound until the user interacts with the page; the animation plays either way.
        audio.play().catch(function () { /* muted autoplay */ });
      }
      raf = requestAnimationFrame(frame);
    });
    return { close: close };
  }

  window.MCSplash = { play: play, styles: Object.keys(SCENES) };

  var script = document.currentScript;
  var target = script && script.getAttribute('data-target');
  if (!target) return;
  var key = 'mcSplashShown:' + target;
  try {
    if (sessionStorage.getItem(key)) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  } catch (err) { return; }
  fetch('/api/splash/active?target=' + encodeURIComponent(target), { credentials: 'same-origin' })
    .then(function (res) { return res.ok ? res.json() : null; })
    .then(function (data) {
      if (!data || !data.ok || !(SCENES[data.style] || LEGACY[data.style] || data.style === 'random')) return;
      try {
        if (data.frequency === 'daily') {
          var today = new Date().toDateString();
          if (localStorage.getItem(key) === today) return;
          localStorage.setItem(key, today);
        } else if (data.frequency !== 'always') {
          sessionStorage.setItem(key, '1');
        }
      } catch (err) { /* private mode: play anyway */ }
      play(data);
    })
    .catch(function () { /* the splash is decoration; never block the page */ });
})();
