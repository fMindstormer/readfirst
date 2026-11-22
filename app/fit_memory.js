/* Fit the memory of words being learned (MEMORY in app/engine.js) to what readers did, from the
 * files the app's "Back up progress" saves (they hold every word's events).
 *
 *   node app/fit_memory.js backup.json [more.json ...] [--fit h0,passive,lapse] [--tap-rate 1]
 *
 * The likelihood and the fit are the engine's (fitMemory in app/engine.js, which the app also runs
 * as it reads): the numbers in --fit are chosen by maximum likelihood (Nelder-Mead on log or logit
 * scales), with 95% ranges from the curvature there; the others stay the app's.
 * app/test/check_fit.js checks that it recovers known numbers from simulated readers.
 */
const fs = require("fs");
const R = require("./engine.js");

const {memoryObservations: observations, memoryLogLik: logLik, fitMemory: fit, memoryCalibration: calibration} = R;
const SCALES = {h0: 1, passive: 1, base: 1, boost: 1, lapse: 1, tap: 1};    // the numbers it can fit

function main(argv) {
  const files = [], opt = {fit: "h0,passive,lapse", "tap-rate": "1"};
  for (let i = 0; i < argv.length; i++) if (argv[i].startsWith("--")) opt[argv[i].slice(2)] = argv[++i]; else files.push(argv[i]);
  if (!files.length) { console.log("usage: node app/fit_memory.js backup.json [more.json ...] [--fit h0,passive,lapse] [--tap-rate 1]"); process.exit(2); }
  const keys = opt.fit.split(",").filter(Boolean), unknown = keys.filter(k => !(k in SCALES));
  if (unknown.length) { console.log(`can't fit ${unknown.join(", ")}; choose from ${Object.keys(SCALES).join(", ")}`); process.exit(2); }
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
  for (const k of [...Object.keys(SCALES)]) {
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
