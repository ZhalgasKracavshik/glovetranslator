"""Быстрая проверка перчатки: насколько меняется каждый флекс от ладони к кулаку,
и отвечают ли оба MPU.
  python check.py --port COM5
"""
import argparse, time
import numpy as np
import common as C


def grab(g, sec, text):
    print(f"\n>>> {text}")
    for k in (3, 2, 1):
        print(f"   {k}...", end="", flush=True); time.sleep(1)
    print("  держи!")
    g.ser.reset_input_buffer() if not g.fake else None
    rows, t0 = [], time.time()
    while time.time() - t0 < sec:
        _, v = g.read()
        rows.append(v)
    return np.array(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--fake", action="store_true")
    a = ap.parse_args()
    g = C.Glove(a.port, fake=a.fake)

    st = grab(g, 5, "Положи руку на стол и НЕ двигайся (проверка шума)")
    op = grab(g, 3, "Раскрой ладонь, пальцы прямо")
    fi = grab(g, 3, "Сожми кулак")

    o = np.nanmedian(op[:, :5], axis=0)
    f = np.nanmedian(fi[:, :5], axis=0)
    print("\nПалец          ладонь, В   кулак, В   разница, мВ")
    for i, name in enumerate(C.FINGERS):
        d = (f[i] - o[i]) * 1000
        mark = "  <-- мало!" if abs(d) < 15 else ""
        print(f"{name:14s} {o[i]:9.3f} {f[i]:10.3f} {d:+11.0f}{mark}")

    print("\nШум в покое (стандартное отклонение за 5 с):")
    print(f"  кадров получено: {len(st)} из ~{5*C.FS}")
    for i, name in enumerate(C.FINGERS):
        print(f"  {name:14s} {np.nanstd(st[:, i])*1000:6.2f} мВ")
    for nm, a0 in (("ладонь", 5), ("предплечье", 11)):
        blk = st[:, a0:a0 + 6]
        if np.isfinite(blk).all():
            acc = np.nanstd(blk[:, :3], axis=0).max()
            gyr = np.nanstd(blk[:, 3:], axis=0).max()
            g0 = np.linalg.norm(np.nanmean(blk[:, :3], axis=0))
            print(f"  MPU {nm:10s} акселерометр {acc:.4f} g (|g| = {g0:.3f}),  гироскоп {gyr:.2f} °/с")
    print("  Норма: флексы < 1 мВ, акселерометр < 0.01 g, |g| ≈ 1.0, гироскоп < 1 °/с")

    allv = np.vstack([op, fi])
    for nm, sl in (("MPU ладонь", slice(5, 11)), ("MPU предплечье", slice(11, 17))):
        ok = np.isfinite(allv[:, sl]).all()
        print(f"{nm}: {'есть' if ok else 'НЕТ (nan) — не отвечает'}")
    print("\nНорма: у всех пальцев разница одного знака и не меньше ~15 мВ (шум около 0,1 мВ).")


if __name__ == "__main__":
    main()
