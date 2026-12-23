"""The meaning under a word is the one it has in its sentence: the tagger reads the words around it, phrases and
separated verbs count as one word, translators' choices order the senses, and a word the dictionaries lack is
explained by what it is made of. Small dictionaries and treebanks written here; the last test needs `fetch`."""

import re
import zipfile

import pytest

from readfirst import dictionary
from readfirst.dictionary import DICTS, GRAMMAR, Evidence, both, compile_en, compile_language, compose, female, read_wiktionary, readings, sense, weigh
from readfirst.meanings import Meanings, first_of, first_sense, short_gloss
from readfirst.pack import pack_data
from readfirst.course import build_course
from readfirst.tagger import Tagger, gap, read_conllu, train, unpack
from readfirst.text import analyze


def treebank(*sentences, times=12):
    """A treebank in CoNLL-U of sentences written "el/DET viajero/NOUN"."""
    out = []
    for s in sentences * times:
        for i, x in enumerate(s.split(), 1):
            word, tag = x.rsplit("/", 1)
            feats = "VerbForm=Part" if tag == "PART_" else "_"
            out.append("\t".join([str(i), word, word.lower(), "VERB" if tag == "PART_" else tag, "_", feats, "0", "_", "_", "_"]))
        out.append("")
    return "\n".join(out) + "\n"


def language(lang, words, forms=None, bank=None, evidence=None, articles=None):
    """A language compiled from {headword: "n traveller | a travelling"}."""
    raw = {h: [tuple([*x.strip().split(" ", 1), ""]) for x in text.split("|")] for h, text in words.items()}
    return Meanings(lang, compile_language(lang, raw, forms or {}, bank or BANKS[lang], articles, None, evidence or Evidence()))


def shown(M, text):
    """{word as written: (headword, class, meaning)} of a text, in its sentences."""
    doc, _ = analyze(text, M.lang, names=False)
    return {t.text: M.reading(s, k) for p in doc.paragraphs for s in p.sentences for k, t in enumerate(s.tokens)}


SPANISH = treebank("El/DET viajero/NOUN llegó/VERB ./PUNCT", "Un/DET pueblo/NOUN alegre/ADJ duerme/VERB ./PUNCT",
                   "Bebió/VERB un/DET vaso/NOUN ./PUNCT", "Ella/PRON llegó/VERB tarde/ADV ./PUNCT", "El/DET buen/ADJ hombre/NOUN come/VERB pan/NOUN ./PUNCT",
                   "La/DET mujer/NOUN vieja/ADJ canta/VERB ./PUNCT", "Bebe/VERB agua/NOUN ./PUNCT")
GERMAN = treebank("Er/PRON sah/VERB den/DET Mann/NOUN ./PUNCT", "Die/DET alte/ADJ Frau/NOUN sang/VERB schnell/ADV ./PUNCT",
                  "Er/PRON lag/VERB auf/ADP dem/DET Bett/NOUN ./PUNCT", "Sie/PRON ging/VERB schnell/ADV weg/ADV ./PUNCT")
FRENCH = treebank("Il/PRON voit/VERB le/DET livre/NOUN ./PUNCT", "La/DET vieille/ADJ femme/NOUN chante/VERB ./PUNCT",
                  "En/ADP ville/NOUN ,/PUNCT il/PRON mange/VERB du/DET pain/NOUN ./PUNCT")

ENGLISH = treebank("The/DET bear/NOUN sleeps/VERB ./PUNCT", "A/DET bear/NOUN could/AUX see/VERB the/DET man/NOUN ./PUNCT",
                   "She/PRON could/AUX be/AUX married/PART_ ./PUNCT", "He/PRON saw/VERB the/DET bear/NOUN ./PUNCT")

BANKS = {"es": SPANISH, "fr": FRENCH, "de": GERMAN, "en": ENGLISH}


# ------------------------------------------------------------------ the tagger
def test_tagger_reads_the_words_around():
    classes = {"viajero": "na", "alegre": "a", "vino": "nv"}
    model = train(read_conllu(SPANISH, str.split), lambda w: classes.get(w, ""))
    T = Tagger(model)
    tag = lambda text: "".join(T.tag([(w, classes.get(w, "")) if w != "." else "." for w in text.split()]))
    assert tag("el viajero llegó .") == "dnv."
    assert tag("un pueblo viajero duerme .") == "dnav."
    assert tag("bebió el vino .") == "vdn."
    assert tag("ella vino tarde .") == "pvr."
    assert T.tag([]) == []


def test_the_model_is_integers():
    """app/engine.js adds the same numbers, so it makes the same choices."""
    model = train(read_conllu(SPANISH, str.split), lambda w: "")
    assert all(type(x) is int for x in model["next"])
    assert all(re.fullmatch(r"([a-zA-Z]-?\d+)+", s) for s in [*model["words"].values(), *model["ends"].values()])
    assert unpack("n-5a-120") == {"n": -5, "a": -120}


def test_votes_go_to_the_right_tag():
    """Adjectives that a translation shows are not participles, though a participle is listed as an adjective."""
    bank = read_conllu(treebank("Die/DET Frau/NOUN sang/VERB still/ADV ./PUNCT", "Er/PRON kam/VERB an/ADP ./PUNCT"), str.split)
    T = Tagger(train(bank, lambda w: "av" if w == "still" else "", {"still": {"a": 40, "v": 1}}, True), True)
    assert max(T.scores("still", "av"), key=lambda x: x[1])[0] == "nNvuVa".index("a")


def test_treebank_words_are_cut_as_the_book_is():
    text = "\n".join(["1-2\tdel\t_\t_\t_\t_\t_\t_\t_\t_", "1\tde\tde\tADP\t_\t_\t_\t_\t_\t_", "2\tel\tel\tDET\t_\t_\t_\t_\t_\t_",
                      "3-4\tdarle\t_\t_\t_\t_\t_\t_\t_\t_", "3\tdar\tdar\tVERB\t_\t_\t_\t_\t_\t_", "4\tle\tél\tPRON\t_\t_\t_\t_\t_\t_",
                      "5\troto\tromper\tVERB\t_\tVerbForm=Part\t_\t_\t_\t_", "6\t3\t3\tNUM\t_\t_\t_\t_\t_\t_", "7\t.\t.\tPUNCT\t_\t_\t_\t_\t_\t_", "", ""])
    assert list(read_conllu(text, str.split)) == [[("del", "e"), ("darle", "v"), ("roto", "V"), ("", "m"), ("", ".")]]
    assert [gap(x) for x in (" ", "-", ", ", " 12 ")] == ["", "", ".", "m"]


# ----------------------------------------------- the part of speech, in a sentence
def test_a_word_has_the_meaning_of_its_part_of_speech():
    M = language("es", {"viajero": "n traveller | a travelling", "vino": "n wine", "venir": "v to come", "beber": "v to drink"},
                 {"vino": ["venir"], "bebió": ["beber"]})
    assert shown(M, "El viajero bebió un vino.")["viajero"][2] == "traveller"
    assert shown(M, "Un pueblo viajero duerme.")["viajero"] == ("viajero", "a", "travelling")
    assert shown(M, "Bebió un vino.")["vino"] == ("vino", "n", "wine")
    assert shown(M, "Ella vino tarde.")["vino"] == ("venir", "v", "to come")


def test_an_english_modal_wants_a_verb():
    """A treebank full of animals does not make one of "more than she could bear"."""
    M = Meanings("en", compile_language("en", {
        "bear": "n large furry animal\nv put up with", "answer": "n reply\nv give a reply", "married": "a having a husband or wife",
        "marry": "v take as a husband or wife"}, {"married": ["marry"]}, ENGLISH, None, None, Evidence()))
    sentence = lambda text: analyze(text, "en", names=False)[0].paragraphs[0].sentences[0]
    for text in ("She could bear it.", "She could not bear it.", "Could she bear it?", "I don't bear it."):
        assert shown(M, text)["bear"][1] == "v", text
    assert shown(M, "He did not answer.")["answer"][1] == "v"
    assert shown(M, "The bear sleeps.")["bear"][1] == shown(M, "He saw a bear.")["bear"][1] == "n"
    for text, k, yes in (("He could bear it.", 2, True), ("It was his will bear.", 4, False), ("He could, bear.", 2, False), ("He could be.", 2, False)):
        assert M.after_modal(sentence(text).tokens, k, text) == yes, text
    assert "".join(M.tags(sentence("She could be married."))) == "puuV"           # "be" stays an auxiliary


def test_a_reflexive_verb_has_its_own_meaning():
    M = language("es", {"figurar": "v to appear | z to imagine", "yo": "p I"}, {"figuro": ["figurar"], "figuró": ["figurar"]})
    assert shown(M, "Me figuro.")["figuro"] == ("figurar", "z", "to imagine")
    assert shown(M, "Ella figuró tarde.")["figuró"] == ("figurar", "v", "to appear")


def test_a_fixed_phrase_is_one_word():
    M = language("fr", {"en": "e in", "effet": "n effect", "en effet": "r indeed", "avoir": "v to have", "peur": "n fear", "avoir peur": "v to be afraid"},
                 {"a": ["avoir"]})
    got = shown(M, "En effet, il mange du pain.")
    assert got["effet"] == ("en effet", "r", "indeed") and got["En"][2] == "in; by"           # a small word keeps its own
    assert shown(M, "Il voit le effet.")["effet"] == ("effet", "n", "effect")
    got = shown(M, "Il a peur.")                                                  # "to fear" is what peur says already
    assert got["a"][2] == "to be afraid" or got["peur"][2] == "fear"


def test_a_saying_stands_alone():
    M = language("fr", {"bien": "r well", "faire": "v to do", "bien fait": "i serves you right", "homme": "n man"}, {"fait": ["faire"]})
    assert shown(M, "Bien fait !")["fait"] == ("bien fait", "i", "serves you right")
    assert shown(M, "Il voit un homme bien fait.")["fait"][0] == "faire"


def test_what_a_form_means_itself_comes_before_its_lemma():
    M = language("fr", {"son": "d his, her, its", "votre": "d your", "marquis": "n marquess", "marquise": "n marchioness",
                        "parole": "n word", "paroles": "n lyrics"})
    assert shown(M, "Il voit votre femme.")["votre"][2] == "your"                 # simplemma: votre is a form of son
    assert shown(M, "Il voit la marquise.")["marquise"][2] == "marchioness"
    assert shown(M, "Il mange les paroles.")["paroles"][2] == "word"              # but not for a plural


def test_a_german_verb_finds_its_prefix():
    M = language("de", {"stehen": "v to stand", "aufwachen": "v to wake up", "wachen": "v to guard", "auf": "e on", "Tisch": "n table"},
                 {"stand": ["stehen"], "wachte": ["wachen"]})
    got = shown(M, "Er wachte schnell auf.")
    assert got["wachte"] == got["auf"] == ("aufwachen", "v", "to wake up")
    got = shown(M, "Er stand auf dem Tisch.")
    assert got["stand"][2] == "to stand" and got["auf"][2] == "on"


# -------------------------------------------- words the dictionaries do not have
@pytest.mark.parametrize("lang, words, form, meaning", [
    ("es", {"ojo": "n eye"}, "ojuelos", "eye (little)"),
    ("es", {"vivo": "a lively"}, "vivísima", "very lively"),
    ("es", {"rico": "a rich"}, "riquísimo", "very rich"),
    ("es", {"sosegado": "a calm"}, "sosegadamente", "in a calm way"),
    ("es", {"decir": "v to say"}, "díjole", "to say"),
    ("de", {"Tür": "n door", "Spalt": "n gap"}, "Türspalt", "door + gap"),
    ("de", {"acht": "m eight", "Uhr": "n clock", "Zug": "n train"}, "Achtuhrzug", "eight + clock + train"),
    ("de", {"kriechen": "v to crawl"}, "hinaufkriechen", "to crawl up"),
    ("de", {"Träne": "n tear"}, "tränenlos", "without tear"),
    ("de", {"Schwester": "n sister"}, "Wohnung", ""),
])
def test_made_from_a_known_word(lang, words, form, meaning):
    M = language(lang, words, {"dijo": ["decir"], "sosegada": ["sosegado"]})
    assert M.usual(form, [form]) == meaning


@pytest.mark.parametrize("lang, forms", [
    ("es", "quebraban:quebrar acobardarás:acobardar frisaba:frisar enflaquezco:enflaquecer aguardemos:aguardar toques:tocar llegué:llegar "
           "empiecen:empezar cuelgue:colgar durmieron:dormir repita:repetir huyeron:huir cediendo:ceder ensillose:ensillar"),
    ("es", "ondinas:ondina clamores:clamor voces:voz melocotones:melocotón bribona:bribón holgazanas:holgazán francesas:francés"),
    ("en", "skurried:skurry curtseying:curtsey tittered:titter dropped:drop comfits:comfit watches:watch pleasanter:pleasant happiest:happy"),
])
def test_forms_without_a_lemmatizer(lang, forms):
    """The app's list of words lacks the rarer forms: regular endings lead to their entries."""
    pairs = [x.split(":") for x in forms.split()]
    classes = {"a": {"pleasant", "happy"}, "v": {"skurry", "curtsey", "titter", "drop"}}
    entry = lambda h: next((c for c, heads in classes.items() if h in heads), "v" if h.endswith(("ar", "er", "ir")) else "n") + " the " + h
    M = Meanings(lang, {"": {h: entry(h) for _, h in pairs}}, lambda w: w)
    assert {f: M.usual(f, [f]) for f, _ in pairs} == {f: f"the {h}" for f, h in pairs}


def test_old_spellings():
    M = language("de", {"küssen": "v to kiss", "Tür": "n door"}, {"küsste": ["küssen"]})
    assert M.usual("küßte", ["küßte"]) == "to kiss" and M.usual("Thür", ["Thür"]) == "door"
    M = language("fr", {"être": "v to be", "avoir": "v to have"}, {"était": ["être"], "avait": ["avoir"]})
    assert M.usual("avoit", ["avoit"]) == "to have"


# --------------------------------------------- the order of the senses, by evidence
def test_translators_order_the_senses(tmp_path, monkeypatch):
    monkeypatch.setattr(dictionary, "EVIDENCE", tmp_path)
    (tmp_path / "es.tsv").write_text("# a comment\nw\treponer\tv\t40\treply:70 replace:4\tto reply\nc\tviajero\tn9a1\n"
                                     "h\tmiente\tv\tmentir\nd\tfrente\tn\tforehead front\no\tjar\tn\t2 1\n", encoding="utf-8")
    ev = Evidence("es")
    assert ev.words["reponer", "v"] == (40, {"reply": 0.7, "replace": 0.04}, ["to reply"])
    assert ev.classes == {"viajero": {"n": 9, "a": 1}} and ev.heads == {("miente", "v"): "mentir"}
    assert ev.doubles == {("frente", "n"): ["forehead", "front"]} and ev.orders == {("jar", "n"): [2, 1]}
    words = {"reponer": "v to replace, put back"}
    assert language("es", words).usual("reponer") == "to replace, put back"
    assert language("es", words, evidence=ev).usual("reponer").startswith("to reply; to replace")


def test_a_sense_that_is_used_comes_first():
    senses = [(["to fire", "to discharge"], ""), (["to draw"], ""), (["to jerk off"], "vulgar")]
    order = lambda *x: [es[0] for _, es in weigh("v", senses, *x)]
    assert order() == ["to fire", "to draw", "to jerk off"]
    assert order(50, {"draw": 0.5, "fire": 0.2})[0] == "to draw"
    assert order(0.1, {"draw": 0.5})[0] == "to fire"                      # one place in a novel is not enough


def test_two_unrelated_meanings_are_both_shown():
    order = weigh("n", [(["book"], ""), (["pound (weight)"], ""), (["franc"], "historical")])
    assert compose("n", both("n", order, ["book", "pound"])) == "book / pound; franc"
    assert compose("n", both("n", order, None)) == "book; pound (weight); franc"
    order = weigh("v", [(["to hire", "to rent"], ""), (["to praise"], "")])
    assert compose("v", both("v", order, ["hire", "praise"])) == "to hire / praise; to rent"
    trap = weigh("n", [(["trap"], ""), (["door"], ""), (["trap door"], "")])
    assert both("n", trap, ["trap", "door"]) == trap                      # one meaning of two words


def test_senses_that_point_to_another_word():
    assert sense("a", "feminine singular of doux") == ("a", [], "", ("singular", "doux"))
    assert sense("n", "(slang, rare) lazy person")[1:3] == (["lazy person"], "slang, rare")
    M = language("es", {"perro": "n dog", "perra": "n female equivalent of perro", "perrito": "n diminutive of perro",
                        "viejo": "n old man", "vieja": "n female equivalent of viejo"})
    assert M.usual("perra") == "dog (female)" and M.usual("perrito") == "dog (little)" and M.usual("vieja") == "old woman"
    assert [female(x) for x in ("Frenchman", "duke (nobleman)", "neighbour")] == ["Frenchwoman", "duchess", "neighbour (female)"]


def small_wordnet(path, synsets):
    """A WordNet of [(class, words, definition, {word: times in SemCor})]; a word's senses are in this order."""
    names, where, files = {"n": "noun", "v": "verb", "a": "adj", "r": "adv"}, {}, {}
    sense = []
    for k, (c, words, text, times) in enumerate(synsets, 1):
        files.setdefault(f"data.{names[c]}", []).append(f"{k:08} 00 {c} {len(words):02x} " + " ".join(f"{w} 0" for w in words) + f" 000 | {text}")
        for w in words:
            where.setdefault((c, w), []).append(f"{k:08}")
            sense.append(f"{w}%{'_nvar'.index(c)}:00:00:: {k:08} 1 {times.get(w, 0)}")
    for (c, w), ks in where.items():
        files.setdefault(f"index.{names[c]}", []).append(f"{w} {c} {len(ks)} 0 {len(ks)} 0 " + " ".join(ks))
    with zipfile.ZipFile(path, "w") as z:
        for name in names.values():
            for f in (f"data.{name}", f"index.{name}"):
                z.writestr(f"wordnet/{f}", "".join(ln + "\n" for ln in files.get(f, [])))
            z.writestr(f"wordnet/{name}.exc", "")
        z.writestr("wordnet/index.sense", "\n".join(sense) + "\n")
    return path


def test_english_definitions(tmp_path):
    entries, _, _ = compile_en(small_wordnet(tmp_path / "wordnet.zip", [
        ("n", ["lobster"], "flesh of a lobster", {"lobster": 2}),
        ("n", ["lobster"], "any of several edible marine crustaceans", {}),
        ("n", ["walk"], "(baseball) an advance to first base by a batter who receives four balls", {}),
        ("n", ["walk"], "the act of walking somewhere", {}),
        ("n", ["tart", "prostitute"], "a woman who engages in sexual intercourse for money", {}),
        ("n", ["tart"], "a small open pie with a fruit filling", {}),
        ("a", ["graceful"], "characterized by beauty of movement, style, form, or execution", {}),
        ("n", ["sky"], "the atmosphere and outer space as viewed from the earth", {"sky": 30}),
        ("v", ["toss", "sky"], "throw or toss with a light motion", {}),
        ("v", ["answer"], "react verbally", {"answer": 9}),
        ("v", ["riposte", "answer"], "make a quick return", {}),
        ("n", ["spleen", "lien"], "a large oval organ on the left side of the body", {}),
        ("n", ["lien"], "the right to take another's property", {}),
        ("a", ["eatable", "edible"], "suitable for use as food", {}),
        ("n", ["goose"], "a web-footed long-necked bird", {"goose": 3}),
        ("v", ["goose"], "pinch in the buttocks", {}),
        ("a", ["stupid"], "lacking or marked by lack of intellectual acuity", {}),
    ]), Evidence())
    assert entries["lobster"] == "n edible marine crustaceans; flesh of a lobster"
    assert entries["walk"].startswith("n act of walking somewhere") and entries["tart"].startswith("n small open pie with a fruit filling")
    assert entries["graceful"] == "a characterized by beauty of movement"         # "style" is no meaning of it
    assert entries["toss"] == "v throw or toss with a light motion"               # nor "sky" one a learner would know
    assert entries["riposte"] == "v answer; make a quick return"                  # a commoner synonym goes first,
    assert entries["spleen"] == "n large oval organ on the left side of the body"  # if this is what it usually means
    assert entries["eatable"] == "a edible; suitable for use as food"             # or all it means
    assert entries["stupid"] == "a lacking intellectual acuity"
    assert readings(entries["goose"]) == [("n", False, "web-footed long-necked bird"), ("v", True, "pinch in the buttocks")]       # a rare verb


def test_grammar_is_no_meaning(tmp_path):
    f = tmp_path / "de.tsv"
    f.write_text("meinen\t<i>det</i><br><ol><li>accusative masculine singular</li><li>dative plural</li></ol>\n"
                 "gebot\t<i>verb</i><br><ol><li>first/third-person singular preterite of gebieten</li></ol>\n"
                 "gebieten|gebietet\t<i>verb</i><br><ol><li>to command</li></ol>\n", encoding="utf-8")
    raw, forms = read_wiktionary(f)
    assert "meinen" not in raw and forms == {"gebietet": ["gebieten"]}
    M = Meanings("de", compile_language("de", raw, forms, GERMAN, None, None, Evidence()))
    assert shown(M, "Er gebot schnell.")["gebot"] == ("gebieten", "v", "to command")
    assert not GRAMMAR.fullmatch("present") and not GRAMMAR.fullmatch("second person")


# ------------------------------------------------------------------ what is shown
def test_short_gloss():
    assert short_gloss("to say; to tell") == "to say"
    assert short_gloss("to have a very good time, enjoy oneself") == "to enjoy oneself"
    assert short_gloss("bar (of soap), ingot") == "bar"
    assert short_gloss("in the immediate neighbourhood of something") == "in the immediate…"
    assert short_gloss("piece of wood that is in a fireplace of some sort") == "piece of wood…"        # not "... that is in a…"
    assert short_gloss("") == ""
    assert first_of("castle (building), palace; fort") == "castle"


def test_brackets_do_not_show_in_half():
    assert first_sense("dry (not wet; arid); barren") == "dry (not wet; arid)" and first_sense("room") == "room"
    assert short_gloss("dry (not wet; arid); barren") == "dry"                    # a "; " inside brackets ends no sense
    assert short_gloss("electric vehicle (powered by an accumulator (rechargeable battery))") == "electric vehicle"
    assert short_gloss("Lebanon (a country in West Asia, in the Middle…") == "Lebanon"                 # cut inside them
    assert first_of("to flee (to run away; to escape), escape") == "to flee" and short_gloss("(greeting)") == "greeting"


def test_readings_of_an_entry():
    assert readings("n traveller\na- travelling") == [("n", False, "traveller"), ("a", True, "travelling")]


def test_the_pack_shows_each_meaning():
    M = language("es", {"viajero": "n traveller | a travelling", "pueblo": "n town", "dormir": "v to sleep", "llegar": "v to arrive"},
                 {"duerme": ["dormir"], "llegó": ["llegar"]})
    doc, _ = analyze("El viajero llegó.\n\nUn pueblo viajero duerme.\n\nEl viajero duerme.", "es", names=False)
    data = pack_data("Viaje", doc, build_course(doc, cap=2), M=M)
    assert {(w[0], w[2]) for w in data["words"] if w[0] == "viajero"} == {("viajero", "traveller"), ("viajero", "travelling")}


# --------------------------------------- the real dictionaries, once they are fetched
REAL = {
    "es": [("Tras el breve crepúsculo vino tranquila la noche, y el viajero siguió adelante.", "viajero", "travell?er"),
           ("Me figuro que será como un molino.", "figuro", "imagine"),
           ("—No lo sé —repuso el viajero.", "repuso", "reply|answer"),
           ("El ciego y su lazarillo salieron de la casa.", "lazarillo", "guide"),
           ("Se dio cuenta de que era tarde.", "cuenta", "reali[sz]e|notice"),
           ("Una muchacha pequeña salió a la puerta.", "muchacha", "girl"),
           ("El viajero se detuvo un momento.", "detuvo", "stop"),
           ("La claridad de la luna entraba por la ventana.", "claridad", "light|brightness"),
           ("Sacó un fósforo y encendió el cigarro.", "fósforo", "match"),
           ("Díjole que viniese pronto.", "Díjole", "say|tell")],
    "fr": [("Candide, chassé du paradis terrestre, marcha longtemps.", "chassé", "driv|chase|expel"),
           ("Il se rendit par conséquent dans la ville voisine.", "conséquent", "therefore|consequently"),
           ("Il se rendit par conséquent dans la ville voisine.", "voisine", "neighbou?ring|near"),
           ("Hélas ! quel malheur !", "Hélas", "alas"),
           ("Après le dîner, on se leva de table.", "dîner", "dinner"),
           ("En effet, il avait raison.", "effet", "indeed|fact"),
           ("La marquise était malade.", "marquise", "marchioness|marquise")],
    "de": [("Er stand schnell auf und ging zur Tür.", "stand", "get up|rise|stand up"),
           ("Der Reisende war sehr früh aufgestanden.", "Reisende", "travell?er"),
           ("Das war ihm sehr peinlich.", "peinlich", "embarrass|awkward|painful"),
           ("Der Nebel lag auf der Straße.", "Nebel", "fog|mist"),
           ("Er zog einen Kasten unter dem Kanapee hervor.", "Kasten", "box|chest|case"),
           ("Er hatte nicht darauf geachtet.", "geachtet", "attention|regard|mind|heed|respect")],
    "en": [("She took down a jar from one of the shelves as she passed.", "jar", "vessel|container|cylindrical"),
           ("She felt that she was dozing off.", "felt", "undergo|experience|perceive|sens|think|conclu|emotion"),
           ("They all sat down at the table.", "table", "furniture"),
           ("She began to wonder what would happen next.", "wonder", "want to know|curious"),
           ("It was more than she could bear.", "bear", "put up with"),
           ("You are a goose, said the old man.", "goose", "web-footed")],
}


@pytest.mark.parametrize("lang", REAL)
def test_real_sentences(lang):
    if not (DICTS / f"{lang}-tagger.json.gz").exists():
        pytest.skip("python -m readfirst.dictionary fetch")
    M = Meanings(lang)
    wrong = {}
    for text, word, meaning in REAL[lang]:
        got = shown(M, text)[word]
        if not re.search(meaning, first_of(got[2]) + " " + short_gloss(got[2])):
            wrong[word] = got
    assert not wrong
