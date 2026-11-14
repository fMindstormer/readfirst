/* Fit the memory of words being learned (MEMORY in app/engine.js) to what readers did, from the
 * files the app's "Back up progress" saves (they hold every word's events).
 *
 *   node app/fit_memory.js backup.json [more.json ...] [--fit h0,passive,lapse] [--tap-rate 1]
 *
 * Each time a page showed a word being learned with its meaning hidden, the reader tapped it
 * (forgot it) or not; each review card was remembered or forgotten. Replaying a word's earlier
 * events gives its recall r there, and the model's chance of forgetting is 1 - r, times the tap
 * rate on a page (a reader who forgets may read on without tapping; a card always asks), kept
 * within [SLIP, 1 - SLIP]. The numbers in --fit are chosen by maximum likelihood (Nelder-Mead on
 * log or logit scales), with 95% ranges from the curvature there; the others stay the app's.
 * Taps are only seen when the meaning is hidden, which the app decided from earlier events, so
 * this choice does not bias the fit. app/test/check_fit.js checks that it recovers known numbers
 * from simulated readers.
 */
const fs = require("fs");
const R = require("./engine.js");

const SLIP = 0.01;
const SCALE = {h0: "log", passive: "log", base: "log", boost: "log", lapse: "logit", tap: "logit"};
const OBSERVED = {s: 0, t: 1, r: 0, f: 1};               // 1: forgotten
const to = (k, v) => SCALE[k] === "log" ? Math.log(v) : Math.log(v / (1 - v));
const from = (k, x) => SCALE[k] === "log" ? Math.exp(x) : 1 / (1 + Math.exp(-x));

/** Every observation in the event logs, replayed with numbers M: [chance of forgetting, forgotten, kind]. */
function observations(logs, M, tap = 1) {
  const out = [];
  for (const events of logs) for (const evs of Object.values(events)) {
    let m;
    for (const e of evs) {
      const p = parseInt(e, 10), c = e[e.length - 1];
      if (m && p >= m.t && c in OBSERVED) {
        const q = (c === "s" || c === "t" ? tap : 1) * (1 - R.recall(m, p));
        out.push([Math.min(1 - SLIP, Math.max(SLIP, q)), OBSERVED[c], c === "s" || c === "t" ? "page" : "card"]);
      }
      m = R.remember(m, p, c, M);
    }
  }
  return out;
}
const logLik = (logs, M, tap) => observations(logs, M, tap).reduce((a, [q, y]) => a + Math.log(y ? q : 1 - q), 0);

function nelderMead(f, x0, step = 0.5, iters = 600) {
  const n = x0.length;
  let pts = [x0, ...x0.map((_, i) => x0.map((v, j) => v + (i === j ? step : 0)))].map(x => [x, f(x)]);
  for (let it = 0; it < iters; it++) {
    pts.sort((a, b) => a[1] - b[1]);
    if (pts[n][1] - pts[0][1] < 1e-9) break;
    const c = Array(n).fill(0);
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) c[j] += pts[i][0][j] / n;
    const at = t => c.map((v, j) => v + t * (pts[n][0][j] - v)), test = t => { const x = at(t); return [x, f(x)]; };
    const refl = test(-1);
    if (refl[1] < pts[0][1]) { const exp = test(-2); pts[n] = exp[1] < refl[1] ? exp : refl; continue; }
    if (refl[1] < pts[n - 1][1]) { pts[n] = refl; continue; }
    const con = refl[1] < pts[n][1] ? test(-0.5) : test(0.5);
    if (con[1] < Math.min(refl[1], pts[n][1])) { pts[n] = con; continue; }
    pts = pts.map(([x], i) => i === 0 ? pts[0] : (y => [y, f(y)])(x.map((v, j) => pts[0][0][j] + 0.5 * (v - pts[0][0][j]))));
  }
  pts.sort((a, b) => a[1] - b[1]);
  return pts[0];
}

function invert(A) {                                     // Gauss-Jordan; null if singular
  const n = A.length, M = A.map((r, i) => [...r, ...r.map((_, j) => +(i === j))]);
  for (let i = 0; i < n; i++) {
    let p = i;
    for (let k = i + 1; k < n; k++) if (Math.abs(M[k][i]) > Math.abs(M[p][i])) p = k;
    if (Math.abs(M[p][i]) < 1e-12) return null;
    [M[i], M[p]] = [M[p], M[i]];
    const d = M[i][i];
    for (let j = 0; j < 2 * n; j++) M[i][j] /= d;
    for (let k = 0; k < n; k++) if (k !== i) { const f = M[k][i]; for (let j = 0; j < 2 * n; j++) M[k][j] -= f * M[i][j]; }
  }
  return M.map(r => r.slice(n));
}

/** Maximum-likelihood numbers for the keys in `fit`, the rest from `base` (and the tap rate
 * `tap`, fitted if "tap" is in `fit`). Returns {M, tap, est: {key: [value, low, high]}, ll}. */
function fit(logs, keys = ["h0", "passive", "lapse"], base = R.MEMORY, tap = 1) {
  const start = keys.map(k => to(k, k === "tap" ? (tap < 1 ? tap : 0.9) : base[k]));
  const numbers = x => {
    const M = {...base}, out = {M, tap};
    keys.forEach((k, i) => { if (k === "tap") out.tap = from(k, x[i]); else M[k] = from(k, x[i]); });
    return out;
  };
  const f = x => { const {M, tap: t} = numbers(x); return -logLik(logs, M, t); };
  let [x, fx] = nelderMead(f, start);
  [x, fx] = nelderMead(f, x, 0.1);                        // restart, in case the simplex collapsed early
  const e = 1e-3, H = keys.map(() => keys.map(() => 0));
  for (let i = 0; i < keys.length; i++) for (let j = i; j < keys.length; j++) {
    const g = (a, b) => f(x.map((v, k) => v + (k === i ? a : 0) + (k === j ? b : 0)));
    H[i][j] = H[j][i] = (g(e, e) - g(e, -e) - g(-e, e) + g(-e, -e)) / (4 * e * e);
  }
  const C = invert(H), est = {};
  keys.forEach((k, i) => {
    const se = C && C[i][i] > 0 ? Math.sqrt(C[i][i]) : Infinity;
    est[k] = [from(k, x[i]), from(k, x[i] - 1.96 * se), from(k, x[i] + 1.96 * se)];
  });
  return {...numbers(x), est, ll: -fx};
}

/** Observed against predicted: per band of predicted recall, the share not forgotten. */
function calibration(obs) {
  const bands = [0, 0.5, 0.7, 0.8, 0.9, 0.95, 1.0001].map((a, i, B) => i ? [B[i - 1], a] : null).filter(Boolean);
  return bands.map(([a, b]) => {
    const inside = obs.filter(([q]) => 1 - q >= a && 1 - q < b);
    return {band: [a, Math.min(b, 1)], n: inside.length, predicted: inside.reduce((s, [q]) => s + 1 - q, 0) / (inside.length || 1),
            observed: inside.reduce((s, [, y]) => s + 1 - y, 0) / (inside.length || 1)};
  });
}

function main(argv) {
  const files = [], opt = {fit: "h0,passive,lapse", "tap-rate": "1"};
  for (let i = 0; i < argv.length; i++) if (argv[i].startsWith("--")) opt[argv[i].slice(2)] = argv[++i]; else files.push(argv[i]);
  if (!files.length) { console.log("usage: node app/fit_memory.js backup.json [more.json ...] [--fit h0,passive,lapse] [--tap-rate 1]"); process.exit(2); }
  const keys = opt.fit.split(",").filter(Boolean), unknown = keys.filter(k => !(k in SCALE));
  if (unknown.length) { console.log(`can't fit ${unknown.join(", ")}; choose from ${Object.keys(SCALE).join(", ")}`); process.exit(2); }
  const logs = files.map(f => {
    const data = JSON.parse(fs.readFileSync(f, "utf8")), st = data.state || data;
    if (!st.events) { console.log(`${f}: no events (saved before the app kept them)`); process.exit(1); }
    const evs = Object.values(st.events).flat();
    console.log(`${f}: ${st.title || "?"}, ${Object.keys(st.intro || {}).length} words introduced, read to page ${Math.max(0, ...evs.map(e => parseInt(e, 10))) + 1}`);
    return st.events;
  });
  const tap = +opt["tap-rate"], obs = observations(logs, R.MEMORY, tap);
  const pages = obs.filter(o => o[2] === "page"), cards = obs.filter(o => o[2] === "card");
  const n = a => a.toLocaleString("en-US");
  console.log(`\n${n(obs.length)} observations: ${n(pages.length)} meetings with the meaning hidden (tapped ${n(pages.filter(o => o[1]).length)}), `
    + `${n(cards.length)} review cards (forgotten ${n(cards.filter(o => o[1]).length)})`);
  if (keys.includes("tap") && !cards.length) console.log("note: without review cards, the tap rate and forgetting can't be told apart");
  if (pages.filter(o => o[1]).length + cards.filter(o => o[1]).length < 30) console.log("note: fewer than 30 lapses; the ranges below will be wide");
  const res = fit(logs, keys, R.MEMORY, tap), ll0 = logLik(logs, R.MEMORY, tap);
  console.log(`log-likelihood: the app's numbers ${ll0.toFixed(1)}, fitted ${res.ll.toFixed(1)}\n`);
  console.log("          app     fitted   95% range");
  for (const k of [...Object.keys(SCALE)]) {
    const app = k === "tap" ? tap : R.MEMORY[k], e = res.est[k], f3 = v => (Number.isFinite(v) ? +v.toPrecision(3) : v).toString();
    console.log(`  ${k.padEnd(8)}${f3(app).padStart(5)}  ${e ? f3(e[0]).padStart(8) + "   " + f3(e[1]) + " to " + f3(e[2]) : "       (kept)"}`);
  }
  for (const [label, M, t] of [["the app's numbers", R.MEMORY, tap], ["fitted", res.M, res.tap]]) {
    console.log(`\nremembered, by predicted recall, with ${label}:`);
    for (const b of calibration(observations(logs, M, t))) if (b.n)
      console.log(`  ${b.band.map(x => x.toFixed(2)).join("-")}: ${String(b.n).padStart(5)} observations, predicted ${(100 * b.predicted).toFixed(0)}%, observed ${(100 * b.observed).toFixed(0)}%`);
  }
  const out = Object.fromEntries(Object.entries(res.M).map(([k, v]) => [k, +v.toPrecision(3)]));
  console.log(`\nfor app/engine.js:\n  const MEMORY = ${JSON.stringify(out).replace(/"/g, "").replace(/,/g, ", ").replace(/:/g, ": ")};`);
}

module.exports = {observations, logLik, fit, calibration};
if (require.main === module) main(process.argv.slice(2));
