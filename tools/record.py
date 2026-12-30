#!/usr/bin/env python3
"""Steps 2 to 4 of a recording run: decide what needs recording, record it, and file it.

  python tools/record.py plan   --script script.json --index index.json --out plan.json [--again]
  python tools/record.py make   --script script.json --plan plan.json --shard 0 --out parts
  python tools/record.py gather --script script.json --plan plan.json --parts parts --site pages [--stamp TEXT]
  python tools/record.py say "Any sentence."            how the voice will pronounce it (add --mp3 FILE to hear it)

script.json comes from tools/extract.js: for every page of the website, the text its Listen player would read
(block by block) and the fingerprint of that text. A recording is the file a/<fingerprint>.mp3, and index.json
lists the recordings. The player on the website looks its own fingerprint up in index.json.

The voice is Kokoro v1.0 (an open model, Apache 2.0 licence), voice "bm_george": British English, male.
Words are turned into sounds by misaki, the pronunciation library that model was trained with, after the rules in
tidy() and the corrections in tools/pronounce.json have been applied.

Each page also gets a "making" mark: a short code worked out from the exact sounds the voice will be asked to say
and from the settings below. Correct one word in pronounce.json and only the pages that contain that word get a
new mark, so only those are recorded again.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
import warnings

warnings.filterwarnings('ignore')
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------------------------------------------
# Settings. Changing any of them gives every page a new making mark, so every page is recorded again.

VOICE = 'bm_george'        # a Kokoro v1.0 voice: b = British English, m = male
SPEED = 1.0
RATE = 24000               # samples a second: what the model produces
BITRATE = 48               # MP3, one channel, kilobits a second (about 21 MB for an hour)
GAIN_DB = 3.6              # one fixed lift for this voice, to about -18 LUFS. No automatic levelling.
CEILING = 0.84             # the loudest a sample may be (about -1.5 dB below full scale)
RECIPE = 1                 # raise by one to record every page again for a reason not covered above

# Seconds of silence.
PAUSE = {'start': 0.25, 'after_title': 0.9, 'before_heading': 1.0, 'after_heading': 0.55, 'after_label': 0.35,
         'item': 0.5, 'paragraph': 0.62, 'sentence': 0.3, 'end': 0.6}

# The model reads best when it is given 100 to 200 sounds at a time. More than about 400 and it starts to rush.
BEST = 230
MOST = 400

SHARD = 55000              # characters of text one machine records in one run (about an hour of sound)
SHARDS = 20                # the most machines used at once


# ---------------------------------------------------------------------------------------------------------------
# 1. From text to the words the voice should say

NUMBER = r'\d+(?:,\d{3})*(?:\.\d+)?'
SIZE = r'(?:\s(?:thousand|million|billion|trillion))?'
ROMAN = {'I': '1', 'II': '2', 'III': '3', 'IV': '4', 'V': '5', 'VI': '6', 'VII': '7', 'VIII': '8', 'IX': '9', 'X': '10'}
PARTS = {2: 'half', 3: 'third', 4: 'quarter', 5: 'fifth', 6: 'sixth', 7: 'seventh', 8: 'eighth', 9: 'ninth'}
ENDINGS = {'com': 'com', 'ca': 'C A', 'org': 'org', 'net': 'net', 'gov': 'gov', 'io': 'I O', 'co': 'co'}


def _clock(match):
    hour, minute, half = match.group(1), int(match.group(2)), (match.group(3) or '').strip()
    if half:                                        # "9:00 am" is "9 am", "9:30 am" is "9 30 am"
        return hour + ('' if minute == 0 else ' ' + ('oh ' if minute < 10 else '') + str(minute)) + ' ' + half
    if minute == 0:                                 # a mark in a talk: "0:00" is "0", "1:05" is "1 oh 5"
        return hour
    return hour + ' ' + ('oh ' if minute < 10 else '') + str(minute)


def _fraction(match):
    top, bottom = int(match.group(1)), int(match.group(2))
    if top == 1 and bottom in PARTS:
        return 'one ' + PARTS[bottom]
    return str(top) + ' over ' + str(bottom)


def tidy(text):
    """Rewrite the few things the pronunciation library reads badly. No word of the essay is changed:
    only how a sign, a number or an abbreviation is spelled out for the voice."""
    text = text.replace('\u2019', "'").replace('\u2018', "'")
    # money that names its country: "US$220,365" -> "220,365 US dollars", "CAD 132,300" -> "132,300 Canadian dollars"
    text = re.sub(r'US\$\s?(' + NUMBER + ')(' + SIZE + ')', r'\1\2 US dollars', text)
    text = re.sub(r'\$(' + NUMBER + ')(' + SIZE + r')\sUSD\b', r'\1\2 US dollars', text)
    text = re.sub(r'(?:\bCAD\s?|\bCA?\$\s?)(' + NUMBER + ')(' + SIZE + ')', r'\1\2 Canadian dollars', text)
    # "4-5", "4.00%-4.25%" and "$250,000-$300,000" written with a dash: "4 to 5"
    text = re.sub(r'(?<=[\d%])\s?[\u2012\u2013\u2014\u2011]\s?(?=[$\u00A3\u20AC]?\d)', ' to ', text)
    text = re.sub(r'(?<![\w.,-])(\d{1,3})-(\d{1,3})(?![\w-])', r'\1 to \2', text)
    # clock times and the minute marks of a talk
    text = re.sub(r'\b(\d{1,2}):(\d\d)\b(\s?[ap]\.?m\b\.?)?', _clock, text)
    # "1/2" and "1/3" (not "24/7" or "50/30/20")
    text = re.sub(r'(?<![\d/.,])(\d)/(\d)(?![\d/])', _fraction, text)
    # "Part II", "World War II"
    text = re.sub(r'\b(Part|Chapter|Book|Volume|Section|Phase|Act|Stage|Tier|World War|Basel) (I{1,3}|IV|V|VI{1,3}|IX|X)\b',
                  lambda m: m.group(1) + ' ' + ROMAN[m.group(2)], text)
    # "401(k)"
    text = re.sub(r'\b401\(k\)', 'four oh one k', text)
    # web addresses: "canada.ca" -> "canada dot C A"
    text = re.sub(r'\b([A-Za-z][A-Za-z0-9-]*)\.(com|ca|org|net|gov|io|co)\b(?!\.[A-Za-z])',
                  lambda m: m.group(1) + ' dot ' + ENDINGS[m.group(2)], text)
    return text


class Words:
    """tools/pronounce.json: how to say names and terms the pronunciation library gets wrong.
    "/.../" is the exact sounds. Anything else is a plain respelling."""

    def __init__(self, path=None):
        table = json.load(open(path or os.path.join(HERE, 'pronounce.json'), encoding='utf-8'))
        self.table = {}
        for word, how in table.get('words', {}).items():
            self.table[word] = how
            if word == word.lower() and word[:1].isalpha():           # "sukuk" also covers "Sukuk"
                self.table.setdefault(word[0].upper() + word[1:], how)
        keys = sorted(self.table, key=len, reverse=True)
        # the word, and with it a possessive ending if there is one ("Keynes's", "Keynes'")
        self.find = re.compile(r'(?<![A-Za-z0-9_\[/])(' + '|'.join(re.escape(k) for k in keys) + r")('s|'(?![A-Za-z]))?(?![A-Za-z0-9_\]])") if keys else None

    def apply(self, text):
        if not self.find:
            return text

        def swap(match):
            word, owner = match.group(1), match.group(2) or ''
            how = self.table[word]
            if not (how.startswith('/') and how.endswith('/') and len(how) > 2):
                return how + owner                                    # a plain respelling
            sounds = how[1:-1]
            if owner:                                                 # "Keynes's" is "kaynz-iz", "Hayek's" is "hy-eks", "Solow's" is "soh-lohz"
                sounds += 'ɪz' if sounds[-1] in 'szʃʒʧʤ' else 's' if sounds[-1] in 'ptkfθ' else 'z'
            return '[' + word + owner + '](/' + sounds + '/)'         # the library's own way of being told the sounds
        return self.find.sub(swap, text)


class Speller:
    """Text in, the sounds for the voice out (British English)."""

    def __init__(self):
        import espeakng_loader
        from phonemizer.backend.espeak.wrapper import EspeakWrapper
        EspeakWrapper.set_library(espeakng_loader.get_library_path())
        EspeakWrapper.set_data_path(espeakng_loader.get_data_path())
        from misaki import en, espeak
        self.fallback = espeak.EspeakFallback(british=True)
        self.g2p = en.G2P(trf=False, british=True, fallback=self.fallback, unk='')
        self.words = Words()

    def prepare(self, text):
        return self.words.apply(tidy(text))

    def sounds(self, text):
        try:
            phonemes, _ = self.g2p(self.prepare(text))
        except Exception:                                            # a sentence the library cannot take: say it plainly
            import phonemizer
            phonemes = phonemizer.phonemize(tidy(text), 'en-gb', preserve_punctuation=True, with_stress=True)
        return re.sub(r'\s+', ' ', phonemes).strip()


SHORT = re.compile(r'(?:^|[\s(\u201C"])(?:[A-Z]|[A-Za-z]\.[A-Za-z]|Mr|Mrs|Ms|Dr|Prof|St|vs|No|Fig|Inc|Ltd|Co|Jr|Sr|e\.g|i\.e)\.$')


def sentences(text):
    """Whole sentences. "The U.S. Bureau" and "Linda Y. Yueh" are not two sentences each."""
    out, start = [], 0
    for match in re.finditer(r'[.!?\u2026]+["\'\u201D\u2019)\]]*(?=\s+|$)', text):
        piece = text[start:match.end()].strip()
        rest = text[match.end():].lstrip()
        if SHORT.search(piece) or (rest and rest[0].islower()):
            continue
        if piece:
            out.append(piece)
        start = match.end()
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def clauses(text):
    """Where a very long sentence can take a breath."""
    return [part for part in re.split(r'(?<=[,;:\u2013\u2014)])\s+', text) if part.strip()]


def pieces(text, speller):
    """One block of text as a list of (words, sounds), each a comfortable amount for the model."""
    units = []
    for sentence in sentences(text):
        sound = speller.sounds(sentence)
        if len(sound) <= MOST:
            units.append((sentence, sound))
            continue
        run_text, run_sound = '', ''
        for clause in clauses(sentence):                              # a sentence too long for one go
            clause_sound = speller.sounds(clause)
            if len(clause_sound) > MOST:                              # no commas at all: cut between words
                words = clause.split(' ')
                size = max(1, len(words) * BEST // max(1, len(clause_sound)))
                if run_sound:
                    units.append((run_text, run_sound)); run_text, run_sound = '', ''
                for at in range(0, len(words), size):
                    bit = ' '.join(words[at:at + size])
                    units.append((bit, speller.sounds(bit)))
                continue
            if run_sound and len(run_sound) + 1 + len(clause_sound) > BEST:
                units.append((run_text, run_sound)); run_text, run_sound = '', ''
            run_text = (run_text + ' ' + clause).strip()
            run_sound = (run_sound + ' ' + clause_sound).strip()
        if run_sound:
            units.append((run_text, run_sound))
    made, text_now, sound_now = [], '', ''
    for words, sound in units:                                       # short neighbours go together
        if sound_now and len(sound_now) + 1 + len(sound) > BEST:
            made.append((text_now, sound_now)); text_now, sound_now = '', ''
        text_now = (text_now + ' ' + words).strip()
        sound_now = (sound_now + ' ' + sound).strip()
    if sound_now:
        made.append((text_now, sound_now))
    return [(t, s) for t, s in made if s]


def gap(before, kind):
    """Seconds of silence between two blocks."""
    if kind == 'h':
        return PAUSE['before_heading']
    if before == 't':
        return PAUSE['after_title']
    if before == 'h':
        return PAUSE['after_heading']
    if before == 'l':
        return PAUSE['after_label']
    if kind == 'i' or before == 'i':
        return PAUSE['item']
    return PAUSE['paragraph']


def spell_page(blocks, speller):
    """A page as the voice will be asked to say it: [[kind, [sounds, ...]], ...]."""
    return [[kind, [sound for _, sound in pieces(text, speller)]] for kind, text in blocks]


def mark(spelled):
    """The making mark of a page: eight hex digits that change when anything the voice is asked to do changes."""
    recipe = [RECIPE, VOICE, SPEED, RATE, BITRATE, GAIN_DB, CEILING, sorted(PAUSE.items()), spelled]
    return hashlib.sha1(json.dumps(recipe, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:8]


# ---------------------------------------------------------------------------------------------------------------
# 2. From sounds to an MP3

class Voice:
    def __init__(self, model=None, voices=None):
        from kokoro_onnx import Kokoro
        model = model or os.environ.get('KOKORO_MODEL') or os.path.join(HERE, '..', 'models', 'kokoro-v1.0.onnx')
        voices = voices or os.environ.get('KOKORO_VOICES') or os.path.join(HERE, '..', 'models', 'voices-v1.0.bin')
        self.kokoro = Kokoro(model, voices)
        self.odd = []                                                 # passages whose length looked wrong

    def speak(self, sound, words=''):
        import numpy as np
        samples, _ = self.kokoro.create(sound, voice=VOICE, speed=SPEED, is_phonemes=True, trim=True)
        samples = np.asarray(samples, dtype=np.float32)
        spoken = len([c for c in sound if c not in ' .,;:!?\u2014\u2026"()\u201C\u201D'])
        each = len(samples) / RATE / max(1, spoken)                   # seconds for one sound: about 0.06 for this voice
        if spoken >= 12 and not 0.03 <= each <= 0.2:
            self.odd.append({'words': words[:120], 'sounds': spoken, 'seconds': round(len(samples) / RATE, 2)})
        return samples

    def page(self, blocks, speller):
        """The whole page as one run of samples, with the pauses in place."""
        import numpy as np
        quiet = lambda seconds: np.zeros(int(seconds * RATE), dtype=np.float32)
        parts, before = [quiet(PAUSE['start'])], None
        for kind, text in blocks:
            bits = pieces(text, speller)
            if not bits:
                continue
            if before is not None:
                parts.append(quiet(gap(before, kind)))
            for number, (words, sound) in enumerate(bits):
                if number:
                    parts.append(quiet(PAUSE['sentence']))
                parts.append(self.speak(sound, words))
            before = kind
        parts.append(quiet(PAUSE['end']))
        return np.concatenate(parts)


def level(samples):
    """One fixed lift, then pull down the few peaks that would go over the ceiling (smoothly, 5 ms in, 50 ms out)."""
    import numpy as np
    loud = samples * (10 ** (GAIN_DB / 20))
    over = np.flatnonzero(np.abs(loud) > CEILING)
    if not len(over):
        return loud
    gain = np.ones(len(loud), dtype=np.float32)
    lead, tail = int(0.005 * RATE), int(0.05 * RATE)
    breaks = np.flatnonzero(np.diff(over) > tail)
    starts = np.concatenate(([over[0]], over[breaks + 1]))
    ends = np.concatenate((over[breaks], [over[-1]]))
    for first, last in zip(starts, ends):
        depth = CEILING / float(np.abs(loud[first:last + 1]).max())
        a, b = max(0, first - lead), min(len(loud), last + 1 + tail)
        shape = np.full(b - a, depth, dtype=np.float32)
        ramp_in = first - a
        if ramp_in > 0:
            shape[:ramp_in] = 1 - (1 - depth) * (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, ramp_in, endpoint=False)))
        ramp_out = b - (last + 1)
        if ramp_out > 0:
            shape[-ramp_out:] = depth + (1 - depth) * (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, ramp_out, endpoint=False)))
        gain[a:b] = np.minimum(gain[a:b], shape)
    return np.clip(loud * gain, -CEILING, CEILING)


def write_mp3(samples, path):
    import lameenc
    import numpy as np
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(BITRATE)
    encoder.set_in_sample_rate(RATE)
    encoder.set_channels(1)
    encoder.set_quality(2)                                            # 2 is LAME's high quality setting
    try:
        encoder.silence()
    except AttributeError:
        pass
    data = encoder.encode((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes()) + encoder.flush()
    with open(path, 'wb') as out:
        out.write(data)
    return len(data)


# ---------------------------------------------------------------------------------------------------------------
# 3. The steps of a run

def load(path, default):
    try:
        return json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError):
        return default


def step_plan(args):
    script = load(args.script, None)
    if not script or not script.get('pages'):
        sys.exit('no pages in ' + args.script)
    files = load(args.index, {}).get('files', {}) if args.index else {}
    speller = Speller()
    pages, waiting = {}, []
    for page in script['pages']:
        making = mark(spell_page(page['blocks'], speller))
        pages[page['fingerprint']] = {'page': page['page'], 'g': making, 'characters': page['characters']}
        have = files.get(page['fingerprint'])
        if args.again or not have or have.get('g') != making:
            waiting.append(page['fingerprint'])
    waiting.sort(key=lambda fp: -pages[fp]['characters'])
    amount = sum(pages[fp]['characters'] for fp in waiting)
    count = max(1, min(SHARDS, -(-amount // SHARD))) if waiting else 0
    shards = [[] for _ in range(count)]
    sizes = [0] * count
    for fp in waiting:                                                # the biggest first, each to the emptiest machine
        slot = sizes.index(min(sizes))
        shards[slot].append(fp)
        sizes[slot] += pages[fp]['characters']
    stale = sorted(fp for fp in files if fp not in pages)
    json.dump({'pages': pages, 'waiting': waiting, 'shards': shards, 'stale': stale}, open(args.out, 'w', encoding='utf-8'), indent=1)
    print(f'{len(pages)} pages on the website, {len(pages) - len(waiting)} already recorded, {len(waiting)} to record '
          f'({amount:,} characters, on {count} machine{"s" if count != 1 else ""}), {len(stale)} old recordings to remove')
    for fp in waiting[:200]:
        print('  to record:', pages[fp]['page'])
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
            out.write(f'count={len(waiting)}\nstale={len(stale)}\nshards={json.dumps(list(range(count)))}\n')


def step_make(args):
    script = {page['fingerprint']: page for page in load(args.script, {}).get('pages', [])}
    plan = load(args.plan, {})
    mine = plan.get('shards', [[]])[args.shard] if args.shard < len(plan.get('shards', [])) else []
    os.makedirs(os.path.join(args.out, 'a'), exist_ok=True)
    speller, voice = Speller(), Voice()
    done, failed, started = {}, {}, time.time()
    for number, fp in enumerate(mine, 1):
        page = script.get(fp)
        if not page:
            continue
        began = time.time()
        try:
            voice.odd = []
            samples = level(voice.page(page['blocks'], speller))
            size = write_mp3(samples, os.path.join(args.out, 'a', fp + '.mp3'))
            seconds = round(len(samples) / RATE, 1)
            done[fp] = {'s': seconds, 'g': plan['pages'][fp]['g'], 'p': page['page']}
            note = f' ({len(voice.odd)} passages with an unusual length: {json.dumps(voice.odd[:3], ensure_ascii=False)})' if voice.odd else ''
            print(f'[{number}/{len(mine)}] {page["page"]}: {seconds / 60:.1f} min of sound, {size / 1e6:.1f} MB, made in {(time.time() - began) / 60:.1f} min{note}', flush=True)
        except Exception as error:                                    # one bad page must not stop the others
            failed[fp] = {'p': page['page'], 'why': repr(error)[:300]}
            print(f'[{number}/{len(mine)}] {page["page"]}: FAILED {error!r}', flush=True)
    json.dump({'done': done, 'failed': failed}, open(os.path.join(args.out, f'part-{args.shard}.json'), 'w', encoding='utf-8'), indent=1)
    total = sum(entry['s'] for entry in done.values())
    print(f'machine {args.shard}: {len(done)} recorded ({total / 3600:.2f} hours of sound) in {(time.time() - started) / 60:.0f} min, {len(failed)} failed')


def step_gather(args):
    script = {page['fingerprint']: page for page in load(args.script, {}).get('pages', [])}
    if not script:
        sys.exit('no pages in ' + args.script + ': nothing is changed')
    index_path = os.path.join(args.site, 'index.json')
    index = load(index_path, {})
    files = index.get('files', {})
    before = json.dumps(files, sort_keys=True)
    os.makedirs(os.path.join(args.site, 'a'), exist_ok=True)
    added, problems = 0, {}
    for name in sorted(os.listdir(args.parts)) if os.path.isdir(args.parts) else []:
        if not re.fullmatch(r'part-\d+\.json', name):
            continue
        part = load(os.path.join(args.parts, name), {})
        problems.update(part.get('failed', {}))
        for fp, entry in part.get('done', {}).items():
            source = os.path.join(args.parts, 'a', fp + '.mp3')
            if fp in script and os.path.isfile(source) and os.path.getsize(source) > 1000:
                shutil.copyfile(source, os.path.join(args.site, 'a', fp + '.mp3'))
                files[fp] = entry
                added += 1
    removed = 0
    for fp in [fp for fp in files if fp not in script]:              # the page was edited or taken down
        del files[fp]
        removed += 1
    for name in os.listdir(os.path.join(args.site, 'a')):
        if name.endswith('.mp3') and name[:-4] not in files:
            os.remove(os.path.join(args.site, 'a', name))
    for fp in [fp for fp in files if not os.path.isfile(os.path.join(args.site, 'a', fp + '.mp3'))]:
        del files[fp]                                                # listed but missing: never promise a file that is not there
    for fp, entry in files.items():                                  # keep each recording's page name up to date
        entry['p'] = script[fp]['page']
    changed = json.dumps(files, sort_keys=True) != before
    hours = sum(entry['s'] for entry in files.values()) / 3600
    # The stamp says which state of the website this list answers. The hourly check does nothing while the stamp
    # still matches. If some pages could not be recorded, the stamp is marked so that the next check tries once more.
    stamp = args.stamp or index.get('site', '')
    if args.stamp and (problems or len(files) < len(script)) and index.get('site') != args.stamp + '-again':
        stamp = args.stamp + '-again'
    index = {'version': 1, 'about': 'Recordings of the essays on immigranteconomist.com. files: text fingerprint -> s (seconds), g (making mark), p (page).',
             'voice': 'George (Kokoro v1.0, bm_george)', 'updated': index.get('updated', '') if not changed else time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
             'site': stamp, 'problems': problems, 'files': dict(sorted(files.items(), key=lambda kv: kv[1]['p']))}
    json.dump(index, open(index_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
    open(os.path.join(args.site, '.nojekyll'), 'w').close()
    with open(os.path.join(args.site, 'index.html'), 'w', encoding='utf-8') as page:
        page.write('<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex"><title>Essay recordings</title>'
                   '<p>These are the recordings played by the Listen button on <a href="https://immigranteconomist.com/">immigranteconomist.com</a>. '
                   'There is nothing to browse here.</p>\n')
    missing = len(script) - len(files)
    print(f'{added} recordings added, {removed} removed. Now {len(files)} of {len(script)} pages have a recording: {hours:.1f} hours of sound. '
          f'{missing} still to record. {len(problems)} failed this time.')
    for fp, problem in problems.items():
        print('  failed:', problem.get('p'), problem.get('why'))
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
            out.write(f'summary=Recordings: {len(files)} pages, {hours:.1f} hours\n')


def step_say(args):
    speller = Speller()
    for text in args.text:
        print('written :', text)
        print('prepared:', speller.prepare(text))
        for words, sound in pieces(text, speller):
            print('sounds  :', sound)
    if args.mp3:
        import numpy as np
        voice = Voice()
        samples = level(voice.page([['p', text] for text in args.text], speller))
        write_mp3(samples, args.mp3)
        print(f'{args.mp3}: {len(samples) / RATE:.1f} seconds')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    steps = parser.add_subparsers(dest='step', required=True)
    plan = steps.add_parser('plan'); plan.add_argument('--script', required=True); plan.add_argument('--index'); plan.add_argument('--out', required=True); plan.add_argument('--again', action='store_true')
    make = steps.add_parser('make'); make.add_argument('--script', required=True); make.add_argument('--plan', required=True); make.add_argument('--shard', type=int, default=0); make.add_argument('--out', required=True)
    gather = steps.add_parser('gather'); gather.add_argument('--script', required=True); gather.add_argument('--plan', required=True); gather.add_argument('--parts', required=True); gather.add_argument('--site', required=True); gather.add_argument('--stamp', default='')
    say = steps.add_parser('say'); say.add_argument('text', nargs='+'); say.add_argument('--mp3')
    args = parser.parse_args()
    {'plan': step_plan, 'make': step_make, 'gather': step_gather, 'say': step_say}[args.step](args)


if __name__ == '__main__':
    main()
