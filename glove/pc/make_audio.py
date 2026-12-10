"""Заранее записанная озвучка: все предложения, которые умеет строить перчатка, и каждое слово отдельно.
Нужен интернет только для этого шага. На защите программа работает без интернета.

  python make_audio.py                              # женский голос (Айгүл)
  python make_audio.py --voice kk-KZ-DauletNeural   # мужской голос
  python make_audio.py --force                      # перезаписать всё

Создаёт:
  audio/sentences.json   предложение -> файл
  audio/words.json       слово -> файл (запасная пословная озвучка)
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

import grammar as G

AUDIO = Path(__file__).resolve().parent / "audio"


def fname(prefix, text):
    return f"{prefix}_{hashlib.md5(text.encode('utf-8')).hexdigest()[:10]}.mp3"


async def one(text, path, voice, sem):
    import edge_tts
    async with sem:
        for attempt in range(3):
            try:
                await edge_tts.Communicate(text, voice).save(str(path))
                return True
            except Exception as e:
                err = e
                await asyncio.sleep(1 + attempt)
        print("  ✗", text, repr(err))
        return False


async def run(voice, force):
    AUDIO.mkdir(exist_ok=True)
    sentences = sorted(set(G.phrasebook()) | {t for _, t in G.DEMO})
    words = sorted({w for s in sentences for w in G.split_words(s)})
    jobs, s_idx, w_idx = [], {}, {}
    for text in sentences:
        f = fname("s", text)
        s_idx[text] = f
        jobs.append((text, f))
    for w in words:
        f = fname("w", w)
        w_idx[w] = f
        jobs.append((w + ".", f))
    sem = asyncio.Semaphore(6)
    todo = [(t, f) for t, f in jobs if force or not (AUDIO / f).exists()]
    print(f"Предложений {len(sentences)}, слов {len(words)}; нужно записать {len(todo)} файлов")
    res = await asyncio.gather(*(one(t, AUDIO / f, voice, sem) for t, f in todo))
    (AUDIO / "sentences.json").write_text(json.dumps(s_idx, ensure_ascii=False, indent=1), encoding="utf-8")
    (AUDIO / "words.json").write_text(json.dumps(w_idx, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = len(res) - sum(res)
    print("Готово" if not bad else f"Готово, но {bad} файлов не записались — запусти ещё раз")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", default="kk-KZ-AigulNeural")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    asyncio.run(run(a.voice, a.force))
