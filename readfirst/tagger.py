"""Which part of speech each word of a sentence is: a trigram hidden Markov model, trained by counting.

`train` counts a treebank (Universal Dependencies) in a second or two. The dictionary says which
classes a word can have; the model chooses among them from the words around it. Every score is an
integer, a hundredth of a natural logarithm, so the copy in app/engine.js makes the same choices.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

# n noun, N name, v verb, u auxiliary, V participle, a adjective, r adverb, t particle, e preposition,
# d determiner, p pronoun, c and s conjunctions, m number, i interjection, x other, . punctuation
TAGS = "nNvuVartedpcsmix."
UD = {"NOUN": "n", "PROPN": "N", "VERB": "v", "AUX": "u", "ADJ": "a", "ADV": "r", "PART": "t", "ADP": "e", "DET": "d",
      "PRON": "p", "CCONJ": "c", "SCONJ": "s", "NUM": "m", "INTJ": "i", "PUNCT": ".", "SYM": "x", "X": "x"}
# dictionary class -> tags; z is a verb used with a reflexive pronoun, x a word whose class is not known
ALLOW = {"n": "nN", "v": "vuV", "z": "vuV", "a": "aV", "r": "rt", "e": "es", "d": "d", "p": "p", "c": "cs", "m": "m",
         "i": "i", "x": "nNvuVartedpcsmi"}
OPEN = "nNvVar"
FAR = -900                                    # a tag the word's ending never had
WEAK = -300                                   # a class the dictionary has only as rare, regional or slang
BEAM = 1400
WORD = re.compile(r"[^\W\d_]")


def gap(between: str) -> str:
    """What stands between two words, as a tag: "" for a space or a hyphen, "m" for figures, "." for
    punctuation."""
    s = between.strip()
    return "" if s in ("", "-") else "m" if re.search(r"[0-9]", s) else "."


def read_conllu(text: str, split):
    """Sentences of (word, tag) from a treebank, cut into words as `split` cuts them ("aujourd'hui" in
    two); a word written together ("del", "darle") has the tag of its verb, else of its first part."""
    sent, multi, left, got = [], "", 0, []

    def add(w, t):
        w = w.replace("’", "'")
        if not WORD.search(w):
            t = "m" if re.search(r"[0-9]", w) else "."
            if w != "-" and not (sent and sent[-1][1] == t):
                sent.append(("", t))
            return
        for part in [w] if w[-1] == "'" else split(w):         # "l'" is a word as it stands
            sent.append((part, t))
    for ln in text.split("\n"):
        if not ln:
            if sent:
                yield sent
            sent = []
            continue
        c = ln.split("\t")
        if ln[0] == "#" or "." in c[0]:
            continue
        if "-" in c[0]:
            a, b = c[0].split("-")
            multi, left, got = c[1], int(b) - int(a) + 1, []
            continue
        t = UD.get(c[3], "x")
        if t == "v" and "VerbForm=Part" in c[5]:
            t = "V"
        if left:
            got.append(t)
            left -= 1
            if not left:
                add(multi, next((x for x in got if x in "vuV"), got[0]))
            continue
        add(c[1], t)


def _score(p: float) -> int:
    return round(100 * math.log(p))


def _pack(scores: dict) -> str:
    """{"n": -5, "a": -120} as "n-5a-120", the best first; tags far below the best are left out."""
    top = max(scores.values())
    return "".join(f"{t}{s}" for t, s in sorted(scores.items(), key=lambda x: (-x[1], x[0])) if s > top + FAR)


def unpack(s: str) -> dict:
    return {t: int(v) for t, v in re.findall(r"([a-zA-Z])(-?\d+)", s)}


def train(sentences, classes, votes=None, cased: bool = False, ends: int = 4) -> dict:
    """The model as plain data: `next[a, b, c]` the score of tag c after a and b, `words` the scores of
    words seen (those whose class the dictionary leaves open), `ends` the scores of word endings, for the
    others. `classes(word)` gives the word's dictionary classes (a capital letter for a weak one); `votes`
    {word: {class: times}} adds what other evidence says about a word; `cased`: capitals matter (German)."""
    word, uni, bi, tri = defaultdict(Counter), Counter(), Counter(), Counter()
    for sent in sentences:
        a = b = "^"
        for i, (w, t) in enumerate(sent):
            if w:
                word[w if cased and i else w.lower()][t] += 1
            uni[t] += 1
            bi[b, t] += 1
            tri[a, b, t] += 1
            a, b = b, t
        uni["$"] += 1
        bi[b, "$"] += 1
        tri[a, b, "$"] += 1
    total = sum(uni.values())
    base = {t: (uni[t] + 0.5) / total for t in TAGS if t != "." and (cased or t != "N")}   # names are told apart before

    # how much to trust one, two and three tags in a row (Brants's deleted interpolation)
    after1, after2, weight = Counter(), Counter(), [0.0, 0.0, 0.0]
    for (b, c), n in bi.items():
        after1[b] += n
    for (a, b, c), n in tri.items():
        after2[a, b] += n
    for (a, b, c), n in sorted(tri.items()):
        f = [(uni[c] - 1) / (total - 1), (bi[b, c] - 1) / (after1[b] - 1) if after1[b] > 1 else 0,
             (n - 1) / (after2[a, b] - 1) if after2[a, b] > 1 else 0]
        weight[max((2, 1, 0), key=lambda k: f[k])] += n
    weight = [x / sum(weight) for x in weight]
    left = "^" + TAGS
    follow = [_score(weight[0] * uni[c] / total + (weight[1] * bi[b, c] / after1[b] if after1[b] else 0)
                     + (weight[2] * tri[a, b, c] / after2[a, b] if after2[a, b] else 0) + 1e-7)
              for a in left for b in left for c in TAGS + "$"]

    # endings, from the rarer words; a longer ending starts from what the shorter one says
    end = defaultdict(Counter)
    for w, c in word.items():
        if not cased:
            del c["N"]
        if 0 < sum(c.values()) <= 10:
            cap = "^" if cased and w[0].isupper() else ""
            for k in range(min(ends, len(w)) + 1):
                end[cap + w[len(w) - k:]].update(c)
    dist = {}

    def ending(w):
        p = base
        cap = "^" if cased and w[0].isupper() else ""
        for k in range(min(ends, len(w)) + 1):
            e = cap + w[len(w) - k:]
            n = sum(end[e].values()) if e in end else 0
            if n < 10 and k:
                break
            if e not in dist:
                dist[e] = {t: ((end[e][t] / n if n else 0) + 0.1 * p[t]) / (1.1 if n else 0.1) for t in base}
            p = dist[e]
        return p

    known = {}
    for w in sorted(set(word) | set(votes or {})):
        c, v = Counter(word.get(w, {})), (votes or {}).get(w, {})
        sure = {t for t, n in c.items() if n >= 3}
        for cls, n in v.items():                       # a vote for "verb" goes to the kind of verb it mostly is
            if cls == "i" and sure and "i" not in sure:        # "nun" is "well" now and then, but no interjection
                continue
            ts = ALLOW[cls] if cls != "a" else "a"
            c[max(ts, key=lambda t: (c[t], ending(w)[t] if cls == "v" else 0, -ts.index(t)))] += n
        can, allowed = classes(w), {}
        for x in can:
            for t in ALLOW[x.lower()]:
                allowed[t] = max(allowed.get(t, 0), 0.05 if x.isupper() else 1)
        n = sum(c.values())
        if n < 2 or len(set(can)) == 1 and not (sure - set(allowed)) and can in "nvar" and "u" not in sure:
            continue                                   # one class only: the dictionary and the ending are enough
        p = ending(w)
        q = {t: (c[t] + p[t]) / (n + 1) * (1 if not allowed or t in sure else allowed.get(t, 0.002)) for t in base}
        known[w] = _pack({t: _score(q[t] / base[t]) for t in base if q[t] > 0})
    for w in list(end):                                # "^" + ending or ending: every one that is used
        ending(w.lstrip("^").capitalize() if w[:1] == "^" and len(w) > 1 else w or "a")
    return {"next": follow, "words": known, "ends": {e: _pack({t: _score(p[t] / base[t]) for t in p}) for e, p in dist.items()}}


class Tagger:
    def __init__(self, model: dict, cased: bool = False, ends: int = 4):
        self.next, self.cased, self.n_ends = model["next"], cased, ends
        self.words, self.ends = model["words"], model["ends"]
        self.K = len(TAGS) + 1
        self._cache: dict = {}

    def scores(self, word: str, can: str) -> list:
        """[(tag, score)] of a word whose dictionary classes are `can` (a capital letter: a weak class)."""
        k = (word, can)
        if k not in self._cache:
            if word in self.words:
                s = unpack(self.words[word])
            else:
                cap, s = "^" if self.cased and word[0].isupper() else "", {}
                for n in range(min(self.n_ends, len(word)), -1, -1):
                    if cap + word[len(word) - n:] in self.ends:
                        s = unpack(self.ends[cap + word[len(word) - n:]])
                        break
                allowed: dict[str, int] = {}
                for c in can:
                    for t in ALLOW[c.lower()]:
                        if t != "N" or self.cased:
                            allowed[t] = max(allowed.get(t, FAR), WEAK if c.isupper() else 0)
                if allowed:
                    s = {t: s.get(t, FAR) + w for t, w in allowed.items()}
                else:
                    s = {t: v for t, v in s.items() if t in OPEN} or {"n": 0}
            self._cache[k] = [(TAGS.index(t), v) for t, v in sorted(s.items(), key=lambda x: TAGS.index(x[0]))]
        return self._cache[k]

    def tag(self, items) -> list[str]:
        """The best tags for a sentence: `items` holds (word, classes), or a tag that is given (punctuation
        "." and figures "m" between words, "N" for a name)."""
        K, nxt = self.K, self.next
        end = len(TAGS)
        beam, back = [(0, 0, 0)], []                   # (tag before last, last tag, score); 0 is the start
        for it in items:
            opts = [(TAGS.index(it), 0)] if isinstance(it, str) else self.scores(*it)
            best: dict = {}
            for i, (a, b, s) in enumerate(beam):
                row = (a * K + b) * K
                for t, e in opts:
                    v = s + nxt[row + t] + e
                    j = b * K + t + 1
                    if j not in best or v > best[j][0]:
                        best[j] = (v, i)
            top = max(v for v, _ in best.values())
            keep = [(j, v, i) for j, (v, i) in sorted(best.items()) if v > top - BEAM]
            back.append(keep)
            beam = [(j // K, j % K, v) for j, v, _ in keep]
        if not back:
            return []
        i = max(range(len(beam)), key=lambda q: (beam[q][2] + nxt[(beam[q][0] * K + beam[q][1]) * K + end], -q))
        out = []
        for keep in reversed(back):
            j, _, before = keep[i]
            out.append(TAGS[j % K - 1])
            i = before
        return out[::-1]
