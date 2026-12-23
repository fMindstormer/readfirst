"""How translators rendered the words of public-domain novels: this makes readfirst/evidence/, and tests it.

Each novel is set against its published English translation, passage by passage (dynamic programming over
groups of one to four sentences, scored by the dictionary words they share and by their lengths). Then:

  - a written form can belong to several parts of speech. Where the translation has a meaning of only one
    of them, that one gets a vote (*viajero*: "traveller", so a noun). The votes help the tagger; the same is
    done for headwords (*miente* is from *mentir*, "to lie", not *mentar*);
  - every word then gets its reading, a headword and part of speech, and IBM model 1 (expectation
    maximisation) estimates how often each English word renders each reading. That orders the senses the
    dictionary lists, and adds the few it lacks (*reponer*, "to reply");
  - the same estimates for Spanish and French, read from the English side and joined to WordNet by the Open
    Multilingual Wordnet, order the senses of English words.

    python -m bench.translations              makes readfirst/evidence/*.tsv
    python -m bench.translations --test       how often the meaning shown under a word is in the published
                                              translation of its passage, on novels the evidence does not include

It keeps about 400 MB of downloads in bench/translations/ (not part of the repository). Candide and Die Verwandlung
are samples in the app, so they stay out of the evidence for good.
"""
import json
import math
import multiprocessing
import re
import sys
import time
import zipfile
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

import numpy as np
import simplemma

from wordfreq import zipf_frequency

from readfirst.dictionary import (BASE, EVIDENCE, LATIN, STOP, WORDNET, Evidence, compile_glosses, compile_language, content, english,
                                  fixed_phrases, read_wordnet, sense, sources)
from readfirst.meanings import Meanings, reflexive, short_gloss
from readfirst.text import analyze

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "bench" / "translations"
# Project Gutenberg numbers: the original (its volumes) and the translation
NOVELS = {
    "es": {"perfecta": ("15725", "2462"), "quijote": ("2000", "996"), "jinetes": ("24536", "1484"), "mare": ("23236", "11697"),
           "barraca": ("14944", "38165"), "catedral": ("16670", "12041"), "sangre": ("26983", "54222"), "naranjos": ("30122", "11674"),
           "muertos": ("21651", "27068"), "maja": ("43030", "18876"), "enemigos": ("37139", "38458"), "pepita": ("17223", "30236"),
           "trafalgar": ("16961", "47980"), "marta": ("32364", "37969"), "poder": ("24601", "38393 38394")},
    "fr": {"candide": ("4650", "19942"), "tour": ("800", "103"), "bovary": ("14155", "2413"), "monte": ("17989", "1184"),
           "lieues": ("54873", "2488"), "mousquetaires": ("13951", "1257"), "centre": ("4791", "18857"), "ile": ("14287", "1268"),
           "miserables": ("17489 17493 17494", "135"), "paris": ("19657", "2610"), "fantome": ("62215", "175"),
           "chambre": ("13765", "1685"), "grandet": ("11049", "1715"), "rouge": ("798", "44747"), "chartreuse": ("796", "57638"),
           "strogoff": ("7442", "1842"), "ballon": ("4548", "3526"), "camelias": ("2419", "1608")},
    "de": {"verwandlung": ("22367", "5200"), "siddhartha": ("2499", "2500"), "heidi": ("7500 7512", "1448"), "werther": ("2407 2408", "2527"),
           "schatzinsel": ("49424", "120"), "weihnacht": ("22465", "46"), "alice": ("19778", "11"), "sawyer": ("30165", "74"),
           "courier": ("34064", "1842"), "karenina": ("44956 44957", "1399"), "raskolnikoff": ("58238", "2554"), "idiot": ("60340", "2638"),
           "karamasoff": ("67541", "28054"), "schlemihl": ("31538", "21943"), "undine": ("18752", "3714"), "maja": ("21021", "22354")}}
SAMPLES = {"candide", "verwandlung"}
PART = {"15725": (r"DOÑA PERFECTA(?=\s+I\s)", r"\n +NOTES\n")}        # an annotated edition: only the novel itself
GITENBERG = "https://raw.githubusercontent.com/GITenberg/"
LIST = "https://raw.githubusercontent.com/gitenberg-dev/gitberg/master/gitenberg/data/GITenberg_repo_list.tsv"
OMW = "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/omw-1.4.zip"
WORDNETS = {"es": "omw-1.4/mcr/wn-data-spa.tab", "fr": "omw-1.4/fra/wn-data-fra.tab"}     # MCR 3.0 (CC BY 3.0); WOLF (CeCILL-C)


# ------------------------------------------------------------------ the novels
def download(name, url):
    path = WORK / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(urlopen(url).read())
    return path


def gutenberg(number):
    """The text of a Project Gutenberg book, from GITenberg's copy."""
    path = WORK / "books" / f"pg{number}.txt"
    if not path.exists():
        repo = next(ln.split("\t")[1] for ln in download("list.tsv", LIST).read_text(encoding="utf-8").splitlines() if ln.split("\t")[0] == number)
        for name in (f"{number}-0", f"{number}-8", number):
            try:
                download(f"books/pg{number}.txt", f"{GITENBERG}{repo}/master/{name}.txt")
                break
            except OSError:
                pass
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    text = text.replace("\r\n", "\n")
    m = re.search(r"\*\*\*\s*START OF[^\n]*\n", text)
    text = text[m.end():] if m else text
    m = re.search(r"\*\*\*\s*END OF|^End of (the )?Project Gutenberg", text, re.M)
    text = text[:m.start()] if m else text
    if number in PART:
        first, last = PART[number]
        text = text[[m.start() for m in re.finditer(first, text)][-1]:]
        text = text[:re.search(last, text).start()]
    return re.sub(r"=\d+=|\[\d+\]|_", "", text)                        # footnote numbers, italics


def joined(m):
    """"to-day", "arm-chair" as they are written now; "well-known" stays."""
    word = m.group(1) + m.group(2)
    return word if zipf_frequency(word, "en") >= 2.5 else m.group()


@lru_cache(None)
def novel(lang, name):
    """Its sentences, analysed, and the sentences of its translation."""
    src, eng = NOVELS[lang][name]
    doc, _ = analyze("\n\n".join(gutenberg(n) for n in src.split()), lang)
    out, _ = analyze(re.sub(r"\b([^\W\d_]{2,})-([^\W\d_]{2,})\b", joined, "\n\n".join(gutenberg(n) for n in eng.split())), "en")
    size = lambda paragraphs: sum(len(s.text) for p in paragraphs for s in p.sentences)
    original, translated = doc.paragraphs[doc.start:], out.paragraphs[out.start:]
    if size(translated) > 1.3 * size(original):                       # the first volumes, against the whole translation
        total, k = 0, 0
        while total < 1.06 * size(original):
            total += size([translated[k]])
            k += 1
        translated = translated[:k]
    return [s for p in original for s in p.sentences], [s.text for p in translated for s in p.sentences]


@lru_cache(None)
def words_in(text):
    """The words of an English passage that carry meaning, as written."""
    return [w for w in LATIN.findall(text) if w.lower() not in STOP and len(w) > 1]


GROUPS = [(1, 1), (1, 2), (2, 1), (1, 3), (3, 1), (2, 2), (1, 0), (1, 4), (0, 1)]


def align(sentences, translated, meanings, width=700, skip=0.6):
    """[(a, b, c, d)]: sentences a:b of the original are sentences c:d of the translation. `meanings(token)` gives
    every English word the dictionary has for a token, whatever the sense, so that the alignment favours none."""
    n, m = len(sentences), len(translated)
    where = defaultdict(list)
    for j, text in enumerate(translated):
        for w in {english(w) for w in words_in(text)}:
            where[w].append(j)
    where = {w: (np.array(js), min(3.0, math.log(m / len(js)) / 2.2)) for w, js in where.items() if len(js) < 0.06 * m}
    size, esize = (np.array([0] + [len(x) for x in xs], float).cumsum() for xs in ([s.text for s in sentences], translated))
    ratio = esize[-1] / size[-1]
    low = np.clip(size / size[-1] * m - width, 0, m).astype(int)       # stay near the diagonal
    high = np.clip(size / size[-1] * m + width, 0, m).astype(int)
    low[0], high[-1] = 0, m
    best, back, shared = {0: np.full(high[0] + 1, -1e18)}, [], {}
    best[0][0] = 0
    best[0] = np.maximum(best[0], -skip * np.arange(high[0] + 1))
    back.append(np.full(high[0] + 1, len(GROUPS) - 1, np.int8))
    for i in range(1, n + 1):
        hits = [where[w] for w in sorted(set().union(*map(meanings, sentences[i - 1].tokens))) if w in where] if sentences[i - 1].tokens else []
        row = np.bincount(np.concatenate([js for js, _ in hits]), np.concatenate([np.full(len(js), x) for js, x in hits]), m) if hits else np.zeros(m)
        shared[i] = np.concatenate(([0], (row / math.sqrt(len(sentences[i - 1].tokens) + 3)).cumsum()))
        js = np.arange(low[i], high[i] + 1)
        top, via = np.full(len(js), -1e18), np.zeros(len(js), np.int8)
        for g, (a, b) in enumerate(GROUPS[:-1]):
            p = i - a
            if p < 0:
                continue
            ok = (js - b >= low[p]) & (js - b <= high[p])
            j = js[ok]
            if not len(j):
                continue
            v = best[p][j - b - low[p]] - skip
            if b:
                together = sum(shared[i - k][j] - shared[i - k][j - b] for k in range(a))
                d = np.log((esize[j] - esize[j - b] + 5) / (ratio * (size[i] - size[p]) + 5))
                v = v + skip + together - 1.5 * d * d - 0.35 * (a + b - 2)
            better = v > top[ok]
            at = np.flatnonzero(ok)[better]
            top[at], via[at] = v[better], g
        run = np.maximum.accumulate(top + skip * js) - skip * js       # leave out sentences of the translation
        via[run > top + 1e-9] = len(GROUPS) - 1
        best[i] = np.maximum(top, run)
        back.append(via)
        best.pop(i - 3, None)
        shared.pop(i - 3, None)
    i, j, out = n, m, []
    while i > 0 or j > 0:
        a, b = GROUPS[back[i][j - low[i]]]
        if a and b:
            out.append((i - a, i, j - b, j))
        i, j = i - a, j - b
    return out[::-1]


# ----------------------------------------------------- one language, book by book
class Language:
    """A language's sources, and the dictionary compiled from them without any evidence."""

    def __init__(self, lang):
        self.lang, self.sources = lang, sources(lang, WORK / "sources")
        raw, forms = self.sources[:2]
        self.entries, _ = compile_glosses({h: ss for h, ss in raw.items() if " " not in h})
        self.words = defaultdict(dict)                 # {headword: {class: content words of its first senses}}
        self.exact = defaultdict(set)                  # {(headword, class): the ones that are an equivalent by themselves}
        self.first = {}                                # {(headword, class): of its first sense}
        self.senses = defaultdict(set)                 # {English word: the (headword, sense) it is an equivalent in}
        for h, ss in {**{h: ss for h, ss in raw.items() if " " not in h}, **fixed_phrases(lang, raw)}.items():
            for k, (c, text, labels) in enumerate(ss):
                c, eqs, _, _ = sense(c, text, labels)
                c = "v" if c == "z" else c
                for w in {w for e in eqs if len(content(e)) == 1 for w in content(e)}:
                    self.senses[w].add((h, k))
                got = self.words[h].setdefault(c, [])
                self.exact[h, c] |= {w for e in eqs if len(content(e)) == 1 for w in content(e)}
                if eqs and len(got) < 8:
                    got.append(frozenset().union(*map(content, eqs)))
            for c, got in self.words[h].items():
                self.first[h, c] = got[0] if got else frozenset()
                self.words[h][c] = frozenset().union(*got)
        # every headword a form can have, not only those that add a part of speech
        self.all = Meanings(lang, {"": self.entries, "forms": {f: "|".join(hs) for f, hs in forms.items()}})

    @lru_cache(None)
    def meanings(self, form, key):
        return frozenset().union(*(self.words[h].get(c, frozenset()) for h, c, _, _ in self.all.options(form, key))) | (
            {english(form)} if key is None or form[:1].isupper() and len(form) > 3 else frozenset())

    def aligned(self, name):
        path = WORK / "aligned" / f"{self.lang}-{name}.json"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            groups = align(*novel(self.lang, name), lambda t: self.meanings(t.text, t.key))
            path.write_text(json.dumps(groups, default=int))
        return json.loads(path.read_text())

    @lru_cache(None)
    def tells(self, form, key):
        """What in a translation would show the class of a form, and its headword: {class: words that only it has},
        {class: {headword: words that only it has}}; nothing where a class cannot be told that way ("to be")."""
        by = defaultdict(dict)
        for h, c, weak, _ in self.all.options(form, key):
            by["v" if c == "z" else c][h] = weak
        words = {c: {h: self.words[h].get(c, frozenset()) for h in hs} for c, hs in by.items()}
        whole = {c: frozenset().union(*hs.values()) for c, hs in words.items()}
        main = lambda c: self.first.get((next(iter(by[c])), c), frozenset())       # of its first headword
        only, heads = {}, {}
        if len(by) > 1 and not any(c in "edcpmx" and not all(hs.values()) for c, hs in by.items()):
            only = {c: ws - frozenset().union(*(x for d, x in whole.items() if d != c)) for c, ws in whole.items()}
            only = only if all(ws & main(c) for c, ws in only.items()) else {}
        for c, hs in words.items():
            if len(hs) > 1 and c in "nvar" and form != next(iter(hs)):
                sets = {h: ws - frozenset().union(*(x for k, x in hs.items() if k != h)) for h, ws in hs.items()}
                if all(ws & self.first.get((h, c), frozenset()) for h, ws in sets.items()):
                    heads[c] = sets
        return only, heads

    def votes(self, name):
        """In one novel, for each form that can be several things: how often words of which of them are in the
        translation ({(form, lemma, class or ""): {(what the translation shows): times}}), and in how many passages
        each English word is."""
        ss, ts = novel(self.lang, name)
        got, passages = defaultdict(Counter), Counter()
        for a, b, c, d in self.aligned(name):
            shown = {english(w) for j in range(c, d) for w in words_in(ts[j])}
            passages.update(shown)
            passages[None] += 1
            for s in ss[a:b]:
                for i, t in enumerate(s.tokens):
                    if t.key is None or t.extra:
                        continue
                    form = self.all.word(t, i)
                    only, heads = self.tells(form, t.key)
                    for what, sets in (("", only), *heads.items()):
                        if sets:
                            got[form, t.key, what][tuple(x for x, ws in sets.items() if ws & shown)] += 1
        return dict(got), passages

    def with_votes(self, votes):
        """Evidence with the votes of some novels, and the dictionary's readings under it."""
        got, passages = defaultdict(Counter), Counter()
        for g, n in votes:
            passages.update(n)
            for k, hits in g.items():
                got[k].update(hits)
        ev = Evidence()
        for (form, key, what), hits in sorted(got.items()):
            only, heads = self.tells(form, key)
            sets = heads[what] if what else only
            times = sum(n for hit, n in hits.items() if hit)
            if not sets or times < max(2, 0.2 * hits.total()):      # its words must be what translators do use
                continue
            chance = {x: min(0.9, sum(passages[w] for w in ws) / passages[None]) for x, ws in sets.items()}
            share = proportions(hits, chance)
            if not what:
                votes = {c: round(p * times) for c, p in share.items()}
                old = ev.classes.get(form, {})
                ev.classes[form] = {c: n + old.get(c, 0) for c, n in votes.items() if n + old.get(c, 0)}
            else:
                best = max(share, key=share.get)
                if best != next(iter(sets)) and share[best] >= 0.75 and times >= 3:
                    ev.heads[form, what] = best
        raw, forms, treebank, articles, first = self.sources
        return ev, Meanings(self.lang, compile_language(self.lang, raw, forms, treebank, articles, first, ev))

    def passages(self, name, M):
        """[(readings, English words)] of a novel's passages. A reading is a headword and a class; a verb with a
        reflexive pronoun is class z."""
        ss, ts = novel(self.lang, name)
        out = []
        for a, b, c, d in self.aligned(name):
            rs, names = [], set()
            for s in ss[a:b]:
                names |= {english(t.text) for t in s.tokens if t.text[:1].isupper()}
                read = {id(r): (r, k) for k, r in reversed(list(enumerate(M.readings(s)))) if r}      # a phrase counts once
                for (h, cls, _), k in read.values():
                    rs.append((h, "z" if reflexive(self.lang, s, k) else "v") if cls in "vz" and " " not in h else (h, cls))
            ws = [w for j in range(c, d) for w in words_in(ts[j])]
            ws = [w for w in ws if not (w[:1].isupper() and english(w) in names)]
            if rs and ws and len(rs) <= 150 and len(ws) <= 100:
                out.append((rs, ws))
        return out


# ------------------------------------------------------------- the estimates
def proportions(hits, chance, there=0.6, rounds=30):
    """How often each of several things a form can be is the right one, by expectation maximisation: words of the
    right one are in the translation in 60% of its uses, words of another one by `chance`."""
    share = {x: 1 / len(chance) for x in chance}
    for _ in range(rounds):
        got = dict.fromkeys(chance, 0.5)
        for hit, n in hits.items():
            p = {x: share[x] * (there / max(q, 1e-4) if x in hit else (1 - there) / (1 - q)) for x, q in chance.items()}
            total = sum(p.values())
            for x in p:
                got[x] += n * p[x] / total
        share = {x: n / sum(got.values()) for x, n in got.items()}
    return share


def renderings(books, rounds=5):
    """IBM model 1 by expectation maximisation over [[(readings, English words)] of a book]:
    {reading: (times, {English word: share})}, and {(reading, word): (books that have it, the largest one's part)}.
    A book counts by the square root of the times it has the reading, so that one novel full of coffins does not
    settle what French *bière* is in the others."""
    F, E = {None: 0}, {}
    rows, cols, token, book, n = [], [], [], [], 0
    for b, passages in enumerate(books):
        for rs, ws in passages:
            f = np.array([0] + [F.setdefault(r, len(F)) for r in rs])
            e = np.array([E.setdefault(english(w), len(E)) for w in ws])
            rows.append(np.repeat(f, len(e)))
            cols.append(np.tile(e, len(f)))
            token.append(np.tile(np.arange(n, n + len(e)), len(f)))
            book.append(np.full(len(f) * len(e), b, np.int8))
            n += len(e)
    keys = np.concatenate(rows) * len(E) + np.concatenate(cols)
    del rows, cols
    token, book = np.concatenate(token), np.concatenate(book)
    pairs, cell = np.unique(keys, return_inverse=True)
    del keys
    of = pairs // len(E)
    p = np.ones(len(pairs))
    for _ in range(rounds):
        part = p[cell]
        part /= np.bincount(token, part, n)[token]
        count = np.bincount(cell, part, len(pairs))
        total = np.bincount(of, count, len(F))
        p = count / total[of]
    keep = np.flatnonzero((p >= 0.02) & (of > 0))
    place = np.full(len(pairs), -1)
    place[keep] = np.arange(len(keep))
    mine = place[cell] >= 0
    support = np.bincount(place[cell[mine]] * len(books) + book[mine], part[mine], len(keep) * len(books)).reshape(len(keep), -1)
    times = np.bincount(of[cell] * len(books) + book, part, len(F) * len(books)).reshape(len(F), -1)
    weigh = np.sqrt(times) / np.sqrt(times).sum(1, keepdims=True)
    even = (support / np.maximum(times, 1e-9)[of[keep]] * weigh[of[keep]]).sum(1)
    F, E = list(F), list(E)
    out, spread = {}, {}
    for k, s, share in zip(keep, support, even):
        r, w = F[of[k]], E[pairs[k] % len(E)]
        out.setdefault(r, (float(total[of[k]]), {}))[1][w] = float(share)
        spread[r, w] = int((s >= 0.5).sum()), float(s.max() / s.sum())
    return out, spread


LIGHT = set("turn grow become get make give take go come put keep present better have".split())       # "to turn pale" is not "to turn"
VAGUE = {"course", "bind", "spite", "past", "madder", "oh"}      # "of course", "in spite of"; "bound" is also "to bound"


@lru_cache(None)
def relations():
    """From WordNet: {(word, class): its synsets}, {(word, class): those and the ones above them}, and how often each
    word is each part of speech in SemCor, {word: Counter({class: times})}."""
    index = read_wordnet(download("sources/wordnet.zip", WORDNET))[0]
    near, uses, above = defaultdict(set), defaultdict(Counter), {}
    with zipfile.ZipFile(download("sources/wordnet.zip", WORDNET)) as z:
        for word, k, times in re.findall(r"^([^%]+)%(\d)\S* \d+ \d+ (\d+)$", z.read("wordnet/index.sense").decode("latin-1"), re.M):
            uses[word]["_nvara"[int(k)]] += int(times)
        for c, name in (("n", "noun"), ("v", "verb"), ("a", "adj"), ("r", "adv")):
            for ln in z.read(f"wordnet/data.{name}").decode("latin-1").splitlines():
                if ln[:1].isdigit():
                    above[c + ln[:8]] = [("a" if k == "s" else k) + o for o, k in re.findall(r" [@&+\\] (\d{8}) ([nvasr]) ", ln.split(" | ")[0])]
    for (w, c), ss in index.items():
        for s in ss:
            near[english(w), c] |= {s, *above.get(s, ())}
    return index, near, uses


def doubles(L, rendered, spread):
    """{word: [two English words]}: the two meanings that the dictionary gives a word and translators in several
    novels both often use, if they are not synonyms: French *livre* is a book or a pound. Synonyms are related in
    WordNet, or the dictionary gives them side by side for two other words ("skill, dexterity")."""
    _, near, _ = relations()
    out = {}
    for (h, k), (n, ws) in rendered.items():
        if k not in "nvzar" or " " in h:
            continue
        often = [(w, p) for w, p in sorted(ws.items(), key=lambda x: (-x[1], x[0]))
                 if p >= 0.15 and w in L.exact[h, "v" if k == "z" else k] and spread[(h, k), w][0] >= 3 and spread[(h, k), w][1] <= 0.7]
        around = [set().union(*(near.get((w, d), ()) for d in "nvar")) for w, _ in often]
        if n >= 8 and len(often) > 1:
            far = next((j for j in range(1, len(often)) if 3 * often[j][1] >= often[0][1] and not around[j] & around[0]
                        and len({x for x, _ in L.senses[often[0][0]] & L.senses[often[j][0]]} - {h}) < 2), 0)
            if far:
                out[h, k] = [often[0][0], often[far][0]]
    return out


def additions(L, rendered, spread, spelled):
    """Meanings that translators in several novels gave a word and the dictionary does not have, or has only in a
    longer explanation, two at most: the English word must often be of that part of speech (in SemCor, whose counts
    WordNet has), and near one of the dictionary's (sharing a synset or a broader term with it) or very frequent."""
    index, near, uses = relations()
    out = {}
    for (h, k), (n, ws) in rendered.items():
        c = "v" if k == "z" else k
        have = L.words[h].get(c, frozenset())
        around = set().union(*(near.get((w, d), ()) for w in have for d in "nvar"))
        good = []
        for w, share in sorted(ws.items(), key=lambda x: -x[1]):
            books, most = spread[(h, k), w]
            if n < 8 or share < 0.2 or books < 3 or most > 0.7 or w in L.exact[h, c] or w in VAGUE or min(len(w), len(h)) < 3 or h.isupper():
                continue
            word = next((x for x in spelled[w] if (x.lower(), c) in index and x.lower() not in BASE), None)
            if not word or c == "v" and w in LIGHT or c != "v" and w == "rise":                   # "rose"
                continue
            if uses[word.lower()].total() >= 5 and uses[word.lower()][c] < 0.2 * uses[word.lower()].total():   # "to father"
                continue
            if (share >= 0.4 if w in have else near[w, c] & around or n >= 15 and share >= 0.3 and books >= 4 and most <= 0.6):
                good.append(f"to {word}" if c == "v" else word)
        if good:
            out[h, k] = good[:2]
    return out


L = None                                               # the language being worked on, shared with the workers


def _call(job):
    method, *args = job
    return getattr(L, method)(*args)


_M = None


def _passages(name):
    return L.passages(name, _M)


def evidence(lang, names, pool_size=4):
    """Everything the novels `names` say about the words of a language, as `Evidence`, and what it was made from."""
    global _M
    fork = multiprocessing.get_context("fork")
    with fork.Pool(pool_size) as pool:
        votes = pool.map(_call, [("votes", b) for b in names], 1)
    ev, _M = L.with_votes(votes)
    with fork.Pool(pool_size) as pool:
        books = pool.map(_passages, names, 1)
    rendered, spread = renderings(books)
    spelled = defaultdict(Counter)                     # how the translators spell each word, commonest first
    for passages in books:
        for _, ws in passages:
            for w in ws:
                spelled[english(w)][w] += 1
    spelled = {w: list(dict.fromkeys(y for x, _ in c.most_common(4) for y in (simplemma.lemmatize(x, lang="en"), x))) for w, c in spelled.items()}
    more = additions(L, rendered, spread, spelled)
    ev.doubles = doubles(L, rendered, spread)
    for r, (n, ws) in rendered.items():
        ev.words[r] = (round(n), ws, more.get(r, []))
    return ev, rendered


def write(lang, ev, novels):
    """readfirst/evidence/<lang>.tsv; see dictionary.Evidence for the lines."""
    lines = []
    for (h, c), (n, ws, more) in sorted(ev.words.items()):
        have = L.words[h].get("v" if c == "z" else c, frozenset()) if L else frozenset()
        shares = [(w, round(100 * p)) for w, p in sorted(ws.items(), key=lambda x: (-x[1], x[0])) if p >= (0.03 if w in have else 0.15)][:9]
        if n >= 2 and shares:
            lines.append("\t".join(["w", h, c, str(n), " ".join(f"{w}:{p}" for w, p in shares)] + (["; ".join(more)] if more else [])))
    lines += ["\t".join(["d", h, c, " ".join(ws)]) for (h, c), ws in sorted(ev.doubles.items())]
    lines += ["\t".join(["c", w, "".join(f"{c}{n}" for c, n in sorted(cs.items(), key=lambda x: (-x[1], x[0])))]) for w, cs in sorted(ev.classes.items())]
    lines += ["\t".join(["h", w, c, h]) for (w, c), h in sorted(ev.heads.items())]
    lines += ["\t".join(["o", w, c, " ".join(map(str, ks))]) for (w, c), ks in sorted(ev.orders.items())]
    EVIDENCE.mkdir(exist_ok=True)
    (EVIDENCE / f"{lang}.tsv").write_text(f"# made by bench/translations.py from {novels}\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"{lang}: " + ", ".join(f"{sum(x[0] == k for x in lines):,} {what}" for k, what in
                                  zip("wdcho", ("words", "with two meanings", "forms with votes", "headwords", "orders"))), flush=True)


def orders(rendered):
    """{(English word, class): the order of its WordNet senses}, the senses first whose Spanish and French words, by
    the Open Multilingual Wordnet, the novels render with it. WordNet's own counts decide the rest."""
    index = read_wordnet(download("sources/wordnet.zip", WORDNET))[0]
    counts = {}
    with zipfile.ZipFile(download("sources/wordnet.zip", WORDNET)) as z:
        for ln in z.read("wordnet/index.sense").decode("latin-1").splitlines():
            key, offset, _, n = ln.split()
            word, c = key.split("%")
            counts[word, "_nvara"[int(c[0])] + offset] = int(n)
    names, by = {}, {}
    with zipfile.ZipFile(download("sources/omw-1.4.zip", OMW)) as z:
        for lang, path in WORDNETS.items():
            names[lang], by[lang] = defaultdict(set), defaultdict(Counter)
            for ln in z.read(path).decode("utf-8").splitlines():
                f = ln.split("\t")
                if len(f) > 2 and f[1].endswith("lemma"):
                    offset, c = f[0].split("-")
                    names[lang][{"s": "a"}.get(c, c) + offset].add(f[2].lower())
            for (h, c), (n, ws) in rendered[lang].items():
                for w, share in ws.items():
                    by[lang][w]["v" if c == "z" else c, h.lower()] += n * share
    out = {}
    for (word, c), ss in index.items():
        if " " in word or len(ss) < 2:
            continue
        prior = np.array([(counts.get((word, s), 0) + 1) * 0.8 ** k for k, s in enumerate(ss)])
        score, total = 6 * prior / prior.sum(), 6.0
        for lang in WORDNETS:
            for (k, h), n in by[lang].get(english(word), {}).items():
                # a sense that this wordnet has no word for could be meant too
                at = np.array([1.0 if h in names[lang][s] else 0.0 if names[lang][s] else 0.5 for s in ss])
                if k == c and at.max() == 1:
                    score, total = score + n * at * prior / (at * prior).sum(), total + n
        order = sorted(range(len(ss)), key=lambda k: (-score[k], k))[:4]
        if order[:3] != list(range(len(ss)))[:3]:
            out[word, c] = [k + 1 for k in order]
    return out


# -------------------------------------------------------------- the test
def synonyms():
    """{word: the words that share a WordNet synset with it}"""
    out = defaultdict(set)
    for ws, _ in read_wordnet(download("sources/wordnet.zip", WORDNET))[1].values():
        ws = {english(w) for w in ws if " " not in w}
        for w in ws:
            out[w] |= ws
    return out


def agreement(lang, name, meaning, same):
    """The share of a novel's words, outside the language's 1,000 most common, whose shown meaning is in the
    translation of the passage: exactly, and allowing a synonym. Each word counts once, by the share of its uses."""
    from readfirst.general import ranked_lemmas
    ss, ts = novel(lang, name)
    common = set(ranked_lemmas(lang, list({t.key for s in ss for t in s.tokens if t.key}))[:1000])
    found = defaultdict(list)
    for a, b, c, d in L.aligned(name):
        shown = {english(w) for j in range(c, d) for w in words_in(ts[j])}
        for s in ss[a:b]:
            for k, t in enumerate(s.tokens):
                if t.key and t.key not in common and len(t.key) > 2:
                    g = content(meaning(s, k))
                    found[t.key].append((bool(g & shown), bool(g & shown or any(same.get(w, set()) & shown for w in g))))
    return [sum(sum(x[i] for x in v) / len(v) for v in found.values()) / len(found) for i in (0, 1)], len(found)


def test(jobs):
    """What each part of the choice adds, on novels left out of the evidence."""
    global L
    same = synonyms()
    for lang, name in jobs:
        L = Language(lang)
        ev, _ = evidence(lang, [b for b in NOVELS[lang] if b != name and b not in SAMPLES])
        none, votes, order = Evidence(), Evidence(), Evidence()
        votes.classes, votes.heads = ev.classes, ev.heads
        order.classes, order.heads = ev.classes, ev.heads
        order.words = {r: (n, ws, []) for r, (n, ws, _) in ev.words.items()}
        more = Evidence()
        more.classes, more.heads, more.words = ev.classes, ev.heads, ev.words
        raw, forms, treebank, articles, first = L.sources
        print(f"{lang} {name}:", flush=True)
        for label, e in (("the dictionary's first meaning of the word", none), ("of the part of speech it has in the sentence", none),
                         ("with the votes of other novels", votes), ("senses in the order translators used them", order),
                         ("with the meanings the dictionary lacked", more), ("with two meanings where both are common", ev)):
            M = Meanings(lang, compile_language(lang, raw, forms, treebank, articles, first, e))
            if label.startswith("the dictionary"):
                M.tagger = None
            (exact, near), n = agreement(lang, name, lambda s, k: short_gloss((M.reading(s, k) or ("", "", ""))[2]), same)
            print(f"  {label:48} {exact:6.1%} {near:6.1%}   of {n:,} words", flush=True)


def main():
    global L
    if sys.argv[1:2] == ["--test"]:
        return test([x.split("/") for x in sys.argv[2:]] or [("es", "perfecta"), ("fr", "candide"), ("de", "verwandlung")])
    rendered = {}
    for lang in sys.argv[1:] or NOVELS:
        t = time.time()
        L = Language(lang)
        names = [b for b in NOVELS[lang] if b not in SAMPLES]
        ev, rendered[lang] = evidence(lang, names)
        write(lang, ev, f"{len(names)} novels and their translations")
        print(f"  {time.time() - t:.0f} seconds", flush=True)
    if set(WORDNETS) <= set(rendered):
        L, ev = None, Evidence()
        ev.orders = orders(rendered)
        write("en", ev, "the Spanish and French ones, MCR 3.0 (CC BY 3.0) and WOLF (CeCILL-C)")


if __name__ == "__main__":
    main()
