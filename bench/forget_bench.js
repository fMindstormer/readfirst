/* Introductions on pages when words are forgotten: plans with and without forgetting, judged by
 * memories that forget as the app assumes, faster and slower, at 8 new words a page.
 *   python app/build_data.py && node bench/forget_bench.js      -> bench/forget_results.json
 *
 * A plan's cost is what the reader meets while reading: hints for words not yet introduced (or never),
 * meanings shown again for words introduced but forgotten, and expected taps on words whose meaning is
 * hidden (1 - recall), all along the path each word's memory takes if the reader never taps
 * (simulate). Plans: the greedy (introductionsOn), the exact whole-book plan without forgetting
 * (introductionPlan, memory null) and with it (the app's numbers, R.MEMORY), and the app's rolling
 * plan with forgetting (introducer: the whole book when small, else 60 pages ahead).
 */
const fs = require("fs"), path = require("path");
const R = require("../app/engine.js");
const ROOT = path.join(__dirname, "..");
const BOOKS = ["es-marianela", "fr-candide", "de-die-verwandlung", "en-alice", "en-emma", "es-don-quijote"];
const JUDGES = {app: R.MEMORY, faster: {...R.MEMORY, h0: 3, passive: 0.15}, slower: {...R.MEMORY, h0: 12, passive: 0.6}};
const K = 8, rows = [];

for (const book of BOOKS) {
  const Lg = R.loadLanguage(JSON.parse(fs.readFileSync(path.join(ROOT, "app", "data", `${book.slice(0, 2)}.json`), "utf8")));
  const doc = R.analyze(R.paragraphsFromText(fs.readFileSync(path.join(ROOT, "books", `${book}.txt`), "utf8")), Lg);
  const pages = R.pagesOf(doc, 220), lemmas = new Set();
  for (const p of doc.paragraphs) for (const s of p.sentences) for (const t of s.tokens) if (t.key !== null) lemmas.add(t.key);
  for (const known of [0, 1000]) {
    const kn = new Set(R.rankedLemmas(Lg, [...lemmas].sort()).slice(0, known).filter(k => !k.startsWith("\0")));
    const {units, occ} = R.storyUnits(doc, kn);
    const learned = R.rentOrBuyRule(units, occ, 6, 2);
    const plans = {greedy: {greedy: true}, once: {horizon: Infinity, memory: null}, forget: {horizon: Infinity}, app: {}};
    const row = {book, known, pages: pages.length, perPage: K};
    for (const [name, opts] of Object.entries(plans)) {
      row[name] = {};
      for (const [judge, M] of Object.entries(JUDGES)) {
        const t = process.hrtime.bigint();
        const sim = R.simulate(doc, pages, learned, kn, K, 0, new Set(), {...opts, judge: M});
        const ms = Number(process.hrtime.bigint() - t) / 1e6, sum = k => sim.reduce((a, x) => a + x[k], 0);
        row[name][judge] = {hints: sum("hinted"), shown: sum("shown"), taps: Math.round(sum("taps")), introduced: sum("introduced"),
                            total: Math.round(sum("hinted") + sum("shown") + sum("taps")), ms: Math.round(ms)};
      }
    }
    rows.push(row);
    const pct = (a, b) => `${a < b ? "" : "+"}${(100 * (a - b) / b).toFixed(1)}%`;
    console.log(`${book} from ${known}: ${pages.length} pages; with forgetting against without, judged by memory as the app assumes `
      + `${pct(row.forget.app.total, row.once.app.total)}, faster ${pct(row.forget.faster.total, row.once.faster.total)}, `
      + `slower ${pct(row.forget.slower.total, row.once.slower.total)}; the app's rolling plan ${pct(row.app.app.total, row.once.app.total)} `
      + `(${row.app.app.ms} ms, the whole book simulated)`);
  }
}
fs.writeFileSync(path.join(__dirname, "forget_results.json"), JSON.stringify(rows, null, 1) + "\n");
