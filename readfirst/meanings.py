"""The meaning a word has in its sentence.

*Ferme* is a farm in "il habitait une ferme", "firm" in "une voix ferme" and "to close" in "il ferme la
porte", where it is a form of *fermer*. A written form has a few readings, a headword and a part of speech
each (dictionary.py). The tagger picks the part of speech that fits the sentence; a verb with
a reflexive pronoun, a word in a fixed phrase ("en effet", indeed) and a German verb whose prefix stands at the
end of the clause ("stand ... auf", got up) have meanings of their own. app/engine.js has the same code, checked
against this one by app/test/check_engine.js.
"""

from __future__ import annotations

import functools
import re

import simplemma

from .dictionary import load, readings
from .tagger import Tagger, gap
from .text import CLITICS_ES, UNACCENT, tokens

# for each tag, the dictionary classes to look for, the best fit first
FITS = {"n": "nxavrim", "N": "nxavrim", "v": "vxanr", "u": "vxanr", "V": "vaxn", "a": "axvnrdm", "r": "rxaecpnv", "t": "rxaecpnv",
        "e": "excrav", "c": "cxrepa", "s": "cxrepa", "d": "dxpamn", "p": "pxdanr", "m": "mxdna", "i": "ixnrva", "x": "xnvar"}
CASED = {"de"}
SELF_ES = {"se", "me", "te", "nos", "os"}
SELF_FR = {"se", "me", "te", "nous", "vous"}
SELF_FR_GO_ON = {"en", "y", "ne", "être", "le", "la", "les", "pas", "bien"}
STOPS = set(",.;:!?«»\"-()“”„—–…")
# a verb's prefix, when it stands at the end of the clause
PREFIXES = set("ab an auf aus bei da durch ein empor entgegen fest fort frei heim her herab heran herauf heraus herbei herein herüber herum "
               "herunter hervor hin hinab hinauf hinaus hinein hinüber hinunter hinweg hinzu los mit nach nieder statt teil um unter vor "
               "voran voraus vorbei vorüber weg weiter wieder zu zurück zurecht zusammen".split())
GO_ON = {"und", "oder", "aber", "denn", "als", "wie", "bis", "zu"}
# an English word right after one of these is a verb if it can be one: more than she could bear, he did not answer
MODALS_EN = set("can cannot could may might must shall should will would can't couldn't don't didn't doesn't mustn't needn't shan't shouldn't "
                "won't wouldn't".split())
OWNED_EN = set("a the my your his her its our their own".split())      # his will
INSIDE_EN = set("not never i you he she it we they".split())           # what may stand between: did he not answer
BETWEEN = {"fr": set("pas plus point jamais toujours guère encore bien si trop aussi donc très déjà".split())}      # n'avoir (pas) besoin de
ACCENT = str.maketrans("aeio", "áéíó")
SHORT = {"es": {"del": "de", "al": "a"}, "fr": {"d'": "de", "du": "de", "des": "de", "au": "à", "aux": "à", "qu'": "que"}}
OLD = {"de": [("ß", "ss"), ("([Tt])h", r"\1"), ("ey", "ei"), ("niss$", "nis"), ("gieb", "gib"), ("gieng", "ging"), ("dt(?=$|e)", "t")],
       "fr": [("ë", "è"), ("ége", "ège"), ("fes", "fais"), ("([ae])ns$", r"\1nts"), ("oi(s|t|ent)$", r"ai\1")]}


# what an ending adds to a Spanish word: vivísimo, sosegadamente, ojuelo, ojazo
ENDINGS_ES = [("ísim[oa]s?", "a", "very {}"), ("mente", "a", "in a {} way"),
              *((e + "[oa]s?", "na", "{} (little)") for e in ("ecill", "ecit", "ezuel", "cill", "cit", "zuel", "ill", "it", "uel")),
              *((e + "[oa]s?", "n", "{} (big)") for e in ("az", "ot"))]
# and to a German one: tränenlos, panzerartig, lächerlicherweise
ENDINGS_DE = [("los", "n", "without {}"), ("artig", "n", "like {}"), ("förmig", "n", "in the shape of {}"), ("voll", "n", "full of {}"),
              ("erweise", "ar", "in a {} way")]
# regular inflections, for the rarer forms that the app's list of words lacks: an ending, what to put in its place and the
# classes to look for (bribona, ondinas, clamores), then WordNet's rules for English
INFLECTED = {"es": [("as?", "o", "a"), ("s", "", "na"), ("es", "", "na"), ("ces", "z", "na"), ("ones", "ón", "na"), ("enes", "én", "na"),
                    ("([^i])onas?", r"\1ón", "na"), ("an(as?|es)", "án", "na"), ("in(as?|es)", "ín", "na"), ("es(as?|es)", "és", "na")],
             "en": [("s", "", "nv"), ("es", "", "nv"), ("ies", "y", "nv"), ("men", "man", "n"), ("ied", "y", "v"), ("(ed|ing)", "e", "v"),
                    ("(ed|ing)", "", "v"), (r"(.)\1(ed|ing)", r"\1", "v"), ("(er|est)", "", "a"), ("(er|est)", "e", "a"), ("i(er|est)", "y", "a")]}
# the endings of Spanish verbs, with the infinitives they can be of (acobardarás, quebraban, cediendo, frise)
VERBS_ES = [("([aei]r)(é|ás|á|emos|éis|án|ía|ías|íamos|íais|ían)", ()),
            ("(a(ba[sn]?|bais|ste|steis|ron|r[ae][sn]?|r[ae]is|se[sn]?|seis|ndo|d|mos)|á(bamos|r[ae]mos|semos|is))", ("ar",)),
            ("(ía[sn]?|íamos|íais|iste|isteis|imos|ió|ieron|ier[ae][sn]?|ier[ae]is|iér[ae]mos|iese[sn]?|ieseis|iésemos|iendo|[ei]d|éis|ís|emos)", ("ir", "er")),
            ("y(ó|eron|er[ae][sn]?|er[ae]is|ér[ae]mos|ese[sn]?|eseis|ésemos|endo)", ("er", "ir")),
            ("([oéóí]|[ae][sn]?|amos|emos|[áé]is)", ("ar", "er", "ir"))]
# how their stems are spelled before some endings (toque, llegué, empiece, enflaquezco, finjo, huyo) or change (pierde, cuelgue, repita, durmió)
STEMS_ES = [("qu(ar)$", r"c\1"), ("gu(ar)$", r"g\1"), ("c(ar)$", r"z\1"), ("zc([ei]r)$", r"c\1"), ("j([ei]r)$", r"g\1"), ("z([ei]r)$", r"c\1"), ("y(ir)$", r"\1")]
CHANGES_ES = [("ie([^aeiou]+[aei]r)$", r"e\1"), ("ue([^aeiou]+[aei]r)$", r"o\1"), ("i([^aeiou]+ir)$", r"e\1"), ("u([^aeiou]+ir)$", r"o\1")]
ENDS_DE = ("sten", "ster", "stes", "stem", "ste", "en", "es", "er", "em", "e", "n", "s")
# what an adverb adds to a verb the dictionaries lack with it: hinaufkriechen, auseinandergepackt
ADVERBS_DE = {"auseinander": "apart", "aneinander": "together", "entgegen": "towards", "zusammen": "together", "hinunter": "down", "herunter": "down",
              "herüber": "over", "hinüber": "over", "vorüber": "past", "vorwärts": "forwards", "rückwärts": "backwards", "hinauf": "up",
              "herauf": "up", "hinaus": "out", "heraus": "out", "hinein": "in", "herein": "in", "herum": "around", "umher": "around", "dahin": "along",
              "hervor": "out", "hinweg": "away", "herbei": "here", "vorbei": "past", "voraus": "ahead", "voran": "ahead", "zurück": "back",
              "hinab": "down", "herab": "down", "heran": "near", "nieder": "down", "wieder": "again", "weiter": "on", "empor": "up", "heim": "home",
              "fest": "firmly", "fort": "away", "nach": "after", "hin": "there", "her": "here", "weg": "away"}
PREFIXES_DE = sorted(PREFIXES | set(ADVERBS_DE), key=lambda p: (-len(p), p))


def first_sense(g: str) -> str:
    """The first sense of a meaning; a "; " inside brackets does not end it: "dry (not wet; arid)"."""
    depth = 0
    for i, ch in enumerate(g):
        depth += (ch == "(") - (ch == ")")
        if ch == ";" and depth <= 0 and g[i + 1:i + 2] == " ":
            return g[:i]
    return g


def bare(g: str) -> str:
    """A sense without what is in brackets, also one inside another or one that was cut."""
    while (out := re.sub(r"\s*\([^()]*(\)|$)", "", g)) != g:
        g = out
    return g.replace(")", "").strip()


def first_of(g: str) -> str:
    """The first equivalent of a meaning, without what is in brackets."""
    g = first_sense(g)
    return (bare(g) or g).split(", ")[0]


ROOM = {"en": 28}                                      # an English word is explained by a definition, which needs more room


def short_gloss(g: str, limit: int = 20) -> str:
    """The meaning to put under a word: the first equivalent of its first sense that fits, without what is in
    brackets; if none does, the first one, cut at a space."""
    if not g:
        return ""
    sense = first_sense(g)
    plain = bare(sense)
    parts = [p.strip() for p in (plain or re.sub(r"[()]", "", sense)).split(", ") if p.strip()]
    for i, p in enumerate(parts):
        p = "to " + p if i and plain.startswith("to ") and not p.startswith("to ") else p
        if len(p) <= limit:
            return p
    if len(parts[0]) <= limit + 8:
        return parts[0]
    start = parts[0][:limit + 7]
    start = start.rsplit(" ", 1)[0] if start.rfind(" ") > limit / 2 else start
    return re.sub(r"( (an?|the|of|in|on|at|to|for|with|by|from|and|or|as|that|which|who|is|are|its|than))+$", "", start).rstrip(" ,;") + "…"


def reflexive(lang: str, sentence, k: int) -> bool:
    """Whether verb k has a reflexive pronoun, by where the pronouns stand."""
    ts, t = sentence.tokens, sentence.tokens[k]
    if lang == "es":
        return any(x in SELF_ES for x in t.extra) or k > 0 and ts[k - 1].key in SELF_ES
    if lang == "fr":
        for j in range(k - 1, max(-1, k - 5), -1):
            if ts[j].key in SELF_FR:
                return ts[j].key == "se" or j > 0 and ts[j - 1].key in ("je", "tu", "nous", "vous")
            if ts[j].key not in SELF_FR_GO_ON:
                return False
    if lang == "de":                                       # "sich" in the same clause, before or after
        for step in (-1, 1):
            j = k + step
            while 0 <= j < len(ts) and abs(j - k) <= 12:
                a, b = (ts[j], ts[j + 1]) if step < 0 else (ts[j - 1], ts[j])
                if any(c in STOPS for c in sentence.text[a.end:b.start]):
                    break
                if ts[j].key == "sich":
                    return True
                j += step
    return False


class Meanings:
    """The readings of the words of a book. `data`: what dictionary.compile_language gives, by default from dicts/;
    `lemma` gives a form's dictionary form."""

    def __init__(self, lang: str, data: dict | None = None, lemma=None):
        self.lang = lang
        data = {part: load(lang, part) for part in ("", "forms", "phrases", "tagger")} if data is None else data
        self.entries, self.forms = data[""], data.get("forms", {})
        self.tagger = Tagger(data["tagger"], lang in CASED) if data.get("tagger") else None
        self.lemma = lemma or (lambda w: simplemma.lemmatize(w, lang=lang))
        self.phrases: dict = {}                           # by their first word; a verb's by its lemma, after "="
        for phrase, entry in data.get("phrases", {}).items():
            words = [w.lower() for w in tokens(phrase, lang)]
            for ln in entry.split("\n"):
                c, mask, gloss = ln.split(" ", 2)
                self.phrases.setdefault("=" * (c in "vz") + words[0], []).append((words, mask, (phrase, c, gloss)))
        for ps in self.phrases.values():                  # the reflexive ones first, then the longest
            ps.sort(key=lambda p: (p[2][1] != "z", -len(p[0])))
        self._readings: dict = {}
        self._listed: dict = {}
        self._options: dict = {}
        self._sentences: dict = {}

    def of(self, head: str) -> list:
        """The readings of a headword, [(headword, class, weak, gloss)]."""
        if head not in self._readings:
            self._readings[head] = [(head, *r) for r in readings(self.entries[head])] if head in self.entries else []
        return self._readings[head]

    def listed(self, form: str, key: str | None) -> list:
        """The readings the dictionaries give a written form: those of its lemma, of itself, then of other words it is
        a form of (first, where the translations say so). What the form itself means goes before its lemma for a
        pronoun or the like (*votre*, whose lemma is *son*) and for a feminine noun (*marquise*, of *marquis*)."""
        k = (form, key)
        if k not in self._listed:
            low, first, more = form.lower(), [], []
            for f in dict.fromkeys((form, low)):
                for h in filter(None, self.forms.get(f, "").split("|")):
                    head, _, only = h.lstrip("!").partition("/")
                    (first if h[0] == "!" else more).append((head, only))
            itself = "dpcemxr" + "n" * (self.lang in ("es", "fr") and low[-1] not in "sx")
            own = [(low, itself)] + [(h, "") for h in ((key, key.lower()) if key else ()) + (form, low)]
            out = []
            for h, only in first + own + more:
                out += [r for r in self.of(h) if r not in out and (not only or r[1] in only or r[1] == "z" and "v" in only)]
            self._listed[k] = out
        return self._listed[k]

    def options(self, form: str, key: str | None) -> list:
        """The readings a written form can have; if the dictionaries give none, by the word it is made from."""
        k = (form, key)
        if k not in self._options:
            self._options[k] = self.listed(form, key) or self.made(form, key)
        return self._options[k]

    def look(self, word: str, classes: str = "nvzarecpdmix") -> list:
        return [r for r in self.listed(word, self.lemma(word)) if r[1] in classes]

    def made(self, form: str, key: str | None) -> list:
        """The readings of a word the dictionaries lack, from the one it is made from: in an old spelling (wußte), with
        an ending (juckende), with pronouns (díjole), a diminutive (puertecilla: "door (little)"), a verb with an adverb
        (hinaufkriechen: "to crawl up") or two nouns in one (Türspalt: "door + gap")."""
        lang, low, look = self.lang, form.lower(), self.look
        if key and key != form and (out := look(key)):              # übernommene: übernommen, a form of übernehmen
            return out
        new = form
        for a, b in OLD.get(lang, ()):
            new = re.sub(a, b, new)
        if new != form and (out := look(new)):
            return out
        if "'" in form[1:-1]:                                       # "ist's"
            return self.options(form.split("'")[0], self.lemma(form.split("'")[0]))
        by = {"es": self._made_es, "fr": self._made_fr, "de": self._made_de, "en": self._inflected}.get(lang)
        return by and (by(form, low) or new != form and by(new, new.lower())) or []

    def _inflected(self, form: str, w: str) -> list:
        for ending, b, classes in INFLECTED[self.lang]:
            if (f := re.sub(ending + "$", b, w)) != w and len(f) > 2 and (out := [r for r in self.of(f) if r[1] in classes]):
                return out
        return []

    def _made_es(self, form: str, w: str) -> list:
        look = self.look
        if out := self._inflected(form, w):
            return out
        for ending, kinds in VERBS_ES:
            if m := re.fullmatch("(.{2,}?)" + ending, w):
                for f in [m[1] + k for k in kinds or (m[2],)]:
                    for x in [f] + [re.sub(a, b, f) for a, b in STEMS_ES]:
                        for y in [x] + [re.sub(a, b, x) for a, b in CHANGES_ES]:
                            if out := look(y, "vz"):
                                return out
        for c in CLITICS_ES:
            if w.endswith(c) and len(w) > len(c) + 1:
                s = w[:-len(c)]
                for f in (s, s.translate(UNACCENT), s[:-1] + s[-1].translate(ACCENT), s.translate(UNACCENT) + "s"):     # díjo-le,
                    if out := [r for r in self.options(f, self.lemma(f)) if r[1] in "vz"]:                      # oyo-se, vámo-nos
                        return out
        for ending, classes, text in ENDINGS_ES:
            if m := re.fullmatch("(.{2,})" + ending, w):
                s, same = m[1], "a" if w.rstrip("s")[-1] == "a" else "o"
                stems = [s + same, s + "e", s, s + "ao"[same == "a"]] if text != "in a {} way" else [s]      # puertecilla: puerta
                if s.endswith("c"):                                   # felicísimo: feliz
                    stems.append(s[:-1] + "z")
                elif s.endswith("qu"):                                # riquísimo: rico
                    stems += [s[:-2] + "co", s[:-2] + "ca"]
                elif s.endswith("gu"):                                # larguísimo: largo
                    stems += [s[:-1] + "o", s[:-1] + "a"]
                for f in stems + [s + "z"]:
                    for h, c, weak, g in look(f, classes)[:1]:
                        return [(h, "r" if text[:3] == "in " else c, weak, text.format(first_of(g) if text[:3] == "in " else first_sense(g)))]
        for a, b in (("ad[oa]s?$", "ar"), ("id[oa]s?$", "ir"), ("id[oa]s?$", "er")):
            if (f := re.sub(a, b, w)) != w and (out := look(f)):
                return out
        return look(re.sub("as?$", "o", w), "n")

    def _made_fr(self, form: str, w: str) -> list:
        for f in (w + "e", w + "'hui", re.sub("qu$", "que", w)):
            if f != w and (out := self.look(f)):
                return out
        for a, b, classes in (("(ai|as|a|âmes|âtes|èrent|ât|asses?|assent|ants?|ante?s?)$", "er", "vz"), ("e?s$", "", "na"), ("e$", "", "na")):
            if (f := re.sub(a, b, w)) != w and len(f) > 2 and (out := self.look(f, classes)):
                return out
        return []

    def _made_de(self, form: str, low: str) -> list:
        look, cap = self.look, form[0].isupper()
        verb = lambda f: look(f, "vz") or look(self.lemma(f), "vz")   # geworfenen: geworfen, werfen
        if out := look(low) if cap else look(form[0].upper() + form[1:], "n"):      # das Erfreuliche; gestern abend
            return out
        for e in ("innen", "in") if cap else ():
            if form.endswith(e) and len(form) - len(e) >= 3 and (out := look(form[:-len(e)], "n")):
                return [(h, c, w, first_sense(g) + " (female)") for h, c, w, g in out[:1]]
        if (m := re.fullmatch("(.{2,}n)d(e[nmrs]?)?", low)) and (out := look(m[1], "vz")):       # zappelnd
            return out
        for e in ENDS_DE:
            if low.endswith(e) and len(low) - len(e) >= 3 and (out := look(low[:-len(e)], "avzr")):
                return out
        for e in () if cap else ("test", "ten", "tet", "te", "st", "t"):                           # lugte: lugen
            if low.endswith(e) and len(low) - len(e) >= 3 and (out := look(low[:-len(e)] + "en", "vz") or look(low[:-len(e)] + "n", "vz")):
                return out
        for ending, classes, text in ENDINGS_DE:
            if m := re.fullmatch("(.{3,}?)" + ending + "(e[nmrs]?)?", low):
                for f in (m[1], m[1][0].upper() + m[1][1:], re.sub("(s|es|n|en)$", "", m[1][0].upper() + m[1][1:])):
                    if out := look(f, classes):
                        return [(low[:m.end(1) + len(ending)], "r" if ending == "erweise" else "a", False, text.format(first_of(out[0][3])))]
        for p in PREFIXES_DE:
            if low.startswith(p) and len(low) - len(p) >= 3:
                v = low[len(p):]
                for f in (v[2:] if v[:2] in ("ge", "zu") and len(v) > 4 else "", v):                # hinaus-zu-schaukeln
                    for h, c, weak, g in verb(f)[:1] if f else ():
                        if out := [r for r in self.of(p + h) if r[1] in "vz"]:
                            return out
                        if p in ADVERBS_DE:
                            return [(p + h, c, weak, first_of(g) + " " + ADVERBS_DE[p])]
        g = self._parts(form, cap)
        return [(form, "n" if cap else "a", False, g)] if g else []

    def _parts(self, word: str, cap: bool, deep: bool = True) -> str:
        """What a compound is made of: "door + gap", "eight + clock + train"; "" if it cannot be told."""
        look, big = self.look, lambda w: w[0].upper() + w[1:]
        firsts = {}
        for i in range(3 if cap else 4, len(word) - (2 if cap else 3)):
            h = word[:i]
            for x in dict.fromkeys((h, re.sub("(s|es|n|en)$", "", h))) if len(h) >= 3 else ():
                for k, f in enumerate((big(x), big(x) + "e", x.lower(), x.lower() + "en", x.lower() + "n")) if len(x) >= 3 else ():
                    if k > 2 and not (k == 3 or x.lower().endswith(("el", "er"))):       # wandern
                        continue
                    rs = [r for r in self.of(f) if r[1] in ("n", "n", "avzrm", "vz", "vz")[k]]
                    if rs and (i not in firsts or firsts[i][0] > (k > 1)):
                        firsts[i] = (k > 1, short_gloss(rs[0][3]))
        for other in (False, True):                                   # the first part a noun, else another word
            for i, (o, first) in firsts.items():
                if o == other:
                    rest = word[i:]
                    tail = look(big(rest), "n") or [r for r in self.of(rest) if r[1] in "vz"] if cap else look(rest, "avz")
                    if tail:
                        return f"{first} + {short_gloss(tail[0][3])}"
        for i, (_, first) in firsts.items() if deep and cap else ():
            if rest := self._parts(big(word[i:]), cap, False):
                return f"{first} + {rest}"
        return ""

    def classes(self, form: str, key: str | None) -> str:
        """Its classes, for the tagger; a capital letter for one that is weak in every reading."""
        strong, weak = [], []
        for _, c, w, _ in self.options(form, key):
            (weak if w else strong).append(c)
        return "".join(dict.fromkeys(strong + [c.upper() for c in weak if c not in strong]))

    def word(self, token, i: int) -> str:
        """The i-th token of a sentence as the tagger's model has it: small letters, but for German nouns."""
        return token.text if self.lang in CASED and (i or token.key[:1].isupper()) else token.text.lower()

    def after_modal(self, ts, k: int, text: str) -> bool:
        if ts[k].key in ("be", "have", "do"):
            return False                                   # "should be married": the tagger knows these as auxiliaries
        j = k - 1
        while j > 0 and ts[j].text.lower() in INSIDE_EN:
            j -= 1
        w = ts[j].text.lower() if j >= 0 else ""
        return ((w in MODALS_EN or j < k - 1 and w in ("do", "does", "did")) and not (j and ts[j - 1].text.lower() in OWNED_EN)
                and not any(gap(text[ts[i].end:ts[i + 1].start]) for i in range(j, k)))

    def tags(self, sentence) -> list[str]:
        """A tag for each token."""
        items, at, last = [], [], 0
        for i, t in enumerate(sentence.tokens):
            if g := gap(sentence.text[last:t.start]):
                items.append(g)
            last = t.end
            at.append(len(items))
            if t.key is None:
                items.append("N")
            elif t.extra:                                      # "darle": a verb and its pronouns
                items.append("v")
            else:
                can = self.classes(t.text, t.key)
                verb = self.lang == "en" and "v" in can.lower() and "r" not in can.lower() and self.after_modal(sentence.tokens, i, sentence.text)
                items.append("v" if verb else (self.word(t, i), can))
        if g := gap(sentence.text[last:]):
            items.append(g)
        y = self.tagger.tag(items)
        return [y[i] for i in at]

    def _alone(self, sentence, k: int, tag: str):
        """The reading of token k by its part of speech."""
        t = sentence.tokens[k]
        opts = self.options(t.text, t.key)
        if not opts:
            return None
        for c in FITS[tag]:
            fit = [o for o in opts if o[1] == c or c == "v" and o[1] == "z"]
            if fit:
                own = [o for o in fit if o[0] == fit[0][0]]        # the first headword with that class
                if len(own) > 1:                                   # a verb with and without its reflexive pronoun
                    want = "z" if reflexive(self.lang, sentence, k) else "v"
                    own = [o for o in own if o[1] == want] or own
                return own[0][0], own[0][1], own[0][3]
        return opts[0][0], opts[0][1], opts[0][3]

    def _phrase(self, sentence, i: int, tag: str) -> dict:
        """{token: reading} of the longest fixed phrase that starts at token i."""
        ts, short = sentence.tokens, SHORT.get(self.lang, {})
        found = [*self.phrases.get("=" + ts[i].key, ())] if tag in "vuV" else []
        for words, mask, reading in found + self.phrases.get(ts[i].text.lower(), []):
            verb = reading[1] in "vz"
            j, at = i, [i]
            for w in words[1:]:
                j += 1
                while verb and j < len(ts) and ts[j].text.lower() in BETWEEN.get(self.lang, ()) and ts[j].text.lower() != w:
                    j += 1
                if j == len(ts) or sentence.text[ts[j - 1].end:ts[j].start].strip(" \n-") or w not in (ts[j].text.lower(), short.get(ts[j].text.lower())):
                    break
                at.append(j)
            if len(at) == len(words) and (reading[1] != "z" or reflexive(self.lang, sentence, i)) and (
                    reading[1] != "i" or self._stop(sentence, i - 1) and self._stop(sentence, j)):       # "à la bonne heure!"
                return {j: reading for j, m in zip(at, mask) if m == "1"}
        return {}

    def _stop(self, sentence, k: int) -> bool:
        """Whether there is punctuation, or nothing, between tokens k and k + 1."""
        ts = sentence.tokens
        return k < 0 or k + 1 == len(ts) or any(c in STOPS for c in sentence.text[ts[k].end:ts[k + 1].start])

    def _separated(self, sentence, k: int, verb: str) -> dict:
        """{token: reading} of a German verb and its prefix at the end of the clause: "stand ... auf"."""
        ts = sentence.tokens
        for j in range(k + 1, len(ts)):
            if self._stop(sentence, j - 1):
                break
            p = ts[j].text
            if p in PREFIXES and (self._stop(sentence, j) or ts[j + 1].text in GO_ON):
                rs = [r for r in self.of(p + verb) if r[1] in "vz"]
                if rs:
                    want = "z" if reflexive(self.lang, sentence, k) else "v"
                    head, c, _, gloss = next((r for r in rs if r[1] == want), rs[0])
                    return dict.fromkeys((k, j), (head, c, gloss))
        return {}

    def readings(self, sentence) -> list:
        """(headword, class, gloss) for each token in its sentence, None for a name or an unknown word."""
        if not self.tagger:                                # a language without one: each word's usual meaning
            return [(t.key, "x", g) if t.key is not None and (g := self.usual(t.key, [t.text])) else None for t in sentence.tokens]
        if id(sentence) not in self._sentences:
            tags, ts = self.tags(sentence), sentence.tokens
            out = [None if t.key is None else self._alone(sentence, k, tags[k]) for k, t in enumerate(ts)]
            other: dict = {}
            for i, t in enumerate(ts):
                if t.key is not None and i not in other:
                    if self.lang == "de" and tags[i] in "vu" and out[i]:
                        other.update(self._separated(sentence, i, out[i][0]))
                    for j, r in self._phrase(sentence, i, tags[i]).items():
                        other.setdefault(j, r)
            for k, r in other.items():
                out[k] = r
            self._sentences[id(sentence)] = (sentence, out)       # the sentence is kept, so its id stays its own
        return self._sentences[id(sentence)][1]

    def reading(self, sentence, k: int):
        return self.readings(sentence)[k]

    def use(self, sentence, k: int, w: str) -> tuple:
        """(headword, class, gloss) of word w at token k: the token's word, or a pronoun attached to it."""
        t = sentence.tokens[k]
        return w == t.key and self.reading(sentence, k) or (w, "", self.usual(w, [t.text]))

    def usual(self, lemma: str, forms=()) -> str:
        """The meaning of a word outside any sentence: its most usual part of speech ("" if none is known)."""
        for k in (lemma, lemma.lower(), *forms, *(f.lower() for f in forms)):
            if k in self.entries:
                return self.entries[k] if self.lang == "zh" else self.of(k)[0][3]
        return next((o[0][3] for f in (lemma, *forms) if (o := self.options(f, lemma))), "")


@functools.lru_cache(None)
def meanings(lang: str) -> Meanings:
    return Meanings(lang)


def gloss(lang: str, lemma: str, forms=()) -> str:
    return meanings(lang).usual(lemma, forms)
