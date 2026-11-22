/* app/fit_memory.js recovers known memory numbers from simulated readers.
 *   node app/test/check_fit.js
 *
 * A simulated reader reads a sample book from 1,000 known words. The app decides what to show
 * from its own numbers (R.MEMORY), as it does for a real reader: new words, meanings shown again,
 * meanings hidden. The reader's memory follows other numbers, and on each page with a word's
 * meaning hidden they tap it with probability tap x (1 - their recall). Some readers also review
 * the app's cards every 10 pages and answer them the same way. The fit must find the reader's
 * numbers within its 95% ranges (allowing one miss in 20); it prints how wide the ranges are, which
 * is how much one book of reading pins them down.
 */
const fs = require("fs"), path = require("path");
const R = require("../engine.js"), F = require("../fit_memory.js");
const ROOT = path.join(__dirname, "..", "..");

function rng(seed) {                                     // mulberry32
  return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
}

function book(lang, file) {
  const Lg = R.loadLanguage(JSON.parse(fs.readFileSync(path.join(ROOT, "app", "data", `${lang}.json`), "utf8")));
  const doc = R.analyze(R.paragraphsFromText(fs.readFileSync(path.join(ROOT, "books", file), "utf8")), Lg);
  const pages = R.pagesOf(doc, 220), lemmas = new Set();
  for (const p of doc.paragraphs) for (const s of p.sentences) for (const t of s.tokens) if (t.key !== null) lemmas.add(t.key);
  const known = new Set(R.rankedLemmas(Lg, [...lemmas].sort()).slice(0, 1000).filter(k => !k.startsWith("\0")));
  const {units, occ} = R.storyUnits(doc, known);
  return {doc, pages, known, learned: R.rentOrBuyRule(units, occ, 6, 2)};
}

/** A reader's events, as the app would log them. */
function read({doc, pages, known, learned}, M, tap, seed, cards) {
  const rand = rng(seed), events = {}, app = new Map(), mind = new Map(), introduced = new Map();
  const counts = R.pageCounts(doc, pages);
  const log = (p, w, c) => {
    (events[w] = events[w] || []).push(`${p}${c}`);
    app.set(w, R.remember(app.get(w), p, c)); mind.set(w, R.remember(mind.get(w), p, c, M));
  };
  const intro = R.introducer(doc, pages, learned, w => known.has(w) || introduced.has(w), 8);
  for (let p = 0; p < pages.length; p++) {
    for (const w of intro(p)) { introduced.set(w, p); log(p, w, "i"); }
    const seen = new Set();
    for (const s of R.pageSentences(doc, pages[p])) for (const w of R.wordsOf(s)) {
      if (seen.has(w) || !introduced.has(w) || introduced.get(w) === p) continue;
      seen.add(w);
      if (R.recall(app.get(w), p) < R.MEMORY.show) log(p, w, "h");
      else log(p, w, rand() < tap * (1 - R.recall(mind.get(w), p)) ? "t" : "s");
    }
    if (cards && p % 10 === 9) {                         // the app's cards: forgotten, not coming back within 20 pages
      const soon = new Set();
      for (let q = p; q < Math.min(pages.length, p + 20); q++) for (const w of counts[q].keys()) soon.add(w);
      const due = [...introduced.keys()].filter(w => introduced.get(w) < p && !soon.has(w) && R.recall(app.get(w), p) < R.MEMORY.show).slice(0, 20);
      for (const w of due) log(p, w, rand() < 1 - R.recall(mind.get(w), p) ? "f" : "r");
    }
  }
  return events;
}

let failed = 0, inside = 0, total = 0;
const check = (ok, msg) => { if (!ok) { failed++; console.log("  FAIL " + msg); } };
const READERS = [
  {label: "forgets faster than the app assumes", M: {...R.MEMORY, h0: 3.5, passive: 0.15, lapse: 0.3}, tap: 1},
  {label: "forgets slower", M: {...R.MEMORY, h0: 10, passive: 0.5, lapse: 0.5}, tap: 1},
  {label: "as the app assumes", M: R.MEMORY, tap: 1},
  {label: "forgets slower, taps 70% of lapses, reviews cards", M: {...R.MEMORY, h0: 10, passive: 0.5, lapse: 0.5}, tap: 0.7, cards: true, fit: ["h0", "passive", "lapse", "tap"]},
];
for (const [lang, file] of [["en", "en-alice.txt"], ["es", "es-marianela.txt"]]) {
  const b = book(lang, file);
  console.log(`== ${file} from 1,000 words, ${b.pages.length} pages`);
  READERS.forEach((rd, i) => {
    const events = read(b, rd.M, rd.tap, 7 + i, rd.cards), keys = rd.fit || ["h0", "passive", "lapse"];
    const obs = F.observations([events], rd.M, rd.tap), lapses = obs.filter(o => o[1]).length;
    const res = F.fit([events], keys, R.MEMORY, rd.cards ? 0.9 : 1);
    const parts = keys.map(k => {
      const [v, lo, hi] = res.est[k], truth = k === "tap" ? rd.tap : rd.M[k];
      total++; if (lo <= truth && truth <= hi) inside++;
      return `${k} ${truth} -> ${+v.toPrecision(3)} (${+lo.toPrecision(2)} to ${+hi.toPrecision(2)})`;
    });
    console.log(`  ${rd.label}: ${obs.length} observations, ${lapses} lapses\n    ${parts.join(", ")}`);
    check(res.ll >= F.logLik([events], rd.M, rd.tap) - 1e-6, `${file}, ${rd.label}: the fit is less likely than the truth`);
  });
}
console.log(`${inside} of ${total} true numbers inside their 95% range`);
// the app's own fit: nothing until there is enough to go on, then the reader's numbers, within bounds
{
  const b = book("en", "en-alice.txt"), M = {...R.MEMORY, h0: 3.5, passive: 0.15, lapse: 0.3}, events = read(b, M, 1, 99, false);
  const few = Object.fromEntries(Object.entries(events).slice(0, 30)), none = R.readerMemory([few]), res = R.readerMemory([events]);
  check(!none.ready && none.M === R.MEMORY, "the app fits with too little to go on");
  check(res.ready && Math.abs(res.M.h0 - M.h0) < 1.5 && res.M.hMin === R.MEMORY.hMin && res.calibration.length === res.before.length,
        `the app's fit: h0 ${res.M.h0.toFixed(2)} for ${M.h0}`);
  console.log(`the app's fit of a reader who forgets faster: h0 ${res.M.h0.toFixed(2)}, passive ${res.M.passive.toFixed(3)}, lapse ${res.M.lapse.toFixed(2)} (${res.n} observations)`);
}
check(inside >= total - Math.ceil(total / 20), "too many true numbers outside their 95% ranges");
console.log(failed ? `${failed} failed` : "all fit checks pass");
process.exit(failed ? 1 : 0);
