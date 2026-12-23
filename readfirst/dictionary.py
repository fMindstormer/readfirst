"""Short English glosses for a book's words, from open dictionaries.

    es  Spanish-English data built from Wiktionary by doozan/spanish_data (CC BY 4.0)
    fr  French-English Wiktionary, extracted by kaikki.org and published as a tab file by
        Vuizur/Wiktionary-Dictionaries (CC BY-SA 3.0); FreeDict fra-eng (GPL 2) for the rest
    de  German-English Wiktionary, from the same place; Ding, Frank Richter, TU Chemnitz (GPL 2+), for
        the rest and for each noun's gender
    en  WordNet 3.0 (English learners get English synonyms and definitions)
    zh  CC-CEDICT (MDBG, CC BY-SA 4.0), keyed by simplified characters, each gloss starting with its
        pinyin; dicts/zh-trad.json.gz maps traditional forms to simplified ones

A word can be more than one part of speech, and a reader needs the meaning it has in the sentence. So a
headword has one short gloss per part of speech ("n traveller" and "a travelling" for *viajero*), and
readfirst/meanings.py picks one for each sentence, with a tagger (readfirst/tagger.py) trained on Universal
Dependencies treebanks. Within a gloss, the senses are in the order novels use them: readfirst/evidence/
counts how translators of public-domain novels rendered each word (made by bench/translations.py). Common
function words are written by hand (OVERRIDES).

`python -m readfirst.dictionary fetch [lang ...]` downloads the sources and compiles, in dicts/:

    <lang>.json.gz             the glosses
    <lang>-forms.json.gz       the other headwords a written form can belong to (*vino*: *venir* too)
    <lang>-phrases.json.gz     fixed phrases, and which of their words take the phrase's meaning
    <lang>-tagger.json.gz      the tagger's model
    fr-inflected.json.gz       French inflected forms, for the app's list of words

They are not part of the repository; each keeps its sources' licences.
"""

from __future__ import annotations

import functools
import gzip
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

DICTS = Path(__file__).resolve().parent.parent / "dicts"
SOURCES = {"es": "Wiktionary via doozan/spanish_data (CC BY 4.0); parts of speech from UD Spanish AnCora (CC BY 4.0)",
           "fr": "Wiktionary via kaikki.org and Vuizur/Wiktionary-Dictionaries (CC BY-SA 3.0), and FreeDict fra-eng (GPL 2); "
                 "parts of speech from UD French GSD (CC BY-SA 4.0)",
           "de": "Wiktionary via kaikki.org and Vuizur/Wiktionary-Dictionaries (CC BY-SA 3.0), and Ding de-en, TU Chemnitz (GPL 2+); "
                 "parts of speech from UD German GSD (CC BY-SA 4.0)",
           "en": "WordNet 3.0 (WordNet licence); parts of speech from UD English EWT (CC BY-SA 4.0); order of senses with the "
                 "Multilingual Central Repository (CC BY 3.0) and WOLF (CeCILL-C)",
           "zh": "CC-CEDICT, MDBG (CC BY-SA 4.0); classical senses written by hand"}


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
    return cut("; ".join(out), limit)


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit + 20 else text[: limit + 17].rsplit(" ", 1)[0].rstrip(",;") + "…"


# Glosses are kept as one line per part of speech: a class letter, "-" if the dictionary has the word
# there only as rare, regional or slang, a space, the gloss: "n traveller\na travelling". The classes:
# n noun, v verb, z verb with a reflexive pronoun (where it means something else), a adjective, r adverb,
# e preposition, d determiner, p pronoun, c conjunction, m number, i interjection, x any.
CLASS = {"n": "n", "noun": "n", "v": "v", "verb": "v", "adj": "a", "adv": "r", "prep": "e", "postp": "e", "conj": "c",
         "pron": "p", "art": "d", "article": "d", "det": "d", "determiner": "d", "interj": "i", "intj": "i", "num": "m",
         "contraction": "e", "particle": "r", "prep_phrase": "r", "prop": "N", "name": "N"}


def readings(entry: str) -> list[tuple[str, bool, str]]:
    """[(class, weak, gloss)] of a compiled entry."""
    return [(ln[0], ln[1] == "-", ln.split(" ", 1)[1]) for ln in entry.split("\n")]


# Function words the sources lack or gloss badly, written by hand. Kept short on purpose.
OVERRIDES = {
    "es": {"a": "e to; at; for", "de": "e of; from; about", "al": "e to the; on (…ing)", "del": "e of the, from the", "en": "e in; on; at",
           "por": "e for, because of; by; through", "para": "e for; in order to", "sobre": "e on, about; above\nn envelope",
           "se": "p oneself, himself, herself, itself, themselves; each other", "lo": "p him, it\nd the (lo bueno: the good thing)",
           "el": "d the", "la": "d the\np her, it", "los": "d the (plural)\np them", "las": "d the (plural)\np them",
           "le": "p to him, to her, to you; him", "les": "p to them, to you (plural); them", "me": "p me, to me; myself",
           "te": "p you, to you; yourself", "nos": "p us, to us; ourselves", "os": "p you, to you (plural); yourselves",
           "yo": "p I", "tú": "p you", "él": "p he; him, it (after a preposition)", "ella": "p she; her, it (after a preposition)",
           "ello": "p it, that",
           "nosotros": "p we; us (after a preposition)", "nosotras": "p we; us (after a preposition)", "vosotros": "p you (plural)",
           "vosotras": "p you (plural)", "ellos": "p they; them (after a preposition)", "ellas": "p they; them (after a preposition)",
           "usted": "p you (polite)", "ustedes": "p you (plural, polite)", "vos": "p you (old, respectful)",
           "mí": "p me (after a preposition)",
           "ti": "p you (after a preposition)", "conmigo": "p with me", "contigo": "p with you",
           "consigo": "p with himself, herself, themselves",
           "un": "d a, an; one", "una": "d a, an; one\np one", "uno": "m one\np one, someone", "unos": "d some, a few; about\np some",
           "unas": "d some, a few; about\np some", "mi": "d my", "mis": "d my", "tu": "d your", "tus": "d your",
           "su": "d his, her, its, their, your", "sus": "d his, her, its, their, your", "mía": "x mine, my (feminine of mío)",
           "tuya": "x yours (feminine of tuyo)", "esto": "p this", "eso": "p that", "aquello": "p that",
           **dict.fromkeys(("estos", "estas"), "d these\np these"), **dict.fromkeys(("éstos", "éstas"), "p these"),
           **dict.fromkeys(("esos", "esas", "aquellos", "aquellas"), "d those\np those"),
           **dict.fromkeys(("ésos", "ésas", "aquéllos", "aquéllas"), "p those"), "ésta": "p this one", "éste": "p this one",
           "que": "c that; than\np that, which, who", "quien": "p who, whom; whoever", "cual": "p which, who\nr like, as", "y": "c and",
           "e": "c and",
           "o": "c or", "u": "c or", "ni": "c nor, neither; not even", "si": "c if, whether",
           "sino": "c but, but rather; except\nn destiny, fate",
           "no": "r not; no", "sí": "r yes\np himself, herself, itself, themselves", "algo": "p something, anything\nr somewhat, rather",
           "entonces": "r then; so", "luego": "r then, afterwards; later; soon\nc therefore", "allí": "r there",
           "allá": "r there, over there; back then", "acá": "r here, over here", "dónde": "r where",
           "nuestro": "d our\np ours", "mayor": "a greater, larger; older, elder\nn major", "menor": "a smaller, lesser; younger\nn minor",
           "hay": "v there is, there are", "haber": "v to have (done something); there to be (hay: there is)\nn asset",
           "tener": "v to have; to hold", "hacer": "v to do, to make; ago (hace un año: a year ago)",
           "ir": "v to go\nz to go away, to leave",
           "venir": "v to come", "tener que": "v to have to", "echar a andar": "v to set off, start walking; to set in motion",
           "deber": "v must, to have to, should; to owe\nz to be due to\nn duty; homework", "gustar": "v to please (me gusta: I like it)",
           "pues": "c well, then; since, because", "santo": "a holy, saintly\nn saint; name day", "santa": "a holy, saintly\nn saint",
           "padres": "n parents; fathers", "hijos": "n children; sons", "hermanos": "n brothers and sisters; brothers",
           "abuelos": "n grandparents", "tíos": "n uncle and aunt; uncles",
           **dict.fromkeys(("mucho", "mucha"), "d much, a lot of\np much, a lot\nr much, a lot"), **dict.fromkeys(("muchos", "muchas"),
           "d many\np many"),
           "poco": "d little, not much\np little\nr little, not much\nn bit", "poca": "d little, not much\np little",
           **dict.fromkeys(("pocos", "pocas"), "d few\np few"), **dict.fromkeys(("tantos", "tantas"),
           "d so many, as many\np so many, as many"),
           "hay que": "x one must, it is necessary to", "había que": "x one had to, it was necessary to",
           "en seguida": "r at once, immediately"},
    "de": {"haben": "v to have", "sagen": "v to say", "werden": "v to become; will (future)", "können": "v can, to be able to",
           "müssen": "v must, to have to", "sollen": "v should, to be supposed to", "wollen": "v to want",
           "dürfen": "v may, to be allowed to", "machen": "v to make, to do", "lassen": "v to let; to leave",
           "kommen": "v to come", "sehen": "v to see", "wissen": "v to know (a fact)", "der": "d the (der/die/das)\np who, which; he",
           "die": "d the\np who, which; she, they", "das": "d the\np that, which", "den": "d the\np whom, that",
           "dem": "d the, to the\np whom, to whom",
           "des": "d of the", "dessen": "p whose, of which; his", "deren": "p whose, of which; their, her",
           "denen": "p whom, to whom, to which",
           "ich": "p I", "mich": "p me; myself", "mir": "p me, to me; myself", "du": "p you", "dich": "p you; yourself",
           "dir": "p you, to you",
           "er": "p he; it", "ihn": "p him; it", "ihm": "p him, to him; it", "sie": "p she, they; her, them; you (Sie)", "es": "p it",
           "ihr": "d her, their; your (Ihr)\np to her; you (plural)", "ihnen": "p them, to them; you (Ihnen)", "wir": "p we",
           "uns": "p us, to us; ourselves", "euch": "p you, to you (plural)", "sich": "p oneself, himself, herself, itself, themselves",
           "mein": "d my\np mine", "dein": "d your\np yours", "sein": "v to be\nd his, its\np his", "unser": "d our\np ours",
           "euer": "d your (plural)\np yours",
           "ein": "d a, an; one\np one\nr in, into", "kein": "d no, not a, not any\np none, no one", "man": "p one, people, you",
           "dieser": "d this, these\np this one, this; that one", "jener": "d that, those\np that one",
           "welcher": "d which, what\np which, who",
           "wer": "p who; whoever", "wen": "p whom", "wem": "p whom, to whom", "wessen": "p whose", "was": "p what; that, which; something",
           "alle": "d all, every\np everyone, all\na finished, gone", "allem": "d all\np everything, all", "mehr": "r more\nd more\np more",
           "zu": "e to\nr to (with a verb); too\na closed", "aus": "e out of, from\nr out; over", "bei": "e at, near; with; by",
           "von": "e of; from; by",
           "in": "e in; into", "im": "e in the (in dem)", "zum": "e to the (zu dem)",
           "zur": "e to the (zu der)", "am": "e at the, on the (an dem)", "vom": "e from the, of the (von dem)",
           "beim": "e at the (bei dem)",
           "ins": "e into the (in das)", "ans": "e to the, on the (an das)", "aufs": "e on the, onto the (auf das)",
           "durchs": "e through the (durch das)",
           "fürs": "e for the (für das)", "übers": "e over the (über das)", "unters": "e under the (unter das)",
           "hinters": "e behind the (hinter das)",
           "unterm": "e under the (unter dem)", "überm": "e over the (über dem)", "hinterm": "e behind the (hinter dem)",
           "ums": "e around the, for the (um das)",
           "vorm": "e in front of the (vor dem)", "wenn": "c if; when, whenever", "als": "c when; as\ne as; than",
           "wie": "c like, as; how\ne like, as\nr how", **dict.fromkeys(("würde", "würden", "würdest", "würdet"), "v would; to become"),
           "daß": "c that",
           "aber": "c but\nr but, really", "denn": "c because, for\nr then (in a question)", "da": "r there; then\nc since, as",
           "so": "r so; like this\nc so", "nur": "r only", "noch": "r still, yet; another", "schon": "r already",
           "wohl": "r probably, I suppose; well",
           "gern": "r gladly, with pleasure", "zwar": "r it is true, admittedly; namely", "nämlich": "r you see, because; namely",
           "hin": "r there, to that place; gone",
           "her": "r here, to this place; ago", "dabei": "r at the same time, in doing so; there", "dadurch": "r through it; by this means",
           "dafür": "r for it, for that; in return", "dagegen": "r against it; on the other hand", "dahin": "r there, to that place; gone",
           "damit": "r with it, with that\nc so that", "danach": "r after that; for it", "daran": "r on it, at it; of it, about it",
           "darauf": "r on it; after that", "daraus": "r out of it, from it", "darin": "r in it, in that", "darüber": "r over it; about it",
           "darum": "r that is why; around it; for it", "darunter": "r under it; among them", "davon": "r of it, from it; about it",
           "davor": "r in front of it; before that; of it", "dazu": "r to it, for it; in addition", "hier": "r here",
           "besser": "a better\nr better", **dict.fromkeys(("beste", "besten", "bester", "bestes", "bestem"), "a best"),
           "mal": "r once, some time; just", "um": "e around; at (um acht Uhr: at eight); about\nc in order to (um … zu)\nr over, finished",
           "gleich": "r at once, immediately; just, equally\na same, equal", "später": "r later\na later", **dict.fromkeys(("spätere",
           "späteren"), "a later"),
           "indem": "c as, while; by (…ing)", **dict.fromkeys(("so daß", "so dass"), "c so that"), "gar nicht": "r not at all",
           "gar nichts": "p nothing at all",
           **dict.fromkeys(("gar kein", "gar keine", "gar keinen"), "d no … at all"), "Eltern": "n parents (die, plural)",
           "Herr": "n Mr; gentleman; lord (der)", "Uhr": "n clock, watch; o'clock (die)",
           "mögen": "v to like; may", "aufstehen": "v to get up; to stand open", "Aufstehen": "n getting up (das)",
           "Zimmerherr": "n lodger (der)",
           "jedesmal": "r every time", "einigemale": "r several times", "erstemal": "r (das erstemal) the first time",
           "erstenmal": "r (zum erstenmal) for the first time", "letztenmal": "r (zum letztenmal) for the last time",
           "zweitemal": "r (das zweitemal) the second time", "zweitenmal": "r (zum zweitenmal) for the second time",
           "einemmal": "r (mit einemmal) all at once", "einemmale": "r (mit einemmale) all at once", "einviertel": "m a quarter",
           "irgendwelch": "d some, any (kind of)", "auf einmal": "r suddenly, all at once", "ein paar": "d a few",
           "nicht mehr": "r no longer",
           "nicht einmal": "r not even", "zum beispiel": "r for example",
           **dict.fromkeys(("ein bisschen", "ein bißchen", "ein wenig"), "r a little, a bit"),
           **dict.fromkeys(("es gibt", "es gab", "gibt es", "gab es"), "x there is, there are (es gibt)")},
    "fr": {"de": "e of; from", "d'": "e of; from", "du": "e of the, from the\nd some (du pain: some bread)",
    "des": "e of the, from the\nd some (plural of un)",
           "à": "e to; at; in", "au": "e to the, at the, in the", "aux": "e to the, at the (plural)", "en": "e in; by\np of it, some",
           "dans": "e in, into",
           "chez": "e at the home of; among", "pour": "e for; in order to", "dès": "e from; as soon as",
           "vers": "e towards; around\nn verse, line",
           "le": "d the\np him, it", "la": "d the\np her, it", "l'": "d the\np him, her, it", "les": "d the (plural)\np them",
           "un": "d a, an; one\np one",
           "une": "d a, an; one\np one", "je": "p I", "j'": "p I", "me": "p me, to me; myself", "m'": "p me, to me; myself", "moi": "p me",
           "tu": "p you", "te": "p you, to you; yourself", "t'": "p you, to you; yourself", "toi": "p you", "il": "p he; it",
           "ils": "p they",
           "elle": "p she; her, it", "elles": "p they; them", "lui": "p him, to him, to her; it", "eux": "p them",
           "on": "p one, we, people",
           "nous": "p we; us; ourselves", "vous": "p you; yourself, yourselves", "se": "p oneself (himself, herself, themselves)",
           "s'": "p oneself (himself, herself, themselves)\nc if (before il)", "y": "p there; to it, about it",
           "ce": "d this, that\np it, this, that", "c'": "p it, this, that",
           "cet": "d this, that", "cette": "d this, that", "ces": "d these, those", "ceux": "p those, the ones",
           "celles": "p those, the ones",
           "celui": "p the one, that one", "celle": "p the one, that one", "mon": "d my", "ma": "d my", "mes": "d my",
           "ton": "d your\nn tone", "ta": "d your",
           "tes": "d your", "son": "d his, her, its\nn sound", "sa": "d his, her, its", "ses": "d his, her, its", "notre": "d our",
           "nos": "d our",
           "votre": "d your", "vos": "d your", "leur": "d their\np them, to them", "leurs": "d their", "sien": "p his, hers, its",
           "tout": "d all, every\np everything, all\nr quite, all\nn whole", "même": "a same; -self (lui-même)\nr even",
           "rien": "p nothing; anything",
           "quelque": "d some; a few", "lequel": "p which; who", "dont": "p of which, whose", "que": "c that; than\np that, which; what",
           "qu'": "c that; than\np that, which; what", "qui": "p who; which", "et": "c and", "ou": "c or", "ni": "c nor, neither",
           "car": "c because, for\nn bus, coach",
           "comme": "e as, like\nc as, like; since\nr how", "parce": "c because (parce que)", "tandis": "c while, whereas (tandis que)",
           "saint": "a holy, saintly; Saint\nn saint", "sainte": "a holy, saintly; Saint\nn saint", "parents": "n parents; relatives",
           "sans doute": "r probably, no doubt", "d'abord": "r first, at first", "au moins": "r at least", "du moins": "r at least",
           "tout de suite": "r at once, immediately",
           "auto da fé": "x auto-da-fé, burning of heretics", "afin": "c so that, in order to (afin de)",
           "monsieur": "n sir, gentleman; Mr", "messieurs": "n gentlemen, sirs", "madame": "n madam, lady; Mrs",
           "mademoiselle": "n miss, young lady", "si": "c if\nr so\ni yes", "où": "r where; when", "jusque": "e until; as far as",
           "jusqu'": "e until; as far as",
           "ne": "r not (with pas, plus, jamais…)", "n'": "r not (with pas, plus, jamais…)", "pas": "r not (with ne)\nn step",
           "plus": "r more; no longer (with ne)", "point": "n point\nr not at all (with ne)", "peu": "r little; few",
           "mieux": "r better\nn best", "voir": "v to see",
           **dict.fromkeys(("meilleur", "meilleure", "meilleurs", "meilleures"), "a better, best\nn best"),
           **dict.fromkeys(("pire", "pires"), "a worse, worst\nn worst"), **dict.fromkeys(("moindre", "moindres"), "a lesser, least"),
           "bien": "r well; very\na good\nn good; possession", "fort": "a strong\nr very; hard\nn fort", "voici": "e here is, here are",
           "voilà": "e there is, there are; that is", "être": "v to be\nn being", "avoir": "v to have",
           "devoir": "v must, to have to; to owe\nn duty",
           "pouvoir": "v can, to be able to\nn power", "baiser": "v to kiss\nn kiss", "surlendemain": "n two days later",
           "aviser": "v to catch sight of, notice; to advise\nz to take it into one's head; to notice", "aujourd": "r today",
           "hui": "r today",
           "m": "n Mr (as M., Monsieur); metre", "il y a": "x there is, there are; ago", "il y avait": "x there was, there were",
           "il faut": "x one must, it is necessary", "il fallait": "x one had to, it was necessary",
           "n'est-ce pas": "x isn't it? is it not so?", "est-ce que": "x (introduces a question)"},
    # WordNet has no function words, and lists "who" only as the World Health Organization
    "en": {"the": "x definite article", "a": "x indefinite article (one)", "an": "x indefinite article (one)",
           "and": "x joins words or clauses", "to": "x toward; marks an infinitive", "of": "x belonging to; from",
           "in": "e inside\nr inside; at home", "that": "x the one there; introduces a clause", "it": "x the thing mentioned",
           "she": "x the woman or girl", "he": "x the man or boy", "you": "x the person addressed", "i": "x the speaker",
           "her": "x the woman or girl (object); belonging to her", "his": "x belonging to him", "they": "x those people or things",
           "with": "x accompanied by; using", "as": "x in the way that; while", "for": "x intended for; because",
           "but": "x however; except", "not": "x negates", "at": "x in or near (a place or time)",
           "on": "e on top of; about\nr forward; in operation", "so": "x very; therefore; in this way", "this": "x the one here",
           "what": "x which thing; that which", "all": "x every one, the whole", "if": "x on condition that; whether",
           "or": "x otherwise; alternatively", "me": "x the speaker (object)", "my": "x belonging to me",
           "we": "x the speaker and others", "him": "x the man or boy (object)", "us": "p the speaker and others (object)",
           "them": "p those people or things (object)", "its": "d belonging to it", "your": "d belonging to you",
           "our": "d belonging to us", "their": "d belonging to them", "mine": "p belonging to me\nn pit where coal or metal is dug",
           "yours": "p belonging to you", "hers": "p belonging to her", "ours": "p belonging to us", "theirs": "p belonging to them",
           "myself": "p me (the same person); I personally", "yourself": "p you (the same person); you personally",
           "himself": "p him (the same person); he personally", "herself": "p her (the same person); she personally",
           "itself": "p it (the same thing)", "ourselves": "p us (the same people); we personally",
           "yourselves": "p you (the same people); you personally", "themselves": "p them (the same people); they personally",
           "oneself": "p a person's own self", "who": "p what person; the person that", "whom": "p what person (object)",
           "whose": "d belonging to which person", "which": "d what one (of several)\np what one (of several); that",
           "whoever": "p any person that", "whatever": "p anything that\nd any, no matter which\nr at all",
           "whichever": "d any one that, no matter which", "something": "p a thing not named", "anything": "p any thing",
           "everything": "p all things", "nothing": "p not anything\nr in no way", "somebody": "p a person not named",
           "someone": "p a person not named", "anybody": "p any person", "anyone": "p any person", "everybody": "p all people",
           "everyone": "p all people", "nobody": "p no person\nn unimportant person", "none": "p not one, not any\nr not at all",
           "one": "m the number 1\np a person, anyone; a thing of that kind\na single", "any": "d one or some, no matter which\nr at all",
           "some": "d a few, an amount of; a certain\np a few, an amount", "each": "d every one separately\np every one separately",
           "every": "d all, each one", "no": "d not any\nr not at all\ni negative answer", "such": "d of that kind; so great",
           "these": "x the ones here", "those": "x the ones there", "another": "d one more; a different one\np one more; a different one",
           "both": "d the two together\np the two together\nc not only",
           "either": "c one or the other\nd one or the other\nr also (after not)",
           "neither": "c not one or the other\nd not one or the other\nr also not", "nor": "c and not", "than": "c compared with",
           "because": "c for the reason that", "although": "c even if, in spite of the fact that",
           "though": "c even if, in spite of the fact that\nr however", "unless": "c except if", "whether": "c if (one or the other)",
           "whereas": "c but on the contrary", "while": "c during the time that; although\nn period of time, often short",
           "whilst": "c during the time that; although", "lest": "c for fear that", "whereupon": "c after which",
           "when": "c at the time that\nr at what time", "whenever": "c every time that",
           "where": "r in or to what place\nc in the place that",
           "wherever": "c in any place that", "why": "r for what reason\ni expresses surprise", "how": "r in what way; to what degree",
           "about": "e concerning; around, near\nr nearly, roughly; around, here and there",
           "above": "e higher than\nr higher up; earlier in a text",
           "across": "e to the other side of\nr to the other side", "after": "e later than; behind\nc later than the time when\nr later",
           "against": "e in opposition to; touching, leaning on", "along": "e from end to end of, beside\nr forward; together",
           "amid": "e in the middle of", "amidst": "e in the middle of", "among": "e in the middle of (many)",
           "amongst": "e in the middle of (many)",
           "around": "e on all sides of; near\nr on all sides; about",
           "before": "e earlier than; in front of\nc earlier than the time when\nr earlier",
           "behind": "e at the back of; later than\nr at the back; late", "below": "e lower than\nr lower down",
           "beneath": "e under, lower than\nr underneath",
           "beside": "e at the side of, next to", "besides": "r in addition, moreover\ne in addition to, apart from",
           "between": "e in the space separating\nr in the middle", "beyond": "e on the farther side of; more than\nr farther on",
           "by": "e through the action of; near, beside; not later than\nr past", "despite": "e in spite of",
           "down": "r to a lower place\ne to a lower place on\nn soft fine feathers", "during": "e at some time in, throughout",
           "except": "e not including\nc but, only", "from": "e starting at, out of", "into": "e to the inside of",
           "like": "v enjoy, find pleasant\ne similar to, in the same way as\nc as, as if\na similar",
           "near": "e close to\na close\nr close\nv approach",
           "off": "r away; not in operation\ne away from; down from\na not in operation; cancelled",
           "onto": "e to a position on", "out": "r not inside; away; to the end\ne through to the outside of",
           "over": "e above; across; more than\nr across; finished; again",
           "past": "e beyond, later than\na gone by, earlier\nn time that has gone\nr by",
           "round": "r in a circle, about; to the other side\ne on all sides of, about\na shaped like a circle or ball\nn series, turn\nv go around; make round",
           "since": "c because; from the time when\ne from (a time) until now\nr from then until now",
           "through": "e from one side to the other of; by means of\nr from one side to the other; to the end\na finished",
           "throughout": "e in every part of, during all of\nr everywhere, all the time",
           "till": "e until\nc until\nv work the land\nn drawer for money",
           "toward": "e in the direction of", "towards": "e in the direction of", "under": "e below; less than\nr below",
           "until": "e up to (a time)\nc up to the time when", "unto": "e to (old)",
           "up": "r to a higher place; completely\ne to a higher place on",
           "upon": "e on, on top of", "within": "e inside; in not more than\nr inside",
           "without": "e not having; outside (old)\nr outside (old)",
           "could": "v was able to; might", "would": "v was going to; was willing to; used to", "should": "v ought to; would",
           "shall": "v will, be going to", "ought": "v have a duty to", "must": "v have to, be obliged to",
           "might": "v would perhaps, could\nn strength",
           "may": "v will perhaps; be allowed to\nn fifth month", "can": "v be able to; be allowed to\nn metal container",
           "cannot": "v be unable to",
           "will": "v be going to; be willing to\nn determination; wish; testament", "be": "v exist; have the quality of",
           "have": "v own, possess; (with a verb: have done) finished; (have to) must",
           "do": "v perform, carry out; (helps to ask and deny)",
           "again": "r one more time", "also": "r in addition, too", "else": "r other, besides; otherwise",
           "even": "r (more than expected) also, indeed\na level, equal\nv make level",
           "ever": "r at any time; always", "here": "r in or to this place", "however": "r but, nevertheless; no matter how",
           "just": "r exactly; only; a moment ago\na fair, right", "many": "a a large number of",
           "more": "r to a greater degree; again\na a greater number or amount of",
           "most": "r to the greatest degree; very\na the greatest number or amount of",
           "less": "r to a smaller degree\na a smaller amount of",
           "least": "r to the smallest degree\na smallest", "much": "r to a great degree; often\na a great amount of", "few": "a not many",
           "only": "r no more than, merely\na single, without others", "other": "a different; second of two\nn different one",
           "own": "a belonging to oneself\nv have, possess; admit",
           "quite": "r completely; fairly", "rather": "r fairly, somewhat; more willingly",
           "still": "r even now; however\na not moving, quiet\nv make quiet",
           "then": "r at that time; after that; in that case", "there": "r in or to that place", "too": "r also; more than is good",
           "very": "r to a high degree\na exact, same",
           "well": "r in a good way; thoroughly\ni introduces a remark\na healthy\nn deep hole for water or oil",
           "yet": "r until now; even, still\nc but, however", "ah": "i expresses surprise, pity or joy",
           "oh": "i expresses surprise or feeling", "yes": "i affirmative answer",
           "thou": "p you (old, to one person)", "thee": "p you (old, object)", "thy": "d your (old)", "thine": "p yours (old)",
           "ye": "p you (old)",
           "of course": "r naturally, as expected", "at last": "r finally, after a long time", "at all": "r in any way, to any degree",
           "at any rate": "r in any case, whatever happens", "oh dear": "i a cry of worry or surprise",
           "now": "r at this time; at that moment", "always": "r at all times, every time", "never": "r at no time",
           "back": "r to where it was before\nn rear part of the body\na rear\nv move backwards; support",
           "thing": "n an object; a matter, fact or event", "time": "n minutes, hours, days; a moment; an occasion\nv measure how long",
           "way": "n path, road; manner, method; distance",
           "say": "v speak, tell", "go": "v move, travel; leave; become", "come": "v move towards; arrive; happen",
           "get": "v receive, obtain; become; reach",
           "see": "v notice with the eyes; understand; meet", "look": "v turn the eyes to; seem\nn act of looking; appearance",
           "make": "v create, produce; cause, force",
           "take": "v pick up, get hold of; carry, lead; need", "give": "v hand over, provide", "put": "v place", "let": "v allow",
           "think": "v have an idea, believe; consider",
           "know": "v be sure of, have learned; be familiar with", "find": "v discover, come upon; consider",
           "seem": "v look, appear to be", "begin": "v start",
           "try": "v attempt, make an effort; test\nn attempt", "feel": "v sense, notice by touch; have an emotion\nn sensation",
           "hear": "v notice with the ears; be told",
           "gold": "n a yellow precious metal; money made of it; its colour\na made of gold; of its colour",
           "wonder": "v want to know, ask oneself; be amazed\nn amazement; a marvel",
           "keep": "v hold on to; continue; store", "hold": "v have in the hands; contain\nn grip",
           "run": "v move fast on foot; flow; manage\nn act of running",
           "turn": "v move round, change direction; become\nn change of direction; one's chance to act",
           "good": "a pleasant, fine; kind\nn benefit\nr well",
           "great": "a very large; important; excellent", "little": "a small; not much\nr not much\nn a small amount",
           "poor": "a having little money; unlucky; bad",
           "afore": "x before (dialect)", "albeit": "c although", "ere": "x before (old)", "hither": "r to this place",
           "thither": "r to that place",
           "whither": "r to what place", "whence": "r from what place", "thence": "r from there"},
}
SKIP = re.compile(r"^(initialism|acronym|symbol|letter\b|(the )?name of the .*letter|the \w+ letter|"
                  r"used other than|senses? |[\w'’]+ \+ [\w'’]+)", re.I)


# ------------------------------------------------------- senses, and their order
# labels of senses a reader of books rarely meets, and of those in one field; kept, but after the others
MARKED = re.compile(
    r"\b(obsolete|archaic|dated|slang|vulgar|derogatory|offensive|euphemis|internet|text messaging|rare|uncommon|regional|dialect|"
    r"nonstandard|proscribed|historical|latin america|mexico|chile|argentina|peru|colombia|venezuela|cuba|bolivia|ecuador|"
    r"honduras|guatemala|nicaragua|salvador|costa rica|panama|puerto rico|dominican|rioplatense|uruguay|paraguay|philippines|"
    r"central america|south america|north america|canary|quebec|louisiana|acadia|canada|switzerland|belgium|austria|swiss|southern german|"
    r"northern german|east germany|bavaria|verlan|cajun)")
FIELD = re.compile(
    r"\b(colloquial|chemistry|computing|physics|mathematics|heraldry|grammar|linguistics|pathology|sports|soccer|biology|geology|"
    r"astronomy|finance|economics|photography|typography|card games|chess|bullfighting|baseball|programming|electr|mineralogy|philosophy|"
    r"geometry|telecom|automotive|aviation|printing|algebra|topology|statistics|genetics|logic|phonetics|soccer|golf|tennis)")
RUDE = re.compile(r"\b(vulgar|offensive|slur|sexual|genital|penis|vulva|vagina|cunt|fuck|homosexual|orgasm|cum\b)")   # left out if there is another sense
SELF = re.compile(r"\b(reflexive|pronominal)\b")
LABEL = re.compile(r"^\(([^()]*(?:\([^()]*\)[^()]*)*)\)\s*(?=\S)")
# "feminine singular of doux", "female equivalent of “primo” (“cousin”)": the word it points to
POINTER = re.compile(r"^(?!an? |the |any |some |one |out |piece |member |group )(?:(?!of\b)[\w’'/.-]+,?\s+){0,6}?"
                     r"(plural|singular|feminine|masculine|neuter|participle|gerund|infinitive|inflection|comparative|preterite|tense|present|"
                     r"imperative|indicative|subjunctive|forms?|spellings?|equivalent|synonym|variant|diminutive|augmentative|superlative|"
                     r"pejorative|misspelling|contraction|nominalization|abbreviation|clipping|ellipsis|elision)"
                     r" of (?:the )?[\"“‘']?([^\"”’',;:()“]+)", re.I)
# "accusative masculine singular", which is no meaning
GRAMMAR = re.compile(r"(?=.*\b(?:nominative|accusative|dative|genitive|indicative|subjunctive|singular|plural)\b)(?:\s*\b(?:nominative|accusative|"
                     r"dative|genitive|indicative|subjunctive|singular|plural|masculine|feminine|neuter|strong|weak|mixed|first|second|third|person|"
                     r"preterite|imperfect|present|past|imperative|all|and|or|form|case|of|the)\b[\s/,;-]*){2,}")
INFLECTED = {"plural", "singular", "feminine", "masculine", "neuter", "participle", "gerund", "infinitive", "inflection", "comparative",
             "preterite", "tense", "present", "imperative", "indicative", "subjunctive"}
ADDS = {"diminutive": "{} (little)", "augmentative": "{} (big)", "superlative": "very {}", "equivalent": "{} (female)"}
FEMALE = dict(x.split(":") for x in (
    "man:woman gentleman:lady boy:girl lad:lass lord:lady king:queen prince:princess duke:duchess count:countess earl:countess marquis:marchioness "
    "marquess:marchioness baron:baroness emperor:empress abbot:abbess monk:nun master:mistress father:mother brother:sister son:daughter "
    "uncle:aunt nephew:niece grandfather:grandmother grandson:granddaughter godfather:godmother godson:goddaughter stepfather:stepmother "
    "stepson:stepdaughter husband:wife widower:widow groom:bride bridegroom:bride host:hostess actor:actress waiter:waitress heir:heiress "
    "hero:heroine god:goddess wizard:witch sorcerer:sorceress shepherd:shepherdess bull:cow ox:cow rooster:hen cock:hen "
    "landlord:landlady policeman:policewoman murderer:murderess").split())
DEFINES = re.compile(r"^(used|only used|found only|expresses|expressing|indicates|introduces|denotes|forms|relative to|related to|relating to|"
                     r"of or |pertaining to|a type of|a kind of|any of|the act of|the state of|the quality of|the property of|something |someone |"
                     r"a person |a category|an? .{30}|the .{20})", re.I)
FRAGMENT = re.compile(r"^(especially|particularly|in|on|at|of|with|which|that|who|whose|such as|as|from|for|by|when|where|used|because) ")
PREPOSITIONS = {"in", "for", "at", "to", "of", "with", "on", "from", "into", "as", "by", "about"}
FILLERS = {"specifically", "especially", "usually", "often", "also", "etc", "etc.", "e.g.", "i.e.", "in general", "generally", "literally",
           "figuratively", "sometimes", "in particular", "typically", "hence", "chiefly"}
STOP = set("a an the to of in on at by for with from and or but not no be is are was were been being am i you he she it we they me him her us "
           "them my your his its our their this that these those as so if than then there here do does did done have has had having will would "
           "shall should can could may might must who whom whose which what when where why how all any some one someone something somebody etc "
           "used one's oneself out up down off over into onto upon about very more most other such own".split())
KEEP_ISE = set("advertise advise apprise arise chastise circumcise comprise compromise concise demise despise devise disguise enterprise "
               "excise exercise expertise franchise guise improvise incise merchandise paradise poise praise precise premise promise raise "
               "revise rise supervise surmise surprise televise tortoise treatise wise noise bruise cruise likewise otherwise clockwise "
               "marquise turquoise chemise valise anise porpoise braise liaise chaise sunrise".split())
KEEP_OUR = {"hour", "four", "pour", "your", "flour", "tour", "sour", "our", "devour", "scour", "contour", "detour", "velour", "dour", "downpour"}
# what simplemma leaves as it is or takes for another word, and one spelling where there are two
BASE = {"felt": "feel", "left": "leave", "leaves": "leaf", "rose": "rise", "bound": "bind", "thought": "think", "saw": "see", "gan": "go",
        "bede": "bid", "thinke": "think", "fixe": "fix", "singe": "sing", "growe": "grow", "playe": "play", "longe": "long", "mixe": "mix",
        "preferr": "prefer", "sweare": "swear", "travell": "travel", "guarde": "guard", "envie": "envy", "thanke": "thank",
        "deposite": "deposit", "develope": "develop", "unfolde": "unfold", "swinge": "swing", "springe": "spring", "smoothe": "smooth",
        "assaile": "assail", "loave": "loaf", "thieve": "thief", "maladie": "malady", "unwill": "unwilling", "crosse": "cross"}
SPELLING = {"grey": "gray", "theatre": "theater", "centre": "center", "fibre": "fiber", "sombre": "somber", "metre": "meter", "litre": "liter", "sabre": "saber",
            "spectre": "specter", "meagre": "meager", "calibre": "caliber", "sepulchre": "sepulcher", "kilometre": "kilometer", "plough": "plow", "traveller": "traveler",
            "jewellery": "jewelry", "waggon": "wagon", "gaol": "jail", "manoeuvre": "maneuver", "licence": "license", "defence": "defense",
            "offence": "offense", "pretence": "pretense", "sceptic": "skeptic", "cheque": "check", "practise": "practice",
            "moustache": "mustache", "mould": "mold", "kerb": "curb", "tyre": "tire"}
COMPARED = {"less", "least", "better", "best", "worse", "worst", "later", "latest"}
LATIN = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")


@functools.lru_cache(None)
def english(word: str) -> str:
    """An English word as its dictionary form in one spelling, so that a gloss and a translation can be
    compared ("travelled" and "to travel", "honour" and "honor")."""
    import simplemma
    w = word.lower().replace("’", "'")
    if w in COMPARED:
        return w
    w = simplemma.lemmatize(w[:-2] if w.endswith("'s") else w, lang="en").lower()
    w = BASE.get(w) or SPELLING.get(w, w)
    if w.endswith("ise") and w not in KEEP_ISE:
        w = w[:-3] + "ize"
    if w not in KEEP_OUR:
        w = re.sub(r"our(?=$|able|ite|ful|less|er$|y$)", "or", w)
    return w[:-1] if w.endswith("ll") and not simplemma.is_known(w, lang="en") else w


@functools.lru_cache(None)
def content(gloss: str) -> frozenset:
    """The words of an English gloss that carry its meaning, as `english` gives them."""
    plain = re.sub(r"\([^)]*\)", " ", gloss).replace("-", " ")
    return frozenset(english(w) for w in LATIN.findall(plain) if w.lower() not in STOP and len(w) > 1)


def female(e: str) -> str:
    """"old man" -> "old woman", "Frenchman" -> "Frenchwoman", "neighbour" -> "neighbour (female)"."""
    e = re.sub(r"\s*\([^()]*\)", "", e)
    first, _, last = e.rpartition(" ")
    new = FEMALE.get(last.lower()) or re.sub(r"(?<=[a-z]{3})man$", "woman", last)
    return f"{first} {new}".strip() if new != last else ADDS["equivalent"].format(e)


def split_outside(text: str, seps: str = ",;") -> list[str]:
    """Split at commas and semicolons that are not in brackets."""
    out, depth, cur = [], 0, ""
    for ch in text:
        depth += (ch in "([") - (ch in ")]")
        if ch in seps and depth <= 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur]


def equivalents(text: str, cls: str = "") -> list[str]:
    """The English equivalents in one sense: "to catch up to, to overhaul" -> two. A bracket stays with its
    word if it is short ("bar (of soap)")."""
    text = re.sub(r"(?<!e\.g)(?<!i\.e)(?<!etc)\. (?=[a-z])", "; ", text)
    text = re.sub(r"\s*\[[^\]]*\]|\s*\((?:see|used|also|sometimes)\b[^()]*\)", "", text)
    out = []
    for p in split_outside(text):
        p = re.sub(r"\s*/\s*(?=\S)", "/", p.strip(" .;:").split(": ")[0])
        a, _, b = p.partition("/")
        if b and a[:3].lower() == b[:3].lower():                 # "neighbouring/neighboring"
            p = a
        p = re.sub(r"^(?:or otherwise|or|and|i\.e\.|e\.g\.)\s+", "", p)
        p = re.sub(r"\s*\(([^()]*)\)", lambda m: f" ({m.group(1)})" if len(m.group(1)) <= 22 else "", p).strip()
        if p.count("(") != p.count(")"):
            p = p.split("(")[0].strip()
        if not re.search("[\"“”]", q := p.strip("\"“”")):          # “all”
            p = q
        if cls in ("v", "z"):                                     # "to find something"
            p = re.sub(r"^(to [\w-]+(?: [\w-]+)?) (?:something|somebody|someone|sth|sb)$", r"\1", p)
        if re.search(r"[^\W\d_]", re.sub(r"\([^()]*\)", "", p)) and not (out and POINTER.match(p)):
            out.append(p)
    return out if cls == "r" else [p for p in out if p.lower() not in FILLERS] or out


def sense(cls: str, text: str, labels: str = ""):
    """(class, equivalents, labels, pointer) of a raw sense; pointer = (kind, headword) or None."""
    labels = [labels] if labels else []
    text = text.strip()
    while m := LABEL.match(text):
        labels.append(m.group(1))
        text = text[m.end():]
    lab = ", ".join(labels).lower()
    if m := POINTER.match(text):
        said = re.search(r"\(“?([^()”]+)”?\)", text[m.end() - 1:])
        if said and (m.group(1).lower() == "contraction" or cls in "pdec"):      # "contraction of à + le (“to the”)"
            return cls, equivalents(said.group(1), cls), lab, None
        rest = re.sub(r"^[\"”’']?\s*(?:\([^)]*\))?\s*", "", text[m.end():])
        if rest[:1] in (":", ";") and equivalents(rest[1:], cls) and not GRAMMAR.fullmatch(rest[1:]):     # "inflection of él ...; him, you, it"
            text = rest[1:]
        else:
            return cls, [], lab, (m.group(1).lower().rstrip("s"), re.split(" combined | before | and ", m.group(2))[0].strip())
    return cls, equivalents(text, cls), lab, None


def weigh(cls: str, senses, seen: float = 0, rendered=None, more=()) -> list:
    """The senses of one reading in the order to show them, best equivalent first in each:
    [(weight, [equivalents])]. `rendered` {English word: share} says how translators put the word in
    `seen` places of the novels; `more` are equivalents of theirs that the dictionary lacks. An
    equivalent weighs as much as its words were used, and what the dictionary says first, and in one word,
    counts as two places seen."""
    rows, all_of = [], {e for eqs, _ in senses for e in eqs}
    for i, (eqs, lab) in enumerate(senses):
        for j, e in enumerate(eqs):
            most, _, last = e.rpartition(" ")
            e = most if last in PREPOSITIONS and most in all_of else e          # "to live on" where there is "to live"
            plain = re.sub(r"\([^()]*\)|^(to|an?|the) ", "", e).split()
            size = len(plain)
            prior = 0.6 ** i * 0.7 ** j * 0.8 ** (size - 1) * (0.25 if MARKED.search(lab) else 0.5 if FIELD.search(lab) else 1)
            if SELF.search(lab):
                prior *= 4 if cls == "z" else 1 if re.search(r"(?<!in)transitive", lab) else 0.3
            shares = [(rendered or {}).get(w, 0) for w in content(e)] or [0]
            fit = (max(shares) if min(shares) >= 0.1 else sum(shares) / len(shares)) * 0.9 ** len(PREPOSITIONS.intersection(plain))
            if (size > 4 or DEFINES.match(e) or cls in "nva" and FRAGMENT.match(e)                        # it explains
                    or (not eqs[0].startswith("to ") if cls in "vz" else cls != "x" and re.match("(to|be) ", e))):
                fit, prior = fit * 0.6, prior * 0.2
            rows.append((i, j, e, prior, fit))
    total = sum(r[3] for r in rows) or 1
    best: dict[int, list] = {}
    for i, j, e, prior, fit in rows:
        best.setdefault(i, []).append(((seen * fit + 2 * prior / total) / (seen + 2), -j, e))
    if more:
        inside = set().union(*(content(e) for _, _, e, *_ in rows))        # "honour", of "word of honour"
        best[-1] = [(seen * (rendered or {}).get(english(re.sub(r"^to ", "", e)), 0) / (seen + 2) * (0.7 if content(e) <= inside else 1), -j, e)
                    for j, e in enumerate(more)]
    out = []
    for i, es in best.items():
        es.sort(reverse=True)
        weight, counted = es[0][0], set(content(es[0][2]))      # a sense was used as often as its equivalents together
        for _, _, e in es[1:]:
            words = content(e)
            weight += seen / (seen + 2) * sum((rendered or {}).get(w, 0) for w in words - counted) / (len(words) or 1)
            counted |= words
        out.append((weight, -i, [e for _, _, e in es]))
    return [(w, es) for w, _, es in sorted(out, reverse=True)]


def both(cls: str, ordered, two) -> list:
    """With the two meanings `two` (Evidence.doubles) side by side in front, "book / pound"."""
    es = [e for _, es in ordered for e in es]
    a = next((e for e in es if two and content(e) & set(two)), None)
    if not a or a not in ordered[0][1][:2]:
        return ordered
    other = set(two) - content(a)
    b = next((e for e in es if content(e) & other and not content(e) & set(two) - other), None)
    if not b or any(content(e) >= set(two) for e in es):
        return ordered
    first, second = (re.sub(r"\s*\([^()]*\)", "", e).removeprefix("to ") for e in (a, b))
    text = "to " * (cls in "vz") + f"{first} / {second}"
    if len(text) > 28:                                # what fits under a word (meanings.short_gloss)
        return ordered
    return [(1, [text])] + [(w, [e for e in es if e not in (a, b)]) for w, es in ordered]


def compose(cls: str, ordered, limit: int = 60) -> str:
    """One short gloss: senses apart by semicolons, equivalents by commas ("to stop, halt; to arrest")."""
    out, seen, size = [], set(), 0
    for _, es in ordered:
        if cls == "n":                                # "a bird", "the face"
            es = [re.sub(r"^(an?|the) (?=[\w'-]+( [\w'-]+)?( \(|$))", "", e) for e in es]
        verb = cls in "vz" and any(e.startswith("to ") for e in es)
        part = []
        for e in es:
            k = re.sub(r"\([^()]*\)", "", e.lower()).removeprefix("to ").strip()
            if k in seen or len(part) == 3:
                continue
            e = e.removeprefix("to ") if verb else e
            new = len(e) + 2 + (3 if verb and not part else 0)
            if (out or part) and size + new - 2 > limit:
                break
            seen.add(k)
            part.append(("to " if verb and not part else "") + e)
            size += new
        if part:
            out.append(", ".join(part))
        if size > limit - 6 or len(out) == 4:
            break
    return cut("; ".join(out), limit)


# ----------------------------------------------------------------- the sources
# Each reader returns {headword: [(class, sense, labels)]}; class "x" is any, "N" a name.
def read_es(path: Path) -> dict:
    raw, pos, senses = {}, "x", None
    for ln in path.read_text(encoding="utf-8").split("\n"):
        if ln.startswith("_____"):
            senses = None
        elif senses is None:
            senses = raw.setdefault(ln.strip(), [])
        elif ln.startswith("pos: "):
            pos = CLASS.get(ln[5:].strip(), "x")
        elif ln.startswith("  gloss: "):
            g = re.sub(r"\s*\(#[^)]*\)|\{\{[^}]*\}\}", "", ln[9:]).strip()
            if g and not SKIP.match(g):
                senses.append((pos, g, ""))
        elif ln.startswith("    q: ") and senses:
            senses[-1] = (*senses[-1][:2], ln[7:].strip())
    for head in [h for h in raw if h.split(" ")[0].endswith("rse")]:   # "arrepentirse" is what the lemma "arrepentir" means
        verb, *rest = head.split(" ")
        raw.setdefault(" ".join([verb[:-2], *rest]), []).extend(("z", g, lab) for c, g, lab in raw[head] if c == "v")
    return {h: ss for h, ss in raw.items() if h and ss}


def read_wiktionary(path: Path) -> tuple[dict, dict]:
    """The senses, and {written form: [headwords]} from the inflections each entry lists. A headword such as
    "se souvenir" is filed under the verb alone, class z."""
    import html as _html
    raw, forms = {}, {}
    for line in path.read_text(encoding="utf-8").split("\n"):
        if "\t" not in line:
            continue
        heads, body = line.split("\t", 1)
        head, *inflected = (h.strip().replace("’", "'") for h in heads.split("|"))
        own = re.match(r"(?:se |s'|sich )(\S.*)$", head)
        head = own.group(1) if own else head
        if not head:
            continue
        for f in inflected if " " not in head else ():
            if f and f != head and " " not in f and "+" not in f and head not in forms.setdefault(f, []):
                forms[f].append(head)
        senses = raw.setdefault(head, [])
        for pos, ol in re.findall(r"<i>(.*?)</i><br><ol>(.*?)</ol>", body, re.S):
            cls = CLASS.get(pos.strip(), "x")
            for x in re.findall(r"<li>(.*?)</li>", ol, re.S):
                g = _html.unescape(re.sub(r"<[^>]+>", "", x)).strip()
                if g and not SKIP.match(g) and not GRAMMAR.fullmatch(g):
                    senses.append(("z" if own and cls == "v" else cls, g, ""))
    return {h: ss for h, ss in raw.items() if ss}, forms


def read_fr(path: Path) -> dict:
    """FreeDict fra-eng (TEI)."""
    raw = {}
    for e in re.findall(r"<entry>(.*?)</entry>", path.read_text(encoding="utf-8"), re.S):
        pos = re.search(r"<pos>(.*?)</pos>", e)
        cls = CLASS.get({"vt": "v", "vi": "v", "int": "interj"}.get(pos.group(1), pos.group(1)) if pos else "", "x")
        for o in re.findall(r"<orth>(.*?)</orth>", e):
            if " " not in o.strip():
                raw.setdefault(o.strip().lower(), []).extend((cls, q, "") for q in re.findall(r"<quote>(.*?)</quote>", e))
    return {h: ss for h, ss in raw.items() if ss}


GENDER = {"m": "der", "f": "die", "n": "das"}
FRAME = {"sich", "an", "auf", "über", "um", "mit", "zu", "von", "für", "nach", "vor", "in", "aus", "bei", "gegen", "ein"}
DING_CLASS = re.compile(r"\{(m|f|n|pl|adj|adv|v|vt|vi|vr|v[a-z]*|prp|conj|num|pron|ppron|art|interj)[;,}. ]")


def read_ding(path: Path) -> tuple[dict, dict]:
    """Ding: "Zimmer {n}; Raum {m} | Zimmer {pl} :: room | rooms". A headword's senses are those of the
    entries where it stands alone as a term (not inside a phrase), the main one first, so idioms like
    "Zimmer mit Frühstück" do not leak in. Returns them and {noun: its article}."""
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
    best: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or " :: " not in line:
            continue
        left, right = re.sub(r"\s*[⇆®]", "", line).split(" :: ", 1)       # "to pin down ⇆ sb.": to pin sb. down
        de0, en0 = left.split(" | ")[0], right.split(" | ")[0]
        eng = [re.sub(r"\s*\b(sb|sth)\.([’']s)?(/(sb|sth)\.)?", "", e).strip() for e in tag.sub("", en0).split("; ")]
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
            m = DING_CLASS.search(term) or DING_CLASS.search(de0)
            k = m.group(1) if m else ""
            cls = ("n" if k in ("m", "f", "n", "pl") else "v" if k[:1] == "v" else
                   {"adj": "a", "adv": "r", "prp": "e", "conj": "c", "num": "m", "pron": "p", "ppron": "p", "art": "d", "interj": "i"}.get(k, "x"))
            if cls == "v" and parts[0] == "sich":
                cls = "z"
            g = re.search(r"\{([mfn])[;,}]", term)
            # the main entry: the word first, without a qualifier like "(Gefühle)", with the most senses
            # (a main entry lists its inflected forms); a subject label like "[constr.]" decides last
            score = (rank > 0 and bool(re.search(r"\[(übtr|ugs|selten|veraltet|slang|vulg)", de0)),
                     frame, rank > 0, "(" in term, rank, -senses, "[" in term)
            old = best.setdefault(word, {}).get(cls)
            if old is None or score < old[0]:
                best[word][cls] = (score, g and g.group(1), eng)
    raw, articles = {}, {}
    for word, by in best.items():
        raw[word] = [(cls, "; ".join(eng), "") for cls, (_, _, eng) in sorted(by.items(), key=lambda x: x[1][0])]
        if "n" in by and by["n"][1]:
            articles[word] = GENDER[by["n"][1]]
    return raw, articles


# ------------------------------------------------- how translators rendered the words
EVIDENCE = Path(__file__).with_name("evidence")


class Evidence:
    """readfirst/evidence/<lang>.tsv, made by bench/translations.py from public-domain novels and their
    published translations. The kinds of line:
        w  word  class  times seen  "add:88 continue:9"  "to say; ..."   shares (%) of the renderings; meanings
                                                                      the dictionary lacked
        c  written form  "a21n3"      the part of speech the translation shows, counted
        h  written form  class  headword      where the lemmatizer has another word
        d  word  class  "book pound"          two meanings of the dictionary's, both common and unrelated
        o  English word  class  "2 1 3"       the order of WordNet's senses, by how the novels say them in Spanish
                                              and French"""

    def __init__(self, lang: str = ""):
        self.words, self.doubles, self.classes, self.heads, self.orders = {}, {}, {}, {}, {}
        path = EVIDENCE / f"{lang}.tsv"
        for ln in path.read_text(encoding="utf-8").split("\n") if lang and path.exists() else []:
            f = ln.split("\t")
            if f[0] == "w":
                self.words[f[1], f[2]] = (int(f[3]), {w: int(n) / 100 for w, n in (x.rsplit(":", 1) for x in f[4].split())},
                                          f[5].split("; ") if len(f) > 5 else [])
            elif f[0] == "d":
                self.doubles[f[1], f[2]] = f[3].split()
            elif f[0] == "c":
                self.classes[f[1]] = {c: int(n) for c, n in re.findall(r"([a-z])(\d+)", f[2])}
            elif f[0] == "h":
                self.heads[f[1], f[2]] = f[3]
            elif f[0] == "o":
                self.orders[f[1], f[2]] = [int(x) for x in f[3].split()]


def compile_glosses(raw: dict, evidence: Evidence | None = None, articles: dict | None = None) -> tuple[dict, dict]:
    """{headword: a line per part of speech} (see CLASS) from raw senses, and {form: [headwords]} from entries
    that only say they are a form of another word."""
    ev = evidence or Evidence()
    # "Young master" is "young master", but "Spanish lace" stays: by how the word is written inside other glosses
    inside = Counter(w for ss in raw.values() for _, text, _ in ss for w in re.findall(r"(?<=[a-z,;] )[^\W\d_]+", text))

    def small(text):
        first, *rest = text.split(" ")
        lower = first[1:].islower() or first in ("A", "I")
        return (first.lower() + text[len(first):] if rest and lower and not any(w[:1].isupper() for w in rest)
                and inside[first.lower()] > inside[first] else text)
    stands = lambda h: len(h.strip(".")) == 1 or len(h) < 3 and h.isupper()       # for too many words: "D." for don or dama
    parsed = {h: [sense(c, small(t), lab) for c, t, lab in ss if not (stands(h) and "abbreviation" in t.lower())]
              for h, ss in raw.items()}
    points: dict[str, list] = {}
    for h, ss in parsed.items():
        for _, _, _, ptr in ss:
            if ptr and ptr[0] in INFLECTED and ptr[1] != h and ptr[1] in parsed:
                points.setdefault(h, []).append(ptr[1])

    @functools.lru_cache(None)
    def senses_of(h, cls, depth=0):
        """[(equivalents, labels)] of a word in a class; one that is defined as another word's diminutive, female
        equivalent, spelling or synonym takes that word's."""
        def of(ptr, lab):
            there = senses_of(ptr[1], cls, depth + 1) if depth < 3 and ptr[0] not in INFLECTED else []
            if there and ptr[0] in ADDS:
                es = weigh(cls, there, *ev.words.get((ptr[1], cls), ()))[0][1][:2]
                return [([female(e) if ptr[0] == "equivalent" else ADDS[ptr[0]].format(re.sub(r"\s*\([^()]*\)", "", e)) for e in es], lab)]
            return there
        mine = [x for x in parsed.get(h, ()) if x[0] == cls]
        own = [s for _, eqs, lab, ptr in mine for s in ([(eqs, lab)] if eqs else of(ptr, lab) if ptr and ptr[0] in ADDS else [])]
        return own or next((s for _, _, lab, ptr in mine if ptr and (s := of(ptr, lab))), [])

    entries = {}
    for h, ss in parsed.items():
        classes = list(dict.fromkeys(c for c, *_ in ss))
        real = [c for c in classes if c not in "xN" and senses_of(h, c)] or [c for c in classes if senses_of(h, c)]
        lines = []
        for k, cls in enumerate(real):
            of = senses_of(h, cls)
            seen, rendered, more = ev.words.get((h, cls), (0, {}, []))
            have = {content(e) for eqs, _ in of for e in eqs}
            order = both(cls, weigh(cls, of, seen, rendered, [m for m in more if content(m) not in have]), ev.doubles.get((h, cls)))
            text = compose(cls, [(w, [e for e in es if not RUDE.search(e)]) for w, es in order]) or compose(cls, order)
            used = any(rendered.get(w, 0) >= 0.1 for ws in have for w in ws)
            weak = cls == "N" or cls != "z" and all(MARKED.search(lab) for _, lab in of) and not (seen >= 5 and used)
            if cls == "n" and articles and h in articles:
                text += f" ({articles[h]})"
            lines.append((weak, -seen, k, {"N": "n"}.get(cls, cls), text))
        if "v" in real or "z" in real:                            # with a reflexive pronoun: "fijarse" is to notice
            seen, rendered, more = ev.words.get((h, "z"), (0, {}, []))
            of = senses_of(h, "z") + senses_of(h, "v")
            if seen >= 5 or any(SELF.search(lab) for _, lab in of):
                have = {content(e) for eqs, _ in of for e in eqs}
                text = compose("z", both("z", weigh("z", of, seen, rendered, [m for m in more if content(m) not in have]), ev.doubles.get((h, "z"))))
                plain = next((x[4] for x in lines if x[3] == "v"), "")
                lines = [x for x in lines if x[3] != "z"]
                same = {p.removeprefix("to ") for p in plain.split("; ")[0].split(", ")}
                if text and re.split(r"[;,] ", text)[0].removeprefix("to ") not in same:
                    lines.append((False, -min(seen, 1), len(real), "z", text))
        if lines:
            entries[h] = "\n".join(f"{c}{'-' if weak else ''} {text}" for weak, _, _, c, text in sorted(lines) if text)
    return {h: e for h, e in entries.items() if e}, points


ENDS = {"es": {"de", "a", "con"}, "fr": {"de", "à"}}


def fixed_phrases(lang: str, raw: dict) -> dict:
    """The raw senses of entries of two to five words that are used as they are written (adverbs, prepositions,
    conjunctions), and in Spanish and French of those that start with a verb. A preposition at the end is left out,
    but after a verb: "a través (de)", "acabar de"."""
    from .text import tokens
    out = {}
    for head, ss in raw.items():
        words = tokens(head, lang)
        if not 1 < len(words) < 6:
            continue
        for c, text, lab in ss:
            if c in "reciNpx" and len(words) > 2 and words[-1] in ENDS.get(lang, ()):
                key = words[:-1]
            elif c in "recipx" or c in "vz" and lang in ENDS:
                key = words
            else:
                continue
            out.setdefault(" ".join(key).replace("' ", "'"), []).append((c, text, lab))
    return out


def compile_phrases(lang: str, glosses: dict, entries: dict) -> dict:
    """{"en effet": "r 01 indeed"}: a line per part of speech, with a 1 for each word that takes the meaning of the
    phrase; not *peur* in "avoir peur", to fear, nor a small word like *en* beside one that does. A saying ("i")
    counts only where it stands alone (meanings.py), so the dictionaries' other sentences are filed there too."""
    from .text import tokens
    import simplemma
    out = {}
    main = lambda gloss: m if len(m := content(re.split(r"[;,] ", gloss)[0])) < 3 else frozenset()      # not of an explanation

    @functools.lru_cache(None)
    def own(w):
        heads = dict.fromkeys((w, w.rstrip("'"), simplemma.lemmatize(w, lang=lang), *([w.capitalize()] if lang == "de" else [])))
        rs = [r for h in heads if h in entries for r in readings(entries[h])]
        weight = 2 if not rs or rs[0][0] in "nvazri" else int(any(c in "nvazr" for c, _, _ in rs))         # 1: "todo"
        return frozenset().union(*(main(g) for _, _, g in rs)), weight
    hand = OVERRIDES.get(lang, {})
    for phrase, entry in glosses.items():
        words, lines = [own(w.lower()) for w in tokens(phrase, lang)], []
        top = max(weight for _, weight in words)
        if not top and phrase not in hand or phrase in ("pas de", "in the air"):         # "n'a pas de", has no
            continue
        for c, weak, gloss in readings(entry):
            mask = "".join("01"[weight == top and (phrase in hand or not ws & main(gloss))] for ws, weight in words)
            if "1" in mask and not (weak and c in "vz") and not re.match("used |express|indicat|(an? )?(exclamation|expression)", gloss, re.I):
                lines.append(f"{'i' if c == 'x' and phrase not in hand else c} {mask} {gloss}")
        if lines:
            out[phrase] = "\n".join(lines)
    return out


def compile_forms(lang: str, forms: dict, entries: dict, evidence: Evidence | None = None, first: dict | None = None) -> dict:
    """{written form: "venir"}: the other headwords a form can belong to, for a part of speech that neither
    the form's own entry nor its lemma's has (*vino* the noun, and *venir*). "!mentir/v" goes before them all
    as a verb; `first` {form: {class: [headwords]}} and the evidence's "h" lines say which."""
    import simplemma
    from wordfreq import zipf_frequency
    out, before = {}, {f: dict(by) for f, by in (first or {}).items()}
    for (f, c), h in (evidence or Evidence()).heads.items():
        before.setdefault(f, {}).setdefault(c, [h])
    has = {h: {c for c, _, _ in readings(e)} for h, e in entries.items()}
    for f in dict.fromkeys((*forms, *before)):
        heads = [h for h in forms.get(f, ()) if h in entries and h != f]
        front = [f"!{h}/{c}" for c, hs in before.get(f, {}).items() for h in hs if c in has.get(h, ())]
        if not heads and not front:
            continue
        lemma = simplemma.lemmatize(f, lang=lang)
        base = set().union(*(has.get(h, ()) for h in (f, f.lower(), lemma, lemma.lower())))
        more = [h for h in dict.fromkeys(heads) if has[h] - base and h not in (lemma, lemma.lower(), f.lower())]
        more.sort(key=lambda h: -zipf_frequency(h, lang))
        if front or more:
            out[f] = "|".join(front + more)
    return out


WORDNET = "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/wordnet.zip"
FILES = {"n": "noun", "v": "verb", "a": "adj", "r": "adv"}
# regular endings -> what the headword has instead (WordNet's own rules; its exception lists have the rest)
ENDINGS = {"n": [("s", ""), ("ses", "s"), ("xes", "x"), ("zes", "z"), ("ches", "ch"), ("shes", "sh"), ("ies", "y")],
           "v": [("ies", "y"), ("es", "e"), ("es", ""), ("s", ""), ("ed", "e"), ("ed", ""), ("ing", "e"), ("ing", "")],
           "a": [("er", ""), ("er", "e"), ("est", ""), ("est", "e")]}


def read_wordnet(zip_path: Path):
    """({(word, class): its synsets, most frequent first}, {synset: (words, definition)}, {(irregular form,
    class): [headwords]})"""
    index, synsets, irregular = {}, {}, {}
    with zipfile.ZipFile(zip_path) as z:
        for c, name in FILES.items():
            for ln in z.read(f"wordnet/data.{name}").decode("latin-1").splitlines():
                if ln[:1].isdigit():
                    head, text = ln.split(" | ", 1)
                    f = head.split()
                    ws = [re.sub(r"\((?:a|p|ip)\)$", "", f[4 + 2 * i]).replace("_", " ") for i in range(int(f[3], 16))]
                    synsets[c + f[0]] = (ws, split_outside(re.split(r'; "|: "', text.strip())[0], ";")[0].strip())
            for ln in z.read(f"wordnet/index.{name}").decode("latin-1").splitlines():
                if ln[:1] != " ":
                    f = ln.split()
                    index[f[0].replace("_", " "), c] = [c + o for o in f[6 + int(f[3]):]]
            for ln in z.read(f"wordnet/{name}.exc").decode("latin-1").splitlines():
                f, *heads = ln.split()
                irregular[f, c] = heads
    return index, synsets, irregular


MADE_OF = re.compile(r"(?:the )?(?:(?:dark |lean |edible |white )*(?:flesh|meat|fur|hide|leather)|coins made) (?:of|from) ")
SPECIAL = re.compile(r"\((?:baseball|basketball|(?:American )?football|golf|ice hockey|cricket|tennis|rugby|fencing|chess|bridge|card games|computer science|"
                     r"computing|telecommunication|broadcasting|electronics|statistics|accounting|stock market|trademark)\) ")
COARSE = set("ass arse asshole bastard bitch bullshit cock cock-a-hoop crap dick fuck fucking pecker piss prick pussy shit slut whore".split())


def compile_en(zip_path: Path, evidence: Evidence | None = None, vocabulary=()) -> tuple[dict, dict, dict]:
    """English words explained in English, for each part of speech: a commoner synonym if there is one, then
    the definition ("rush; act or move at high speed"). Returns the entries, {written form: [headwords]} for
    the words of `vocabulary`, and the irregular forms, {form: {class: [headwords]}}."""
    from wordfreq import zipf_frequency
    ev = evidence or Evidence()
    index, synsets, irregular = read_wordnet(zip_path)
    rank = {(w, s): k for (w, _), ss in index.items() for k, s in enumerate(ss)}
    used: dict[str, Counter] = {}                     # how often a word is each part of speech in SemCor
    with zipfile.ZipFile(zip_path) as z:
        for w, k, n in re.findall(r"^([^%]+)%(\d)\S* \d+ \d+ (\d+)$", z.read("wordnet/index.sense").decode("latin-1"), re.M):
            used.setdefault(w.replace("_", " "), Counter())["_nvara"[int(k)]] += int(n)
    common = functools.lru_cache(None)(lambda w: zipf_frequency(w, "en"))

    def plain(w: str, s: str, c: str) -> bool:
        """Whether synonym w brings sense s to mind: one of its first two senses, in its usual part of speech, or its only
        sense (not "lien" for spleen, "swan" for to wander or "sky" for to toss)."""
        n = used[w]
        return rank.get((w, s), 9) < 2 and (n[c] * 2 > n.total() or w.isdigit()
                                            or not n.total() and sum(len(index.get((w, k), ())) for k in "nvar") == 1)
    lines: dict[str, list] = {}
    for (word, c), ss in index.items():
        if " " in word and (c != "r" or " the " in word and not used[word]["r"]):      # "in the air": "on everybody's mind"
            continue
        order = [ss[k - 1] for k in ev.orders.get((word, c), ()) if k <= len(ss)]
        glosses = []                                      # a lobster before the flesh of a lobster, a walk before one in baseball
        late = lambda text: bool(MADE_OF.match(text) and word in text or SPECIAL.match(text) or RUDE.search(text))
        for s in sorted(order + [s for s in ss if s not in order], key=lambda s: late(synsets[s][1])):
            ws, text = synsets[s]
            simpler = [w for w in ws if w.lower() != word and " " not in w and common(w.lower()) > max(common(word), 3)
                       and plain(w.lower(), s, c) and not w.lower().startswith(word[:5]) and w.lower() not in {*word.split(), *COARSE}]
            text = re.sub(r"\s*\([^()]*\)", "", text).strip() if len(text) > 45 else text
            text = re.sub(r" (of|in|constituting) the (sub|super)?(family|genus|order|class|phylum|tribe) [A-Z]\w+", "", text)
            text = re.sub(r"^(any of (various|numerous|several|many|the)|any|an?|the) (?=[\w-]+ \w+)", "", text)
            text = re.sub(r"^(?:of|having|showing|feeling|causing|(?:marked|characterized) by) or (?=\w+ing )", "", text)
            text = text.replace("lacking or marked by lack of", "lacking", 1)
            if len(text.split(", ")[0].split()) > 2:      # what follows a comma would pass for a synonym
                text = text.split(", ")[0]
            glosses += [", ".join(sorted(simpler, key=lambda w: -common(w.lower()))[:2])] * bool(simpler) + [text]
        rare = "-" * (20 * used[word][c] < used[word].total())            # "goose" is a verb too, but hardly ever
        lines.setdefault(word, []).append((rare, -len(ss), "nvar".index(c), c + rare, short(glosses, 70)))
    entries = {w: "\n".join(f"{c} {g}" for *_, c, g in sorted(ls) if g) for w, ls in lines.items()}
    forms: dict[str, list] = {}
    for f in vocabulary:
        for c, ends in ENDINGS.items():
            h = next((f[: len(f) - len(a)] + b for a, b in ends if f.endswith(a) and len(f) > len(a) + 1
                      and (f[: len(f) - len(a)] + b, c) in index), f)
            if h != f and h not in forms.setdefault(f, []):
                forms[f].append(h)
    first: dict[str, dict] = {}
    for (f, c), heads in irregular.items():
        if hs := [h for h in heads if h != f and (h, c) in index]:
            first.setdefault(f, {})[c] = hs
    return {w: e for w, e in entries.items() if e}, {f: hs for f, hs in forms.items() if hs}, first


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


TREEBANKS = {"es": "UD_Spanish-AnCora/r2.19/es_ancora", "fr": "UD_French-GSD/r2.19/fr_gsd",      # CC BY 4.0; CC BY-SA 4.0
             "de": "UD_German-GSD/r2.19/de_gsd", "en": "UD_English-EWT/r2.19/en_ewt"}                # CC BY-SA 4.0
UD = "https://raw.githubusercontent.com/UniversalDependencies/"
NAMES = {"es": "Spanish", "fr": "French", "de": "German"}


def order_classes(entries: dict, treebank: str, seen: dict) -> dict:
    """Each entry's parts of speech, the most usual first: by their count in the treebank and in the novels
    (`seen` {(headword, class): times}), the ones the dictionary marks as rare last."""
    from .tagger import UD
    tags = {"u": "v", "t": "r", "s": "c", "N": "n"}
    count: Counter = Counter()
    for ln in treebank.split("\n"):
        f = ln.split("\t", 4)
        if len(f) > 4 and f[3] in UD:
            count[f[2], tags.get(UD[f[3]], UD[f[3]])] += 1
    out = {}
    for h, e in entries.items():
        lines = e.split("\n")
        if len(lines) > 1:
            lines.sort(key=lambda ln: (ln[1] == "-", -count[h, ln[0]] - seen.get((h, ln[0]), 0)))
        out[h] = "\n".join(lines)
    return out


def train_tagger(lang: str, treebank: str, entries: dict, forms: dict, evidence: Evidence | None = None) -> dict:
    """The tagger's model: a treebank counted, with the classes the translations showed (Evidence "c" lines)."""
    from .meanings import CASED, Meanings
    from .tagger import read_conllu, train
    from .text import tokens
    import simplemma
    M = Meanings(lang, {"": entries, "forms": forms})
    return train(read_conllu(treebank, lambda w: tokens(w, lang)), lambda w: M.classes(w, simplemma.lemmatize(w, lang=lang)),
                 (evidence or Evidence()).classes, lang in CASED)


def diminutives(raw: dict, better: dict, words) -> dict:
    """German nouns in -chen and -lein that Wiktionary (`better`) lacks: "diminutive of Bein" for *Beinchen*."""
    out = {}
    for w in words:
        m = re.match(r"([A-ZÄÖÜ][a-zäöüß]{2,})(?:chen|lein)$", w)
        if m and w not in better:
            plain = m.group(1).translate(str.maketrans("äöüÄÖÜ", "aouAOU"))
            of = next((b for stem in (m.group(1), plain) for b in (stem, stem + "e", stem + "en", stem.rstrip("s"))
                       if any(c == "n" for c, _, _ in raw.get(b, ()))), None)
            if of:
                out[w] = [("n", f"diminutive of {of}", "")]
    return out


def compile_language(lang: str, raw: dict, forms: dict, treebank: str, articles: dict | None = None,
                     first: dict | None = None, evidence: Evidence | None = None) -> dict:
    """A language's meanings from its `sources`, ready to save: its entries, forms, phrases and tagger."""
    ev = evidence or Evidence(lang)
    hand = OVERRIDES.get(lang, {})
    if lang == "en":
        entries, points, phrases = {h: e for h, e in raw.items() if " " not in h}, {}, {h: e for h, e in raw.items() if " " in h}
    else:
        entries, points = compile_glosses({h: ss for h, ss in raw.items() if " " not in h}, ev, articles)
        phrases, _ = compile_glosses(fixed_phrases(lang, raw), ev)
    for h in list(entries):                          # "Hidalgo" also answers for "hidalgo" if nothing else does; mœurs is
        if lang != "de":                             # often printed moeurs
            entries.setdefault(h.replace("œ", "oe").replace("æ", "ae"), entries[h])
            entries.setdefault(h.lower(), entries[h])
    entries = order_classes(entries, treebank, {r: times for r, (times, _, _) in ev.words.items()})
    entries.update({h: e for h, e in hand.items() if " " not in h})
    phrases = compile_phrases(lang, {**phrases, **{h: e for h, e in hand.items() if " " in h}}, entries)
    listed, forms = forms, dict(forms)
    for f, hs in points.items():
        forms[f] = list(dict.fromkeys(forms.get(f, []) + hs))
    before = {f: dict(by) for f, by in (first or {}).items()}
    for h, e in hand.items():                        # what is written by hand goes before the lemma's meaning
        if " " not in h:
            before.setdefault(h, {}).update((c, [h]) for c, _, _ in readings(e))
    forms = compile_forms(lang, forms, entries, ev, before)
    out = {"": entries, "forms": forms, "phrases": phrases, "tagger": train_tagger(lang, treebank, entries, forms, ev)}
    if lang == "fr":                                 # forms too rare for the lemmatizer's word list: baisa, fussions
        out["inflected"] = {f: hs[0] for f, hs in listed.items()}
    return out


def explains(text: str) -> bool:
    """Whether a sense starts with more than two words, not counting an article."""
    first = re.split("[,;]", re.sub(r"\([^()]*\)", "", text).strip())[0]
    return len(re.sub(r"^(an?|the|to) ", "", first).split()) > 2


def sources(lang: str, folder: Path) -> tuple:
    """Download a language's sources into `folder` (what is there already stays) and read them: the raw senses
    (for English, the entries), {form: [headwords]}, the treebank, {noun: article} and the irregular forms."""
    def get(name, url, unpack=lambda data: data):
        if not (folder / name).exists():
            (folder / name).write_bytes(unpack(urlopen(url).read()))
        return folder / name

    def sparse(repo, name):                           # one file of a big repository
        d = folder / repo.split("/")[1]
        if not (d / name).exists():
            if not d.exists():
                subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1",
                                f"https://github.com/{repo}.git", str(d)], check=True)
            subprocess.run(["git", "-C", str(d), "checkout", "HEAD", "--", name], check=True)
        return d / name

    treebank = get(f"{lang}.conllu", UD + TREEBANKS[lang] + "-ud-train.conllu").read_text(encoding="utf-8")
    if lang == "en":
        from wordfreq import top_n_list
        raw, forms, first = compile_en(get("wordnet.zip", WORDNET), Evidence("en"), top_n_list("en", 150_000, wordlist="large"))
        return raw, forms, treebank, None, first
    raw, forms = read_wiktionary(sparse("Vuizur/Wiktionary-Dictionaries", f"{NAMES[lang]}-English Wiktionary dictionary.tsv"))
    articles = None
    if lang == "es":
        raw = read_es(sparse("doozan/spanish_data", "es-en.data"))
    if lang == "fr":                                  # the second dictionary fills the gaps
        raw = {**read_fr(sparse("freedict/fd-dictionaries", "fra-eng/fra-eng.tei")), **raw}
    if lang == "de":
        from wordfreq import top_n_list
        ding, articles = read_ding(get("de-en", DING, lambda deb: deb_member(deb, "./usr/share/trans/de-en")))
        both = {**ding, **raw}
        for h in raw.keys() & ding.keys():            # Obst: "edible plant parts, other than nuts" and "fruit"
            firsts = {c: text for c, text, _ in reversed(raw[h])}
            both[h] = raw[h] + [s for s in ding[h] if explains(firsts.get(s[0], ""))]
        raw = {**both, **diminutives(both, raw, [*ding, *(w.capitalize() for w in top_n_list("de", 150_000, wordlist="large"))])}
    return raw, forms, treebank, articles, None


def fetch(langs=None):
    DICTS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for lang in langs or ["es", "fr", "de", "en", "zh"]:
            if lang == "zh":
                entries, trad = compile_zh(gzip.decompress(urlopen(CEDICT).read()).decode("utf-8"))
                save("zh", entries)
                save("zh-trad", trad)
                continue
            for part, data in compile_language(lang, *sources(lang, Path(tmp))).items():
                save(f"{lang}-{part}".strip("-"), data)


def save(name, data):
    with gzip.open(DICTS / f"{name}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{name}: {len(data['words'] if name.endswith('-tagger') else data):,}", file=sys.stderr)


@functools.lru_cache(None)
def _read(name: str) -> dict:
    p = DICTS / f"{name}.json.gz"
    return json.loads(gzip.open(p, "rt", encoding="utf-8").read()) if p.exists() else {}


def load(lang: str, part: str = "") -> dict:
    """{headword: a line per part of speech}, see CLASS; for Chinese {word: "pinyin · senses"}. The other parts:
    "forms" (compile_forms), "phrases" (compile_phrases), "tagger" (tagger.train) and, for French, "inflected"
    ({form: headword}, the inflections Wiktionary lists)."""
    return _read(f"{lang}-{part}".strip("-"))


def wiktionary(lang: str, lemma: str) -> str:
    from urllib.parse import quote
    section = {"es": "Spanish", "fr": "French", "de": "German", "en": "English", "zh": "Chinese"}.get(lang, "")
    return f"https://en.wiktionary.org/wiki/{quote(lemma)}#{section}"


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        fetch(sys.argv[2:] or None)
    else:
        print(__doc__)
