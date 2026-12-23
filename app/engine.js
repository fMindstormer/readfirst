/* Readfirst engine, in the browser and in Node: from a book to a course.
 *
 * A port of the Python package (readfirst/text.py, course.py, pack.py), checked against it by
 * app/test/check_engine.mjs. One difference: words to learn are chosen with the rule (learn every
 * word met `learnCost` times or more, then the most frequent word of any sentence that still needs
 * too many glosses) instead of the integer program, which costs 0-1.2% more words on the books
 * measured.
 */
(function (root) {
  "use strict";

  // ---------------------------------------------------------------- characters
  const L = "[\\p{L}\\p{Nl}\\p{No}]";                       // Python's [^\W\d_]
  const TOKEN = new RegExp(`${L}+(?:['’]${L}+)*`, "gu");
  const OPENERS = "¿¡«“\"'(—–-‘";
  const CLOSERS = "\"'»”’)]";
  const cls = s => "[" + [...s].map(c => ("\\]^-[".includes(c) ? "\\" + c : c)).join("") + "]";
  const SPLIT = new RegExp(`(?<=[.!?…])(${cls(CLOSERS)}*)\\s+(?=${cls(OPENERS)}*${L}(?<=[A-ZÀ-ÖØ-Þ]))`, "gu");
  const ABBREV = new Set(["mr", "mrs", "ms", "dr", "st", "sr", "sra", "srta", "dña", "d", "mme", "mlle", "m", "hr",
    "fr", "nr", "etc", "vs", "jr", "prof", "gen", "capt", "col", "lt", "rev", "hon", "z.b", "u.s", "no"]);
  const ELISION_FR = {l: "le", d: "de", j: "je", qu: "que", n: "ne", s: "se", c: "ce", m: "me", t: "te",
    jusqu: "jusque", lorsqu: "lorsque", puisqu: "puisque", quoiqu: "quoique", presqu: "presque", quelqu: "quelque", entr: "entre"};
  const NOT_NAMES = new Set(["I", "I'm", "I'll", "I've", "I'd", "OK", "O"]);
  const NOUN_CAPS = new Set(["de"]);
  const KEEP = {
    es: new Set("yo me mí conmigo tú te ti contigo usted ustedes él ella ello lo la le se sí consigo nosotros nosotras nos vosotros vosotras os ellos ellas los las les".split(" ")),
    fr: new Set("je me moi tu te toi il elle on le la lui se soi nous vous ils elles les leur eux en y".split(" ")),
    de: new Set("ich mich mir du dich dir er ihn ihm sie es sich wir uns ihr euch ihnen".split(" ")),
    en: new Set("i me you he him she her it we us they them".split(" ")),
  };
  const HEAD_WORD = /^(chapter|chapitre|cap[ií]tulo|kapitel|book|part|libro|parte|livre|teil|tome|acte?)(?![\p{L}\p{N}_])/iu;
  const CHAPTER_WORD = /^(chapter|chapitre|cap[ií]tulo|kapitel)(?![\p{L}\p{N}_])/iu;
  const ROMAN = /^([IVXLC]+)\.?(?:\s+(.*))?$/u;
  // Chinese: "zh" modern, "lzh" Classical (literary) Chinese
  const CJK = new Set(["zh", "lzh"]);
  const HAN = "\\p{Script=Han}";
  const HAN_TOKEN = new RegExp(`${HAN}+|${L}+(?:['’]${L}+)*`, "gu");
  const ZH_SENTENCE = /[^。！？；]+(?:[。！？；]+[」』”’）)]*|$)|[。！？；]+[」』”’）)]*/gu;
  const ZH_HEAD = /^第[〇零一二三四五六七八九十百千两0-9]+[章回卷篇节部](?:\s|$)/u;
  const CLITICS_ES = ["nos", "les", "los", "las", "me", "te", "se", "lo", "la", "le", "os"];
  const VERB_ES = /(ar|er|ir|ír|ando|iendo|yendo)$/u;

  // Python's str.islower / str.isupper: by the Unicode Lowercase and Uppercase properties
  const isLower = c => /\p{Lowercase}/u.test(c);
  const isUpperChar = c => /\p{Uppercase}/u.test(c);
  const isUpperStr = s => /\p{Uppercase}/u.test(s) && !/[\p{Lowercase}\p{Lt}]/u.test(s);
  const capitalize = s => { const a = [...s]; return a.length ? a[0].toUpperCase() + a.slice(1).join("").toLowerCase() : s; };
  const first = s => [...s][0] || "";
  const cmpStr = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const pyStrip = s => s.replace(/^\s+|\s+$/gu, "");

  const HORIZON = 60;                                      // pages introducer looks ahead in a large book
  const EXACT_ARCS = 10000;                                // word-page pairs up to which it plans the whole book
  const GAIN_SCALE = 1000;                                 // gains with forgetting, in thousandths of a gloss

  // ------------------------------------------------------------- language data
  /** Language data as exported by app/build_data.py; `lang` "lzh" reads the Chinese data as
   * Classical Chinese (its character ranking, classical senses first, split into single characters
   * and classical compounds). */
  function decode(table) {
    const forms = new Map();
    for (const line of table.split("\n")) {
      const tab = line.indexOf("\t");
      if (tab < 0) continue;
      const lemma = line.slice(0, tab);
      for (const code of line.slice(tab + 1).split("|")) {
        const k = parseInt(code[0], 36);
        forms.set(lemma.slice(0, k) + code.slice(1), lemma);
      }
    }
    return forms;
  }
  function loadLanguage(data, lang = data.lang) {
    const forms = decode(data.lemmas);
    const known = new Set(data.known ? data.known.split("\n") : []);
    const ruled = new Set(data.ruled ? data.ruled.split("\n") : []);
    const out = {lang, forms, known, ruled, freq: data.freq ? data.freq.split("\n") : [], gloss: data.gloss || {},
                 source: data.source || "", also: decode(data.also || ""), phrases: phraseIndex(data.phrases || {}, lang),
                 tagger: data.tagger && data.tagger.next ? data.tagger : null, listed: new Map(), options: new Map(), scores: new Map(), read: new WeakMap()};
    if (CJK.has(lang)) {                                     // the words text may be split into, in both scripts
      const classical = lang === "lzh", words = new Set((classical ? data.compounds : data.words || "").split("\n").filter(Boolean));
      for (const [t, simp] of forms) if (words.has(simp)) words.add(t);
      out.words = words;
      out.longest = Math.max(1, ...[...words].map(w => [...w].length));
      if (classical) { out.freq = (data.freqClassical || "").split("\n"); out.gloss = {...out.gloss, ...(data.classical || {})}; }
    }
    return out;
  }

  function lemmaOf(L, w) {
    const r = L.forms.get(w);
    return r === undefined ? w : r;
  }
  // simplemma.is_known: in its dictionary (forms it lemmatizes by rule are not)
  const isKnown = (L, w) => (L.forms.has(w) && !L.ruled.has(w)) || L.known.has(w);

  function splitClitics(L, word) {
    let w = word.toLowerCase();
    if (isKnown(L, w)) return null;
    const found = [];
    for (let round = 0; round < 2; round++) {
      let hit = false;
      for (const c of CLITICS_ES) {
        if (w.endsWith(c) && w.length - c.length >= 3) {
          const stem = w.slice(0, -c.length).replace(/[áéíóú]/g, ch => "aeiou"["áéíóú".indexOf(ch)]);
          found.unshift(c);
          w = w.slice(0, -c.length);
          if (VERB_ES.test(stem) && isKnown(L, stem)) return [stem, found.slice()];
          hit = true;
          break;
        }
      }
      if (!hit) break;
    }
    return null;
  }

  // ------------------------------------------------------------------- text
  function stripGutenberg(text) {
    let m = /\*\*\*\s*START OF (THE|THIS) PROJECT GUTENBERG[^\n]*\n/.exec(text);
    if (m) text = text.slice(m.index + m[0].length);
    m = /\*\*\*\s*END OF (THE|THIS) PROJECT GUTENBERG|^End of (the )?Project Gutenberg/m.exec(text);
    if (m) text = text.slice(0, m.index);
    return text;
  }

  function splitParagraph(para, lang) {
    if (CJK.has(lang)) return (para.match(ZH_SENTENCE) || []).map(pyStrip).filter(s => s);
    const out = [];
    if (para) {
      let start = 0;
      SPLIT.lastIndex = 0;
      let m;
      while ((m = SPLIT.exec(para)) !== null) {
        if (m[0].length === 0) { SPLIT.lastIndex++; continue; }
        const before = para.slice(start, m.index);
        const last = /([\p{L}\p{N}_]+)\.$/u.exec(before);
        if (last && (ABBREV.has(last[1].toLowerCase()) || ([...last[1]].length === 1 && isUpperStr(last[1])))) continue;
        out.push(pyStrip(para.slice(start, m.index + m[1].length)));
        start = m.index + m[0].length;
      }
      out.push(pyStrip(para.slice(start)));
    }
    return out.filter(s => s);
  }

  /** Chinese characters as words, longest first from the left (forward maximum matching), else one character each. */
  function segment(run, words, longest) {
    const cs = [...run], out = [];
    for (let i = 0; i < cs.length;) {
      let n = Math.min(longest, cs.length - i);
      while (n > 1 && !words.has(cs.slice(i, i + n).join(""))) n--;
      out.push(cs.slice(i, i + n).join(""));
      i += n;
    }
    return out;
  }

  /** Tokens with their spans (in UTF-16 units of the sentence); French elisions split after the
   * apostrophe; Chinese split into words (segment, with the words `Lg` lists). */
  function tokenSpans(sentence, lang, Lg = null) {
    const out = [];
    if (CJK.has(lang)) {
      HAN_TOKEN.lastIndex = 0;
      let m;
      while ((m = HAN_TOKEN.exec(sentence)) !== null) {
        if (!new RegExp(`^${HAN}`, "u").test(m[0])) { out.push([m[0], m.index, m.index + m[0].length]); continue; }
        let a = m.index;
        for (const w of segment(m[0], Lg ? Lg.words : new Set(), Lg ? Lg.longest : 1)) { out.push([w, a, a + w.length]); a += w.length; }
      }
      return out;
    }
    TOKEN.lastIndex = 0;
    let m;
    while ((m = TOKEN.exec(sentence)) !== null) {
      let t = m[0].replace(/’/g, "'"), a = m.index;
      if ((lang === "fr" || lang === "it" || lang === "ca") && t.includes("'")) {
        while (t.includes("'")) {
          const i = t.indexOf("'");
          const head = t.slice(0, i);
          out.push([head + "'", a, a + head.length + 1]);
          a += head.length + 1;
          t = t.slice(i + 1);
        }
        if (t) out.push([t, a, a + t.length]);
      } else {
        out.push([t, a, m.index + m[0].length]);
      }
    }
    return out;
  }

  function isHeading(par) {
    if (ZH_HEAD.test(par) && [...par].length <= 30) return true;
    const words = par.match(TOKEN) || [];
    const lastCh = par.slice(-1);
    if (!par || "?!\"»”".includes(lastCh) || words.length > (HEAD_WORD.test(par) ? 25 : 12)) return false;
    if (HEAD_WORD.test(par)) return true;
    const m = ROMAN.exec(par);
    if (!m) return false;
    const rest = m[2];
    if (!rest) return true;
    const firstRest = rest.split(/\s+/).filter(Boolean)[0] || "";
    return !isLower(first(rest)) && !(m[1].length === 1 && isLower(first(firstRest)));
  }

  /** Paragraphs from plain text: blank lines separate paragraphs; short "Chapter ..." lines are headings. */
  function paragraphsFromText(text) {
    text = stripGutenberg(text.normalize("NFC"));
    const out = [];
    for (const block of text.split(/\n\s*\n/)) {
      const flat = pyStrip(block.replace(/\s+/gu, " "));
      if (!flat) continue;
      const lines = (pyStrip(block).match(/\n/g) || []).length + 1;
      const head = isHeading(flat) && (lines === 1 || (lines <= 3 && HEAD_WORD.test(flat)));
      out.push({text: flat, heading: head});
    }
    return out;
  }

  /** The book in reading order, every token with its dictionary form (null for a name). */
  function analyze(paras, Lg, opts = {}) {
    const lang = Lg.lang;
    const raw = paras.map(p => ({text: p.text, heading: p.heading,
      sents: splitParagraph(p.text, lang).map(s => [s, tokenSpans(s, lang, Lg)])}));
    const lowerSeen = new Set(), capMid = new Set();
    for (const p of raw) for (const [, spans] of p.sents) spans.forEach(([t], i) => {
      if (isLower(first(t))) lowerSeen.add(t.toLowerCase());
      else if (i > 0) capMid.add(t);
    });
    const names = opts.names === undefined ? !NOUN_CAPS.has(lang) && !CJK.has(lang) : opts.names;
    const nameSet = new Set();
    if (names) for (const t of capMid) {
      if (!lowerSeen.has(t.toLowerCase()) && [...t].length > 1 && !NOT_NAMES.has(t) && !isUpperStr(t)) nameSet.add(t);
    }
    const keep = KEEP[lang] || new Set();
    const cache = new Map();
    const key = (t, initial) => {
      const ck = t + "\u0001" + (initial ? 1 : 0);
      if (cache.has(ck)) return cache.get(ck);
      let r;
      if (keep.has(t.toLowerCase())) r = t.toLowerCase();
      else if ((lang === "fr" || lang === "it" || lang === "ca") && t.endsWith("'")) {
        const h = t.slice(0, -1).toLowerCase();
        r = lang === "fr" ? (ELISION_FR[h] || h) : lemmaOf(Lg, h);
      } else if (NOUN_CAPS.has(lang)) {
        let w = t;
        if (isUpperStr(t) && [...t].length > 1) w = capitalize(t);
        if (initial && isUpperChar(first(t)) && lowerSeen.has(t.toLowerCase()) && !capMid.has(t)) w = t.toLowerCase();
        r = lemmaOf(Lg, w);
        if (!isUpperChar(first(w))) r = r.toLowerCase();
      } else if (CJK.has(lang)) {                            // traditional to simplified, as a word or by character
        r = Lg.forms.has(t) ? lemmaOf(Lg, t) : [...t].map(c => lemmaOf(Lg, c)).join("");
      } else {
        r = lemmaOf(Lg, t.toLowerCase()).toLowerCase();
      }
      cache.set(ck, r);
      return r;
    };
    const paragraphs = raw.map(p => ({heading: p.heading, sentences: p.sents.map(([s, spans]) => ({
      text: s,
      tokens: spans.map(([t, a, b], i) => {
        if (nameSet.has(t)) return {text: t, start: a, end: b, key: null, extra: []};
        const split = lang === "es" ? splitClitics(Lg, t) : null;
        if (split) return {text: t, start: a, end: b, key: key(split[0], false), extra: split[1]};
        return {text: t, start: a, end: b, key: key(t, i === 0), extra: []};
      }),
    }))}));
    return {lang, paragraphs, start: mainStart(paragraphs), names: nameSet};
  }

  function narrative(p) {
    const toks = [];
    for (const s of p.sentences) for (const t of s.tokens) toks.push(t.text);
    return !p.heading && toks.length >= 40 && toks.filter(t => isLower(first(t)) || /^\p{Script=Han}/u.test(t)).length >= 0.6 * toks.length;
  }

  function mainStart(pars) {
    const followed = i => {
      for (let q = i + 1; q < pars.length; q++) {
        if (pars[q].heading) return false;
        if (narrative(pars[q])) return true;
      }
      return false;
    };
    const texts = pars.map(p => p.sentences.map(s => s.text).join(" "));
    for (const pick of [i => CHAPTER_WORD.test(texts[i]) || ZH_HEAD.test(texts[i]), () => true]) {
      for (let i = 0; i < pars.length; i++) if (pars[i].heading && pick(i) && followed(i)) return i;
    }
    const i = pars.findIndex(narrative);
    return i < 0 ? 0 : i;
  }

  // ----------------------------------------------------------------- course
  function sessionsOf(doc, target = 1000, minSize = 200, firstSize = 250) {
    const out = [], pars = doc.paragraphs;
    let start = doc.start, size = 0, title = "", chapter = "";
    const close = end => {
      if (end > start) out.push({index: out.length, title, paragraphs: [start, end], tokens: size,
                                 learn: [], glossed: new Map(), sentences: 0, sentencesGlossed: 0});
      start = end; size = 0;
    };
    for (let i = doc.start; i < pars.length; i++) {
      const p = pars[i];
      if (p.heading) {
        if (size >= minSize) close(i);
        chapter = p.sentences.map(s => s.text).join(" ");
        if (size === 0) title = chapter;
        continue;
      }
      if (size === 0 && !title) title = chapter;
      for (const s of p.sentences) size += s.tokens.length;
      if (size >= Math.min(target, firstSize * (out.length + 1))) {
        close(i + 1);
        title = chapter ? chapter + " (cont.)" : "";
      }
    }
    close(pars.length);
    out.forEach((s, k) => { if (!s.title) s.title = `Part ${k + 1}`; });
    return out;
  }

  function wordsOf(ds) {
    const out = [];
    for (const t of ds.tokens) if (t.key !== null) { out.push(t.key); for (const x of t.extra) out.push(x); }
    return out;
  }

  function storyUnits(doc, known) {
    const units = [], occ = new Map();
    for (const p of doc.paragraphs.slice(doc.start)) for (const ds of p.sentences) {
      const ws = wordsOf(ds).filter(w => !known.has(w));
      units.push(new Set(ws));
      for (const w of ws) occ.set(w, (occ.get(w) || 0) + 1);
    }
    return {units, occ};
  }

  function rentOrBuyRule(units, occ, learnCost = 6, cap = 2) {
    const learned = new Set();
    for (const [w, n] of occ) if (n >= learnCost) learned.add(w);
    for (const u of units) {
      const rest = [...u].filter(w => !learned.has(w)).sort((a, b) => (occ.get(b) - occ.get(a)) || cmpStr(a, b));
      while (rest.length > cap) learned.add(rest.shift());
    }
    return learned;
  }

  // min-heap of [negScore, negFreq, index] in Python tuple order
  function heapPush(h, x) {
    h.push(x);
    let i = h.length - 1;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (lessT(h[i], h[p])) { [h[i], h[p]] = [h[p], h[i]]; i = p; } else break;
    }
  }
  function heapPop(h) {
    const top = h[0], last = h.pop();
    if (h.length) {
      h[0] = last;
      let i = 0;
      for (;;) {
        const l = 2 * i + 1, r = l + 1;
        let m = i;
        if (l < h.length && lessT(h[l], h[m])) m = l;
        if (r < h.length && lessT(h[r], h[m])) m = r;
        if (m === i) break;
        [h[i], h[m]] = [h[m], h[i]]; i = m;
      }
    }
    return top;
  }
  const lessT = (a, b) => a[0] !== b[0] ? a[0] < b[0] : a[1] !== b[1] ? a[1] < b[1] : a[2] < b[2];

  /** The plan's greedy (readfirst/order.py): learn the word that makes the most sentences readable
   * now, with a little credit for sentences it brings to one or two missing words. */
  function greedy(words, edges, freq, credit = [0.0, 1.0, 0.05, 0.002]) {
    const n = words.length;
    const ofWord = Array.from({length: n}, () => []);
    edges.forEach((e, j) => { for (const w of e) ofWord[w].push(j); });
    const miss = edges.map(e => e.length);
    const f = m => (m < credit.length ? credit[m] : 0.0);
    const score = new Array(n).fill(0.0);
    edges.forEach(e => { const v = f(e.length); if (v) for (const w of e) score[w] += v; });
    const known = new Array(n).fill(false), current = new Set(Array.from({length: n}, (_, i) => i));
    const heap = [];
    for (let w = 0; w < n; w++) heapPush(heap, [-score[w], -freq[w], w]);
    const order = [];
    while (current.size) {
      const [s, , w] = heapPop(heap);
      if (known[w] || -s !== score[w]) continue;
      known[w] = true; current.delete(w); order.push(w);
      for (const j of ofWord[w]) {
        const old = miss[j]; miss[j] -= 1;
        const d = f(miss[j]) - f(old);
        if (d) for (const u of edges[j]) if (!known[u]) {
          score[u] += d;
          if (current.has(u)) heapPush(heap, [-score[u], -freq[u], u]);
        }
      }
    }
    return order;
  }

  function unlockOrder(units, chosen, occ) {
    if (!chosen.size) return [];
    const sets = [];
    for (const u of units) { const s = [...u].filter(w => chosen.has(w)); if (s.length) sets.push(s); }
    const words = [...new Set(sets.flat())].sort(cmpStr);
    const index = new Map(words.map((w, i) => [w, i]));
    const edges = sets.map(s => s.map(w => index.get(w)).sort((a, b) => a - b));
    const order = greedy(words, edges, words.map(w => occ.get(w) || 0)).map(i => words[i]);
    const inOrder = new Set(order);
    const rest = [...chosen].filter(w => !inOrder.has(w)).sort((a, b) => ((occ.get(b) || 0) - (occ.get(a) || 0)) || cmpStr(a, b));
    return order.concat(rest);
  }

  function buildCourse(doc, known, {cap = 2, learnCost = 6, daily = 15, sessions = null} = {}) {
    known = new Set(known);
    const {units, occ} = storyUnits(doc, known);
    const learned = rentOrBuyRule(units, occ, learnCost, cap);
    sessions = sessions || sessionsOf(doc);
    const seen = new Set(known);
    for (const s of sessions) {
      const sUnits = [];
      for (let i = s.paragraphs[0]; i < s.paragraphs[1]; i++) for (const ds of doc.paragraphs[i].sentences) {
        const ws = wordsOf(ds);
        sUnits.push(new Set(ws.filter(w => !known.has(w))));
        let hit = false;
        for (const w of ws) if (!known.has(w) && !learned.has(w)) { s.glossed.set(w, (s.glossed.get(w) || 0) + 1); hit = true; }
        s.sentences += 1;
        s.sentencesGlossed += hit ? 1 : 0;
      }
      const nw = new Set();
      for (const u of sUnits) for (const w of u) if (learned.has(w) && !seen.has(w)) nw.add(w);
      s.learn = unlockOrder(sUnits, nw, occ);
      for (const w of nw) seen.add(w);
    }
    return {lang: doc.lang, known, sessions, learned, daily, cap, learnCost};
  }

  function courseStats(c) {
    const tok = c.sessions.reduce((a, s) => a + s.tokens, 0);
    let g = 0;
    for (const s of c.sessions) for (const v of s.glossed.values()) g += v;
    const days = c.sessions.reduce((a, s) => a + Math.max(1, Math.ceil(s.learn.length / c.daily)), 0);
    return {sessions: c.sessions.length, taught: c.learned.size, days,
            startDay: c.sessions.length ? Math.max(1, Math.ceil(c.sessions[0].learn.length / c.daily)) : 0,
            glosses: g, glossesPerPage: 250 * g / Math.max(1, tok), coverage: 1 - g / Math.max(1, tok), tokens: tok,
            sentencesWithGloss: c.sessions.reduce((a, s) => a + s.sentencesGlossed, 0) /
                                Math.max(1, c.sessions.reduce((a, s) => a + s.sentences, 0))};
  }

  /** Words to learn against glosses per page, for each comfort level. */
  function tradeoff(doc, known, learnCost = 6) {
    const {units, occ} = storyUnits(doc, new Set(known));
    let tok = 0;
    for (const p of doc.paragraphs.slice(doc.start)) for (const s of p.sentences) tok += s.tokens.length;
    return [1, 2, 3].map(cap => {
      const learned = rentOrBuyRule(units, occ, learnCost, cap);
      let g = 0;
      for (const [w, n] of occ) if (!learned.has(w)) g += n;
      return {cap, taught: learned.size, glosses: g, tokens: tok, glossesPerPage: 250 * g / Math.max(1, tok),
              coverage: 1 - g / Math.max(1, tok)};
    });
  }

  // ---------------------------------------------------------- general frequency
  /** The book's words in the order a general frequency list reaches them (readfirst/general.py);
   * list words the book never uses are kept as placeholders starting with "\0". */
  function rankedLemmas(Lg, bookLemmas) {
    const lower = new Map();
    for (const k of bookLemmas) { const l = k.toLowerCase(); if (!lower.has(l)) lower.set(l, []); lower.get(l).push(k); }
    const keep = KEEP[Lg.lang] || new Set();
    const out = [], seen = new Set();
    for (const w of Lg.freq) {
      let cands;
      if (keep.has(w)) cands = [w];
      else {
        cands = [lemmaOf(Lg, w).toLowerCase(), w];
        if (Lg.lang === "de") cands.unshift(lemmaOf(Lg, capitalize(w)).toLowerCase());
      }
      let keys = null;
      for (const c of cands) if (lower.has(c)) { keys = lower.get(c); break; }
      if (!keys) keys = ["\0" + cands[0]];
      for (const k of keys) if (!seen.has(k)) { seen.add(k); out.push(k); }
    }
    return out;
  }

  /** A word typed or pasted by the learner, as the book's dictionary forms it could be. */
  function knownKeys(Lg, word, bookLemmas) {
    const w = word.trim();
    if (!w) return [];
    const c = new Set([w, w.toLowerCase(), lemmaOf(Lg, w).toLowerCase(), lemmaOf(Lg, w.toLowerCase()).toLowerCase(),
                       lemmaOf(Lg, w), capitalize(w), lemmaOf(Lg, capitalize(w))]);
    return [...c].filter(k => bookLemmas.has(k));
  }

  // ------------------------------------------------- parts of speech (readfirst/tagger.py)
  const TAGS = "nNvuVartedpcsmix.";
  const ALLOW = {n: "nN", v: "vuV", z: "vuV", a: "aV", r: "rt", e: "es", d: "d", p: "p", c: "cs", m: "m", i: "i", x: "nNvuVartedpcsmi"};
  const OPEN = "nNvVar", FAR = -900, WEAK = -300, BEAM = 1400;
  const CASED = new Set(["de"]);
  const upper = c => c !== c.toLowerCase();

  /** What stands between two words, as a tag: "" for a space or a hyphen, "m" for figures, "." for punctuation. */
  function gapTag(between) {
    const s = pyStrip(between);
    return s === "" || s === "-" ? "" : /[0-9]/.test(s) ? "m" : ".";
  }
  /** [[tag, score]] of a word whose dictionary classes are `can` (a capital letter: a weak class). */
  function tagScores(Lg, word, can) {
    const k = word + "\0" + can;
    if (!Lg.scores.has(k)) {
      const own = Object.prototype.hasOwnProperty, {words, ends} = Lg.tagger, cased = CASED.has(Lg.lang);
      const unpack = s => new Map([...s.matchAll(/([a-zA-Z])(-?\d+)/g)].map(m => [m[1], +m[2]]));
      let s = new Map();
      if (own.call(words, word)) s = unpack(words[word]);
      else {
        const cap = cased && isUpperChar(first(word)) ? "^" : "", cs = [...word];
        for (let n = Math.min(4, cs.length); n >= 0; n--) {
          const e = cap + cs.slice(cs.length - n).join("");
          if (own.call(ends, e)) { s = unpack(ends[e]); break; }
        }
        const allowed = new Map();
        for (const c of can) for (const t of ALLOW[c.toLowerCase()]) {
          if (t !== "N" || cased) allowed.set(t, Math.max(allowed.has(t) ? allowed.get(t) : FAR, upper(c) ? WEAK : 0));
        }
        if (allowed.size) s = new Map([...allowed].map(([t, w]) => [t, (s.has(t) ? s.get(t) : FAR) + w]));
        else {
          s = new Map([...s].filter(([t]) => OPEN.includes(t)));
          if (!s.size) s.set("n", 0);
        }
      }
      Lg.scores.set(k, [...s].map(([t, v]) => [TAGS.indexOf(t), v]).sort((a, b) => a[0] - b[0]));
    }
    return Lg.scores.get(k);
  }
  /** The best tags for a sentence: `items` holds [word, classes], or a tag that is given. */
  function tagItems(Lg, items) {
    const K = TAGS.length + 1, next = Lg.tagger.next, end = TAGS.length, back = [];
    let beam = [[0, 0, 0]];
    for (const it of items) {
      const opts = typeof it === "string" ? [[TAGS.indexOf(it), 0]] : tagScores(Lg, it[0], it[1]);
      const best = new Map();
      beam.forEach(([a, b, s], i) => {
        const row = (a * K + b) * K;
        for (const [t, e] of opts) {
          const v = s + next[row + t] + e, j = b * K + t + 1, old = best.get(j);
          if (old === undefined || v > old[0]) best.set(j, [v, i]);
        }
      });
      let top = -Infinity;
      for (const [v] of best.values()) if (v > top) top = v;
      const keep = [...best].filter(([, [v]]) => v > top - BEAM).map(([j, [v, i]]) => [j, v, i]).sort((x, y) => x[0] - y[0]);
      back.push(keep);
      beam = keep.map(([j, v]) => [Math.floor(j / K), j % K, v]);
    }
    if (!back.length) return "";
    let i = 0, high = -Infinity;
    beam.forEach(([a, b, s], q) => { const v = s + next[(a * K + b) * K + end]; if (v > high) { high = v; i = q; } });
    const out = [];
    for (let q = back.length - 1; q >= 0; q--) { const [j, , before] = back[q][i]; out.push(TAGS[j % K - 1]); i = before; }
    return out.reverse();
  }

  // ----------------------------------------- the meaning in the sentence (readfirst/meanings.py)
  const FITS = {n: "nxavrim", N: "nxavrim", v: "vxanr", u: "vxanr", V: "vaxn", a: "axvnrdm", r: "rxaecpnv", t: "rxaecpnv",
    e: "excrav", c: "cxrepa", s: "cxrepa", d: "dxpamn", p: "pxdanr", m: "mxdna", i: "ixnrva", x: "xnvar"};
  const SELF_ES = new Set(["se", "me", "te", "nos", "os"]), SELF_FR = new Set(["se", "me", "te", "nous", "vous"]);
  const SELF_FR_GO_ON = new Set(["en", "y", "ne", "être", "le", "la", "les", "pas", "bien"]);
  const STOPS = /[,.;:!?«»"\-()“”„—–…]/u;
  const PREFIXES = new Set(("ab an auf aus bei da durch ein empor entgegen fest fort frei heim her herab heran herauf heraus herbei herein herüber herum "
    + "herunter hervor hin hinab hinauf hinaus hinein hinüber hinunter hinweg hinzu los mit nach nieder statt teil um unter vor "
    + "voran voraus vorbei vorüber weg weiter wieder zu zurück zurecht zusammen").split(" "));
  const GO_ON = new Set(["und", "oder", "aber", "denn", "als", "wie", "bis", "zu"]);
  const MODALS_EN = new Set(("can cannot could may might must shall should will would can't couldn't don't didn't doesn't mustn't needn't shan't shouldn't "
    + "won't wouldn't").split(" "));
  const OWNED_EN = new Set("a the my your his her its our their own".split(" "));
  const INSIDE_EN = new Set("not never i you he she it we they".split(" "));
  const BETWEEN = {fr: new Set("pas plus point jamais toujours guère encore bien si trop aussi donc très déjà".split(" "))};
  const SHORT = {es: {del: "de", al: "a"}, fr: {"d'": "de", du: "de", des: "de", au: "à", aux: "à", "qu'": "que"}};
  const OLD = {de: [[/ß/g, "ss"], [/([Tt])h/g, "$1"], [/ey/g, "ei"], [/niss$/g, "nis"], [/gieb/g, "gib"], [/gieng/g, "ging"], [/dt(?=$|e)/g, "t"]],
    fr: [[/ë/g, "è"], [/ége/g, "ège"], [/fes/g, "fais"], [/([ae])ns$/g, "$1nts"], [/oi(s|t|ent)$/g, "ai$1"]]};

  const classLines = entry => entry.split("\n").map(ln => [ln[0], ln[1] === "-", ln.slice(ln.indexOf(" ") + 1)]);

  function phraseIndex(phrases, lang) {
    const out = new Map();
    for (const phrase of Object.keys(phrases)) {
      const words = tokenSpans(phrase, lang).map(t => t[0].toLowerCase());
      for (const ln of phrases[phrase].split("\n")) {
        const [c, mask] = ln.split(" ", 2), k = ("vz".includes(c) ? "=" : "") + words[0];
        if (!out.has(k)) out.set(k, []);
        out.get(k).push([words, mask, [phrase, c, ln.slice(mask.length + 3)]]);
      }
    }
    for (const ps of out.values()) ps.sort((a, b) => (a[2][1] !== "z") - (b[2][1] !== "z") || b[0].length - a[0].length);
    return out;
  }

  /** The readings of a headword, [[headword, class, weak, gloss]]. */
  const readingsOf = (Lg, head) => Object.prototype.hasOwnProperty.call(Lg.gloss, head) ? classLines(Lg.gloss[head]).map(r => [head, ...r]) : [];

  /** The readings the dictionaries give a written form: of its dictionary form, of itself, of other words it is a form of. */
  function listed(Lg, form, key) {
    const k = form + "\0" + (key === null ? "" : key);
    if (!Lg.listed.has(k)) {
      const low = form.toLowerCase(), front = [], more = [];
      for (const f of new Set([form, low])) for (const h of (Lg.also.get(f) || "").split("|")) {
        if (!h) continue;
        const [head, only = ""] = h.replace(/^!/, "").split("/");
        (h[0] === "!" ? front : more).push([head, only]);
      }
      // *votre* before its lemma *son*, *marquise* before *marquis*
      const itself = "dpcemxr" + ((Lg.lang === "es" || Lg.lang === "fr") && !"sx".includes(low.at(-1)) ? "n" : "");
      const own = [[low, itself], ...[...(key ? [key, key.toLowerCase()] : []), form, low].map(h => [h, ""])];
      const out = [], seen = new Set();
      for (const [h, only] of [...front, ...own, ...more]) for (const r of readingsOf(Lg, h)) {
        const id = r.join("\0");
        if (!seen.has(id) && (!only || only.includes(r[1]) || (r[1] === "z" && only.includes("v")))) { seen.add(id); out.push(r); }
      }
      Lg.listed.set(k, out);
    }
    return Lg.listed.get(k);
  }
  /** The readings a written form can have; if the dictionaries give none, by the word it is made from. */
  function optionsOf(Lg, form, key) {
    const k = form + "\0" + (key === null ? "" : key);
    if (!Lg.options.has(k)) { const own = listed(Lg, form, key); Lg.options.set(k, own.length ? own : made(Lg, form, key)); }
    return Lg.options.get(k);
  }
  const optionsFor = (Lg, w) => optionsOf(Lg, w, lemmaOf(Lg, w));

  // what an ending adds to a Spanish word: vivísimo, sosegadamente, ojuelo, ojazo; and to a German one: tränenlos,
  // panzerartig, lächerlicherweise
  const ENDINGS_ES = [["ísim[oa]s?", "a", "very {}"], ["mente", "a", "in a {} way"],
    ...["ecill", "ecit", "ezuel", "cill", "cit", "zuel", "ill", "it", "uel"].map(e => [e + "[oa]s?", "na", "{} (little)"]),
    ...["az", "ot"].map(e => [e + "[oa]s?", "n", "{} (big)"])].map(([e, c, text]) => [new RegExp(`^(.{2,})${e}$`, "u"), c, text]);
  const ENDINGS_DE = [["los", "n", "without {}"], ["artig", "n", "like {}"], ["förmig", "n", "in the shape of {}"], ["voll", "n", "full of {}"],
    ["erweise", "ar", "in a {} way"]].map(([e, c, text]) => [new RegExp(`^(.{3,}?)${e}(e[nmrs]?)?$`, "u"), e, c, text]);
  // regular inflections, for the rarer forms that the list of words lacks: an ending, what to put in its place and the classes to
  // look for (bribona, ondinas, clamores), then WordNet's rules for English
  const ends = rules => rules.map(([e, b, c]) => [new RegExp(e + "$", "u"), b, c]);
  const INFLECTED = {es: ends([["as?", "o", "a"], ["s", "", "na"], ["es", "", "na"], ["ces", "z", "na"], ["ones", "ón", "na"], ["enes", "én", "na"],
      ["([^i])onas?", "$1ón", "na"], ["an(as?|es)", "án", "na"], ["in(as?|es)", "ín", "na"], ["es(as?|es)", "és", "na"]]),
    en: ends([["s", "", "nv"], ["es", "", "nv"], ["ies", "y", "nv"], ["men", "man", "n"], ["ied", "y", "v"], ["(ed|ing)", "e", "v"],
      ["(ed|ing)", "", "v"], ["(.)\\1(ed|ing)", "$1", "v"], ["(er|est)", "", "a"], ["(er|est)", "e", "a"], ["i(er|est)", "y", "a"]])};
  // the endings of Spanish verbs, with the infinitives they can be of (acobardarás, quebraban, cediendo, frise)
  const VERBS_ES = [["([aei]r)(é|ás|á|emos|éis|án|ía|ías|íamos|íais|ían)", null],
    ["(a(ba[sn]?|bais|ste|steis|ron|r[ae][sn]?|r[ae]is|se[sn]?|seis|ndo|d|mos)|á(bamos|r[ae]mos|semos|is))", ["ar"]],
    ["(ía[sn]?|íamos|íais|iste|isteis|imos|ió|ieron|ier[ae][sn]?|ier[ae]is|iér[ae]mos|iese[sn]?|ieseis|iésemos|iendo|[ei]d|éis|ís|emos)", ["ir", "er"]],
    ["y(ó|eron|er[ae][sn]?|er[ae]is|ér[ae]mos|ese[sn]?|eseis|ésemos|endo)", ["er", "ir"]],
    ["([oéóí]|[ae][sn]?|amos|emos|[áé]is)", ["ar", "er", "ir"]]].map(([e, kinds]) => [new RegExp(`^(.{2,}?)${e}$`, "u"), kinds]);
  // how their stems are spelled before some endings (toque, llegué, empiece, enflaquezco, finjo, huyo) or change (pierde, cuelgue, repita, durmió)
  const STEMS_ES = [[/qu(ar)$/, "c$1"], [/gu(ar)$/, "g$1"], [/c(ar)$/, "z$1"], [/zc([ei]r)$/, "c$1"], [/j([ei]r)$/, "g$1"], [/z([ei]r)$/, "c$1"], [/y(ir)$/, "$1"]];
  const CHANGES_ES = [[/ie([^aeiou]+[aei]r)$/u, "e$1"], [/ue([^aeiou]+[aei]r)$/u, "o$1"], [/i([^aeiou]+ir)$/u, "e$1"], [/u([^aeiou]+ir)$/u, "o$1"]];
  const ENDS_DE = ["sten", "ster", "stes", "stem", "ste", "en", "es", "er", "em", "e", "n", "s"];
  // what an adverb adds to a verb the dictionaries lack with it: hinaufkriechen, auseinandergepackt
  const ADVERBS_DE = new Map(Object.entries({auseinander: "apart", aneinander: "together", entgegen: "towards", zusammen: "together", hinunter: "down",
    herunter: "down", herüber: "over", hinüber: "over", vorüber: "past", vorwärts: "forwards", rückwärts: "backwards", hinauf: "up", herauf: "up", hinaus: "out",
    heraus: "out", hinein: "in", herein: "in", herum: "around", umher: "around", dahin: "along", hervor: "out", hinweg: "away", herbei: "here", vorbei: "past",
    voraus: "ahead", voran: "ahead", zurück: "back", hinab: "down", herab: "down", heran: "near", nieder: "down", wieder: "again", weiter: "on", empor: "up",
    heim: "home", fest: "firmly", fort: "away", nach: "after", hin: "there", her: "here", weg: "away"}));
  const PREFIXES_DE = [...new Set([...PREFIXES, ...ADVERBS_DE.keys()])].sort((a, b) => b.length - a.length || (a < b ? -1 : 1));

  /** The first equivalent of a meaning, without what is in brackets. */
  /** The first sense of a meaning; a "; " inside brackets does not end it: "dry (not wet; arid)". */
  function firstSense(g) {
    let depth = 0;
    for (let i = 0; i < g.length; i++) {
      depth += (g[i] === "(") - (g[i] === ")");
      if (g[i] === ";" && depth <= 0 && g[i + 1] === " ") return g.slice(0, i);
    }
    return g;
  }
  /** A sense without what is in brackets, also one inside another or one that was cut. */
  function bare(g) {
    for (let last = null; last !== g;) { last = g; g = g.replace(/\s*\([^()]*(\)|$)/gu, ""); }
    return g.replace(/\)/g, "").trim();
  }
  const firstOf = g => (bare(firstSense(g)) || firstSense(g)).split(", ")[0];

  /** The readings of a word the dictionaries lack, from the one it is made from: in an old spelling (wußte), with an
   * ending (juckende), with pronouns (díjole), a diminutive (puertecilla: "door (little)"), a verb with an adverb
   * (hinaufkriechen: "to crawl up") or two nouns in one (Türspalt: "door + gap"). */
  function made(Lg, form, key) {
    const w = form.toLowerCase(), look = (x, cs = "nvzarecpdmix") => listed(Lg, x, lemmaOf(Lg, x)).filter(r => cs.includes(r[1]));
    let out;
    if (key && key !== form && (out = look(key)).length) return out;                // übernommene: übernommen, a form of übernehmen
    let now = form;
    for (const [a, b] of OLD[Lg.lang] || []) now = now.replace(a, b);
    if (now !== form && (out = look(now)).length) return out;
    if (form.slice(1, -1).includes("'")) return optionsFor(Lg, form.split("'")[0]);  // "ist's"
    out = madeFrom(Lg, form, w, look);
    return out.length || now === form ? out : madeFrom(Lg, now, now.toLowerCase(), look);
  }
  function madeFrom(Lg, form, w, look) {
    let out;
    if (INFLECTED[Lg.lang]) for (const [ending, b, classes] of INFLECTED[Lg.lang]) {
      const f = w.replace(ending, b);
      if (f !== w && f.length > 2 && (out = readingsOf(Lg, f).filter(r => classes.includes(r[1]))).length) return out;
    }
    if (Lg.lang === "es") {
      for (const [ending, kinds] of VERBS_ES) {
        const m = w.match(ending);
        if (m) for (const f of (kinds || [m[2]]).map(k => m[1] + k)) {
          for (const x of [f, ...STEMS_ES.map(([a, b]) => f.replace(a, b))]) for (const y of [x, ...CHANGES_ES.map(([a, b]) => x.replace(a, b))]) {
            if ((out = look(y, "vz")).length) return out;
          }
        }
      }
      for (const c of CLITICS_ES) if (w.endsWith(c) && w.length > c.length + 1) {
        const s = w.slice(0, -c.length), plain = s.replace(/[áéíóú]/g, ch => "aeiou"["áéíóú".indexOf(ch)]);
        for (const f of [s, plain, s.replace(/[aeio]$/, ch => "áéíó"["aeio".indexOf(ch)]), plain + "s"]) {       // díjo-le, oyo-se, vámo-nos
          if ((out = optionsFor(Lg, f).filter(r => "vz".includes(r[1]))).length) return out;
        }
      }
      for (const [ending, classes, text] of ENDINGS_ES) {
        const m = w.match(ending);
        if (!m) continue;
        const s = m[1], how = text.startsWith("in "), [same, other] = /as*$/.test(w) ? ["a", "o"] : ["o", "a"];
        const stems = how ? [s] : [s + same, s + "e", s, s + other];                 // puertecilla: puerta
        if (s.endsWith("c")) stems.push(s.slice(0, -1) + "z");                       // felicísimo: feliz
        else if (s.endsWith("qu")) stems.push(s.slice(0, -2) + "co", s.slice(0, -2) + "ca");      // riquísimo: rico
        else if (s.endsWith("gu")) stems.push(s.slice(0, -1) + "o", s.slice(0, -1) + "a");        // larguísimo: largo
        for (const f of [...stems, s + "z"]) for (const [h, c, weak, g] of look(f, classes).slice(0, 1)) {
          return [[h, how ? "r" : c, weak, text.replace("{}", () => (how ? firstOf(g) : firstSense(g)))]];
        }
      }
      for (const [a, b] of [[/ad[oa]s?$/, "ar"], [/id[oa]s?$/, "ir"], [/id[oa]s?$/, "er"]]) {
        const f = w.replace(a, b);
        if (f !== w && (out = look(f)).length) return out;
      }
      return look(w.replace(/as?$/, "o"), "n");
    }
    if (Lg.lang === "fr") {
      for (const f of [w + "e", w + "'hui", w.replace(/qu$/, "que")]) if (f !== w && (out = look(f)).length) return out;
      for (const [a, b, classes] of [[/(ai|as|a|âmes|âtes|èrent|ât|asses?|assent|ants?|ante?s?)$/, "er", "vz"], [/e?s$/, "", "na"], [/e$/, "", "na"]]) {
        const f = w.replace(a, b);
        if (f !== w && f.length > 2 && (out = look(f, classes)).length) return out;
      }
    }
    return Lg.lang === "de" ? madeDe(Lg, form, w, look) : [];
  }
  const big = w => w[0].toUpperCase() + w.slice(1);
  function madeDe(Lg, form, low, look) {
    const cap = upper(first(form));
    const verb = f => { const rs = look(f, "vz"); return rs.length ? rs : look(lemmaOf(Lg, f), "vz"); };      // geworfenen: geworfen, werfen
    let out = cap ? look(low) : look(big(form), "n");                                 // das Erfreuliche; gestern abend
    if (out.length) return out;
    if (cap) for (const e of ["innen", "in"]) if (form.endsWith(e) && form.length - e.length >= 3 && (out = look(form.slice(0, -e.length), "n")).length) {
      return out.slice(0, 1).map(([h, c, w, g]) => [h, c, w, firstSense(g) + " (female)"]);
    }
    const part = low.match(/^(.{2,}n)d(e[nmrs]?)?$/u);                                // zappelnd
    if (part && (out = look(part[1], "vz")).length) return out;
    for (const e of ENDS_DE) if (low.endsWith(e) && low.length - e.length >= 3 && (out = look(low.slice(0, -e.length), "avzr")).length) return out;
    if (!cap) for (const e of ["test", "ten", "tet", "te", "st", "t"]) if (low.endsWith(e) && low.length - e.length >= 3) {      // lugte: lugen
      const b = low.slice(0, -e.length);
      if ((out = look(b + "en", "vz")).length || (out = look(b + "n", "vz")).length) return out;
    }
    for (const [ending, e, classes, text] of ENDINGS_DE) {
      const m = low.match(ending);
      if (m) for (const f of [m[1], big(m[1]), big(m[1]).replace(/(s|es|n|en)$/, "")]) if ((out = look(f, classes)).length) {
        return [[m[1] + e, e === "erweise" ? "r" : "a", false, text.replace("{}", () => firstOf(out[0][3]))]];
      }
    }
    for (const p of PREFIXES_DE) if (low.startsWith(p) && low.length - p.length >= 3) {
      const v = low.slice(p.length);
      for (const f of [/^(ge|zu)/.test(v) && v.length > 4 ? v.slice(2) : "", v]) if (f) for (const [h, c, weak, g] of verb(f).slice(0, 1)) {      // hinaus-zu-schaukeln
        out = readingsOf(Lg, p + h).filter(r => "vz".includes(r[1]));
        if (out.length) return out;
        if (ADVERBS_DE.has(p)) return [[p + h, c, weak, `${firstOf(g)} ${ADVERBS_DE.get(p)}`]];
      }
    }
    const g = partsDe(Lg, form, cap, look);
    return g ? [[form, cap ? "n" : "a", false, g]] : [];
  }
  /** What a compound is made of: "door + gap", "eight + clock + train"; "" if it cannot be told. */
  function partsDe(Lg, word, cap, look, deep = true) {
    const firsts = new Map();
    for (let i = cap ? 3 : 4; i < word.length - (cap ? 2 : 3); i++) {
      const h = word.slice(0, i);
      for (const x of new Set([h, h.replace(/(s|es|n|en)$/, "")])) if (x.length >= 3) {
        [big(x), big(x) + "e", x.toLowerCase(), x.toLowerCase() + "en", x.toLowerCase() + "n"].forEach((f, k) => {
          if (k > 2 && !(k === 3 || /(el|er)$/.test(x.toLowerCase()))) return;               // wandern
          const rs = readingsOf(Lg, f).filter(r => ["n", "n", "avzrm", "vz", "vz"][k].includes(r[1]));
          if (rs.length && (!firsts.has(i) || firsts.get(i)[0] > (k > 1))) firsts.set(i, [k > 1, shortGloss(rs[0][3])]);
        });
      }
    }
    for (const other of [false, true]) for (const [i, [o, start]] of firsts) if (o === other) {      // the first part a noun, else another word
      const rest = word.slice(i);
      let tail = cap ? look(big(rest), "n") : look(rest, "avz");
      if (cap && !tail.length) tail = readingsOf(Lg, rest).filter(r => "vz".includes(r[1]));
      if (tail.length) return `${start} + ${shortGloss(tail[0][3])}`;
    }
    if (deep && cap) for (const [i, [, start]] of firsts) {
      const rest = partsDe(Lg, big(word.slice(i)), cap, look, false);
      if (rest) return `${start} + ${rest}`;
    }
    return "";
  }

  /** What else a written form can be: [headword, class, meaning] of its other readings, not the rare ones. */
  const otherReadings = (Lg, form, key, head, cls) => optionsOf(Lg, form, key).filter(o => !o[2] && o[1] !== "x" && (o[0] !== head || o[1] !== cls)
    && !("vz".includes(cls) && cls && "vz".includes(o[1]) && o[0] === head)).map(o => [o[0], o[1], o[3]]);

  /** Whether verb k has a reflexive pronoun, by where the pronouns stand. */
  function reflexive(lang, s, k) {
    const ts = s.tokens, t = ts[k];
    if (lang === "es") return t.extra.some(x => SELF_ES.has(x)) || (k > 0 && SELF_ES.has(ts[k - 1].key));
    if (lang === "fr") {
      for (let j = k - 1; j > Math.max(-1, k - 5); j--) {
        if (SELF_FR.has(ts[j].key)) return ts[j].key === "se" || (j > 0 && ["je", "tu", "nous", "vous"].includes(ts[j - 1].key));
        if (!SELF_FR_GO_ON.has(ts[j].key)) return false;
      }
    }
    if (lang === "de") {
      for (const step of [-1, 1]) {
        for (let j = k + step; j >= 0 && j < ts.length && Math.abs(j - k) <= 12; j += step) {
          const [a, b] = step < 0 ? [ts[j], ts[j + 1]] : [ts[j - 1], ts[j]];
          if (STOPS.test(s.text.slice(a.end, b.start))) break;
          if (ts[j].key === "sich") return true;
        }
      }
    }
    return false;
  }

  function afterModal(ts, k, text) {
    if (["be", "have", "do"].includes(ts[k].key)) return false;
    const low = i => ts[i].text.toLowerCase();
    let j = k - 1;
    while (j > 0 && INSIDE_EN.has(low(j))) j--;
    const w = j >= 0 ? low(j) : "";
    if (!(MODALS_EN.has(w) || (j < k - 1 && ["do", "does", "did"].includes(w))) || (j && OWNED_EN.has(low(j - 1)))) return false;
    for (let i = j; i < k; i++) if (gapTag(text.slice(ts[i].end, ts[i + 1].start))) return false;
    return true;
  }
  function tagsOf(Lg, s) {
    const items = [], at = [];
    let last = 0;
    s.tokens.forEach((t, i) => {
      const g = gapTag(s.text.slice(last, t.start));
      if (g) items.push(g);
      last = t.end;
      at.push(items.length);
      if (t.key === null) items.push("N");
      else if (t.extra.length) items.push("v");
      else {
        const strong = [], weak = [];
        for (const [, c, w] of optionsOf(Lg, t.text, t.key)) (w ? weak : strong).push(c);
        const can = [...new Set([...strong, ...weak.filter(c => !strong.includes(c)).map(c => c.toUpperCase())])].join("");
        const classes = can.toLowerCase();
        if (Lg.lang === "en" && classes.includes("v") && !classes.includes("r") && afterModal(s.tokens, i, s.text)) items.push("v");
        else items.push([CASED.has(Lg.lang) && (i || upper(first(t.key))) ? t.text : t.text.toLowerCase(), can]);
      }
    });
    const g = gapTag(s.text.slice(last));
    if (g) items.push(g);
    const y = tagItems(Lg, items);
    return at.map(i => y[i]);
  }

  function readAlone(Lg, s, k, tag) {
    const t = s.tokens[k], opts = optionsOf(Lg, t.text, t.key);
    if (!opts.length) return null;
    for (const c of FITS[tag]) {
      const fit = opts.filter(o => o[1] === c || (c === "v" && o[1] === "z"));
      if (!fit.length) continue;
      let own = fit.filter(o => o[0] === fit[0][0]);
      if (own.length > 1) {
        const want = reflexive(Lg.lang, s, k) ? "z" : "v", mine = own.filter(o => o[1] === want);
        if (mine.length) own = mine;
      }
      return [own[0][0], own[0][1], own[0][3]];
    }
    return [opts[0][0], opts[0][1], opts[0][3]];
  }

  /** Whether there is punctuation, or nothing, between tokens j and j + 1. */
  const stopAfter = (s, j) => j < 0 || j + 1 === s.tokens.length || STOPS.test(s.text.slice(s.tokens[j].end, s.tokens[j + 1].start));

  /** [[token, reading]] of the longest fixed phrase that starts at token i. */
  function readPhrase(Lg, s, i, tag) {
    const ts = s.tokens, short = SHORT[Lg.lang] || {}, between = BETWEEN[Lg.lang];
    const low = j => ts[j].text.toLowerCase();
    const found = [...("vuV".includes(tag) && Lg.phrases.get("=" + ts[i].key) || []), ...(Lg.phrases.get(low(i)) || [])];
    for (const [words, mask, reading] of found) {
      const verb = "vz".includes(reading[1]), at = [i];
      let j = i;
      for (const w of words.slice(1)) {
        j++;
        while (verb && between && j < ts.length && between.has(low(j)) && low(j) !== w) j++;
        if (j >= ts.length || s.text.slice(ts[j - 1].end, ts[j].start).replace(/[ \n-]/g, "") || (low(j) !== w && short[low(j)] !== w)) break;
        at.push(j);
      }
      if (at.length === words.length && (reading[1] !== "z" || reflexive(Lg.lang, s, i))
          && (reading[1] !== "i" || (stopAfter(s, i - 1) && stopAfter(s, j)))) return at.map((q, n) => [q, reading]).filter((_, n) => mask[n] === "1");
    }
    return [];
  }

  /** [[token, reading]] of a German verb and its prefix at the end of the clause: "stand ... auf". */
  function readSeparated(Lg, s, k, verb) {
    const ts = s.tokens;
    for (let j = k + 1; j < ts.length; j++) {
      if (stopAfter(s, j - 1)) break;
      const p = ts[j].text;
      if (PREFIXES.has(p) && (stopAfter(s, j) || GO_ON.has(ts[j + 1].text))) {
        const rs = readingsOf(Lg, p + verb).filter(r => "vz".includes(r[1]));
        if (rs.length) {
          const want = reflexive(Lg.lang, s, k) ? "z" : "v", r = rs.find(x => x[1] === want) || rs[0];
          return [[k, [r[0], r[1], r[3]]], [j, [r[0], r[1], r[3]]]];
        }
      }
    }
    return [];
  }

  /** [headword, class, gloss] for each token in its sentence, null for a name or an unknown word. */
  function readSentence(Lg, s) {
    if (!Lg.read.has(s)) {
      let out;
      if (!Lg.tagger) out = s.tokens.map(t => { const g = t.key === null ? "" : glossOf(Lg, t.key, [t.text]); return g ? [t.key, "x", g] : null; });
      else {
        const tags = tagsOf(Lg, s), other = new Map();
        out = s.tokens.map((t, k) => t.key === null ? null : readAlone(Lg, s, k, tags[k]));
        s.tokens.forEach((t, i) => {
          if (t.key === null || other.has(i)) return;
          if (Lg.lang === "de" && "vu".includes(tags[i]) && out[i]) for (const [j, r] of readSeparated(Lg, s, i, out[i][0])) other.set(j, r);
          for (const [j, r] of readPhrase(Lg, s, i, tags[i])) if (!other.has(j)) other.set(j, r);
        });
        for (const [k, r] of other) out[k] = r;
      }
      Lg.read.set(s, out);
    }
    return Lg.read.get(s);
  }

  /** [headword, class, meaning] of word w at token k of sentence s: the token's word, or a pronoun attached to it. */
  function meaningAt(Lg, s, k, w) {
    const t = s.tokens[k];
    return (w === t.key && readSentence(Lg, s)[k]) || [w, "", glossOf(Lg, w, [t.text])];
  }

  // ------------------------------------------------------------------ glosses
  /** The meaning to put under a word: the first equivalent of its first sense that fits, without what is in
   * brackets; if none does, the first one, cut at a space (readfirst/meanings.py). */
  const ROOM = {en: 28};                               // an English word is explained by a definition, which needs more room
  function shortGloss(g, limit = 20) {
    if (!g) return "";
    const sense = firstSense(g), plain = bare(sense), verb = plain.startsWith("to ");
    const parts = (plain || sense.replace(/[()]/g, "")).split(/, /u).map(p => pyStrip(p)).filter(p => p);
    const fit = parts.map((p, i) => (verb && i && !p.startsWith("to ") ? "to " + p : p)).find(p => [...p].length <= limit);
    if (fit) return fit;
    if ([...(parts[0] || "")].length <= limit + 8) return parts[0] || "";
    const cs = [...parts[0]].slice(0, limit + 7), at = cs.lastIndexOf(" ");
    return (at > limit / 2 ? cs.slice(0, at) : cs).join("")
      .replace(/( (an?|the|of|in|on|at|to|for|with|by|from|and|or|as|that|which|who|is|are|its|than))+$/, "").replace(/[ ,;]+$/, "") + "…";
  }
  /** The meaning of a word outside any sentence: its most usual part of speech. */
  function glossOf(Lg, lemma, forms = []) {
    const own = k => Object.prototype.hasOwnProperty.call(Lg.gloss, k);
    for (const k of [lemma, lemma.toLowerCase(), ...forms, ...forms.map(f => f.toLowerCase())]) {
      if (own(k)) return CJK.has(Lg.lang) ? Lg.gloss[k] : classLines(Lg.gloss[k])[0][2];
    }
    if (!CJK.has(Lg.lang)) for (const f of [lemma, ...forms]) { const o = optionsOf(Lg, f, lemma); if (o.length) return o[0][3]; }
    return "";
  }
  const escHtml = s => String(s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#x27;"}[c]));

  function mark(text, spans, ids) {
    const out = [];
    let at = 0;
    for (const [a, b, wid] of spans.slice().sort((x, y) => x[0] - y[0] || x[1] - y[1] || cmpStr(String(x[2]), String(y[2])))) {
      if (ids.has(wid)) { out.push(escHtml(text.slice(at, a))); out.push("<b>" + escHtml(text.slice(a, b)) + "</b>"); at = b; }
    }
    out.push(escHtml(text.slice(at)));
    return out.join("");
  }

  /** Everything the reader shows: each session's study list with an example from its pages, and
   * its pages with every word to gloss marked (pack.py's pack_data). With `all`, words already
   * learned or known are marked too (kind 3), so the reader can show any word's meaning on tap. */
  function packData(doc, course, Lg, {all = false} = {}) {
    const forms = new Map(), idOf = (w, [head, cls]) => `${w}\0${head}\0${cls}`;
    for (const p of doc.paragraphs.slice(doc.start)) for (const ds of p.sentences) ds.tokens.forEach((t, k) => {
      if (t.key === null) return;
      const id = idOf(t.key, meaningAt(Lg, ds, k, t.key));
      if (!forms.has(id)) forms.set(id, new Map());
      const m = forms.get(id);
      m.set(t.text, (m.get(t.text) || 0) + 1);
    });
    const ids = new Map(), words = [];
    const wid = (ds, k, w) => {
      const use = meaningAt(Lg, ds, k, w), id = idOf(w, use);
      if (!ids.has(id)) {
        let form = w, most = 0;
        for (const [f, n] of forms.get(id) || []) if (n > most) { most = n; form = f; }
        ids.set(id, words.length);
        words.push([use[0], form, use[2], shortGloss(use[2], ROOM[Lg.lang])]);
      }
      return ids.get(id);
    };
    const known = course.known, learnedBefore = new Set(known);
    const sessions = [];
    for (const s of course.sessions) {
      const nw = new Set(s.learn);
      const paras = [], sentList = [];
      for (let i = s.paragraphs[0]; i < s.paragraphs[1]; i++) {
        const ps = [];
        for (const ds of doc.paragraphs[i].sentences) {
          const spans = [];
          ds.tokens.forEach((t, k) => {
            if (t.key === null) return;
            const ws = [t.key, ...t.extra];
            const n1 = ws.find(w => nw.has(w));
            if (n1 !== undefined) spans.push([t.start, t.end, 1, wid(ds, k, n1)]);
            else {
              const n2 = ws.find(w => !course.learned.has(w) && !known.has(w));
              if (n2 !== undefined) spans.push([t.start, t.end, 2, wid(ds, k, n2)]);
              else if (all) spans.push([t.start, t.end, 3, wid(ds, k, t.key)]);
            }
          });
          ps.push([ds.text, spans]);
          sentList.push([ds, new Set(wordsOf(ds).filter(w => !known.has(w)))]);
        }
        paras.push(ps);
      }
      const have = new Set(learnedBefore), gl = new Set(s.glossed.keys());
      const learn = [];
      const left = u => { let n = 0; for (const x of u) if (!have.has(x) && !gl.has(x)) n++; return n; };
      for (const w of s.learn) {
        const before = sentList.filter(([, u]) => {
          if (!u.has(w)) return false;
          for (const x of u) if (x !== w && !have.has(x) && !gl.has(x)) return false;
          return true;
        });
        have.add(w);
        let ds, lft;
        if (before.length) {
          ds = before.reduce((a, b) => (b[0].text.length < a[0].text.length ? b : a))[0]; lft = 0;
        } else {
          const cands = sentList.filter(([, u]) => u.has(w));
          const best = cands.reduce((a, b) => {
            const la = left(a[1]), lb = left(b[1]);
            return lb < la || (lb === la && b[0].text.length < a[0].text.length) ? b : a;
          });
          ds = best[0]; lft = left(best[1]);
        }
        const at = ds.tokens.map((t, k) => k).filter(k => ds.tokens[k].key !== null && (ds.tokens[k].key === w || ds.tokens[k].extra.includes(w)));
        const spans = at.map(k => [ds.tokens[k].start, ds.tokens[k].end, w]);
        learn.push([wid(ds, at[0], w), mark(ds.text, spans, new Set([w])), lft]);
      }
      for (const w of nw) learnedBefore.add(w);
      let glosses = 0;
      for (const v of s.glossed.values()) glosses += v;
      sessions.push({title: s.title, learn, paras, tokens: s.tokens, glosses});
    }
    return {lang: doc.lang, words, sessions, source: Lg.source};
  }

  // ------------------------------------------------------- pages for reading
  const sentenceTokens = s => s.tokens.length;

  /** Screen-sized pages of the story, about `size` words each. A page ends at a paragraph break,
   * or at a sentence break inside a long paragraph; a chapter heading starts a new page. A page is
   * {pieces: [[paragraph, first sentence, end sentence], ...], tokens, chapter}. */
  function pagesOf(doc, size = 220) {
    const pages = [], pars = doc.paragraphs;
    let cur = null, chapter = "";
    const open = () => { cur = {pieces: [], tokens: 0, chapter}; pages.push(cur); };
    for (let i = doc.start; i < pars.length; i++) {
      const p = pars[i], n = p.sentences.length;
      const total = p.sentences.reduce((a, s) => a + sentenceTokens(s), 0);
      if (p.heading) {
        chapter = p.sentences.map(s => s.text).join(" ");
        if (!cur || cur.tokens >= 0.3 * size) open();
        cur.chapter = chapter;
        cur.pieces.push([i, 0, n]); cur.tokens += total;
        continue;
      }
      if (!cur) open();
      if (total <= 1.6 * size) {
        if (cur.tokens > 0.5 * size && cur.tokens + total > 1.6 * size) open();
        cur.pieces.push([i, 0, n]); cur.tokens += total;
        if (cur.tokens >= size) cur = null;
        continue;
      }
      let a = 0;                                   // a long paragraph: cut between sentences
      for (let k = 0; k < n; k++) {
        cur.tokens += sentenceTokens(p.sentences[k]);
        if (cur.tokens >= size && k + 1 < n) { cur.pieces.push([i, a, k + 1]); a = k + 1; open(); }
      }
      cur.pieces.push([i, a, n]);
      if (cur.tokens >= size) cur = null;
    }
    return pages;
  }

  function* pageSentences(doc, page) {
    for (const [pi, a, b] of page.pieces) for (let k = a; k < b; k++) yield doc.paragraphs[pi].sentences[k];
  }

  /** The words a page introduces: words worth learning met on it that the reader does not know and
   * has not met as new words before, at most `perPage`, preferring those the rest of the book uses
   * most (`occ`: occurrences from this page on); in reading order. */
  function introductionsOn(doc, page, learned, isDone, perPage, occ) {
    const cands = [], seen = new Set();
    for (const s of pageSentences(doc, page)) for (const w of wordsOf(s)) {
      if (learned.has(w) && !isDone(w) && !seen.has(w)) { seen.add(w); cands.push(w); }
    }
    const pick = new Set(cands.slice().sort((x, y) => ((occ.get(y) || 0) - (occ.get(x) || 0)) || cmpStr(x, y)).slice(0, perPage));
    return cands.filter(w => pick.has(w));
  }

  /** Words to pages, exactly: `gains[i]` lists [page, gain] for word i, the pages it may go to; each
   * word goes to at most one page, each page takes at most `cap` words, and the total gain is the
   * largest possible (`cap` a number, or one per page). A min-cost flow (source -> word -> page ->
   * sink), primal-dual: Dijkstra with
   * potentials finds the cheapest augmenting cost, then a blocking flow (Dinic) on the arcs of
   * reduced cost 0 takes every path of that cost; it stops when a path would gain nothing. Returns
   * each word's page, or -1. */
  function assignPages(gains, nPages, cap) {
    const n = gains.length, S = n + nPages, T = S + 1, V = T + 1;
    const E = 2 * (n + nPages + gains.reduce((a, g) => a + g.length, 0));
    const head = new Int32Array(V).fill(-1), to = new Int32Array(E), next = new Int32Array(E), res = new Int32Array(E), cost = new Float64Array(E);
    let m = 0;
    const arc = (a, b, c, w) => {
      to[m] = b; res[m] = c; cost[m] = w; next[m] = head[a]; head[a] = m++;
      to[m] = a; res[m] = 0; cost[m] = -w; next[m] = head[b]; head[b] = m++;
      return m - 2;
    };
    const pot = new Float64Array(V), wordArcs = gains.map(() => []);
    for (let p = 0; p < nPages; p++) arc(n + p, T, typeof cap === "number" ? cap : cap[p], 0);
    gains.forEach((g, i) => {
      arc(S, i, 1, 0);
      for (const [p, gain] of g) { wordArcs[i].push([arc(i, n + p, 1, -gain), p]); pot[n + p] = Math.min(pot[n + p], -gain); }
    });
    for (let p = 0; p < nPages; p++) pot[T] = Math.min(pot[T], pot[n + p]);   // shortest distances: reduced costs >= 0
    const reduced = e => cost[e] + pot[to[e ^ 1]] - pot[to[e]];
    const dist = new Float64Array(V), done = new Uint8Array(V), level = new Int32Array(V), it = new Int32Array(V);
    const hk = new Float64Array(E + V), hv = new Int32Array(E + V), queue = new Int32Array(V), path = new Int32Array(V);
    for (;;) {
      dist.fill(Infinity); done.fill(0);                       // Dijkstra on reduced costs, to T
      dist[S] = 0;
      let size = 0;
      const push = (k, v) => {
        let i = size++;
        while (i > 0) { const p = (i - 1) >> 1; if (hk[p] <= k) break; hk[i] = hk[p]; hv[i] = hv[p]; i = p; }
        hk[i] = k; hv[i] = v;
      };
      push(0, S);
      while (size) {
        const d = hk[0], v = hv[0], k = hk[--size], x = hv[size];
        let i = 0;
        for (;;) {
          let c = 2 * i + 1;
          if (c >= size) break;
          if (c + 1 < size && hk[c + 1] < hk[c]) c++;
          if (hk[c] >= k) break;
          hk[i] = hk[c]; hv[i] = hv[c]; i = c;
        }
        hk[i] = k; hv[i] = x;
        if (done[v]) continue;
        done[v] = 1;
        if (v === T) break;
        for (let e = head[v]; e >= 0; e = next[e]) {
          if (!res[e]) continue;
          const u = to[e], nd = d + reduced(e);
          if (nd < dist[u]) { dist[u] = nd; push(nd, u); }
        }
      }
      if (dist[T] === Infinity) break;
      for (let v = 0; v < V; v++) pot[v] += Math.min(dist[v], dist[T]);
      if (pot[T] - pot[S] >= 0) break;                         // the cheapest path gains nothing
      for (;;) {                                               // blocking flows on the arcs of reduced cost 0
        level.fill(-1); level[S] = 0;
        let qa = 0, qb = 0;
        queue[qb++] = S;
        while (qa < qb) {
          const v = queue[qa++];
          for (let e = head[v]; e >= 0; e = next[e]) if (res[e] && level[to[e]] < 0 && reduced(e) === 0) { level[to[e]] = level[v] + 1; queue[qb++] = to[e]; }
        }
        if (level[T] < 0) break;
        it.set(head);
        let depth = 0, v = S;                                  // every path carries one unit (word arcs have capacity 1)
        for (;;) {
          if (v === T) {
            for (let k = 0; k < depth; k++) { res[path[k]]--; res[path[k] ^ 1]++; }
            depth = 0; v = S;
            continue;
          }
          let e = it[v];
          while (e >= 0 && !(res[e] && level[to[e]] === level[v] + 1 && reduced(e) === 0)) e = next[e];
          it[v] = e;
          if (e >= 0) { path[depth++] = e; v = to[e]; continue; }
          if (v === S) break;
          level[v] = -1;                                       // a dead end for this phase
          v = to[path[--depth] ^ 1];
          it[v] = next[it[v]];
        }
      }
    }
    return wordArcs.map(a => { const hit = a.find(([e]) => !res[e]); return hit ? hit[1] : -1; });
  }

  /** Per page, the tokens that contain each word: Map word -> count, computed once for a book's pages. */
  const COUNTS = new WeakMap();
  function pageCounts(doc, pages) {
    if (!COUNTS.has(pages)) COUNTS.set(pages, pages.map(pg => {
      const here = new Map();
      for (const s of pageSentences(doc, pg)) for (const t of s.tokens) {
        if (t.key === null) continue;
        for (const w of new Set([t.key, ...t.extra])) here.set(w, (here.get(w) || 0) + 1);
      }
      return here;
    }));
    return COUNTS.get(pages);
  }

  /** What a word still costs after it is introduced on page occ[i][0] (occ: its pages, [page,
   * tokens], in order), with memory M, along the path its memory takes if the reader never taps
   * (remember): each later page shows its meaning again (`shown`, a gloss) or hides it, at the risk
   * of a tap (`taps`, 1 - recall there). */
  function afterIntroduction(occ, i, M) {
    let m = remember(undefined, occ[i][0], "i", M), shown = 0, taps = 0;
    for (let k = i + 1; k < occ.length; k++) {
      const q = occ[k][0], r = recall(m, q);
      if (r < M.show) { shown++; m = remember(m, q, "h", M); }
      else { taps += 1 - r; m = remember(m, q, "s", M); }
    }
    return {shown, taps};
  }

  /** The words to introduce on each page from page `from` on: each word worth learning that is not
   * done goes to at most one page where it occurs, at most `perPage` a page, so as to avoid the most
   * hints. A word introduced on page p saves its tokens from p on, less what forgetting costs after
   * it with `memory` (afterIntroduction): each page that shows its meaning again and the expected
   * taps; with `memory` null it is never forgotten. Exact (assignPages, on gains rounded to 1/1000
   * of a gloss) over the next `horizon` pages; a word can also be left for after them, where it is
   * taken to be introduced on its first page, with room. bench/pages_bench.py measures the plan
   * without forgetting against introductionsOn, bench/forget_bench.js both plans with it. Returns
   * Map word -> page, for the pages of the horizon. */
  function introductionPlan(doc, pages, learned, isDone, perPage, from = 0, horizon = HORIZON, memory = MEMORY) {
    const end = Math.min(pages.length, from + horizon), counts = pageCounts(doc, pages), occ = new Map();
    for (let p = from; p < pages.length; p++) for (const [w, c] of counts[p]) {
      if (!learned.has(w) || isDone(w) || (p >= end && !occ.has(w))) continue;
      if (!occ.has(w)) occ.set(w, []);
      occ.get(w).push([p, c]);
    }
    const words = [], seen = new Set();                            // by last page in the horizon, as before
    for (let p = end - 1; p >= from; p--) for (const w of counts[p].keys()) if (occ.has(w) && !seen.has(w)) { seen.add(w); words.push(w); }
    const gains = words.map(w => {
      const o = occ.get(w), rest = [];
      for (let k = o.length - 1, sum = 0; k >= 0; k--) rest[k] = sum += o[k][1];
      const value = k => { if (!memory) return rest[k]; const a = afterIntroduction(o, k, memory); return rest[k] - a.shown - a.taps; };
      const j = o.findIndex(([p]) => p >= end), later = j < 0 ? 0 : value(j);
      const g = [];
      for (let k = o.length - 1; k >= 0; k--) {
        if (o[k][0] >= end) continue;
        const x = memory ? Math.round(GAIN_SCALE * (value(k) - later)) : value(k) - later;
        if (x > 0) g.push([o[k][0] - from, x]);
      }
      return g;
    });
    const at = assignPages(gains, end - from, perPage), plan = new Map();
    words.forEach((w, i) => { if (at[i] >= 0) plan.set(w, at[i] + from); });
    return plan;
  }

  /** The words page p introduces, for a reader going forward: `introducer(...)(p)`, in reading
   * order. A book whose words and pages make a small enough problem is planned whole, exactly;
   * a larger one `horizon` pages ahead (introductionPlan), planned again halfway through. It plans
   * again when a page is opened out of order; `isDone` is asked again on each page. */
  function introducer(doc, pages, learned, isDone, perPage, horizon = null, memory = MEMORY) {
    let plan = null, from = 0, next = -1, ahead = 0;
    const counts = pageCounts(doc, pages);
    return p => {
      if (!plan || p !== next || p >= from + Math.ceil(ahead / 2)) {
        ahead = horizon;
        if (ahead === null) {                                     // the size of the whole problem from p
          let arcs = 0;
          for (let q = p; q < pages.length && arcs <= EXACT_ARCS; q++) for (const w of counts[q].keys()) if (learned.has(w) && !isDone(w)) arcs++;
          ahead = arcs <= EXACT_ARCS ? Infinity : HORIZON;
        }
        plan = introductionPlan(doc, pages, learned, isDone, perPage, p, ahead, memory);
        from = p;
      }
      next = p + 1;
      const out = [];
      for (const s of pageSentences(doc, pages[p])) for (const w of wordsOf(s)) if (plan.get(w) === p && !isDone(w) && !out.includes(w)) out.push(w);
      return out;
    };
  }

  /** Occurrences of each word from page `from` on. */
  function occurrencesFrom(doc, pages, from = 0) {
    const occ = new Map();
    for (let p = from; p < pages.length; p++) for (const s of pageSentences(doc, pages[p])) for (const w of wordsOf(s)) occ.set(w, (occ.get(w) || 0) + 1);
    return occ;
  }

  /** Reading the whole book from `fromPage` with `known` words: per page, the share of its words
   * the reader knows before it, the words it introduces, the words that get a hint, and, for the
   * words it introduced, the meanings shown again and the expected taps with memory `judge`, if the
   * reader never taps (as afterIntroduction). Pages introduce words by introductionPlan with
   * `memory`, or with `greedy` by introductionsOn. */
  function simulate(doc, pages, learned, known, perPage, fromPage = 0, introduced = new Set(),
                    {greedy = false, horizon = null, memory = MEMORY, judge = memory || MEMORY} = {}) {
    const met = new Set(introduced), out = [], occ = occurrencesFrom(doc, pages, fromPage), mind = new Map(), counts = pageCounts(doc, pages);
    const isDone = w => known.has(w) || met.has(w), intro = introducer(doc, pages, learned, isDone, perPage, horizon, memory);
    for (let p = fromPage; p < pages.length; p++) {
      const fresh = greedy ? introductionsOn(doc, pages[p], learned, isDone, perPage, occ) : intro(p);
      let shown = 0, taps = 0;
      for (const w of counts[p].keys()) {
        const m = mind.get(w);
        if (!m) continue;
        const r = recall(m, p);
        if (r < judge.show) { shown++; mind.set(w, remember(m, p, "h", judge)); }
        else { taps += 1 - r; mind.set(w, remember(m, p, "s", judge)); }
      }
      for (const w of fresh) mind.set(w, remember(undefined, p, "i", judge));
      for (const s of pageSentences(doc, pages[p])) for (const w of wordsOf(s)) occ.set(w, occ.get(w) - 1);
      let tok = 0, knownTok = 0, hinted = 0;
      for (const s of pageSentences(doc, pages[p])) for (const t of s.tokens) {
        if (t.key === null) continue;
        tok++;
        const ws = [t.key, ...t.extra];
        if (ws.every(w => known.has(w) || met.has(w))) knownTok++;
        else if (!ws.some(w => fresh.includes(w))) hinted++;
      }
      for (const w of fresh) met.add(w);
      out.push({page: p, known: tok ? knownTok / tok : 1, introduced: fresh.length, hinted, shown, taps, tokens: tok});
    }
    return out;
  }

  /** Memory of a word being learned, with time counted in pages: on page p the reader recalls it
   * with probability 2^(-(p - t) / h), t the page of its last event and h its half-life in pages
   * (half-life regression, Settles & Meeder 2016). Events: "i" introduced; "s" met with its meaning
   * hidden and not tapped; "h" met with its meaning shown; "t" tapped for its meaning (forgotten);
   * "r" and "f" remembered and forgotten on a review card. A success multiplies h by more the less
   * likely recall was, and meeting the word in the text counts `passive` of a card; a lapse keeps
   * `lapse` of what it has above `hMin` (smooth, so that the fit can find `lapse`). The page shows the meaning below recall `show` and asks the reader to recall it (meaning on
   * tap) below `check`. The numbers are starting guesses; app/fit_memory.js fits them to readers'
   * events. */
  const MEMORY = {h0: 6, hMin: 2, passive: 0.3, base: 0.5, boost: 4, lapse: 0.4, show: 0.5, check: 0.9};
  const recall = (m, p) => m ? Math.pow(2, -Math.max(0, p - m.t) / m.h) : 0;
  /** The memory after an event on page p ({h, t}, or undefined for a word not introduced), with
   * the numbers `M`. */
  function remember(m, p, code, M = MEMORY) {
    if (code === "i") return {h: M.h0, t: p};
    if (!m || p < m.t) return m;                               // before the word was met: nothing to learn
    const r = recall(m, p);
    if (code === "s" || code === "r") return {h: m.h * (1 + (code === "s" ? M.passive : 1) * (M.base + M.boost * (1 - r))), t: p};
    if (code === "t" || code === "f") return {h: m.h > M.hMin ? M.hMin + (m.h - M.hMin) * M.lapse : m.h, t: p};
    if (code === "h") return {h: m.h, t: p};
    return m;
  }
  /** Memory of each word from its events, {word: ["12i", "14s", ...]} in the order they happened. */
  function memoryOf(events, M = MEMORY) {
    const mem = new Map();
    for (const [w, evs] of Object.entries(events)) {
      let m;
      for (const e of evs) m = remember(m, parseInt(e, 10), e[e.length - 1], M);
      if (m) mem.set(w, m);
    }
    return mem;
  }

  // ---------------------------------------------------------- fitting memory
  /* Fitting the numbers in MEMORY to what readers did (app/fit_memory.js from the command line, the
   * app as it reads). Each time a page showed a word being learned with its meaning hidden, the
   * reader tapped it (forgot it) or not; each review card was remembered or forgotten. Replaying a
   * word's earlier events gives its recall r there, and the model's chance of forgetting is 1 - r,
   * times the tap rate on a page (a reader who forgets may read on without tapping; a card always
   * asks), kept within [SLIP, 1 - SLIP]. Taps are only seen where the app hid the meaning, which it
   * decided from earlier events, so this does not bias the fit. */
  const SLIP = 0.01;
  const SCALE = {h0: "log", passive: "log", base: "log", boost: "log", lapse: "logit", tap: "logit"};
  const OBSERVED = {s: 0, t: 1, r: 0, f: 1};               // 1: forgotten
  const to = (k, v) => SCALE[k] === "log" ? Math.log(v) : Math.log(v / (1 - v));
  const from = (k, x) => SCALE[k] === "log" ? Math.exp(x) : 1 / (1 + Math.exp(-x));

  /** Every observation in the event logs, replayed with numbers M: [chance of forgetting, forgotten, kind]. */
  function memoryObservations(logs, M, tap = 1) {
    const out = [];
    for (const events of logs) for (const evs of Object.values(events)) {
      let m;
      for (const e of evs) {
        const p = parseInt(e, 10), c = e[e.length - 1];
        if (m && p >= m.t && c in OBSERVED) {
          const q = (c === "s" || c === "t" ? tap : 1) * (1 - recall(m, p));
          out.push([Math.min(1 - SLIP, Math.max(SLIP, q)), OBSERVED[c], c === "s" || c === "t" ? "page" : "card"]);
        }
        m = remember(m, p, c, M);
      }
    }
    return out;
  }
  const memoryLogLik = (logs, M, tap) => memoryObservations(logs, M, tap).reduce((a, [q, y]) => a + Math.log(y ? q : 1 - q), 0);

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
  function fitMemory(logs, keys = ["h0", "passive", "lapse"], base = MEMORY, tap = 1) {
    const start = keys.map(k => to(k, k === "tap" ? (tap < 1 ? tap : 0.9) : base[k]));
    const numbers = x => {
      const M = {...base}, out = {M, tap};
      keys.forEach((k, i) => { if (k === "tap") out.tap = from(k, x[i]); else M[k] = from(k, x[i]); });
      return out;
    };
    const f = x => { const {M, tap: t} = numbers(x); return -memoryLogLik(logs, M, t); };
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
  function memoryCalibration(obs) {
    const bands = [0, 0.5, 0.7, 0.8, 0.9, 0.95, 1.0001].map((a, i, B) => i ? [B[i - 1], a] : null).filter(Boolean);
    return bands.map(([a, b]) => {
      const inside = obs.filter(([q]) => 1 - q >= a && 1 - q < b);
      return {band: [a, Math.min(b, 1)], n: inside.length, predicted: inside.reduce((s, [q]) => s + 1 - q, 0) / (inside.length || 1),
              observed: inside.reduce((s, [, y]) => s + 1 - y, 0) / (inside.length || 1)};
    });
  }

  /** A reader's own memory numbers, fitted (fitMemory) to their event logs once there is enough to go
   * on: at least `minLapses` lapses (taps on hidden meanings, forgotten cards) among `minObs`
   * observations; within bounds that keep a short or odd log from running away. Returns {ready, n,
   * lapses, M (the fitted numbers, or base), est, ll, ll0 (base's), calibration, before (base's)}. */
  const FIT_BOUNDS = {h0: [1, 100], passive: [0.01, 3], lapse: [0.02, 0.98]};
  function readerMemory(logs, base = MEMORY, {minLapses = 30, minObs = 300} = {}) {
    const obs = memoryObservations(logs, base), lapses = obs.filter(o => o[1]).length;
    const out = {ready: false, n: obs.length, lapses, M: base, ll0: obs.reduce((a, [q, y]) => a + Math.log(y ? q : 1 - q), 0),
                 before: memoryCalibration(obs)};
    if (lapses < minLapses || obs.length < minObs) return out;
    const res = fitMemory(logs, Object.keys(FIT_BOUNDS), base), M = {...base};
    for (const [k, [lo, hi]] of Object.entries(FIT_BOUNDS)) M[k] = Math.min(hi, Math.max(lo, res.M[k]));
    return {...out, ready: true, M, est: res.est, ll: res.ll, calibration: memoryCalibration(memoryObservations(logs, M))};
  }

  const api = {CJK, segment, pagesOf, pageSentences, pageCounts, introductionsOn, assignPages, afterIntroduction, introductionPlan, introducer, occurrencesFrom, simulate,
               MEMORY, recall, remember, memoryOf, memoryObservations, memoryLogLik, fitMemory, memoryCalibration, readerMemory, loadLanguage, lemmaOf, stripGutenberg, splitParagraph, tokenSpans, isHeading, paragraphsFromText,
               analyze, sessionsOf, wordsOf, storyUnits, rentOrBuyRule, greedy, unlockOrder, buildCourse, courseStats,
               tradeoff, rankedLemmas, knownKeys, ROOM, shortGloss, glossOf, tagsOf, readSentence, meaningAt, otherReadings, packData, KEEP};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.Readfirst = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
