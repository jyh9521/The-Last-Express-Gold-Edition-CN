#!/usr/bin/env python3
"""Transcribe the sounds exported by voice_extract.py with faster-whisper.

Needs a separate environment (not in requirements.txt):
    py -3.12 -m venv build/asr-venv
    build/asr-venv/Scripts/python -m pip install faster-whisper nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
    build/asr-venv/Scripts/python tools/voice_asr.py

Writes build/voice/asr.json; already transcribed sounds are kept, so the run can resume.
With --foreign, the sounds listed in locales/zh-CN/voice-foreign.json are transcribed again
with their language forced (language detection is unreliable on one- or two-word lines); the
record gets a 'forced' field so it is not redone.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VOICE_DIR = ROOT / 'build' / 'voice'
PROMPT = ('Robert Cath, Tyler Whitney, Anna Wolff, Alexei, Tatiana, Count Obolensky, Kronos, '
          'Kahina, August Schmidt, George Abbot, Mahmud, Boutarel, Milos, Vesna, Ivo, Salko, '
          'the Firebird, Constantinople, Orient Express, conductor.')


def cuda_dlls():
    for site in sys.path:
        for d in glob.glob(os.path.join(site, 'nvidia', '*', 'bin')):
            os.add_dll_directory(d)
            os.environ['PATH'] = d + os.pathsep + os.environ['PATH']


def load(path):
    import numpy as np
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '1', '-ar', '16000',
                          '-f', 's16le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--model', default='large-v3')
    ap.add_argument('--device', default='cuda')
    ap.add_argument('--pause', type=float, default=0.0,
                    help='seconds to rest after each sound, to keep power draw down')
    ap.add_argument('--beam', type=int, default=5)
    ap.add_argument('--foreign', action='store_true',
                    help='re-transcribe the non-English sounds with their language forced')
    a = ap.parse_args(argv)
    cuda_dlls()
    from faster_whisper import WhisperModel
    items = json.loads((VOICE_DIR / 'list.json').read_text(encoding='utf-8'))
    out_path = VOICE_DIR / 'asr.json'
    done = json.loads(out_path.read_text(encoding='utf-8')) if out_path.exists() else {}
    model = WhisperModel(a.model, device=a.device, compute_type='float16' if a.device == 'cuda' else 'int8')
    forced = {}
    if a.foreign:
        forced = json.loads((ROOT / 'locales' / 'zh-CN' / 'voice-foreign.json')
                            .read_text(encoding='utf-8'))['sounds']
        items = [i for i in items if i['name'] in forced]
    for n, item in enumerate(items):
        lang = forced.get(item['name'])
        if item['name'] in done and (not lang or done[item['name']].get('forced') == lang):
            continue
        pcm = load(VOICE_DIR / 'audio' / item['file'])
        segs, info = model.transcribe(pcm, beam_size=a.beam, word_timestamps=True, vad_filter=False,
                                      condition_on_previous_text=False,
                                      initial_prompt=None if lang else PROMPT, language=lang)
        segs = list(segs)
        done[item['name']] = {
            'language': info.language, 'probability': round(info.language_probability, 3),
            'duration': round(len(pcm) / 16000, 3),
            'segments': [{'start': s.start, 'end': s.end, 'text': s.text.strip(),
                          'no_speech': round(s.no_speech_prob, 3), 'logprob': round(s.avg_logprob, 3),
                          'words': [[w.start, w.end, w.word, round(w.probability, 3)] for w in (s.words or [])]}
                         for s in segs]}
        if lang:
            done[item['name']]['forced'] = lang
        if n % 20 == 0:
            out_path.write_text(json.dumps(done, ensure_ascii=False), encoding='utf-8')
            print(f'{n + 1}/{len(items)}', flush=True)
        if a.pause:
            time.sleep(a.pause)
    out_path.write_text(json.dumps(done, ensure_ascii=False), encoding='utf-8')
    print(f'PASS: {len(done)} transcribed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
