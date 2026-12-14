// Besondere Formen fuer Systeme, die sie nicht selbst zeichnen koennen (WebKitGTK unter Linux): liest "border-shape" und
// "corner-shape" aus dem CSS eines Designs und haengt gleichwertige Regeln an - die Form als clip-path, der Rand als
// Ring in ::after. Unter Windows kann der Browser das selbst, dann bleibt das CSS unveraendert.
// Grenzen: Schatten folgen der Form nicht, "squircle" bleibt eine runde Ecke.
const shapeFallback = (() => {

  const needed = () => !CSS.supports('border-shape', 'polygon(round 1px, 0 0, 1px 0, 0 1px)') && CSS.supports('clip-path', 'shape(from 0 0, hline to 1px, close)');
  // Nur fuer Kanten, deren Winkel von der Groesse des Teils abhaengt (Pfeilspitze, Welle): angenommene Groesse
  const size = (sel) => (/\.(nav|btn|badge|chip|count|tab)\b/.test(sel) ? [180, 38] : [240, 200]);
  // Diese Teile schweben schon fest oder absolut - "position: relative" wuerde sie verschieben
  const FLOATING = /\.(toast|more-menu|badge|overlay|store-frame|mini)\b[^\s]*$/;

  // Rand, den das Teil schon ohne eigene Angabe im Design hat (styles.css)
  const ownBorder = (sel) => (/\.(nav|badge|count|hero|plugin-tag)\b[^\s]*$/.test(sel) ? { w: 0 }
    : /\.btn\b/.test(sel) ? { w: 1, colour: /\.ghost\b(?![^(]*\))/.test(sel) ? 'var(--line)' : /\.danger\b(?![^(]*\))/.test(sel) ? 'var(--danger)' : 'var(--brand)' }
      : { w: 1, colour: /\.(chip|tab|panel|toast|more-menu)\b|input|select|textarea/.test(sel) ? 'var(--line)' : 'var(--line-soft)' });

  // ---- CSS lesen ----
  function blocks(css) {  // [{ head, body }] der obersten Ebene
    const out = [];
    let depth = 0, start = 0, open = 0, quote = '';
    for (let i = 0; i < css.length; i++) {
      const c = css[i];
      if (quote) { if (c === '\\') i++; else if (c === quote) quote = ''; continue; }
      if (c === '"' || c === "'") quote = c;
      else if (c === '{') { if (!depth++) open = i; }
      else if (c === '}') { if (depth && !--depth) { out.push({ head: css.slice(start, open).trim(), body: css.slice(open + 1, i) }); start = i + 1; } }
      else if (c === ';' && !depth) start = i + 1;
    }
    return out;
  }
  function split(text, sep) {  // trennt nur ausserhalb von Klammern und Anfuehrungszeichen
    const out = [];
    let depth = 0, cur = '', quote = '';
    for (const c of text) {
      if (quote) { if (c === quote) quote = ''; } else if (c === '"' || c === "'") quote = c;
      else if (c === '(' || c === '[') depth++;
      else if (c === ')' || c === ']') depth--;
      if (!depth && !quote && (sep === ' ' ? /\s/.test(c) : c === sep)) { if (cur.trim()) out.push(cur.trim()); cur = ''; } else cur += c;
    }
    if (cur.trim()) out.push(cur.trim());
    return out;
  }
  const decls = (body) => Object.fromEntries(split(body, ';').map((d) => { const i = d.indexOf(':'); return [d.slice(0, i).trim().toLowerCase(), d.slice(i + 1).replace(/!important/i, '').trim()]; }));

  // ---- Laengen: { p: Anteil der Breite/Hoehe, c: Pixel } ----
  function len(s) {
    const m = /^calc\((.*)\)$/i.exec(s);
    const v = { p: 0, c: 0 };
    for (const [, sign, num, unit] of (m ? m[1] : s).replace(/\s+/g, '').matchAll(/([+-]?)(\d*\.?\d+)(px|%)?/g)) {
      const x = (sign === '-' ? -1 : 1) * num;
      if (unit === '%') v.p += x / 100; else if (unit === 'px' || !x) v.c += x; else throw new Error('unit');
    }
    if (/[a-z*/]/i.test((m ? m[1] : s).replace(/px/g, ''))) throw new Error('length');
    return v;
  }
  const n2 = (x) => +x.toFixed(2);
  const css = ({ p, c }) => (Math.abs(c) < .005 ? `${n2(p * 100)}%` : !p ? `${n2(c)}px` : `calc(${n2(p * 100)}% ${c < 0 ? '-' : '+'} ${n2(Math.abs(c))}px)`);
  const pt = ([x, y]) => `${css(x)} ${css(y)}`;
  const move = ([x, y], dx, dy) => [{ p: x.p, c: x.c + dx }, { p: y.p, c: y.c + dy }];

  // ---- Form -> Stuecke { to, arc: [radius, cw], via: [c1, c2] } ab "from" ----
  function parse(text) {
    const m = /^(polygon|shape)\((.*)\)$/is.exec(text.trim());
    if (!m) throw new Error('shape');
    const parts = split(m[2], ',');
    if (m[1].toLowerCase() === 'polygon') {
      const round = /^(?:nonzero\s+|evenodd\s+)?round\s+(\S+)$/i.exec(parts[0]);
      if (round || /^(nonzero|evenodd)$/i.test(parts[0])) parts.shift();
      const points = parts.map((p) => split(p, ' ').map(len)).filter((p, i, a) => JSON.stringify(p) !== JSON.stringify(a[(i + a.length - 1) % a.length]));
      if (points.length < 3 || points.some((p) => p.length !== 2)) throw new Error('points');
      return { points, round: round ? len(round[1]).c : 0 };
    }
    let cur = split(parts.shift().replace(/^(nonzero|evenodd)\s+/i, ''), ' ').slice(1).map(len);
    const from = cur, segs = [];
    for (const p of parts) {
      const w = split(p, ' '), cmd = w[0].toLowerCase();
      if (cmd === 'close') break;
      if (w[1]?.toLowerCase() !== 'to') throw new Error('relative');
      const seg = {};
      if (cmd === 'hline') seg.to = [len(w[2]), cur[1]];
      else if (cmd === 'vline') seg.to = [cur[0], len(w[2])];
      else {
        seg.to = [len(w[2]), len(w[3])];
        if (cmd === 'arc') { if (w[6] && !/^c?cw$/i.test(w[6]) || w[7]) throw new Error('arc'); seg.arc = [len(w[5]).c, (w[6] || 'ccw').toLowerCase() === 'cw']; }
        else if (cmd === 'curve') {
          const a = [len(w[5]), len(w[6])];
          const b = w[7] === '/' ? [len(w[8]), len(w[9])] : null;
          seg.via = b ? [a, b] : [cur, seg.to].map((q) => q.map((v, i) => ({ p: v.p + (a[i].p - v.p) * 2 / 3, c: v.c + (a[i].c - v.c) * 2 / 3 })));
        } else if (cmd !== 'line') throw new Error(cmd);
      }
      segs.push(seg);
      cur = seg.to;
    }
    return { from, segs };
  }

  // Runde Ecken eines Vielecks: so gross wie verlangt, hoechstens bis zur Mitte der Kante (wie im Browser)
  function corners({ points, round }, box) {
    const real = points.map(([x, y]) => [x.p * box[0] + x.c, y.p * box[1] + y.c]);
    const N = points.length, segs = [];
    const edge = (i) => {  // Laenge und Richtung der Kante i -> i+1; fest = haengt nicht von der Groesse ab
      const a = points[i], b = points[(i + 1) % N], dx = real[(i + 1) % N][0] - real[i][0], dy = real[(i + 1) % N][1] - real[i][1], l = Math.hypot(dx, dy);
      const px = Math.abs(a[0].p - b[0].p) > 1e-6, py = Math.abs(a[1].p - b[1].p) > 1e-6;
      return { l, d: [dx / l, dy / l], fixed: (!px && !py) || (!px && Math.abs(dx) < .01) || (!py && Math.abs(dy) < .01) };
    };
    let from = null;
    const add = (seg) => { if (!from) from = seg.to; else segs.push(seg); };
    for (let i = 0; i < N; i++) {
      const a = edge((i + N - 1) % N), b = edge(i);
      const cross = a.d[0] * b.d[1] - a.d[1] * b.d[0], turn = Math.atan2(cross, a.d[0] * b.d[0] + a.d[1] * b.d[1]);
      const tan = Math.tan(Math.abs(turn) / 2), t = Math.min(round * tan, a.l / 2, b.l / 2);
      if (!round || !a.fixed || !b.fixed || Math.abs(turn) < .02 || t < .05) { add({ to: points[i] }); continue; }
      add({ to: move(points[i], -a.d[0] * t, -a.d[1] * t) });
      segs.push({ to: move(points[i], b.d[0] * t, b.d[1] * t), arc: [t / tan, turn > 0] });
    }
    segs.push({ to: from });
    return { from, segs };
  }

  // ---- Form um d nach innen versetzen (negativ = nach aussen). Im Uhrzeigersinn gezeichnet liegt "innen" rechts. ----
  function offset({ from, segs }, d, box) {
    const real = ([x, y]) => [x.p * box[0] + x.c, y.p * box[1] + y.c];
    const unit = (a, b) => { const l = Math.hypot(b[0] - a[0], b[1] - a[1]); return l < .02 ? null : [(b[0] - a[0]) / l, (b[1] - a[1]) / l]; };
    let cur = from;
    const list = [];
    for (const s of segs) {
      const a = real(cur), b = real(s.to), chord = unit(a, b);
      if (!chord) { cur = s.to; continue; }
      let start = chord, end = chord;
      if (s.arc) {  // Richtung am Anfang und Ende des Bogens
        const half = Math.asin(Math.min(1, Math.hypot(b[0] - a[0], b[1] - a[1]) / 2 / s.arc[0])) * (s.arc[1] ? 1 : -1);
        const rot = (v, w) => [v[0] * Math.cos(w) - v[1] * Math.sin(w), v[0] * Math.sin(w) + v[1] * Math.cos(w)];
        start = rot(chord, -half); end = rot(chord, half);
      } else if (s.via) { start = unit(a, real(s.via[0])) || chord; end = unit(real(s.via[1]), b) || chord; }
      list.push({ ...s, start, end });
      cur = s.to;
    }
    // gegen den Uhrzeigersinn gezeichnet: "innen" liegt links
    let area = 0;
    const pts = [from, ...segs.map((s) => s.to)].map(real);
    pts.forEach((p, i) => { const q = pts[(i + 1) % pts.length]; area += p[0] * q[1] - q[0] * p[1]; });
    if (area < 0) d = -d;
    const closed = unit(real(cur), real(from));
    if (closed) list.push({ to: from, start: closed, end: closed });
    const joint = (s, next) => {  // Versatz an der Nahtstelle zweier Stuecke
      const a = s.end, b = next.start, arc = s.arc || next.arc;
      if (arc && !(s.arc && next.arc) && !s.via && !next.via && Math.abs(a[0] * b[1] - a[1] * b[0]) > .2) {
        // Bogen trifft im Winkel auf eine Gerade (Kerbe): Schnittpunkt der versetzten Geraden mit dem versetzten Kreis
        const g = s.arc ? b : a, t = s.arc ? a : b, k = arc[1] ? 1 : -1, r = arc[0] - k * d;
        const q = [-g[1] * d + t[1] * k * arc[0], g[0] * d - t[0] * k * arc[0]];  // versetzte Gerade, vom Mittelpunkt aus
        const h = q[0] * g[0] + q[1] * g[1], D = h * h - (q[0] * q[0] + q[1] * q[1] - r * r);
        if (D >= 0) {
          const x = [-h + Math.sqrt(D), -h - Math.sqrt(D)].sort((m, n) => Math.abs(m) - Math.abs(n))[0];
          return [-g[1] * d + g[0] * x, g[0] * d + g[1] * x];
        }
      }
      const n = [-a[1], a[0]], m = [-b[1], b[0]], k = 1 + n[0] * m[0] + n[1] * m[1];
      return k < .25 ? [n[0] * d, n[1] * d] : [(n[0] + m[0]) / k * d, (n[1] + m[1]) / k * d];
    };
    // Mehr als ein Halbkreis? Dann muss der Bogen "large" heissen, sonst liegt er auf der falschen Seite.
    const large = (s, i) => {
      const b = real(s.to), k = s.arc[1] ? 1 : -1, r = s.arc[0], c = [b[0] - s.end[1] * k * r, b[1] + s.end[0] * k * r];
      const a = [c[0] + s.start[1] * k * r, c[1] - s.start[0] * k * r], p = J[(i + J.length - 1) % J.length], q = J[i];
      const turn = (Math.atan2(b[1] + q[1] - c[1], b[0] + q[0] - c[0]) - Math.atan2(a[1] + p[1] - c[1], a[0] + p[0] - c[0])) * k;
      return ((turn % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI) > Math.PI + .002 && ((turn % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI) < 2 * Math.PI - .05;
    };
    const J = list.map((s, i) => joint(s, list[(i + 1) % list.length]));
    return {
      from: move(from, ...J[J.length - 1]),
      segs: list.map((s, i) => ({ to: move(s.to, ...J[i]),
        arc: s.arc && [Math.max(.01, s.arc[0] + (s.arc[1] ? -d : d)), s.arc[1], large(s, i)],
        via: s.via && [move(s.via[0], -s.start[1] * d, s.start[0] * d), move(s.via[1], -s.end[1] * d, s.end[0] * d)] })),
    };
  }
  const write = ({ from, segs }) => `${pt(from)}, ${segs.map((s) => (s.arc ? `arc to ${pt(s.to)} of ${n2(s.arc[0])}px ${s.arc[1] ? 'cw' : 'ccw'}${s.arc[2] ? ' large' : ''}`
    : s.via ? `curve to ${pt(s.to)} with ${pt(s.via[0])} / ${pt(s.via[1])}` : `line to ${pt(s.to)}`)).join(', ')}, close`;
  const circle = (x, y, r) => `${n2(x - r)}px ${n2(y)}px, arc to ${n2(x + r)}px ${n2(y)}px of ${n2(r)}px cw, arc to ${n2(x - r)}px ${n2(y)}px of ${n2(r)}px cw, close`;

  // Nach innen gebogene Ecken ("corner-shape: scoop"); Masse gelten fuer die Aussenkante
  function scoop(r) {
    const z = { p: 0, c: 0 }, R = { p: 0, c: r }, f = { p: 1, c: 0 }, e = { p: 1, c: -r }, arc = [r, false];
    return { from: [R, z], segs: [{ to: [e, z] }, { to: [f, R], arc }, { to: [f, e] }, { to: [e, f], arc }, { to: [R, f] }, { to: [z, e], arc }, { to: [z, R] }, { to: [R, z], arc }] };
  }

  function border(d, old) {
    const b = { ...old };
    for (const v of [d.border, d['border-width']]) { const w = /(?:^|\s)(\d*\.?\d+)px/.exec(v || ''); if (w) b.w = +w[1]; else if (/^(none|0)\b/.test(v || '')) b.w = 0; }
    const colour = d['border-color'] || (d.border && split(d.border, ' ').find((x) => !/^[\d.]+(px)?$|^(solid|dashed|dotted|double|none)$/i.test(x)));
    if (colour) b.colour = colour;
    return b;
  }

  function convert(text) {
    const out = [], state = {}, signs = {};
    const base = (sel) => sel.replace(/:(hover|active|focus|focus-visible)\b/g, '').replace(/:not\(\)/g, '');
    const all = [];
    const walk = (src, wrap) => blocks(src).forEach(({ head, body }) => {
      if (/^@supports/i.test(head) && /border-shape|corner-shape/i.test(head)) {
        out.push(wrap(body));  // das gilt jetzt auch hier
        blocks(body).forEach((b) => {  // rundes Zeichen neben der Form: seinen Platz nicht wegschneiden
          const d = decls(b.body), v = ['top', 'left', 'width'].map((k) => /^([\d.]+)px$/.exec(d[k] || ''));
          if (v.every(Boolean)) split(b.head, ',').filter((x) => /::before$/.test(x)).forEach((x) => { signs[x.replace(/::before$/, '')] = v.map((m) => +m[1]); });
        });
      } else if (/^@(media|supports|layer|container)/i.test(head)) walk(body, (x) => wrap(`${head} { ${x} }`));
      else if (!head.startsWith('@')) all.push({ head, d: decls(body), wrap });
    });
    walk(text, (x) => x);
    for (const { head, d, wrap } of all) {
      const shape = d['border-shape'], corner = d['corner-shape'];
      for (const sel of split(head, ',')) {
        if (/::/.test(sel)) continue;
        const key = base(sel), same = sel === key, old = state[key] || ownBorder(key);
        const now = { ...old, ...border(d, old) };
        if (shape && shape !== 'none') now.shape = shape; else if (shape === 'none') now.shape = '';
        if (corner) now.corner = corner;
        if (d['border-radius']) now.radius = d['border-radius'];
        if (same) state[key] = now;
        const touched = shape || corner || (now.corner === 'scoop' && d['border-radius']) || (now.shape && (d.border || d['border-color'] || d['border-width']));
        if (!touched) continue;
        const r = /^([\d.]+)px$/.exec(now.radius || ''), isScoop = !now.shape && now.corner === 'scoop' && r && +r[1];
        if (!now.shape && !isScoop) {  // dieses Teil hat wieder normale Ecken
          if (old.on) out.push(wrap(`${sel} { clip-path: ${d['clip-path'] || 'none'}; } ${sel}::after { content: none; }`));
          if (same) state[key].on = false;
          continue;
        }
        try {
          const boxSize = size(sel), w = now.w, half = isScoop ? 0 : w / 2;
          let path = isScoop ? scoop(+r[1]) : parse(now.shape);
          if (path.points) path = corners(path, boxSize);
          // border-shape rechnet ab der Mitte des Rands, clip-path ab seiner Aussenkante
          const into = (p) => [{ p: p[0].p, c: p[0].c + half - 2 * half * p[0].p }, { p: p[1].p, c: p[1].c + half - 2 * half * p[1].p }];
          path = { from: into(path.from), segs: path.segs.map((s) => ({ to: into(s.to), arc: s.arc, via: s.via && s.via.map(into) })) };
          const outer = write(half ? offset(path, -half, boxSize) : path);
          const sign = signs[sel] || signs[key];
          const hole = sign ? `, move to ${circle(sign[1] + w + sign[2] / 2, sign[0] + w + sign[2] / 2, sign[2] / 2)}` : '';
          const draw = w > 0 && (now.ring || d.border || d['border-color'] || d['border-width'] || shape || isScoop);
          // --shape-radius: die Ecke ohne besondere Form - Plugins bekommen nur sie (app.js, pluginTheme)
          let rule = `${sel} { border-radius: 0; --shape-radius: ${now.radius || '0px'}; clip-path: shape(from ${outer}${hole});${same && !FLOATING.test(sel) && draw ? ' position: relative;' : ''}${d.transition ? ` transition: ${d.transition.replace(/border-shape/g, 'clip-path')};` : ''} }`;
          if (same) rule += ` ${sel}:focus-visible { outline-offset: -${Math.max(3, Math.ceil(w) + 2)}px; }`;
          if (draw) {
            const ring = `shape(evenodd from ${outer}, move to ${write(offset(path, isScoop ? w : half, boxSize))})`;
            rule += same
              ? ` ${sel}::after { content: ""; display: block; position: absolute; inset: -${w}px; z-index: 1; width: auto; height: auto; margin: 0; padding: 0; border: 0; border-radius: 0; opacity: 1; transform: none; mask: none; filter: none; box-shadow: none; animation: none; pointer-events: none; background: ${now.colour}; clip-path: ${ring}; transition: clip-path .28s ease, background-color .2s; }`
              : ` ${sel}::after { inset: -${w}px; background: ${now.colour}; clip-path: ${ring}; }`;
            if (same) state[key].ring = true;
          }
          if (same) state[key].on = true;
          if (/NaN|Infinity/.test(rule)) throw new Error('numbers');
          out.push(wrap(rule));
        } catch (err) { /* Form nicht verstanden: die runde Ecke des Designs bleibt */ }
      }
    }
    return out.join('\n');
  }

  const fallback = (text) => {
    const plain = text.replace(/\/\*[\s\S]*?\*\//g, ' ');
    if (!/(border|corner)-shape\s*:/i.test(plain) || !needed()) return text;
    try { return `${text}\n${convert(plain)}`; } catch (err) { console.error('shapes', err); return text; }
  };
  fallback.needed = needed;
  return fallback;
})();
