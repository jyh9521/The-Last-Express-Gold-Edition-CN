#!/usr/bin/env python3
"""Turn transcripts (build/voice/asr.json) into subtitle cues and the 'voice' catalog.

Cue timing goes to locales/zh-CN/voice-cues.json (committed, no text). The English
transcript is only kept in build/catalog/voice.json as the translation source.
An existing cue file is kept unless --rebuild-cues is given, because cues are edited
by hand during translation; transcripts are matched to it by time overlap.

Timing unit: 1/30 s from the start of the sound, as in the game's SBE files.
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tlecn import common  # noqa: E402

VOICE_DIR = common.BUILD_DIR / 'voice'
CUES = common.LOCALE_DIR / 'voice-cues.json'
CUE_SCHEMA = 'tle-voice-cues-1'
TICKS = 30
MAX_CHARS = 84        # English characters per cue (about two Chinese lines)
MAX_SECONDS = 6.5
GAP_SPLIT = 1.5       # silence inside a segment that always starts a new cue
LEAD, TAIL = 0.10, 0.35
MIN_TICKS = 24        # shortest cue shown (0.8 s)
NOISE = re.compile(r"^[\W_]*$|thanks for watching|subtitles by|please subscribe|^(thank you|you|bye)[.!]?$", re.I)
ABBREV = re.compile(r"\b(Mr|Mrs|Dr|St|Mme|Mlle|M)\.$")


ENGLISH = re.compile(r"\b(the|you|your|i|i'm|is|are|a|an|to|of|me|my|what|who|it|not|no|yes|please|"
                     r"have|do|don't|this|that|we|he|she|in|on|for|with|be|can|will|sir|madam|mister)\b", re.I)
LATIN = re.compile(r"^[\x20-\x7e\u00c0-\u024f\u2018-\u201d\u2026]+$")   # "Fräulein", "appétit" are in English lines


def is_english(text, language):
    if not LATIN.match(text):
        return False
    return language == 'en' or bool(ENGLISH.search(text))


LOOSE = False    # --fill-gaps: keep speech in any language (the new cues are reviewed by hand)


def keep_segment(seg, language='en', forced=None):
    if NOISE.search(seg['text']):
        return False
    if not forced and not LOOSE and not is_english(seg['text'], language):
        return False
    return not (seg['no_speech'] > 0.6 and seg['logprob'] < -0.7)


def words_of(rec):
    return [w[:3] for seg in rec['segments'] if keep_segment(seg, rec['language'], rec.get('forced'))
            for w in seg['words']]


def ends_sentence(text):
    text = text.rstrip('"\' ')
    return text.endswith(('.', '?', '!')) and not ABBREV.search(text)


def split_words(words):
    """Split one segment's words into cue-sized chunks, preferring punctuation."""
    chunks, cur = [], []
    for w in words:
        if cur:
            text = ''.join(x[2] for x in cur)
            too_long = len(text) + len(w[2]) > MAX_CHARS or w[1] - cur[0][0] > MAX_SECONDS
            if w[0] - cur[-1][1] > GAP_SPLIT:
                chunks.append(cur)
                cur = []
            elif too_long:
                cut = 0
                for i in range(len(cur) - 1, 0, -1):
                    t = ''.join(x[2] for x in cur[:i]).rstrip()
                    if ends_sentence(t) or t.endswith((',', ';', ':')):
                        if len(t) >= 20:
                            cut = i
                            break
                if cut:
                    chunks.append(cur[:cut])
                    cur = cur[cut:]
                else:
                    chunks.append(cur)
                    cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


COVER_MARGIN = 6      # ticks kept clear around the game's own cues


def in_covered(t, covered):
    return any(a - COVER_MARGIN <= t * TICKS <= b + COVER_MARGIN for a, b in covered)


def make_cues(rec, covered=()):
    cues = []
    for seg in rec['segments']:
        if not keep_segment(seg, rec['language'], rec.get('forced')) or not seg['words']:
            continue
        words = [w for w in seg['words'] if not in_covered((w[0] + w[1]) / 2, covered)]
        if not words:
            continue
        for chunk in split_words(words):
            text = ''.join(w[2] for w in chunk).strip()
            if text and not NOISE.search(text):
                cues.append([chunk[0][0], chunk[-1][1], text])
    out = []
    dur = rec['duration']
    for i, (start, end, text) in enumerate(cues):
        a = max(0.0, start - LEAD)
        b = min(end + TAIL, dur + 0.2)
        if i + 1 < len(cues):
            b = min(b, cues[i + 1][0] - LEAD)
        ta, tb = round(a * TICKS), round(b * TICKS)
        if out and ta < out[-1][1]:
            ta = out[-1][1]
        tb = max(tb, ta + MIN_TICKS)
        for ca, cb in covered:       # never overlap the game's own subtitles
            if ta < cb and tb > ca:
                if ta >= ca:
                    ta = cb
                else:
                    tb = ca
        if tb - ta >= MIN_TICKS // 2:
            out.append([ta, tb, text])
    return out


def overlap_text(rec, start, stop):
    """English words of the transcript inside [start, stop] ticks."""
    a, b = start / TICKS, stop / TICKS
    ws = [w for w in words_of(rec) if (w[0] + w[1]) / 2 >= a and (w[0] + w[1]) / 2 <= b]
    return ''.join(w[2] for w in ws).strip()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--rebuild-cues', action='store_true')
    ap.add_argument('--fill-gaps', action='store_true',
                    help='add cues for transcribed speech, in any language, that no cue covers yet; '
                         'they are appended after the existing cues so that IDs stay the same')
    a = ap.parse_args(argv)
    asr = json.loads((VOICE_DIR / 'asr.json').read_text(encoding='utf-8'))
    items = {i['name']: i for i in json.loads((VOICE_DIR / 'list.json').read_text(encoding='utf-8'))}
    if CUES.exists() and not a.rebuild_cues:
        cue_data = json.loads(CUES.read_text(encoding='utf-8'))
        if cue_data.get('schema') != CUE_SCHEMA:
            raise SystemExit(f'{CUES}: unsupported schema')
    else:
        sounds = {}
        for name in sorted(asr):
            rec = asr[name]
            cues = make_cues(rec)
            if cues:
                sounds[name] = {'kind': items[name]['kind'], 'cues': [c[:2] for c in cues]}
        cue_data = {'schema': CUE_SCHEMA, 'track': 'EN', 'unit': '1/30 s', 'sounds': sounds}
    # Non-English speech (voice-foreign.json) is added to an existing cue file once transcribed
    # with its language forced; cues already there are kept.
    added = 0
    for name in sorted(asr):
        rec = asr[name]
        if rec.get('forced') and name not in cue_data['sounds']:
            cues = make_cues(rec)
            if cues:
                cue_data['sounds'][name] = {'kind': items[name]['kind'], 'cues': [c[:2] for c in cues]}
                added += 1
    # Sounds that already have the game's own subtitles get cues only for the speech outside
    # them; build.py merges these cues into the existing SBE file ('merge').
    for name in sorted(asr):
        item = items.get(name)
        if item and 'covered' in item and name not in cue_data['sounds']:
            cues = make_cues(asr[name], item['covered'])
            if cues:
                cue_data['sounds'][name] = {'kind': item['kind'], 'merge': True, 'cues': [c[:2] for c in cues]}
                added += 1
    if a.fill_gaps:
        global LOOSE
        LOOSE = True
        for name in sorted(asr):
            snd, item = cue_data['sounds'].get(name), items.get(name)
            if not snd or not item:
                continue
            for ta, tb, _text in make_cues(asr[name], item.get('covered', ())):
                if not any(min(tb, b) - max(ta, c) > 0.3 * (tb - ta) for c, b in snd['cues']):
                    for c, b in snd['cues']:      # keep clear of the neighbours
                        if c <= ta < b:
                            ta = b
                        if ta < c < tb:
                            tb = c
                    if tb - ta >= MIN_TICKS // 2:
                        snd['cues'].append([ta, tb])
                        added += 1
        LOOSE = False
    cue_data['sounds'] = dict(sorted(cue_data['sounds'].items()))
    if added or a.rebuild_cues or not CUES.exists():
        CUES.write_text(json.dumps(cue_data, indent=1) + '\n', encoding='utf-8', newline='\n')
    fresh = []
    for name, snd in sorted(cue_data['sounds'].items()):
        rec = asr.get(name)
        for i, (start, stop) in enumerate(snd['cues']):
            source = overlap_text(rec, start, stop) if rec else ''
            ctx = f'{snd["kind"].upper()} {name}, {start / TICKS:.1f}-{stop / TICKS:.1f} s'
            fresh.append(common.new_entry(f'voice:{name}:{i + 1:02d}', f'voice:{name}', ctx, 'dialogue',
                                          source))
    total, retired = common.merge('voice', 'asr:' + common.load_manifest()['id'], fresh)
    print(f'PASS: {len(cue_data["sounds"])} sounds, {total} cues; retired IDs: {len(retired)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
