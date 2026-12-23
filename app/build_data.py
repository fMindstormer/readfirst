"""Export what the browser app needs, one JSON file per language: app/data/<lang>.json

    python app/build_data.py            (needs simplemma, wordfreq and the compiled dicts/)

  lemmas   written form -> dictionary form, for the forms a general word list knows (wordfreq's
           large list, top 150,000), as simplemma lemmatizes them; for French also the rarer
           inflected forms Wiktionary lists (passé simple, subjunctive), where simplemma agrees or
           does not know the form. Forms whose dictionary form is
           themselves are left out. Encoded per dictionary form: "lemma<TAB>f1|f2|...", where each
           form is one base-36 digit (how many leading characters it shares with the lemma) and
           the rest of the form.
  known    (Spanish) more forms simplemma knows, the ones the clitic split asks about.
  ruled    (Spanish) forms in `lemmas` that simplemma lemmatizes by rule, not from its dictionary:
           the clitic split treats them as unknown, as Python does.
  freq     the 30,000 most common written forms, most common first: the app maps them onto a
           book's words to estimate what a learner knows.
  gloss    short English meanings, for the forms and dictionary forms above: a line per part of speech
           ("n traveller\\na travelling", see readfirst/dictionary.py).
  also     (encoded like lemmas) the other words a form can belong to; phrases, tagger: fixed phrases and
           the part-of-speech tagger's model, as readfirst/dictionary.py compiles them.

Chinese (zh) differs: words are not inflected, so `lemmas` maps traditional characters and words to
simplified ones (CC-CEDICT); `freq` is wordfreq's list of words, for modern Chinese, and
`freqClassical` ranks single characters (by the frequency of the words they are in) and a few
classical compounds, for Classical Chinese, which the app reads one character at a time; `words`
are the words the app may split modern text into (wordfreq's, longest first), `compounds` the
classical ones; `classical` overrides glosses with classical senses. Each gloss starts with pinyin.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
from pathlib import Path

import simplemma
from simplemma.strategies.dictionaries import DefaultDictionaryFactory
from wordfreq import get_frequency_dict, top_n_list

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from readfirst.dictionary import CLASSICAL, COMPOUNDS_CLASSICAL, DICTS, OVERRIDES, SOURCES, load  # noqa: E402
from readfirst.meanings import PREFIXES, Meanings, first_of  # noqa: E402
from readfirst.text import CLITICS_ES, KEEP  # noqa: E402

OUT = Path(__file__).resolve().parent / "data"
N_FORMS = 150_000
N_FREQ = 30_000
LICENCES = {
    "lemmas": "Dictionary forms from simplemma 2.0 (MIT licence; its word lists are derived from "
              "lemmatization-lists by Michal Měchura, ODbL) applied to the wordfreq word list "
              "(Robyn Speer; data CC BY-SA 4.0).",
    "freq": "wordfreq (Robyn Speer), data CC BY-SA 4.0.",
}
VERB = re.compile(r"(ar|er|ir|ír|ando|iendo|yendo)$")


def b36(n):
    return "0123456789abcdefghijklmnopqrstuvwxyz"[min(n, 35)]


def encode(table: dict) -> str:
    by = {}
    for form, lemma in table.items():
        by.setdefault(lemma, []).append(form)
    lines = []
    for lemma in sorted(by):
        codes = []
        for f in sorted(by[lemma]):
            k = 0
            while k < min(len(f), len(lemma), 35) and f[k] == lemma[k]:
                k += 1
            codes.append(b36(k) + f[k:])
        lines.append(lemma + "\t" + "|".join(codes))
    return "\n".join(lines)


def build(lang: str) -> dict:
    forms = top_n_list(lang, N_FORMS, wordlist="large")
    table, identity = {}, set()

    def add(w):
        if not w or w in table or w in identity:
            return
        r = simplemma.lemmatize(w, lang=lang)
        if r != w:
            table[w] = r
        else:
            identity.add(w)

    for w in forms:
        add(w)
        if lang == "de":
            add(w.capitalize())
    if lang == "fr":                       # rarer inflected forms, from Wiktionary (passé simple, subjunctive)
        listed = set(table) | identity
        for f, head in load("fr", "inflected").items():
            f, head = f.lower(), head.lower()
            if f not in listed and f != head and simplemma.lemmatize(f, lang=lang) in (f, head):
                table[f] = head
                listed.add(f)
    if lang == "de":                       # forms with ß (wordfreq writes them with ss)
        wordset = set(forms)
        for k in DefaultDictionaryFactory().get_dictionary("de"):
            if "ß" in k and k.lower().replace("ß", "ss") in wordset:
                add(k)
    out = {"lang": lang, "version": 2, "lemmas": encode(table)}
    if lang == "es":
        known = sorted(w for w in identity
                       if (w.endswith(CLITICS_ES) or VERB.search(w)) and simplemma.is_known(w, lang="es"))
        out["known"] = "\n".join(known)
        out["ruled"] = "\n".join(sorted(w for w in table if not simplemma.is_known(w, lang="es")))
    out["freq"] = "\n".join(top_n_list(lang, N_FREQ, wordlist="large"))
    # the meanings of every dictionary form and written form the app can produce
    d = load(lang)
    keys = set(table) | set(table.values()) | identity | set(KEEP.get(lang, ())) | set(OVERRIDES.get(lang, {}))
    keys |= {k.lower() for k in keys}
    also = {f: hs for f, hs in load(lang, "forms").items() if f in keys}
    keys |= {h.lstrip("!").split("/")[0] for hs in also.values() for h in hs.split("|")}
    if lang == "de":                       # "stand ... auf" is aufstehen
        verbs = {k for k in keys if k in d and re.search(r"^[vz]", d[k], re.M)}
        keys |= {h for h in d if any(h.startswith(p) and h[len(p):] in verbs for p in PREFIXES)}
    # and of the rarer words the lemmatizer knows (for French, whose list is short, of all), but for those the app
    # can tell from their parts: Morgennebel, "morning + mist"
    M = Meanings(lang, {"": {k: d[k] for k in keys if k in d}, "forms": also}, lambda w: table.get(w, w))
    told = lambda k: any((any if " + " in g else all)(w in d[k] for w in re.findall(r"\w{3,}", first_of(g))) for _, _, _, g in M.options(k, k)[:1])
    keys |= {k for k in d if k not in keys and (lang == "de" or k.islower())
             and (lang == "fr" or simplemma.is_known(k, lang=lang)) and not told(k)}
    out["gloss"] = {k: d[k] for k in sorted(keys) if k in d}
    out["also"], out["phrases"], out["tagger"] = encode(also), load(lang, "phrases"), load(lang, "tagger")
    out["source"] = SOURCES.get(lang, "")
    out["licences"] = LICENCES
    return out


N_WORDS_ZH = 100_000


def build_zh() -> dict:
    d = load("zh")
    trad = json.loads(gzip.open(DICTS / "zh-trad.json.gz", "rt", encoding="utf-8").read())
    freq = get_frequency_dict("zh", wordlist="large")
    words = [w for w in top_n_list("zh", N_WORDS_ZH, wordlist="large") if len(w) > 1 and all("\u4e00" <= c <= "\u9fff" for c in w)]
    chars = {}
    for w, f in freq.items():                  # a character is as common as the words it is in
        for c in w:
            if "\u3400" <= c <= "\u9fff":
                chars[c] = chars.get(c, 0) + f
    classical = sorted([(f, c) for c, f in chars.items()] + [(freq.get(w, 0), w) for w in COMPOUNDS_CLASSICAL], reverse=True)
    keep = set(chars) | set(words) | set(COMPOUNDS_CLASSICAL)
    # a traditional form that is also common in simplified text keeps its own meaning there: 著 is
    # zhù ("to write", in 著名), not only the traditional form of 着; 於 is rare, so it becomes 于
    common = lambda t, s: (0 < chars.get(t, 0) >= 0.05 * chars.get(s, 0)) if len(t) == 1 else freq.get(t, 0) > 0
    trad = {t: s for t, s in trad.items() if not common(t, s) and (s in keep or len(t) == 1)}
    return {"lang": "zh", "version": 1, "lemmas": encode(trad),
            "freq": "\n".join(top_n_list("zh", N_FREQ, wordlist="large")),
            "freqClassical": "\n".join(w for _, w in classical[:N_FREQ]),
            "words": "\n".join(sorted(words, key=lambda w: (-len(w), w))), "compounds": "\n".join(COMPOUNDS_CLASSICAL),
            "gloss": {k: d[k] for k in sorted(keep) if k in d}, "classical": CLASSICAL,
            "source": SOURCES["zh"], "licences": {**LICENCES, "lemmas": "Traditional to simplified forms from CC-CEDICT (MDBG, CC BY-SA 4.0)."}}


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for lang in sys.argv[1:] or ["es", "fr", "de", "en", "zh"]:
        data = build_zh() if lang == "zh" else build(lang)
        path = OUT / f"{lang}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        size = path.stat().st_size
        gz = len(gzip.compress(path.read_bytes()))
        print(f"{lang}: {size / 1e6:.1f} MB ({gz / 1e6:.1f} MB gzipped); "
              f"{data['lemmas'].count(chr(10)) + 1} lemma lines, {len(data['gloss'])} glosses")
