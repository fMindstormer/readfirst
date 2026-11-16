"""Short English glosses for a book's lemmas, from open dictionaries.

    es  Spanish-English data built from Wiktionary by doozan/spanish_data (CC BY 4.0)
    fr  French-English Wiktionary, extracted by kaikki.org and published as a tab file by
        Vuizur/Wiktionary-Dictionaries (CC BY-SA 3.0); FreeDict fra-eng (GPL 2) for the rest
    en  WordNet 3.0 definitions (English learners get English definitions)
    de  Ding German-English, Frank Richter, TU Chemnitz (GPL 2+), with each noun's gender
    zh  CC-CEDICT (MDBG, CC BY-SA 4.0), keyed by simplified characters, each gloss starting with its
        pinyin; dicts/zh-trad.json.gz maps traditional forms to simplified ones

`python -m readfirst.dictionary fetch [lang ...]` downloads the sources and compiles dicts/<lang>.json.gz,
one short gloss per headword. The compiled files are not part of the repository; each keeps its
source's licence.
"""

from __future__ import annotations

import gzip
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from urllib.request import urlopen

DICTS = Path(__file__).resolve().parent.parent / "dicts"
SOURCES = {"es": "Wiktionary via doozan/spanish_data (CC BY 4.0)",
           "fr": "Wiktionary via kaikki.org and Vuizur/Wiktionary-Dictionaries (CC BY-SA 3.0), and FreeDict fra-eng (GPL 2)",
           "en": "WordNet 3.0 (WordNet licence)", "de": "Ding de-en, TU Chemnitz (GPL 2+)",
           "zh": "CC-CEDICT, MDBG (CC BY-SA 4.0); classical senses written by hand"}
FORM_OF = re.compile(r"^(plural|feminine|masculine|inflection|alternative|obsolete|archaic|pronunciation|"
                     r"misspelling|apocopic|diminutive|superlative|augmentative|nonstandard|eye dialect|"
                     r"rare|dated)\b.*\bof\b", re.I)


def short(glosses, limit=60):
    """Join the first few glosses, cleaned of leading qualifiers, to at most `limit` characters."""
    out, seen = [], set()
    for g in glosses:
        g = re.sub(r"^\([^)]*\)\s*", "", g.strip()).strip(" .;")
        g = re.split(r";\s", g)[0]
        if g.count("(") > g.count(")"):           # "castle (fortified building; ...)" cut inside the brackets
            g = g[: g.rfind("(")].rstrip(" ,")
        if not g or g.lower() in seen:
            continue
        if out and len("; ".join(out + [g])) > limit:
            break
        seen.add(g.lower()); out.append(g)
    text = "; ".join(out)
    return text if len(text) <= limit + 20 else text[: limit + 17].rsplit(" ", 1)[0] + "…"


# Function words the sources lack or gloss badly, written by hand. Kept short on purpose.
OVERRIDES = {
    "es": {"a": "to; at; for", "mía": "mine, my (feminine of mío)", "tuya": "yours (feminine of tuyo)"},
    "de": {"haben": "to have", "sagen": "to say", "werden": "to become; will (future)", "können": "can, to be able to",
           "müssen": "must, to have to", "sollen": "should, to be supposed to", "wollen": "to want",
           "dürfen": "may, to be allowed to", "machen": "to make, to do", "lassen": "to let; to leave",
           "kommen": "to come", "sehen": "to see", "wissen": "to know (a fact)", "der": "the (der/die/das); who, which",
           "die": "the; who, which", "das": "the; that, which", "sich": "oneself (reflexive)", "es": "it",
           "zu": "to; too; closed", "aber": "but", "nur": "only", "noch": "still; yet; another", "schon": "already",
           "er": "he; it", "sie": "she; they; it", "ihn": "him; it", "im": "in the (in dem)", "zum": "to the (zu dem)",
           "zur": "to the (zu der)", "am": "at the, on the (an dem)", "vom": "from the (von dem)", "beim": "at the (bei dem)",
           "ins": "into the (in das)", "Eltern": "parents (die, plural)", "Herr": "Mr; gentleman; lord (der)",
           "Stand": "state, position; stall (der)", "Satz": "sentence; leap; set (der)", "Gut": "estate; goods (das)",
           "mögen": "to like; may", "Moment": "moment (der)", "Traum": "dream (der)", "Wand": "wall (die)"},
    "fr": {"m": "Mr (as M., Monsieur); metre", "bien": "well; good; very", "tout": "all, every; whole; quite",
           "même": "same; even; -self (lui-même)", "rien": "nothing; anything", "fort": "strong; very; hard",
           "point": "point; not at all (with ne)", "devoir": "must, to have to; to owe", "pouvoir": "can, to be able to", "se": "oneself (reflexive: himself, herself, themselves)", "ne": "not (with pas, plus, jamais…)",
           "y": "there; to it, about it", "peu": "little; few", "quelque": "some; a few", "ni": "nor; neither",
           "lequel": "which; who", "en": "of it, some; in", "de": "of; from", "à": "to; at; in", "le": "the; him, it", "les": "the (plural); them",
           "un": "a, an; one", "et": "and", "que": "that; than; what", "qui": "who; which", "il": "he; it",
           "être": "to be", "avoir": "to have", "dont": "of which, whose", "où": "where; when", "si": "if; so; yes",
           "on": "one, we, people", "ce": "this, that; it", "son": "his, her, its", "dans": "in, into",
           "pour": "for; in order to", "pas": "not (with ne); step", "plus": "more; no longer (with ne)"},
    "en": {"the": "definite article", "a": "indefinite article (one)", "an": "indefinite article (one)",
           "and": "joins words or clauses", "to": "toward; marks an infinitive", "of": "belonging to; from",
           "in": "inside", "that": "the one there; introduces a clause", "it": "the thing mentioned",
           "she": "the woman or girl", "he": "the man or boy", "you": "the person addressed", "i": "the speaker",
           "her": "the woman or girl (object); hers", "his": "belonging to him", "they": "those people or things",
           "with": "accompanied by; using", "as": "in the way that; while", "for": "intended for; because",
           "but": "however", "not": "negates", "at": "in or near (a place or time)", "on": "on top of; about",
           "so": "very; therefore", "this": "the one here", "what": "which thing", "all": "every one",
           "if": "on condition that", "or": "otherwise; alternatively", "me": "the speaker (object)",
           "my": "belonging to me", "we": "the speaker and others", "him": "the man or boy (object)"},
}
ABBREV = re.compile(r"^(abbreviation|initialism|acronym|symbol|clipping|ellipsis|letter\b|(the )?name of the .*letter)", re.I)


def compile_es(path: Path) -> dict:
    """Glosses of the first part of speech that is not a proper noun, skipping abbreviations;
    "form of" glosses only when nothing else is there."""
    entries = {}
    for block in path.read_text(encoding="utf-8").split("_____\n"):
        lines = block.split("\n")
        head = lines[0].strip()
        if not head:
            continue
        groups, pos = [], None
        for ln in lines[1:]:
            if ln.startswith("pos: "):
                pos = ln[5:].strip(); groups.append((pos, []))
            m = re.match(r"  gloss: (.*)", ln)
            if m and groups:
                g = re.sub(r"\s*\(#[^)]*\)|\{\{[^}]*\}\}", "", m.group(1)).strip()
                if FORM_OF.match(g) and "; " in g and not FORM_OF.match(g.rsplit("; ", 1)[1]):
                    g = g.rsplit("; ", 1)[1]             # "inflection of él ...; him, you, it" -> "him, you, it"
                if g and not ABBREV.match(g):
                    groups[-1][1].append(g)
        good = [gs for p_, gs in groups if p_ != "prop" and gs and not all(FORM_OF.match(g) for g in gs)]
        if len(head) <= 4:                           # "a", "de", "que": the function word first
            func = [gs for p_, gs in groups if p_ in ("prep", "conj", "art", "determiner", "pron") and gs]
            good = func + [g for g in good if g not in func]
        rest = [gs for p_, gs in groups if gs]
        pick = good[0] if good else (rest[0] if rest else [])
        g = short([x for x in pick if not FORM_OF.match(x)] or pick)
        if g:
            entries[head] = g
    for head, g in list(entries.items()):           # "apocopic form of "suyo"" -> what suyo means
        m = FORM_OF.match(g) and re.search(r'of "([^"]+)"', g)
        if m and m.group(1) in entries and not FORM_OF.match(entries[m.group(1)]):
            entries[head] = entries[m.group(1)]
    for head in list(entries):                       # "Hidalgo" also answers for "hidalgo" if nothing else does
        entries.setdefault(head.lower(), entries[head])
    return entries


def compile_fr(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    entries = {}
    for e in re.findall(r"<entry>(.*?)</entry>", text, re.S):
        orth = re.findall(r"<orth>(.*?)</orth>", e)
        quotes = re.findall(r"<quote>(.*?)</quote>", e)
        if orth and quotes:
            for o in orth:
                k = o.strip().lower()
                entries[k] = short(([entries[k]] if k in entries else []) + quotes)
    return entries


def compile_fr_wiktionary(path: Path) -> dict:
    """French words with English meanings from the English Wiktionary (the kaikki.org extraction,
    as a tab file by Vuizur/Wiktionary-Dictionaries): for each headword, the senses of its first
    part of speech that is not a name, skipping abbreviations; "form of" senses only when nothing
    else is there, and then the meaning of the word they point to."""
    import html as _html
    entries, inflected = {}, {}
    for line in path.read_text(encoding="utf-8").split("\n"):
        if "\t" not in line:
            continue
        heads, body = line.split("\t", 1)
        head = heads.split("|")[0].strip()
        for f in heads.split("|")[1:]:              # its inflected forms, for words the lemmatizer misses
            if f and " " not in f and "+" not in f:
                inflected.setdefault(f.strip(), head)
        if not head or head in entries:
            continue
        groups = []
        for pos, ol in re.findall(r"<i>(.*?)</i><br><ol>(.*?)</ol>", body, re.S):
            senses = [_html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in re.findall(r"<li>(.*?)</li>", ol, re.S)]
            groups.append((pos.strip(), [x for x in senses if x and not ABBREV.match(x)]))
        good = [(p_, gs) for p_, gs in groups if p_ != "name" and gs and not all(FORM_OF.match(g) for g in gs)]
        if re.search(r"(er|ir|re|oir)$", head):      # avoir, devoir, sourire: the verb before the noun
            good = [x for x in good if x[0] == "verb"] + [x for x in good if x[0] != "verb"]
        if len(head) <= 4:                           # "de", "que", "en": the function word first
            func = [x for x in good if x[0] in ("prep", "conj", "article", "det", "pron", "contraction")]
            good = func + [x for x in good if x not in func]
        rest = [gs for p_, gs in groups if gs]
        pick = [x for x in good[0][1] if not FORM_OF.match(x)] if good else (rest[0] if rest else [])
        if len(good) > 1:                            # bien, pas: also the first sense of the next part of speech
            second = next((x for x in good[1][1] if not FORM_OF.match(x)), None)
            if second:
                pick = pick[:1] + [second] + pick[1:]
        g = short(pick)
        if g:
            entries[head] = g
    for head, g in list(entries.items()):           # "feminine plural of doux" -> what doux means
        m = FORM_OF.match(g) and re.search(r"\bof ([^\s,;()]+)", g)
        if m and m.group(1) in entries and not FORM_OF.match(entries[m.group(1)]):
            entries[head] = entries[m.group(1)]
    for f, head in inflected.items():
        if head in entries:
            entries.setdefault(f, entries[head])
    for head in list(entries):                       # mœurs is often printed moeurs; Paris answers for paris
        entries.setdefault(head.replace("œ", "oe").replace("æ", "ae"), entries[head])
        entries.setdefault(head.lower(), entries[head])
    return entries


def fr_wiktionary_forms(path: Path) -> dict:
    """Inflected form -> headword, from the same tab file (baisa -> baiser, fussions -> être), for
    forms too rare for the lemmatizer's word list. A form listed under several headwords keeps the
    first."""
    forms = {}
    for line in path.read_text(encoding="utf-8").split("\n"):
        if "\t" not in line:
            continue
        heads = line.split("\t", 1)[0].split("|")
        head = heads[0].strip()
        for f in heads[1:]:
            f = f.strip()
            if f and f != head and " " not in f and "+" not in f:
                forms.setdefault(f, head)
    return forms


def compile_en(zip_path: Path) -> dict:
    """First (most frequent) sense of each lemma, from the WordNet database files."""
    entries = {}
    with zipfile.ZipFile(zip_path) as z:
        for pos in ("noun", "verb", "adj", "adv"):
            idx = z.read(f"wordnet/index.{pos}").decode("latin-1").splitlines()
            data = z.read(f"wordnet/data.{pos}").decode("latin-1")
            offsets = {}
            for line in data.splitlines():
                if line[:1].isdigit():
                    offsets[int(line[:8])] = line
            for line in idx:
                if line.startswith(" "):
                    continue
                parts = line.split()
                lemma, n_ptr = parts[0], int(parts[3])
                synsets = parts[4 + n_ptr + 2:]
                if not synsets:
                    continue
                gloss = offsets[int(synsets[0])].split("| ", 1)[-1].split(";")[0].strip()
                tagcnt = int(parts[4 + n_ptr + 1]) if len(parts) > 4 + n_ptr + 1 else 0
                key = lemma.replace("_", " ")
                if key not in entries or tagcnt > entries[key][1]:
                    entries[key] = (short([gloss], 70), tagcnt)
    return {k: v[0] for k, v in entries.items()}


GENDER = {"m": "der", "f": "die", "n": "das"}
FRAME = {"sich", "an", "auf", "über", "um", "mit", "zu", "von", "für", "nach", "vor", "in", "aus", "bei", "gegen", "ein"}


def compile_de(path: Path) -> dict:
    """Ding: "Zimmer {n}; Raum {m} | Zimmer {pl} :: room | rooms". A headword's gloss is the first
    sense of the entries where it stands alone as the first term (not inside a phrase), so
    idioms like "Zimmer mit Frühstück" do not leak in; nouns carry their article."""
    tag = re.compile(r"\s*(\[[^]]*\]|\{[^}]*\}|<[^>]*>|/[^/]*/|\([^)]*\))")

    def terms(side):                           # "du {ppron} (deiner; dir; dich)": split at "; " outside brackets
        out, depth, cur = [], 0, ""
        for i, ch in enumerate(side):
            depth += ch in "([{<"
            depth -= ch in ")]}>"
            if depth <= 0 and side.startswith("; ", i):
                out.append(cur)
                cur = ""
                continue
            if depth <= 0 and cur == "" and ch == " " and out:
                continue
            cur += ch
        return out + [cur]
    best: dict[str, tuple] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or " :: " not in line:
            continue
        left, right = line.split(" :: ", 1)
        de0, en0 = left.split(" | ")[0], right.split(" | ")[0]
        eng = [e.strip() for e in tag.sub("", en0).split("; ")]
        eng = [e for e in eng if e]
        if not eng:
            continue
        senses = len(left.split(" | "))
        for rank, term in enumerate(terms(de0)):
            word = tag.sub("", term).strip()
            parts = word.split(" ")              # "sich an jdn./etw. erinnern" -> erinnern
            frame = len(parts) > 1 and all(w in FRAME or "jd" in w or "etw." in w for w in parts[:-1])
            if frame:
                word = parts[-1]
            if not word or " " in word:
                continue
            g = re.search(r"\{([mfn])\}", term)
            g = g.group(1) if g else None
            # the main entry: the word first, without a qualifier like "(Gefühle)", with the most senses
            # (a main entry lists its inflected forms); a subject label like "[constr.]" decides last
            score = (rank > 0 and bool(re.search(r"\[(übtr|ugs|selten|veraltet|slang|vulg)", de0)),
                     frame, rank > 0, "(" in term, rank, -senses, "[" in term)
            if word not in best or score < best[word][0]:
                best[word] = (score, g, eng)
    out = {}
    for word, (_, g, eng) in best.items():
        text = short(eng)
        out[word] = f"{text} ({GENDER[g]})" if g and text else text
    return out


DING = "https://deb.debian.org/debian/pool/main/d/ding/trans-de-en_1.9-10_all.deb"   # Ding 1.9, packaged by Debian


def deb_member(deb: bytes, name: str) -> bytes:
    """One file from a .deb without dpkg: the package is an ar archive holding data.tar.xz."""
    pos = 8                                    # after "!<arch>\n"
    while pos < len(deb):
        member, size = deb[pos:pos + 16].decode().strip().rstrip("/"), int(deb[pos + 48:pos + 58])
        if member.startswith("data.tar"):
            with tarfile.open(fileobj=io.BytesIO(deb[pos + 60:pos + 60 + size])) as tar:
                return tar.extractfile(name).read()
        pos += 60 + size + size % 2
    raise ValueError("no data.tar in the package")


# ------------------------------------------------------------------ Chinese
CEDICT = "https://www.mdbg.net/chinese/export/cedict/cedict_1_0_ts_utf-8_mdbg.txt.gz"
CEDICT_LINE = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/$")
SKIP_ZH = re.compile(r"^(surname |(old |archaic |ancient |Japanese |unofficial )?variant of |see |CL:|also written |"
                     r"also pr\.|abbr\. for |used in |erhua variant)", re.I)
# senses that rarely help a reader, moved after the others: sounds, measure words, slang, dialect
LATER_ZH = re.compile(r"^\((onom\.|slang|Internet slang|dialect|[A-Z][a-z]+ dialect|coll\.|loanword|Tw|Cantonese|neologism)[^)]*\)|"
                      r"^(classifier for|abbr\.|onom\.)", re.I)
VOWELS = "aoeiuü"
MARKS = {"a": "āáǎà", "o": "ōóǒò", "e": "ēéěè", "i": "īíǐì", "u": "ūúǔù", "ü": "ǖǘǚǜ"}


def pinyin_syllable(syl: str) -> str:
    """CC-CEDICT's numbered pinyin ("lu:4", "xian2") with its tone mark ("lǜ", "xián")."""
    syl = syl.replace("u:", "ü").replace("U:", "Ü")
    if not syl or not syl[-1].isdigit():
        return syl
    tone, base = int(syl[-1]), syl[:-1]
    if tone not in (1, 2, 3, 4):
        return base
    low = base.lower()
    if "a" in low or "e" in low:
        i = low.index("a" if "a" in low else "e")
    elif "ou" in low:
        i = low.index("o")
    else:
        i = max((k for k, c in enumerate(low) if c in VOWELS), default=-1)
        if i < 0:
            return base
    mark = MARKS[low[i]][tone - 1]
    return base[:i] + (mark.upper() if base[i].isupper() else mark) + base[i + 1:]


def pinyin(numbered: str) -> str:
    """A word's pinyin as written: its syllables joined ("tian1 xia4" -> "tiānxià"), with an
    apostrophe before a syllable that starts with a, o or e ("nǚ'ér")."""
    out = ""
    for k, syl in enumerate(numbered.split()):
        py = pinyin_syllable(syl)
        if k and py[:1].lower() in "aāáǎàoōóǒòeēéěè":
            out += "'"
        out += py
    return out


def compile_zh(text: str):
    """CC-CEDICT as {simplified: "pinyin · sense; sense"} (readings of a character after one another,
    "wéi · ...; wèi · ..."; proper names only where nothing else is listed), and the traditional forms
    that differ, {traditional: simplified} (app/build_data.py drops those common as simplified forms too)."""
    readings, trad = {}, {}
    for line in text.splitlines():
        m = CEDICT_LINE.match(line)
        if not m:
            continue
        t, simp, pron, defs = m.groups()
        senses = []
        for d in defs.split("/"):
            d = re.sub(r"\s*\(CL:[^)]*\)", "", d)                                   # measure words
            d = re.sub(r"[^\s\[|(),;:]+\|([^\s\[|(),;:]+)\[[^\]]*\]", r"\1", d)      # 為|为[wei2] -> 为
            d = re.sub(r"\[[a-zA-Z:1-5 ]+\]", "", d).strip()                         # 的[de5] -> 的
            label = re.match(r"^\(([^()]*)\)\s+(\S.*)$", d)                       # "(literary) to look at" -> "to look at (literary)"
            if label:
                d = f"{label.group(2)} ({label.group(1)})"
            if d and not SKIP_ZH.match(d):
                senses.append(d)
        if t != simp:
            trad.setdefault(t, simp)
        if senses:
            proper = pron[:1].isupper()
            readings.setdefault(simp, []).append((proper, pinyin(pron), senses))
    entries = {}
    for simp, rs in readings.items():
        common = [r for r in rs if not r[0]] or rs
        merged = {}
        for _, py, senses in common:
            merged.setdefault(py, [])
            merged[py] += [x for x in senses if x not in merged[py]]
            merged[py].sort(key=lambda x: bool(LATER_ZH.match(x)))     # stable: the dictionary's order otherwise
        entries[simp] = "; ".join(f"{py} · {'; '.join(senses[:6])}" for py, senses in merged.items())
    return entries, trad


# Meanings in Classical Chinese, where CC-CEDICT gives the modern sense first (道 "road", 是 "to be"),
# for reading classical texts (the app's "Classical Chinese"); simplified characters.
CLASSICAL = {
    "之": "zhī · of; it, him; to go to", "其": "qí · his, its, their; that", "而": "ér · and; but, yet",
    "也": "yě · it is so (final particle); also", "者": "zhě · one who; that which", "以": "yǐ · by means of; with; so as to",
    "于": "yú · at, in; to; than", "乎": "hū · question or exclamation particle; at", "矣": "yǐ · final particle: so it is now",
    "焉": "yān · in it, there; how", "兮": "xī · ah (a pause in verse)", "故": "gù · therefore; old; reason",
    "夫": "fú · now, as for (opening a statement); that; fū · man, husband", "莫": "mò · none, nothing; do not",
    "弗": "fú · not", "勿": "wù · do not", "吾": "wú · I, my", "尔": "ěr · you; thus", "是": "shì · this; to be",
    "是以": "shìyǐ · therefore", "是故": "shìgù · therefore", "无": "wú · without, not have; nothing",
    "为": "wéi · to do, to act; to be, to become; wèi · for, because of", "谓": "wèi · to call, to name; to say of",
    "曰": "yuē · to say; to be called", "若": "ruò · like, as if; if", "则": "zé · then; rule, standard",
    "唯": "wéi · only; yes", "奚": "xī · why, how", "恶": "è · evil; wù · to hate; wū · how",
    "斯": "sī · this; then", "亦": "yì · also", "皆": "jiē · all", "自": "zì · self; from", "不": "bù · not",
    "天下": "tiānxià · the world, all under heaven", "圣人": "shèngrén · the sage", "万物": "wànwù · all things",
    "百姓": "bǎixìng · the people", "天地": "tiāndì · heaven and earth", "无为": "wúwéi · non-action, not forcing",
    "自然": "zìrán · so of itself, natural", "侯王": "hóuwáng · lords and kings", "德": "dé · virtue; power (of the Way)",
    "道": "dào · the Way; way; to speak", "名": "míng · name; to name", "常": "cháng · constant; always",
    "玄": "xuán · dark, mysterious", "民": "mín · the people", "欲": "yù · desire; to want", "知": "zhī · to know; zhì · wisdom",
    "善": "shàn · good; good at", "物": "wù · thing, being", "治": "zhì · to govern; order", "身": "shēn · body; oneself",
    "足": "zú · enough; foot", "久": "jiǔ · long, lasting", "国": "guó · state, country", "兵": "bīng · weapons; soldiers; war",
    "争": "zhēng · to contend, to strive", "静": "jìng · still, quiet", "柔": "róu · soft, supple", "弱": "ruò · weak",
    "强": "qiáng · strong; to force", "大": "dà · great, big", "小": "xiǎo · small", "生": "shēng · to give birth; life; to live",
    "死": "sǐ · to die; death", "有": "yǒu · to have; there is; being", "君子": "jūnzǐ · the noble person",
    "天子": "tiānzǐ · the Son of Heaven, the king", "诸侯": "zhūhóu · the feudal lords", "社稷": "shèjì · the state (its altars)",
    "仁义": "rényì · benevolence and righteousness", "所以": "suǒyǐ · that by which; the reason", "然后": "ránhòu · only then",
    # where the dictionary's first reading or sense is modern or rare (checked against the Tao Te Ching)
    "第": "dì · ordinal prefix (第一 first)", "所": "suǒ · that which; place", "行": "xíng · to go, to act; háng · row",
    "天": "tiān · heaven, sky; day", "贵": "guì · to value; noble", "信": "xìn · trust, faithful; letter",
    "后": "hòu · after, behind; empress", "居": "jū · to dwell; to stay in", "谷": "gǔ · valley; grain", "地": "dì · earth, ground",
    "令": "lìng · to cause, to make; command", "朴": "pǔ · simplicity (uncarved wood)", "作": "zuò · to do; to arise",
    "正": "zhèng · upright, correct", "然": "rán · so, thus; but", "象": "xiàng · image, form; elephant",
    "致": "zhì · to reach; to bring about", "士": "shì · scholar, officer", "式": "shì · model, pattern",
    "礼": "lǐ · ritual, propriety", "重": "zhòng · heavy, weighty; chóng · again", "几": "jī · almost; jǐ · how many",
    "奇": "qí · strange, unusual; jī · odd", "离": "lí · to leave, to part", "当": "dāng · to serve as; at (the time); ought",
    "合": "hé · to join; to fit together", "广": "guǎng · wide, broad", "兑": "duì · opening (of the senses); to exchange",
    "台": "tái · terrace, platform", "熙": "xī · bright; joyful", "结": "jié · to tie, knot", "应": "yìng · to respond",
    "甲": "jiǎ · armour; first", "被": "pī · to wear (被褐); bèi · by (passive)", "客": "kè · guest",
    "盖": "gài · it seems, for; lid", "气": "qì · breath, vital energy", "真": "zhēn · true, genuine", "文": "wén · pattern, culture; writing",
    "敝": "bì · worn out; my (humble)", "什": "shí · ten (什伯 tenfold)", "望": "wàng · to look toward; to hope",
    "老": "lǎo · old; to grow old", "冲": "chōng · empty; to rush", "挫": "cuò · to blunt; setback", "解": "jiě · to untie; to explain",
    "利": "lì · benefit, profit; sharp", "和": "hé · harmony; and", "神": "shén · spirit; god", "执": "zhí · to hold, to grasp",
    "固": "gù · firm; certainly", "主": "zhǔ · ruler, master", "果": "guǒ · result; resolute", "亲": "qīn · close, dear; parent",
    "妙": "miào · subtle, wondrous", "尚": "shàng · to esteem; still", "服": "fú · to submit; clothes", "闷": "mèn · dull",
    "夷": "yí · level, plain; foreign tribes", "巧": "qiǎo · skilful, clever", "灵": "líng · spirit; efficacious",
    "制": "zhì · to cut, to regulate", "与": "yǔ · to give; with; and", "器": "qì · vessel; tool", "乃": "nǎi · then; to be",
    "下": "xià · below; to put oneself below", "长": "cháng · long; zhǎng · to grow; to lead",
}
# Words of more than one character that a classical text keeps whole; the rest of it is read one
# character at a time, so that a modern word (非常 "very") does not swallow two (非 常道 "not the constant Way").
COMPOUNDS_CLASSICAL = ["天下", "天地", "天子", "天命", "天道", "圣人", "君子", "小人", "万物", "百姓", "诸侯", "侯王",
                       "社稷", "仁义", "先王", "鬼神", "阴阳", "自然", "无为", "是以", "是故", "所以", "然后", "然则",
                       "于是", "何以", "大夫", "夫子", "寡人", "宗庙", "赤子", "四海", "九州", "日月", "春秋", "礼乐"]


def fetch(langs=None):
    langs = langs or ["es", "fr", "de", "en", "zh"]
    DICTS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def sparse(repo, paths):
            d = tmp / repo.split("/")[1]
            subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1",
                            f"https://github.com/{repo}.git", str(d)], check=True)
            subprocess.run(["git", "-C", str(d), "checkout", "HEAD", "--", *paths], check=True)
            return d
        if "zh" in langs:
            entries, trad = compile_zh(gzip.decompress(urlopen(CEDICT).read()).decode("utf-8"))
            save("zh", entries)
            save("zh-trad", trad)
        if "es" in langs:
            es = sparse("doozan/spanish_data", ["es-en.data"])
            save("es", compile_es(es / "es-en.data"))
        if "fr" not in langs:
            return _fetch_rest(tmp, langs)
        fr = sparse("freedict/fd-dictionaries", ["fra-eng/fra-eng.tei"])
        wk = sparse("Vuizur/Wiktionary-Dictionaries", ["French-English Wiktionary dictionary.tsv"])
        entries = compile_fr_wiktionary(wk / "French-English Wiktionary dictionary.tsv")
        for k, g in compile_fr(fr / "fra-eng" / "fra-eng.tei").items():   # FreeDict fills the gaps
            entries.setdefault(k, g)
        save("fr", entries)
        save("fr-forms", fr_wiktionary_forms(wk / "French-English Wiktionary dictionary.tsv"))
        _fetch_rest(tmp, langs)


def _fetch_rest(tmp, langs):
    if "de" in langs:
        (tmp / "de-en").write_bytes(deb_member(urlopen(DING).read(), "./usr/share/trans/de-en"))
        save("de", compile_de(tmp / "de-en"))
    if "en" in langs:
        wn = tmp / "wordnet.zip"
        wn.write_bytes(urlopen("https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/wordnet.zip").read())
        save("en", compile_en(wn))


def save(lang, entries):
    with gzip.open(DICTS / f"{lang}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{lang}: {len(entries):,} headwords", file=sys.stderr)


_cache: dict[str, dict] = {}


def load(lang: str) -> dict:
    if lang not in _cache:
        p = DICTS / f"{lang}.json.gz"
        _cache[lang] = json.loads(gzip.open(p, "rt", encoding="utf-8").read()) if p.exists() else {}
        _cache[lang].update(OVERRIDES.get(lang, {}))
    return _cache[lang]


def gloss(lang: str, lemma: str, forms=()) -> str:
    """A short gloss for the lemma, else for one of its written forms; "" if none is known."""
    d = load(lang)
    for k in (lemma, lemma.lower(), *forms, *(f.lower() for f in forms)):
        if k in d:
            return d[k]
    return ""


def wiktionary(lang: str, lemma: str) -> str:
    from urllib.parse import quote
    section = {"es": "Spanish", "fr": "French", "de": "German", "en": "English", "zh": "Chinese"}.get(lang, "")
    return f"https://en.wiktionary.org/wiki/{quote(lemma)}#{section}"


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        fetch(sys.argv[2:] or None)
    else:
        print(__doc__)
