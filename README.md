# Essay recordings for immigranteconomist.com

This repository makes and holds the recordings that the **Listen** button on
[immigranteconomist.com](https://immigranteconomist.com/) plays. The voice is "George": a British
English male voice from an open, free voice model. Every essay and every Economics 101 lesson is
recorded once, ahead of time, so every reader hears the same voice on every phone and computer.

Nothing here needs looking after. When an essay is published or edited on the website, its
recording is made by itself at the next timed check. Until then the Listen button on that page
falls back to the voice built into the reader's own device.

The check is set for once an hour, but GitHub starts timed jobs when it has room, not on the
minute. On the website's own repository its timed jobs started between five minutes and five
hours late in December 2026. So allow a few hours. **To have a recording at once:** Actions tab,
"Record the essays", "Run workflow". It takes about three minutes plus the recording itself
(roughly one minute for every three minutes of sound).

## How it fits together

| Where | What |
|---|---|
| The website (`Awdahir/Awdahir-Site`, `assets/site.js`, the "Read or listen" block) | Decides what is read and what is skipped. Takes a fingerprint of that text and asks this repository for the recording filed under it. |
| This repository, `main` branch | The tools that make the recordings, and the job that runs them (`.github/workflows/record.yml`). |
| This repository, `gh-pages` branch | The recordings themselves (`a/<fingerprint>.mp3`) and the list of them (`index.json`). GitHub Pages serves this branch at `https://awdahir.github.io/awdahir-site-audio/`. It is one commit that is replaced on every run, so old recordings do not pile up. |
| This repository, Releases, tag `voice-model` | A copy of the voice model, kept so new recordings can always be made. |

A recording belongs to one exact wording of a page. Change one word of an essay and its
fingerprint changes: the old recording stops being used at once, and a new one is made on the
next run. A recording can never play over text it does not match.

## The job, step by step

`Actions` tab, "Record the essays". It is set to run every hour (see above for how late GitHub can
start it), whenever something in `tools/` changes, and by hand ("Run workflow").

1. **plan**. Has anything on the website changed that could change what is read (a page, the
   player's code, the styles)? If not, it stops after a few seconds. Otherwise it opens every page
   of the website in a browser, takes the text the Listen button would read (`tools/extract.js`),
   and works out which pages need recording (`tools/record.py plan`).
2. **record**. Records those pages (`tools/record.py make`). A big job, such as recording the
   whole website for the first time (about 15 hours of sound), is shared between up to 20 machines
   running at once.
3. **publish**. Files the new MP3s, removes recordings of pages that no longer exist, updates
   `index.json` and replaces the `gh-pages` branch (`tools/record.py gather`). Then it hands the
   branch to GitHub Pages, trying up to three times, and asks the public address whether the new
   list is the one being served. The run's summary says "Served and checked" or "NOT SERVED YET".

Saving to the branch and serving it are two steps, and the second can fail by itself: on Dec 30
one run in three could not hand the recordings to Pages, because GitHub had not yet filed the pack
it had just been sent. The timed check therefore also compares the list on the branch with the
list being served (`.github/same-list.py`). If they differ, that run hands the recordings over
again, even when nothing on the website has changed.

The repository is public, so GitHub charges nothing for the machines.

## To fix how a word is said

Open `tools/pronounce.json` and add or change a line. Two forms:

```json
"sukuk": "/sʊkˈuːk/",
"ROE": "R O E"
```

Between slashes are the exact sounds. Anything else is a plain respelling that the voice reads
instead. To see how any sentence will be said, without recording it:

```
pip install -r tools/requirements.txt
python tools/record.py say "Shariah screening of sukuk."
```

Add `--mp3 test.mp3` to hear it (this needs the two model files in a folder called `models/`;
download them from this repository's Releases, tag `voice-model`).

When the change is saved to `main`, the job runs by itself and records again only the pages that
contain the word.

## To change how numbers and signs are read

`tidy()` near the top of `tools/record.py`. It rewrites a few things before the voice sees them:
"4–5%" becomes "4 to 5%", "US$220,365" becomes "220,365 US dollars", "1/3" becomes "one third",
"Part II" becomes "Part 2", "401(k)" becomes "four oh one k", and so on. No word of an essay is
changed, only how a sign or a number is spelled out.

## To change the voice, the speed or the pauses

The settings at the top of `tools/record.py` (`VOICE`, `SPEED`, `PAUSE`, `BITRATE`). Any change
there records every page again on the next run. Other voices in the same model: `bm_fable`,
`bm_lewis`, `bm_daniel` (British men), `bf_emma` (British woman), `am_michael` (American man),
`af_heart` (American woman). The voice reads English only.

To record everything again without changing anything: Actions tab, "Record the essays",
"Run workflow", tick "Record every page again".

## What to change on the website, and what not to

- The rules for what is read are in the website's `assets/site.js`, not here. This repository
  never repeats them. It asks the website's own code.
- The address of this repository's published branch is written in `assets/site.js` as
  `RECORDINGS`. If this repository is renamed or moved, change it there.
- To keep a block of a page silent, give it the attribute `data-no-listen` on the website.

## If recordings stop appearing

1. Actions tab: is "Record the essays" switched on, and what did the last run say? Each run
   writes a short summary.
2. `index.json` on the `gh-pages` branch has a `problems` entry listing pages that could not be
   recorded, with the reason.
3. Settings, Pages: the source must be "GitHub Actions". ("Deploy from a branch", branch `gh-pages`,
   folder `/ (root)` works too.)
4. Is the timed check running at all? The Actions tab lists every run with what started it. If
   the newest run that says "Scheduled" is more than a day old, GitHub is not starting the timer.
   Press "Run workflow" to record now. The lasting cure is to start this job from the website's
   repository whenever a page changes, which needs an access token that only the owner can create.
5. Recorded but not heard: compare `index.json` on the `gh-pages` branch with
   `https://awdahir.github.io/awdahir-site-audio/index.json`. If the second is older, the recordings
   were saved but not served. The next timed check puts that right, and so does "Run workflow".

## Credits and licences

- Voice model: [Kokoro v1.0](https://huggingface.co/hexgrad/Kokoro-82M) by hexgrad, Apache 2.0.
  ONNX files from the [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) project (MIT).
- Pronunciation: [misaki](https://github.com/hexgrad/misaki), with espeak-ng as its fallback.
- The recordings are AI narration of essays written by Awdahir. The player on the website says so
  ("AI narration").
