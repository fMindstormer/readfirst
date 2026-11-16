/* Invariants of reading pages and in-context introductions, on the four sample books.
 *   node app/test/check_pages.js
 */
const fs = require("fs"), path = require("path");
const R = require("../engine.js");
const APP = path.join(__dirname, "..");
const BOOKS = {es: "es-marianela.txt", fr: "fr-candide.txt", de: "de-die-verwandlung.txt", en: "en-alice.txt"};
let failed = 0;
const check = (ok, msg) => { if (!ok) { failed++; console.log("  FAIL " + msg); } };
for (const [lang, file] of Object.entries(BOOKS)) {
  const Lg = R.loadLanguage(JSON.parse(fs.readFileSync(path.join(APP, "data", `${lang}.json`), "utf8")));
  const doc = R.analyze(R.paragraphsFromText(fs.readFileSync(path.join(APP, "..", "books", file), "utf8")), Lg);
  const pages = R.pagesOf(doc, 220);
  // every sentence of the story on exactly one page, in order
  const order = [];
  for (const pg of pages) for (const [pi, a, b] of pg.pieces) for (let k = a; k < b; k++) order.push(pi * 100000 + k);
  const want = [];
  for (let pi = doc.start; pi < doc.paragraphs.length; pi++) doc.paragraphs[pi].sentences.forEach((_, k) => want.push(pi * 100000 + k));
  check(JSON.stringify(order) === JSON.stringify(want), `${file}: pages do not cover the story exactly once`);
  const sizes = pages.map(p => p.tokens).sort((a, b) => a - b);
  const longest = Math.max(...pages.map(pg => Math.max(...[...R.pageSentences(doc, pg)].map(s => s.tokens.length))));
  check(sizes[sizes.length - 1] <= 1.6 * 220 + longest, `${file}: a page of ${sizes[sizes.length - 1]} words`);
  // introductions
  for (const [label, n] of [["zero", 0], ["1,000 words", 1000]]) {
    const lemmas = new Set();
    for (const p of doc.paragraphs) for (const s of p.sentences) for (const t of s.tokens) if (t.key !== null) lemmas.add(t.key);
    const known = new Set(R.rankedLemmas(Lg, [...lemmas].sort()).slice(0, n).filter(k => !k.startsWith("\0")));
    const {units, occ} = R.storyUnits(doc, known);
    const learned = R.rentOrBuyRule(units, occ, 6, 2);
    const met = new Set(), intro = R.introducer(doc, pages, learned, w => known.has(w) || met.has(w), 8);
    let maxNew = 0, total = 0;
    const atApp = new Map();
    pages.forEach((pg, p) => {
      const fresh = intro(p);
      maxNew = Math.max(maxNew, fresh.length);
      const onPage = new Set([...R.pageSentences(doc, pg)].flatMap(s => R.wordsOf(s)));
      check(fresh.every(w => onPage.has(w) && !met.has(w) && !known.has(w)), `${file}: page ${p} introduces a word it lacks or one already met`);
      fresh.forEach(w => { met.add(w); atApp.set(w, p); }); total += fresh.length;
    });
    const sim = R.simulate(doc, pages, learned, known, 8), sum = (a, k) => a.reduce((s, x) => s + x[k], 0);
    check(sum(sim, "introduced") === total, `${file}: simulation and page walk disagree`);
    // without forgetting, the plan needs no more hints than the greedy
    const hints = sum(R.simulate(doc, pages, learned, known, 8, 0, new Set(), {memory: null}), "hinted");
    const greedySim = R.simulate(doc, pages, learned, known, 8, 0, new Set(), {greedy: true}), greedy = sum(greedySim, "hinted");
    check(hints <= greedy, `${file}: the plan needs more hints (${hints}) than the greedy (${greedy})`);
    // with forgetting: what each word costs after its introduction, two ways (afterIntroduction on
    // its pages, simulate page by page), and the whole-book plan with forgetting is the best of the
    // three plans on what it maximises
    const counts = R.pageCounts(doc, pages), occOf = new Map();
    counts.forEach((m, p) => { for (const [w, c] of m) if (learned.has(w) && !known.has(w)) { if (!occOf.has(w)) occOf.set(w, []); occOf.get(w).push([p, c]); } });
    const objective = at => {
      let v = 0, after = 0;
      for (const [w, p] of at) {
        const o = occOf.get(w), i = o.findIndex(([q]) => q === p), a = R.afterIntroduction(o, i, R.MEMORY);
        v += o.slice(i).reduce((s, [, c]) => s + c, 0) - a.shown - a.taps; after += a.shown + a.taps;
      }
      return {v, after};
    };
    const greedyAt = new Map(), metG = new Set(), rem = R.occurrencesFrom(doc, pages, 0);
    pages.forEach((pg, p) => {
      for (const w of R.introductionsOn(doc, pg, learned, w => known.has(w) || metG.has(w), 8, rem)) { metG.add(w); greedyAt.set(w, p); }
      for (const s of R.pageSentences(doc, pg)) for (const w of R.wordsOf(s)) rem.set(w, rem.get(w) - 1);
    });
    const plans = {once: R.introductionPlan(doc, pages, learned, w => known.has(w), 8, 0, Infinity, null),
                   forget: R.introductionPlan(doc, pages, learned, w => known.has(w), 8, 0, Infinity)};
    const app = objective(atApp), ob = {once: objective(plans.once), forget: objective(plans.forget), greedy: objective(greedyAt)};
    check(Math.abs(app.after - sum(sim, "shown") - sum(sim, "taps")) < 1e-6, `${file}: forgetting costs ${app.after} by word, ${sum(sim, "shown") + sum(sim, "taps")} by page`);
    check(ob.forget.v >= ob.once.v - plans.forget.size / 1000 && ob.forget.v >= ob.greedy.v - plans.forget.size / 1000,
          `${file}: the plan with forgetting saves ${ob.forget.v.toFixed(1)}, without ${ob.once.v.toFixed(1)}, greedy ${ob.greedy.v.toFixed(1)}`);
    const cost = a => Math.round(sum(a, "hinted") + sum(a, "shown") + sum(a, "taps"));
    const missed = [...learned].filter(w => !met.has(w) && !known.has(w)).length;
    const q = i => sim[Math.min(sim.length - 1, i)].known;
    console.log(`${file} from ${label}: ${pages.length} pages (median ${sizes[sizes.length >> 1]} words), at most ${maxNew} new words a page, `
      + `${total} introduced of ${learned.size} worth learning (${missed} never get a free slot), ${hints} hints without forgetting (greedy ${greedy}); `
      + `with forgetting, hints + meanings shown again + taps ${cost(sim)} (plan without forgetting ${cost(R.simulate(doc, pages, learned, known, 8, 0, new Set(), {memory: null, judge: R.MEMORY}))}, greedy ${cost(greedySim)}); words known: `
      + `page 1 ${(100 * q(0)).toFixed(0)}%, page 20 ${(100 * q(19)).toFixed(0)}%, middle ${(100 * q(sim.length >> 1)).toFixed(0)}%, end ${(100 * q(sim.length - 1)).toFixed(0)}%`);
    check(maxNew <= 8, `${file}: more than 8 new words on a page`);
  }
}
// assignPages is exact: random small instances against every assignment
let seed = 1;
const rand = n => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed % n; };
for (let trial = 0; trial < 300; trial++) {
  const nPages = 1 + rand(4), cap = 1 + rand(2);
  const caps = trial % 2 ? Array.from({length: nPages}, () => 1 + rand(3)) : Array(nPages).fill(cap);
  const gains = Array.from({length: 1 + rand(6)}, () => [...new Set(Array.from({length: rand(4)}, () => rand(nPages)))].map(p => [p, 1 + rand(9)]));
  let best = -1;
  const walk = (i, used, sum) => {
    if (i === gains.length) { best = Math.max(best, sum); return; }
    walk(i + 1, used, sum);
    for (const [p, g] of gains[i]) if (used[p] < caps[p]) { used[p]++; walk(i + 1, used, sum + g); used[p]--; }
  };
  walk(0, Array(nPages).fill(0), 0);
  const at = R.assignPages(gains, nPages, trial % 2 ? caps : cap), used = Array(nPages).fill(0);
  let sum = 0;
  at.forEach((p, i) => { if (p >= 0) { used[p]++; sum += gains[i].find(([q]) => q === p)[1]; } });
  check(sum === best && used.every((u, p) => u <= caps[p]), `assignPages: gain ${sum}, best ${best} (trial ${trial})`);
}
// memory of words being learned: recall fades with pages; a success lengthens the half-life, more
// when recall was less likely and more on a card than in the text; a lapse shortens it
{
  const M = R.MEMORY, m = R.remember(undefined, 10, "i");
  check(R.recall(m, 10) === 1 && R.recall(m, 10 + M.h0) === 0.5 && R.recall(m, 5) === 1 && R.recall(undefined, 10) === 0, "recall");
  check(R.remember(undefined, 3, "s") === undefined && R.remember(m, 4, "s") === m, "events before the introduction count");
  const after = (p, code) => R.remember(m, p, code).h;
  check(after(12, "s") > M.h0 && after(16, "s") > after(12, "s") && after(16, "r") > after(16, "s"), "a success lengthens the half-life");
  check(after(12, "t") < M.h0 && after(12, "f") >= M.hMin && after(12, "h") === M.h0 && R.remember(m, 13, "h").t === 13, "a lapse or a shown meaning");
  const evs = ["10i", "12s", "20h", "21t", "30r"];
  let fold;
  for (const e of evs) fold = R.remember(fold, parseInt(e, 10), e.slice(-1));
  const mem = R.memoryOf({w: evs, looked: ["5l"], before: ["-1i", "0s"]});
  check(JSON.stringify(mem.get("w")) === JSON.stringify(fold) && !mem.has("looked") && mem.get("before").t === 0, "memoryOf");
}
// Chinese: sentences, chapter headings, words (classical: single characters and a few compounds;
// modern: the longest words first), traditional characters read as simplified
{
  const zh = JSON.parse(fs.readFileSync(path.join(APP, "data", "zh.json"), "utf8"));
  const lzh = R.loadLanguage(zh, "lzh"), modern = R.loadLanguage(zh, "zh");
  const words = (s, Lg) => R.tokenSpans(s, Lg.lang, Lg).map(([t]) => t).join("|");
  check(words("道可道，非常道", lzh) === "道|可|道|非|常|道", `classical words: ${words("道可道，非常道", lzh)}`);
  check(words("是以圣人处无为之事", lzh) === "是以|圣人|处|无为|之|事", `classical compounds: ${words("是以圣人处无为之事", lzh)}`);
  check(words("我们非常喜欢中国", modern) === "我们|非常|喜欢|中国", `modern words: ${words("我们非常喜欢中国", modern)}`);
  check(JSON.stringify(R.splitParagraph("天下皆知美之为美。故有无相生！可乎？", "lzh")) === JSON.stringify(["天下皆知美之为美。", "故有无相生！", "可乎？"]), "Chinese sentences");
  const doc = R.analyze(R.paragraphsFromText("道德經\n\n第一章\n\n" + "聖人無為，萬物作焉而不辭。".repeat(6) + "\n\n第二章\n\n天下皆知。"), lzh);
  check(doc.paragraphs.filter(p => p.heading).length === 2 && doc.start === 1, "Chinese chapter headings and where the text starts");
  const keys = doc.paragraphs[2].sentences[0].tokens.map(t => t.key).join("|");
  check(keys === "圣人|无为|万物|作|焉|而|不|辞", `traditional characters as simplified: ${keys}`);
  check(doc.names.size === 0 && R.glossOf(lzh, "道", []).startsWith("dào · the Way") && R.glossOf(modern, "道", []).startsWith("dào · road"), "Chinese names and meanings");
}
console.log(failed ? `${failed} failed` : "all page checks pass");
process.exit(failed ? 1 : 0);
