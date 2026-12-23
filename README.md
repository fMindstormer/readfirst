# Readfirst

Which words should you learn first to read a particular book, and how do you get from there to
reading it?

Readfirst does two things with one book:

- **The plan.** It orders the book's vocabulary so whole sentences become readable as early as
  possible, and proves how close that order is to the best possible.
- **The course.** It turns the book into a course: study a few words, read a few pages, repeat.
  Each word is learned just before the first page that uses it, and every other word is glossed in
  place. The output is a study pack: a reader page, an Anki deck in study order, and a word list.

```
$ python -m readfirst course books/es-marianela.txt --lang es --title Marianela --out pack/
Marianela: 50 sessions; learn 2,684 words (15 a day), gloss the rest (12.52 a page, 95.0% of the text known while reading).
First page on day 12, last page on day about 205.
comfort      words to learn   glosses a page
  comfortable       3,405          7.3
  balanced          2,684         12.5
  fast              2,230         16.6
wrote pack/reader.html, pack/deck.apkg (2684 cards), pack/words.tsv
```

**Pages:** the app is https://fmindstormer.github.io/readfirst/app/, the project page is
https://fmindstormer.github.io/readfirst/, and the Marianela study pack is
https://fmindstormer.github.io/readfirst/marianela-reader.html. GitHub Actions builds and
publishes them on every push to `main` (`.github/workflows/pages.yml`).

## The app

`app/` is Readfirst as a web app that runs entirely in the browser, for learners who will not
install anything. It is built around reading, not flashcards:

1. **Open a book**: a DRM-free EPUB or a text file, or one of four public-domain samples. The book
   is read in the browser and never uploaded; Readfirst detects the language and where the story
   starts (both can be changed).
2. **Answer one question**: how much of the language you know, in plain words (just starting, some
   basics, simple texts, reading with a dictionary), each answer showing the share of the opening
   you would already know. Choosing one shows what reading this book will be like ("62% of the
   words on the first page, 72% by page 20 and 92% near the end, learning 1,458 words along the
   way"). A one-minute word check (35 of the book's words, from the 250 most common words of the
   language to the 16,000th) is there for anyone unsure.
3. **Read.** The story comes in screen-sized pages of about 220 words. Each page introduces at most
   8 words worth learning (5 or 12 in the settings), highlighted with the meaning they have in that
   sentence under them (see "Meanings" below), chosen so that the book needs the fewest hints
   overall. A word being learned is underlined, and shows by how likely you are to recall it (see
   "Remembering words" below): its meaning under it again if you have probably forgotten it, a dashed
   underline to try to recall it (the meaning on tap), or a plain underline. If it means something
   else there than on the page that taught it, that meaning is under it. Every other unknown word has
   a dotted underline and its meaning on tap (or under it, in the settings). Tap any word for its
   meaning and part of speech there, what it means as another part of speech, "I know this word", and
   a Wiktionary link. Below the text, "New on this page" lists the page's words, each with "I knew
   it".
4. **Review cards, if you turn them on**: words you have probably forgotten that the book will not
   show in the next 20 pages, in their sentence from the book, at most 20 at a time and those the
   rest of the book uses most first. A badge shows how many are due; reading never waits for it.

Everything else is in the menu: the contents (jump to a chapter), new words per page, hints on tap
or under words, review cards, changing your level, pasting words you know, "Export to Anki" (tab-separated, with
the example sentences) and "Back up progress" (a file to restore in another browser). Progress stays
in the browser (local storage, the book in IndexedDB).

Which words are worth learning is the rule below (learn every word met six times, then patch
sentences that would need more than two hints), applied to what you know plus what you have met;
the pages then hand those words out, at most 8 a page, by a min-cost flow that needs the fewest
hints, counting the meanings that forgetting will bring back (see "Which page introduces which
word" and "Planning with forgetting" below). Some words worth learning never get a page and
stay hinted: 73 of 606 in Alice from 1,000 words, rare ones, left out so that frequent ones get the
places (`app/test/check_pages.js` checks the pages, the per-page counts and the flow). A word with no meaning in the dictionary is never
introduced. On top of the shared analysis, the app reads chapter headings written as a bare Roman
numeral ("-II-") with the title under them, treats the parts of a hyphenated name
(*Thunder-ten-tronckh*) and capitalized German words no dictionary knows (*Gregor*, *Samsa*) as names,
and reads older French spellings (*fesait*, *étoit*) as modern ones.

**The same engine, in JavaScript.** `app/engine.js` ports the text analysis, the course, the
meanings and the study pack, and adds the pages. `app/test/check_engine.js` runs it on the four
samples against the Python implementation (`app/test/export_reference.py`):

- the same paragraphs, headings, sentences, tokens with their positions, names and story start;
- given the same dictionary forms, exactly the same course (words to learn, parts, study lists in
  order, glosses), the same example sentences and the same general frequency ranking, from zero
  and knowing 1,000 words;
- given the same language data, the same part of speech and the same meaning for every word of the
  four books.

Two things differ. The browser chooses words with the rule (learn every word met six times, then
patch sentences that need too many glosses), which costs 0% to 1.2% more words than the integer
program. And it lemmatizes with a table: simplemma applied to the 150,000 most common written forms
of each language (wordfreq), shipped with the meanings as `app/data/<lang>.json` (4.2 to 7.5 MB, 1.4
to 2.3 MB gzipped). For French it also takes the rarer inflected forms Wiktionary lists (passé
simple, imperfect subjunctive: *baisa*, *fussions*). It agrees with Python's lemmatizer on 98.9%
(Marianela), 99.9% (Candide), 98.7% (Die Verwandlung) and 99.9% (Alice) of tokens; the rest are rare
forms (archaic enclitics such as *hallábase*, German compounds such as *Zimmerherren*), which the
browser counts as words of their own. That adds up to 3.4% to the words to learn.

In the browser, 98% of Marianela's distinct words have a meaning, 96% to 98% of the words of the three
French books, 98% of Die Verwandlung's and 99% of Alice's, but 87% of Don Quijote's; counting every
occurrence, 98% to 99.8%. The rest are mostly names, Roman numerals, foreign words and old spellings.

## The plan: sentences first

Learn one word per step. A sentence becomes readable at the step its last unknown word is learned.
To make sentences readable as early as possible, minimise

    sum over sentences of (the step at which its last word is learned)

That is single-machine scheduling with precedence constraints, `1 | prec | Σ wⱼCⱼ`. Words are
unit-length jobs of weight 0, and each sentence is a zero-length job of weight 1 that must come after
all of its words.

- **Densest clusters first.** Sidney (1975) showed that good schedules come in blocks. First take the
  set of words that completes the most sentences per word, then do the same on what remains. That set
  is a densest sub-hypergraph, a maximum-weight closure, which one max-flow finds exactly (Picard
  1976). Any order that respects the blocks is within a factor of two of optimal (Chekuri & Motwani
  1999; Margot, Queyranne & Wang 2003). Inside a block, Readfirst picks greedily: next, the word that
  completes the most sentences.
- **A proof comes with it.** Let g(k) be the most sentences any k words can make readable. The block
  boundaries are the corners of g's upper concave envelope. So no order can beat the envelope at any
  k, and the block order meets it at every corner. That gives the "fewest possible" row in the table
  below, a lower bound on the words any order needs to reach a given share.

The table covers eleven public-domain books, for a learner starting from zero. `bench/results.json`
also has each book for a learner who already knows the 1,000 most common words.

| Book | Words | Sentences | 50%: fewest possible | this plan | frequency order | 90%: fewest possible | this plan | frequency order |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Alice's Adventures in Wonderland (en) | 1,851 | 1,370 | 648 | 648 | 832 (+28%) | 1,389 | 1,389 | 1,693 (+22%) |
| Stories to Tell to Children (en) | 2,733 | 2,582 | 902 | 903 | 1,089 (+21%) | 2,070 | 2,070 | 2,433 (+18%) |
| The Innocence of Father Brown (en) | 5,446 | 3,579 | 1,760 | 1,760 | 2,608 (+48%) | 4,247 | 4,249 | 5,039 (+19%) |
| Emma (en) | 4,774 | 6,972 | 1,227 | 1,227 | 1,361 (+11%) | 3,398 | 3,398 | 3,936 (+16%) |
| Metamorphosis (en) | 1,997 | 769 | 815 | 817 | 1,297 (+59%) | 1,620 | 1,625 | 1,908 (+17%) |
| Marianela (es) | 4,676 | 3,217 | 1,118 | 1,118 | 1,646 (+47%) | 3,304 | 3,306 | 4,300 (+30%) |
| Don Quijote (es) | 9,326 | 10,239 | 2,761 | 2,762 | 3,267 (+18%) | 6,816 | 6,818 | 8,117 (+19%) |
| Candide (fr) | 3,401 | 1,411 | 1,189 | 1,190 | 2,005 (+68%) | 2,623 | 2,624 | 3,236 (+23%) |
| Le tour du monde en 80 jours (fr) | 5,316 | 4,200 | 1,499 | 1,499 | 2,014 (+34%) | 3,801 | 3,801 | 4,815 (+27%) |
| Le Comte de Monte-Cristo I (fr) | 6,066 | 5,640 | 1,680 | 1,680 | 2,165 (+29%) | 4,401 | 4,401 | 5,385 (+22%) |
| Die Verwandlung (de) | 2,845 | 625 | 1,017 | 1,018 | 2,322 (+128%) | 2,267 | 2,283 | 2,780 (+22%) |

How close the plan comes to the proven minimum, across all 22 runs:

| Share of sentences | Furthest from the minimum |
|---|---|
| 50% | 2 words |
| 75% and 90% | within 1% |
| 25% | within 5% |

Learning the book's most frequent words first needs 11% to 181% more words to read half the
sentences. A plain greedy order without blocks is already 0–5% above the minimum. The envelope is
what shows how good both are.

James Tauber posed this ordering problem, for the Greek New Testament, as a programming competition.

## The course: read the book, in order

The plan opens sentences from all over the book, but a learner wants to read the story. So the
course cuts the story into sessions, about one page at first, then two, three and up to four.

1. **Learn just before the pages that use a word.** Before each session, the learner studies the
   session's words worth learning and reads with glosses for the rest.
2. **Decide what is worth learning as rent or buy.** A word can be glossed every time it appears
   (rent) or learned once with a flashcard (buy, counted as `--learn-cost` look-ups, 6 by default).
   Each word alone is simple: buy it if it appears six times or more. What couples the words is
   comfort: no sentence may need more than one, two or three glosses (`--comfort`). Readfirst solves
   the whole book at once as an integer program (OR-Tools CP-SAT), with a proven optimum in a second
   or less, even for Don Quijote:

       minimise   6 × words learned + occurrences of words not learned
       subject to every sentence has at most `cap` unknown words left

3. **Study in an order that opens the coming pages.** A session's list is studied in the order that
   makes its sentences readable soonest: the plan's greedy, applied to the session. Each word comes
   with an example from those pages, the sentence it completes where there is one.

The course for each book, from zero, at 15 new words a day and one session a day once its words are
learned:

| Book | Words in the story | Learn (comfort 1 / 2 / 3) | Glosses a page (1 / 2 / 3) | First page (2) | Last page (2) |
|---|---:|---:|---:|---:|---:|
| Alice's Adventures in Wonderland | 1,860 | 1,360 / 1,103 / 953 | 5.7 / 10.1 / 13.2 | day 9 | day 91 |
| Stories to Tell to Children | 2,736 | 1,885 / 1,462 / 1,222 | 5.8 / 10.2 / 13.3 | day 5 | day 122 |
| The Innocence of Father Brown | 5,459 | 3,862 / 2,942 / 2,381 | 6.4 / 11.5 / 15.5 | day 11 | day 233 |
| Emma | 4,797 | 3,292 / 2,632 / 2,266 | 3.1 / 5.2 / 6.6 | day 10 | day 283 |
| Metamorphosis | 1,995 | 1,521 / 1,224 / 1,023 | 5.7 / 10.0 / 13.7 | day 12 | day 91 |
| Marianela | 4,701 | 3,405 / 2,684 / 2,230 | 7.3 / 12.5 / 16.6 | day 12 | day 205 |
| Don Quijote | 9,213 | 6,312 / 4,967 / 4,230 | 2.4 / 4.1 / 5.2 | day 14 | day 576 |
| Candide | 3,326 | 2,548 / 2,060 / 1,727 | 6.0 / 10.8 / 14.9 | day 9 | day 158 |
| Le tour du monde en 80 jours | 5,316 | 3,750 / 2,944 / 2,455 | 6.4 / 11.2 / 14.7 | day 9 | day 244 |
| Le Comte de Monte-Cristo I | 6,063 | 4,383 / 3,532 / 3,003 | 3.9 / 6.8 / 9.0 | day 8 | day 304 |
| Die Verwandlung | 2,800 | 2,309 / 1,931 / 1,643 | 6.5 / 11.8 / 16.2 | day 11 | day 135 |

`bench/course_results.json` has the same for a learner who already knows 1,000 common words. For
that learner the first page comes on day 1 to 6.

### What the experiments decided

Each design choice above was measured first (`bench/course_bench.py`, `bench/unlock_bench.py`).

- **Comfort decides most of the cost.** At one gloss per sentence (about 97% of the text known while
  reading), a novel needs 69% to 82% of its distinct words learned. That is the long tail of rare
  words, and at that setting fewer than half the learned words come back three or more times
  afterwards. Allowing three glosses cuts the words to learn by 29% to 38%. The default allows two,
  which is about 95% of the text known: the level reading research gives for reading with support.
  The pack shows the trade-off and the choice is the learner's.
- **The exact choice is only slightly better than the obvious rule.** The rule is: learn every word
  met six times, then patch any sentence that needs too many glosses. It costs 0% to 1.2% more. The
  integer program earns its place by proving that, not by large savings.
- **The order of study matters while studying.** In Readfirst's order, 66% to 80% of a session's
  sentences are readable on average while its list is being studied. Studying the same list most
  frequent first gives 44% to 65%. Measured on Alice, Marianela, Le tour du monde and Die Verwandlung.
- **A book-wide head start does not pay.** Learning the plan's first 1,000 words before the story
  pushes Marianela's first page from day 12 to day 71, and adds 142 words to the course. It lowers
  glosses from 12.5 to 10.5 a page. So the course starts with the story, and the plan stays the tool
  for sentence practice.

## Which page introduces which word

The app hands out the words worth learning on the pages themselves, at most 8 a page. It used to do
it greedily, page by page: each page took its words that the rest of the book uses most.
`bench/pages_bench.py` sets that greedy schedule against exact ones, on the app's own pages, on the
four sample books from zero and from 1,000 words, at 5, 8 and 12 a page; the app now uses the
min-cost flow (below).

The problem: introduce each word on at most one page where it occurs, at most K a page. Before that
page, and if it is never introduced, each occurrence is glossed. Introducing word w on page p avoids
R(w, p) glosses, its occurrences from p on. So:

- **The most words any schedule can introduce** is a max flow (source → word → page → sink, page
  capacity K). The rest are missed whatever the order.
- **The fewest glosses** is a maximum-weight b-matching of words to pages, weight R(w, p): one
  min-cost flow, exact, in 3 to 40 ms.
- **The fewest uncomfortable sentences**, those with more than two words neither known nor
  introduced by their page, is an integer program (CP-SAT, 60 s, started from the min-cost flow),
  with the fewest glosses as a tiebreak. Its bound is a proven minimum.

Glosses are counted exactly as the app counts hints (`simulate` in `app/engine.js`); the benchmark
checks its count against the app's on every greedy schedule. At 8 a page:

| Book | From | Words worth learning | Slots | Missed: greedy / unavoidable | Glosses: greedy / min-cost flow | Uncomfortable sentences: greedy / CP-SAT (proven minimum) |
|---|---|---:|---:|---:|---:|---:|
| Marianela | zero | 2,819 | 1,640 | 1,283 / 1,179 | 7,762 / 7,338 (-5.5%) | 903 / 588 (≥ 97) |
| Marianela | 1,000 words | 2,162 | 1,640 | 807 / 522 | 4,376 / 4,183 (-4.4%) | 468 / 206 (≥ 192) |
| Candide | zero | 2,090 | 1,168 | 970 / 922 | 5,359 / 5,065 (-5.5%) | 585 / 394 (≥ 92) |
| Candide | 1,000 words | 1,458 | 1,168 | 465 / 290 | 2,484 / 2,364 (-4.8%) | 287 / 131 (≥ 124) |
| Die Verwandlung | zero | 1,969 | 592 | 1,377 / 1,377 | 4,885 / 4,676 (-4.3%) | 489 / 367 (≥ 231) |
| Die Verwandlung | 1,000 words | 1,408 | 592 | 824 / 816 | 2,131 / 2,099 (-1.5%) | 293 / 173 (≥ 164) |
| Alice | zero | 1,124 | 864 | 330 / 260 | 3,871 / 3,593 (-7.2%) | 380 / 237 (≥ 120) |
| Alice | 1,000 words | 606 | 864 | 97 / 6 | 1,171 / 1,113 (-5.0%) | 63 / 25 (≥ 25) |

What it shows, over all 24 runs (`bench/pages_results.json`):

- **Most misses from zero are unavoidable; from 1,000 words most are not.** A book from zero has more
  words worth learning than slots (Die Verwandlung: 1,969 words, 592 slots), so the greedy misses
  almost exactly the unavoidable number. With 1,000 words known, or at 12 a page, slots are no longer
  short and the greedy misses words it could have placed: 91 of Alice's 97, 285 of Marianela's 807.
- **The min-cost flow needs 1% to 9% fewer glosses than the greedy.** The greedy fills each page
  with the words used most later, which takes slots from words that occur only on that page; the
  flow can place those and introduce a frequent word at its next occurrence instead. It takes 3 to
  40 ms (OR-Tools).
- **Fewest glosses is not fewest misses.** Introducing every word that can be introduced costs up to
  24% more glosses than the min-cost flow (Alice from zero, 12 a page): the extra words are rare
  ones that take slots from frequent ones.
- **Comfort is a different objective, and the greedy is far from it.** CP-SAT cuts uncomfortable
  sentences by 17% to 71% (at 8 a page: 25 instead of 63 in Alice from 1,000 words, proven
  optimal), at 2% fewer to 11% more glosses than the greedy. From 1,000 words its schedules are
  within 0% to 19% of the proven minimum. From zero they are not proven: the bound is weak there
  (588 found, at least 97 proven, for Marianela). CP-SAT stops at 60 s, so these numbers move a
  little from run to run and machine to machine; the flows do not.

**In the app.** `app/engine.js` solves the same min-cost flow in the browser (`assignPages`:
shortest paths with potentials, taking all the paths of the same cost at once), and gets the
same optimum as OR-Tools on all 24 runs. `check_pages.js` also checks it against every possible
assignment on 300 small instances. A page's words are fixed the first time it is opened, from a
plan of the pages ahead. The plan is made again when the reader marks a word known or changes the
page limit:

- **Small enough** (up to 10,000 word-page pairs left, which covers every sample from 1,000
  words): the plan covers the rest of the book, and is exact.
- **Larger:** it covers the next 60 pages, any word can be left for the pages after them, and it
  is redone every 30 pages.

For words that are never forgotten (`memory` null, as in this section), this gets 92% to 100% of
the exact plan's improvement over the greedy on the sample books (the `app` rows of
`bench/pages_results.json`), and plans a whole book in 6 to 82 ms. On long books the 60-page horizon
costs more: 80% to 89% for Emma (639 pages) and 51% to 65% for Don Quijote (1,489 pages), in under a
second for the whole book (`node bench/pages_long.js`).

Everything in this section assumes that a word introduced once is understood from then on, which is
what lets every number here be proven. Whether learners actually retain and recognise a word after
one introduction in context is a separate, empirical question that only a study with learners can
answer. The app now plans and shows pages with a model of forgetting instead ("Remembering words"
and "Planning with forgetting" below).

### Remembering words

Words read in context are learned slowly and forgotten without more meetings: in one study, words
met 5 to 8 times in a novel had their meaning recalled 11% of the time, 55% at 10 or more meetings
(Pellicer-Sánchez & Schmitt 2010), and recalled meanings fell by about 80% over three months
(Waring & Takaki 2003). So the app keeps a memory of each word being learned, with time counted in
pages: on page p the reader recalls it with probability 2^(-(p - t)/h), where t is the page of its
last event and h its half-life (half-life regression, Settles & Meeder 2016). The events, kept in
the saved progress in the order they happen:

| Event | When | Half-life |
|---|---|---|
| introduced | the page that introduces the word | 6 pages |
| met | a page shows it with its meaning hidden, and it is not tapped | x (1 + 0.3 (0.5 + 4 (1 - recall))) |
| shown | a page shows its meaning under it | unchanged |
| tapped | tapped for its meaning, meaning hidden | 2 + 0.4 (h - 2) |
| remembered, forgotten | a review card | x (1 + 0.5 + 4 (1 - recall)); 2 + 0.4 (h - 2) |

Every event also restarts the clock (t = its page). A success lengthens the half-life more the less
likely recall was, and a meeting in the text counts 0.3 of a card, because retrieving a meaning
teaches more than reading it again (Karpicke & Roediger 2008). When a page opens, a word on it whose
recall is below 0.5 gets its meaning under it, below 0.9 a dashed underline (try to recall it, tap
if you can't), and otherwise a plain underline. These numbers are starting guesses, not
fitted (`MEMORY`, `recall`, `remember` and `memoryOf` in `app/engine.js`; `check_pages.js` checks
them). Taps on other words are kept too, as look-ups.

**Fitting them, in the app.** The app fits the numbers to each reader as they read, one set per
language, from the events of every book in it (`readerMemory` in `app/engine.js`): once there are
300 observations and 30 lapses, and again after every 50 more, in the background (a fit takes tens
of milliseconds). Until then, or if the reader turns it off, it uses the starting guesses. From then
on every word's memory, what each page shows, the review cards and the plan of the pages ahead use
the reader's numbers, kept within bounds (a starting half-life of 1 to 100 pages). The menu's "Your
memory" shows them, with their 95% ranges, and how often the reader remembered words that each set
of numbers expected them to remember. Nothing leaves the browser.

**Fitting them, from backups.** "Back up progress" saves every word's events, and `app/fit_memory.js` fits the
numbers to one or more of those files:

```
node app/fit_memory.js "Alice - Readfirst progress.json" [more.json ...] [--fit h0,passive,lapse] [--tap-rate 1]
```

Each meeting with the meaning hidden is an observation: tapped (forgotten) or not, with the model's
chance of forgetting 1 - recall, recall replayed from the word's earlier events. Each review card is
one too. The fit maximises the likelihood of what the reader did over the numbers in `--fit` (by
default the starting half-life, what a meeting counts and what a lapse keeps), prints a 95% range
for each, how often words were remembered against how often each set of numbers predicts, and a
`MEMORY` line for `app/engine.js`. Taps only happen where the app hid the meaning, which it decided
from earlier events, so that choice does not bias the fit. A reader who forgets and reads on without
tapping makes forgetting look rarer than it is: `--tap-rate` sets how often a lapse is tapped, or
`--fit ...,tap` fits it, which needs review cards (a card always asks).

`app/test/check_fit.js` simulates readers whose memory differs from the app's (faster, slower,
tapping 70% of lapses, reviewing cards), shows them pages as the app would, and checks that the fit
finds their numbers: 24 of 26 true numbers fall inside their 95% ranges (one miss in 20 is
allowed). One book from 1,000 words pins the starting half-life to about ±25% and what a meeting
counts to within about a factor of 1.5 (Alice, 108 pages,
about 1,000 observations; Marianela, 205 pages, about 2,300); what a lapse keeps stays loose. It also checks the app's own fit: none with too little to go on, and the reader's numbers after a book.

### Planning with forgetting

Under the memory model, a word introduced on page p follows a fixed path if the reader never taps:
each later page with it either shows its meaning again (recall below 0.5) or hides it, at the risk
of a tap (1 - recall). That path depends only on the word and p. So the planner keeps its exact
min-cost flow and changes only the gains: introducing word w on page p saves its tokens from p on,
less a gloss for each page that shows its meaning again and the expected taps
(`afterIntroduction` and `introductionPlan` in `app/engine.js`; gains rounded to 1/1000 of a gloss).
With `memory` null the plans are the same as before, which keeps the section above and
`bench/pages_results.json` valid. `check_pages.js` checks that the two ways of counting forgetting
(by word along its path, by page in `simulate`) agree, and that the whole-book plan with forgetting
saves at least as much as the plan without it and the greedy, on what it maximises.

`node bench/forget_bench.js` (about 2 minutes, `bench/forget_results.json`) judges each plan by
what the reader meets: hints, meanings shown again and expected taps, at 8 new words a page. Since
the memory numbers are not fitted yet, it also judges by memories that forget faster (starting
half-life 3 pages, meetings counting 0.15) and slower (12 pages, 0.6) than the plans assume:

| Book / known | Greedy | Exact, without forgetting (shown again) | Exact, with forgetting (shown again) | Change | Faster | Slower | The app's plan |
|---|---|---|---|---|---|---|---|
| Marianela / 0 | 11,110 | 10,604 (2,370) | 10,366 (1,611) | -2.2% | -0.9% | +1.0% | -2.2% |
| Marianela / 1,000 | 7,074 | 6,938 (2,312) | 6,682 (1,564) | -3.7% | -2.9% | -1.0% | -3.7% |
| Candide / 0 | 7,378 | 7,031 (1,319) | 6,891 (869) | -2.0% | -1.0% | +1.2% | -1.9% |
| Candide / 1,000 | 4,031 | 3,917 (1,274) | 3,781 (882) | -3.5% | -2.9% | -0.9% | -3.5% |
| Die Verwandlung / 0 | 5,611 | 5,354 (285) | 5,302 (163) | -1.0% | -0.3% | +0.4% | -0.9% |
| Die Verwandlung / 1,000 | 2,787 | 2,759 (489) | 2,717 (283) | -1.5% | -0.9% | +0.9% | -1.5% |
| Alice / 0 | 5,014 | 4,685 (603) | 4,584 (370) | -2.2% | -0.7% | +1.0% | -2.0% |
| Alice / 1,000 | 1,951 | 1,890 (598) | 1,837 (493) | -2.8% | -2.4% | -0.8% | -2.8% |
| Emma / 0 | 18,842 | 18,040 (9,187) | 17,668 (8,395) | -2.1% | -0.3% | +0.8% | -2.0% |
| Emma / 1,000 | 12,886 | 12,763 (7,932) | 12,654 (7,655) | -0.9% | -0.5% | +0.6% | -0.8% |
| Don Quijote / 0 | 41,004 | 39,944 (24,150) | 39,225 (22,624) | -1.8% | -0.7% | +0.1% | -1.6% |
| Don Quijote / 1,000 | 33,643 | 33,292 (21,599) | 32,928 (20,765) | -1.1% | -0.7% | -0.3% | -0.9% |

"Change" is the plan with forgetting against the plan without, judged by the memory both plans were
made for; "Faster" and "Slower", judged by the other memories; "The app's plan" is the rolling plan
the app uses (with forgetting), against the exact plan without.

- **Forgetting is a large part of what a reader meets.** Meanings shown again are over a quarter
  of the total in Alice from 1,000 words and nearly two thirds in Don Quijote, whose words come back after
  long gaps.
- **Choosing the pages well recovers little of it**: 1% to 4% of the total, by cutting meanings
  shown again by up to 43% while introducing some words later, so that they are hinted for longer.
  Forgetting comes from the gaps between a word's pages, which no choice of its first page closes.
- **The gain depends on the numbers being right.** Judged by a memory slower than the plan
  assumes, the plan with forgetting is 1% better to 1.2% worse than the plan without. This is
  why the numbers should be fitted (above) before the plan is trusted.
- **The rolling plan loses at most 0.2 points to the exact one**, and plans and judges a whole book
  in 31 ms (Alice from 1,000 words) to 1.1 s (Don Quijote from zero).

## Meanings

`python -m readfirst.dictionary fetch [lang ...]` downloads the sources and compiles short glosses into
`dicts/`. The compiled files are not part of this repository and keep their sources' licences.

| Language | Source | Licence | Share of the 2,000 most common words glossed |
|---|---|---|---|
| Spanish | Wiktionary, via doozan/spanish_data | CC BY 4.0 | 98% |
| German | Wiktionary, via kaikki.org and Vuizur/Wiktionary-Dictionaries; Ding, TU Chemnitz (Debian package `trans-de-en`), for the gaps and the nouns' articles | CC BY-SA 3.0; GPL 2+ | 95% |
| French | Wiktionary, via kaikki.org and Vuizur/Wiktionary-Dictionaries; FreeDict fra-eng for the gaps | CC BY-SA 3.0; GPL 2 | 98% (75% with FreeDict alone) |
| English | WordNet 3.0, as English definitions | WordNet licence | 99% |
| Chinese | CC-CEDICT (MDBG), each meaning after its pinyin; classical senses by hand | CC BY-SA 4.0 | 95% (Classical Chinese: 100% of the 2,000 most common characters) |

The most common function words are written by hand, 120 to 250 entries per language (`OVERRIDES`), and for
Classical Chinese 143 words whose first dictionary sense is the modern one (道 "road", 天 "day", 贵
"expensive") or a rare reading (行 háng, 居 jī), checked against the Tao Te Ching (`CLASSICAL`). Every word
in the reader also links to Wiktionary.

### The meaning that fits the sentence

*Ferme* is a farm in *il habitait une ferme*, "firm" in *une voix ferme* and "to close" in *il ferme la
porte*. A learner still learns a word by its dictionary form, but in Spanish, French, German and English
the meaning shown is chosen for each sentence (`readfirst/meanings.py`):

- **The part of speech.** An entry has one short meaning per part of speech. A trigram hidden Markov
  model (`readfirst/tagger.py`), counted from Universal Dependencies treebanks, says which one the
  sentence needs. It is right for 95.3% of the words of the Spanish treebank's test sentences, 94.5% of
  the French, 96.1% of the German and 93.7% of the English. All its scores are integers, so the browser
  makes the same choices. An English word right after *could*, *must* or *did not* is read as a verb if
  it can be one (*more than she could bear*).
- **Phrases.** A fixed phrase (*sin embargo*, "nevertheless"), a verb with a reflexive pronoun (*se
  levantó*, "to rise", but *levantó la mano*, "to raise") and a German verb whose prefix stands at the
  end of the clause (*stand … auf*, "to get up") have meanings of their own.
- **The sense novels use.** Dictionaries put senses in any order: *reponer* starts with "to replace",
  but in a novel it means "to reply". `bench/translations.py` sets 47 public-domain novels against their
  published English translations, passage by passage, and estimates how often each English word renders
  each word (IBM model 1). The counts are in `readfirst/evidence/`. They order the senses, add some that
  the dictionaries lack, and where translators often use two unrelated ones, both are shown (*livre*:
  "book / pound").
- **Words the dictionaries lack** are explained by what they are made of: Spanish words with attached
  pronouns (*díjole*) or endings (*puertecilla*: "door (little)"), German compounds (*Fensterblech*:
  "window + sheet") and verbs (*hinaufkriechen*: "to crawl up"), old spellings (*wußte*, *avoit*), and rarer
  inflected forms.
- **English is explained in English**: by a commoner synonym if that is what the synonym mostly means
  (*physician*: "doctor"), else by WordNet's definition, cut to about 35 letters under the word.

**How often it is right.** `python -m bench.translations --test` counts how often the meaning under a
word is in the published translation of its passage, for the words outside the language's 1,000 most
common, on novels left out of the evidence. The second figure in each column also accepts a WordNet
synonym. Translators are free to choose other words, so no dictionary would reach 100%.

| What is shown | Doña Perfecta (es) | Candide (fr) | Die Verwandlung (de) |
|---|---:|---:|---:|
| Before: the first meaning listed, cut at 18 letters | 35.0% / 45.4% | 42.9% / 52.7% | 27.2% / 38.9% |
| The dictionary's first meaning | 37.2% / 48.0% | 43.2% / 53.1% | 36.5% / 49.4% |
| ... of the part of speech in the sentence | 38.0% / 49.3% | 44.7% / 54.7% | 37.1% / 49.7% |
| ... with how translators read ambiguous forms | 38.3% / 49.5% | 45.1% / 55.2% | 37.4% / 50.0% |
| ... senses in the order translators used them | 43.1% / 53.0% | 50.3% / 59.3% | 40.4% / 52.3% |
| ... with meanings the dictionary lacked | 44.5% / 53.9% | 51.8% / 60.1% | 40.5% / 52.6% |
| ... with two meanings where both are common | 44.6% / 54.0% | 52.1% / 60.5% | 40.7% / 52.8% |

**A blind comparison.** For each language, 100 of the words that the app teaches in its sample book were
judged in their sentences, on pages that nobody had looked at while working on the meanings. The meaning
shown before and the one shown now stood in random order, unmarked. The judges were an AI model, not
people.

| Right / close / wrong, of 100 | Marianela (es) | Candide (fr) | Die Verwandlung (de) | Alice (en) |
|---|---:|---:|---:|---:|
| Before | 65 / 21 / 14 | 76 / 11 / 13 | 59 / 21 / 20 | 22 / 36 / 42 |
| Now | 78 / 15 / 7 | 86 / 8 / 6 | 81 / 9 / 10 | 55 / 20 / 25 |

English is the weakest: a definition says less in the same room, and WordNet's first sense is often not
the one a story needs. Its figures come from a second sample, of 100 other words: a first one (23 / 28 /
49 before, 42 / 36 / 22 after) had shown what to mend. The last changes, made after the judging, touched 8
of these English meanings, 1 French one and 1 German one; the table counts them as they were judged.

## Words, names and sentences

- **A word is a dictionary form** (lemma, from simplemma): learning *decir* counts as knowing *dijo*.
  Personal pronouns stay separate words, because simplemma folds *usted* into *tú* and *te* into
  *le*. Spanish verbs with attached pronouns count as their parts: *darle* is *dar* + *le*.
- **Names are free.** A capitalised word the book never writes in lower case counts as a name. German
  capitalises every noun, so in German nothing counts as a name.
- **Chinese has no spaces**, so the app splits it into words itself (`segment` in `app/engine.js`).
  In modern Chinese ("Chinese" in the app) a word is the longest one from wordfreq's list that fits,
  read from the left. Classical Chinese is read one character at a time, with 36 compounds kept
  whole (天下, 圣人, 万物, 无为): a modern list would make 非常 ("very") of 道可道，非常道, which is
  非 常道, "not the constant Way". The app tells the two apart by their particles (之乎者也 against
  的了们), and the reader can change it. Sentences end at 。！？；; chapters are headed 第…章;
  nothing counts as a name; traditional characters are read as simplified ones (CC-CEDICT's forms,
  except those common in simplified text too, such as 著); and in Classical Chinese the levels
  ("about 500 words") count characters, each as common as the words it is in. Only the app reads
  Chinese, not the Python package.
- **The story starts at the first chapter heading followed by prose.** So title pages, tables of
  contents and editors' prefaces are skipped. The plan counts sentences of three or more words; the
  course reads everything from the start of the story.

## How the claims are checked

`python -m pytest tests` runs 1,215 tests in about 10 seconds.

- **The envelope** is never below the true best coverage, found by trying every set of words on 300
  random small books. It equals that coverage at every corner and is strictly concave. The block
  order meets every corner, and its cost is at most twice the optimum found by trying every order.
- **Rent or buy** matches the best choice found by trying every set of words on 120 random small
  books, and always keeps each sentence within its limit. The simple rule never beats it.
- **The course on a real book**, at every comfort level:
  - each word is taught exactly once, in the session where it first appears;
  - no sentence needs more glosses than allowed;
  - the glosses add up.
- **Introductions on pages** (150 random small books): the max flow and both min-cost flows match
  the best schedules found by trying every one, and CP-SAT finds the fewest uncomfortable sentences
  (40 more).
- **The pack:** the Anki deck has one card per word, in study order, and the reader's marks stay
  inside their sentences.
- **Text:** sentence splitting, French elision, names, German nouns, Spanish clitics, and the
  dictionary parsers.
- **Meanings**, on small dictionaries and treebanks written for the tests and on sentences with the
  real ones: the part of speech in a sentence, phrases, reflexive and separated verbs, words made of
  others, the order of senses, and what may not be shown (grammar notes, half phrases).

On the real books, `python -m bench.check_ilp BOOK PERCENT` checks a claimed minimum with CP-SAT.
With one word fewer than the claim, no choice of words reaches the target. Confirmed:

| Book | Share of sentences | Minimum |
|---|---|---|
| Alice | 50% | 648 words |
| Die Verwandlung | 50% | 1,017 words |
| Marianela | 75% | 2,204 words |

## Use it

The app needs nothing installed: open its page. To build it and host it yourself (any static web
server; `app/site/` is the complete site, `app/dist/` the same page for publishing as a Claude
artifact). Neither is in the repository, since the data is compiled from the dictionaries; install
the Python package below first:

```
python app/build_data.py          # app/data/<lang>.json, after `python -m readfirst.dictionary fetch`
python app/build_app.py           # app/dist/ and app/site/
python app/test/export_reference.py && node app/test/check_engine.js
node app/test/check_pages.js
node app/test/check_fit.js
python -m http.server -d app/site 8000
```

The Python package (tested with Python 3.13):

```
pip install -r requirements.txt
python -m readfirst.dictionary fetch
python -m readfirst course my-book.txt --lang es --out pack/                 # the study pack
python -m readfirst course my-book.txt --lang de --comfort comfortable --know-top 1000 --out pack/
python -m readfirst my-book.txt --lang es --know-top 1000 --plan plan.tsv    # the sentence plan
```

`fetch` downloads over HTTPS. If it stops with `CERTIFICATE_VERIFY_FAILED` on macOS, Python from
the python.org installer has no CA certificates yet: run "Install Certificates.command" in its
Applications folder, or point it at certifi's:

```
pip install certifi
SSL_CERT_FILE=$(python -m certifi) python -m readfirst.dictionary fetch
```

`course` options:

| Option | What it sets |
|---|---|
| `--comfort comfortable \| balanced \| fast` | at most 1, 2 or 3 glosses per sentence |
| `--daily N` | new words a day |
| `--learn-cost N` | how many look-ups a flashcard is worth |
| `--know-top N` or `--known FILE` | words already known |

What the pack contains:

- `reader.html` opens offline. It shows each session's words with meanings and examples, then the
  pages with glosses under the words (or on tap). It remembers where you are.
- `deck.apkg` imports into Anki, with new cards in study order and tagged by session.
- `words.tsv` is the same list as a table.

To rebuild everything:

```
python -m bench.translations    # readfirst/evidence/, ~10 min (400 MB of downloads, 9 GB of memory)
python -m bench.translations --test     # how often the meanings are right, ~15 min
python -m bench.run             # the plan, ~4 min
python -m bench.course_bench    # the course, ~30 s
node bench/export_pages.js && python -m bench.pages_bench   # introductions on pages, ~45 min (needs app/data)
node bench/pages_long.js        # the app's introductions on two long books, ~1 min
node bench/forget_bench.js      # introductions with forgetting, six books, ~2 min (needs app/data)
python web/build.py
PYTHONPATH=. python web/build_reader.py
```

## Files

```
readfirst/text.py         the book in reading order: paragraphs, sentences, tokens, lemmas, names
readfirst/order.py        the plan: curves, orders, densest blocks, the envelope bound
readfirst/course.py       the course: sessions, rent-or-buy, study order
readfirst/pack.py         the study pack: reader data, Anki deck, word list
readfirst/dictionary.py   fetching and compiling the meanings
readfirst/meanings.py     the meaning a word has in its sentence
readfirst/tagger.py       the part-of-speech tagger
readfirst/evidence/       how translators of 47 novels rendered each word
readfirst/general.py      a general frequency list mapped onto a book's lemmas
readfirst/plan.py         the sentence plan's example sentences
readfirst/__main__.py     the command line
app/engine.js             the course engine in JavaScript (browser and Node)
app/src/index.html        the app: import, level check, reader, memory, review cards, progress
app/build_data.py         word forms, frequencies, meanings and the tagger for the browser
app/build_app.py          assembles app/dist/ and app/site/
app/fit_memory.js         fits the memory of words to readers' progress backups
app/test/                 the Python reference export and the JavaScript checks
bench/                    benchmarks and their results; check_ilp.py
books/                    the eleven books (Project Gutenberg, via GITenberg and NLTK)
tests/                    the checks above
web/                      the project page and the Marianela study pack
.github/workflows/        builds the app and publishes the pages on GitHub Pages
```

## Licence

The code is under the MIT licence (`LICENSE`). The books are public domain, from Project
Gutenberg. The dictionaries that `fetch` compiles, and the app data built from them, keep their
sources' licences (see Meanings) and are not part of this repository. The one exception is the
Marianela study pack, `web/marianela-reader.html`, whose glosses come from Wiktionary via
doozan/spanish_data (CC BY 4.0).

The taggers that `fetch` trains, which are part of the app data too, come from the Universal
Dependencies treebanks Spanish AnCora (CC BY 4.0), French GSD, German GSD and English EWT (CC BY-SA
4.0). `readfirst/evidence/` holds counts made from novels and translations that are in the public
domain (Project Gutenberg); `en.tsv` also draws on the Multilingual Central Repository 3.0 (CC BY 3.0)
and WOLF (CeCILL-C).
