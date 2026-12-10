"""Запись жестов в набор данных.

  python record.py --port COM5 --who P01            # ты, 10 повторов каждого жеста
  python record.py --port COM5 --who P02 --reps 5   # другой человек
  python record.py --fake --who TEST                # проверка без перчатки

Структура (готова для публикации, например на Zenodo):
  dataset/P01/S01/meta.json           кто, когда, калибровка, каналы
  dataset/P01/S01/<жест>/<nn>.csv     2 с, 50 Гц, 17 каналов (сырые вольты и IMU)
"""
import argparse
import datetime as dt
import random
import sys
import time
import zlib
from pathlib import Path

import numpy as np

import common as C


def load_gestures(path):
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [s.strip() for s in line.split("|")]
        key, word = parts[0], parts[1]
        HINTS[key] = parts[2] if len(parts) > 2 else ""
        out.append((key, word))
    return out


HINTS = {}


def countdown(text):
    for k in (3, 2, 1):
        print(f"\r  {text}  через {k}…   ", end="", flush=True)
        time.sleep(0.6)
    print(f"\r  {text}  >>> ПОКАЗЫВАЙ <<<          ", end="", flush=True)


def save_csv(path, x):
    header = "t," + ",".join(C.CH_NAMES)
    t = np.arange(len(x)) / C.FS
    np.savetxt(path, np.column_stack([t, x]), delimiter=",", header=header,
               comments="", fmt="%.4f")


def fake_pose(key):
    rnd = random.Random(zlib.crc32(key.encode()))
    return [0.0] * 5 if key == "rest" else [rnd.random() for _ in range(5)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", help="COM-порт перчатки, например COM5")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--who", required=True, help="код человека: P01, P02… (без имён)")
    ap.add_argument("--hand", default="right")
    ap.add_argument("--reps", type=int, default=10)
    ap.add_argument("--gestures", default="gestures.txt")
    ap.add_argument("--out", default="dataset")
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    if not a.fake and not a.port:
        sys.exit("Укажи --port COM5 (номер порта как в Arduino IDE) или --fake")

    gestures = load_gestures(a.gestures)
    empty = [w for k, w in gestures if not HINTS.get(k) or "ВПИШИ" in HINTS[k]]
    if empty:
        sys.exit(f"Сначала открой {a.gestures} в Блокноте и опиши, как показываешь: "
                 + ", ".join(empty) + "\n(после второго | в строке этого жеста)")
    print("\nШПАРГАЛКА — так показываем в этой записи:")
    for k, w in gestures:
        print(f"  {w:12s} — {HINTS[k]}")
    input("\nПрочитал? Нажми Enter…")
    who_dir = Path(a.out) / a.who
    who_dir.mkdir(parents=True, exist_ok=True)
    nums = [int(p.name[1:]) for p in who_dir.glob("S*") if p.is_dir() and p.name[1:].isdigit()]
    sess = f"S{max(nums, default=0) + 1:02d}"
    sdir = who_dir / sess
    sdir.mkdir()
    g = C.Glove(a.port, a.fake)

    print(f"\nСессия {a.who}/{sess}. Сначала калибровка (6 секунд).")
    input("  Надень перчатку, раскрой ладонь, пальцы прямо, и нажми Enter…")
    if a.fake: g.set_fake_pose([0] * 5)
    open_hand = g.grab(3)
    input("  Теперь сожми кулак и нажми Enter…")
    if a.fake: g.set_fake_pose([1] * 5)
    fist = g.grab(3)
    calib = C.make_calib(open_hand, fist)
    present = C.channels_present(np.vstack([open_hand, fist]))
    print("  Сгиб, В (прямо → кулак):")
    for i, name in enumerate(C.FINGERS):
        o, f = calib["open"][i], calib["fist"][i]
        warn = "   <-- почти не меняется, проверь флекс!" if abs(f - o) < 0.02 else ""
        print(f"    {name:12s} {o:.3f} → {f:.3f}  (Δ {f - o:+.3f}){warn}")
    print("  Датчики, которые отвечают:", ", ".join(C.CH_NAMES[j] for j in present))

    meta = {
        "who": a.who, "session": sess, "hand": a.hand,
        "date": dt.datetime.now().isoformat(timespec="seconds"),
        "fs_hz": C.FS, "window_s": C.WIN_S, "channels": C.CH_NAMES,
        "channels_present": [C.CH_NAMES[j] for j in present],
        "units": {"F1-F5": "V, divider 3V3-flex-node-47k-GND",
                  "ax,ay,az": "g", "gx,gy,gz": "deg/s"},
        "firmware": "glove_stream.ino", "calibration": calib,
        "gestures": [{"key": k, "word": w} for k, w in gestures],
        "reps_planned": a.reps, "fake": a.fake, "note": a.note, "recordings": [],
    }
    C.save_json(sdir / "meta.json", meta)

    print(f"\nЗапись: {len(gestures)} жестов × {a.reps} повторов. Порядок перемешан,")
    print("чтобы дрейф флексов не совпадал с каким-то одним жестом.")
    print("Каждый жест: начни из спокойной позы, покажи за 2 секунды, вернись в покой.")
    print("Ctrl+C — остановить, всё уже записанное сохранится.\n")
    try:
        for rep in range(1, a.reps + 1):
            order = gestures[:]
            random.shuffle(order)
            for key, word in order:
                d = sdir / key
                d.mkdir(exist_ok=True)
                if a.fake: g.set_fake_pose(fake_pose(key))
                hint = HINTS.get(key, "")
                if hint:
                    print(f"\n  ({word}: {hint})")
                countdown(f"[{rep}/{a.reps}] {word}")
                g.read()
                x = g.grab(C.WIN_S)
                fn = d / f"{rep:02d}.csv"
                save_csv(fn, x)
                meta["recordings"].append({"gesture": key, "rep": rep, "file": f"{key}/{fn.name}"})
                print("  ✓")
                time.sleep(0.8)
            C.save_json(sdir / "meta.json", meta)
    except KeyboardInterrupt:
        print("\nОстановлено.")
    C.save_json(sdir / "meta.json", meta)
    g.close()
    print(f"\nГотово: {len(meta['recordings'])} записей в {sdir}")


if __name__ == "__main__":
    main()
