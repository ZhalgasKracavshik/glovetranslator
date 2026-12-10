"""Обучение модели и честная оценка точности.

  python train.py                 # всё из папки dataset
  python train.py --fast          # без сравнения моделей (быстрее, если торопишься)
Выдаёт:
  model.joblib                    модель для live.py
  results/report.txt              точность, по жестам, сравнения
  results/confusion.png           матрица ошибок

Что улучшено:
  • аугментация — каждая запись дополнительно «проигрывается» чуть быстрее/медленнее,
    с другим сгибом пальцев и шумом. Так модель меньше путается, когда жест показан
    не точно так же, как при записи (волнение, другая посадка перчатки).
  • сравниваются RandomForest и ExtraTrees, в model.joblib идёт лучшая.
Оценка честная: аугментированные копии попадают ТОЛЬКО в обучающую часть,
проверка всегда на настоящих записях, которых модель не видела.
"""
import argparse
import time
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import LeaveOneGroupOut, StratifiedGroupKFold

import common as C

AUG_COPIES = 3


def load(root):
    sessions = sorted(p.parent for p in Path(root).glob("*/S*/meta.json"))
    if not sessions:
        raise SystemExit(f"В {root} нет записей. Сначала запусти record.py")
    present, recs, words = None, [], {}
    for s in sessions:
        meta = C.load_json(s / "meta.json")
        ch = {C.CH_NAMES.index(n) for n in meta["channels_present"]}
        present = ch if present is None else present & ch
        for r in meta["recordings"]:
            x = np.loadtxt(s / r["file"], delimiter=",", skiprows=1)[:, 1:]
            recs.append({"x": C.apply_calib(x, meta["calibration"]), "g": r["gesture"],
                         "who": meta["who"], "sess": f"{meta['who']}/{meta['session']}"})
        words.update({g["key"]: g["word"] for g in meta["gestures"]})
    return recs, sorted(present), words, len(sessions)


def windows(x):
    """Нарезка 2-секундной записи на окна той длины, что видит live.py."""
    n, w = len(x), C.MODEL_WIN
    if n < w:
        x = np.concatenate([x, np.repeat(x[-1:], w - n, 0)])
        n = w
    return [x[o:o + w] for o in range(0, n - w + 1, C.WIN_HOP)]


def augment(x, rng):
    """Правдоподобная «другая попытка» того же жеста."""
    n = len(x)
    f = rng.uniform(0.85, 1.15)
    m = max(int(round(n / f)), C.MODEL_WIN)
    src = np.linspace(0, n - 1, m)
    y = np.stack([np.interp(src, np.arange(n), x[:, j]) for j in range(x.shape[1])], 1)
    fl = C.FLEX
    y[:, fl] = y[:, fl] * rng.normal(1, 0.08, len(fl)) + rng.normal(0, 0.05, len(fl))
    y[:, fl] += rng.normal(0, 0.01, y[:, fl].shape)
    for base in (5, 11):
        acc, gyr = list(range(base, base + 3)), list(range(base + 3, base + 6))
        y[:, acc] += rng.normal(0, 0.03, 3) + rng.normal(0, 0.01, (m, 3))
        y[:, gyr] = y[:, gyr] * rng.normal(1, 0.1, 3) + rng.normal(0, 2.0, (m, 3))
    return y.astype(np.float32)


def featurize(recs, used, aug):
    """Для каждой записи: признаки окон оригинала и (если aug) аугментированных копий."""
    rng = np.random.default_rng(0)
    orig, extra = [], []
    for r in recs:
        orig.append(np.stack([C.features(w, used) for w in windows(r["x"])]))
        if aug:
            parts = [C.features(w, used) for _ in range(AUG_COPIES)
                     for w in windows(augment(r["x"], rng))]
            extra.append(np.stack(parts))
        else:
            extra.append(np.zeros((0, orig[-1].shape[1]), np.float32))
    return orig, extra


ALGOS = {
    "RandomForest": lambda: RandomForestClassifier(n_estimators=400, random_state=0, n_jobs=-1,
                                                   class_weight="balanced", min_samples_leaf=1),
    "ExtraTrees": lambda: ExtraTreesClassifier(n_estimators=500, random_state=0, n_jobs=-1,
                                               class_weight="balanced", min_samples_leaf=1),
}


def stack(idx, orig, extra, recs, with_extra):
    X, y = [], []
    for i in idx:
        X.append(orig[i]); y += [recs[i]["g"]] * len(orig[i])
        if with_extra and len(extra[i]):
            X.append(extra[i]); y += [recs[i]["g"]] * len(extra[i])
    return np.concatenate(X), np.array(y)


def cv_predict(recs, orig, extra, algo, with_extra, splits):
    """Предсказания для каждого окна каждой записи, когда запись была в проверочной части."""
    pred = [None] * len(recs)
    for tr, te in splits:
        Xtr, ytr = stack(tr, orig, extra, recs, with_extra)
        m = ALGOS[algo]().fit(Xtr, ytr)
        for i in te:
            pred[i] = m.predict(orig[i])
    return pred


def score(recs, pred, idx=None):
    idx = range(len(recs)) if idx is None else idx
    yt, yp, whole = [], [], []
    for i in idx:
        if pred[i] is None:
            continue
        yt += [recs[i]["g"]] * len(pred[i]); yp += list(pred[i])
        whole.append(Counter(pred[i]).most_common(1)[0][0] == recs[i]["g"])
    return accuracy_score(yt, yp), float(np.mean(whole)), yt, yp


def rec_splits(recs):
    y = np.array([r["g"] for r in recs])
    k = min(5, min(Counter(y).values()))
    if k < 2:
        raise SystemExit("Слишком мало повторов: нужно хотя бы 2 на каждый жест.")
    cv = StratifiedGroupKFold(k, shuffle=True, random_state=0)
    idx = np.arange(len(recs))
    return list(cv.split(idx, y, groups=idx)), k


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="dataset")
    ap.add_argument("--fast", action="store_true", help="без сравнения моделей")
    a = ap.parse_args()
    out = Path("results"); out.mkdir(exist_ok=True)
    t0 = time.time()

    recs, used, words, n_sess = load(a.data)
    labels = sorted({r["g"] for r in recs}, key=lambda k: list(words).index(k) if k in words else 99)
    n_win = sum(len(windows(r["x"])) for r in recs)
    lines = [f"Записей: {len(recs)} (окон {C.MODEL_WIN_S} с: {n_win}), жестов: {len(labels)}, "
             f"людей: {len({r['who'] for r in recs})}, сессий: {n_sess}",
             f"Каналы: {', '.join(C.CH_NAMES[j] for j in used)}", ""]
    print(lines[0]); print("Считаю признаки…")
    orig, extra = featurize(recs, used, aug=True)
    splits, k = rec_splits(recs)

    configs = [("RandomForest", False)] if a.fast else \
        [("RandomForest", False), ("RandomForest", True), ("ExtraTrees", True)]
    results = {}
    for algo, aug in configs:
        name = f"{algo}{' + аугментация' if aug else ''}"
        print(f"  проверяю {name} …", flush=True)
        p = cv_predict(recs, orig, extra, algo, aug, splits)
        acc, whole, *_ = score(recs, p)
        results[(algo, aug)] = (acc, whole, p)
        lines.append(f"{name:32s} по окнам {acc*100:5.1f}%   по целому жесту {whole*100:5.1f}%")
    best = max(results, key=lambda c: (round(results[c][0], 3), round(results[c][1], 3), c[1]))
    algo, aug = best
    acc, whole, pred = results[best]
    lines += ["", f"ЛУЧШАЯ: {algo}{' + аугментация' if aug else ''}",
              f"Точность (кросс-валидация по записям, {k} частей, окно {C.MODEL_WIN_S} с): {acc*100:.1f}%",
              f"  по целому жесту (большинство окон записи): {whole*100:.1f}%"]

    flex_only = [j for j in used if j in C.FLEX]
    if len(flex_only) < len(used):
        print("  сравнение «только флексы» …", flush=True)
        o2, e2 = featurize(recs, flex_only, aug)
        accf, *_ = score(recs, cv_predict(recs, o2, e2, algo, aug, splits))
        lines.append(f"  только 5 флексов:               {accf*100:.1f}%")
        lines.append(f"  флексы + акселерометр/гироскоп: {acc*100:.1f}%")

    for name, key in (("по сессиям (обучение на одних, проверка на другой)", "sess"),
                      ("по людям (проверка на человеке, которого модель не видела)", "who")):
        grp = np.array([r[key] for r in recs])
        y = np.array([r["g"] for r in recs])
        shared = [g for g in set(y) if g != "rest" and len(set(grp[y == g])) >= 2]
        if len(set(grp)) < 2 or len(shared) < 2:
            continue
        print(f"  проверка {name.split(' (')[0]} …", flush=True)
        idx = np.where(np.isin(y, shared + ["rest"]))[0]
        sub = [recs[i] for i in idx]
        sp = list(LeaveOneGroupOut().split(idx, groups=grp[idx]))
        p2 = cv_predict(sub, [orig[i] for i in idx], [extra[i] for i in idx], algo, aug, sp)
        a2, w2, *_ = score(sub, p2)
        lines.append(f"Точность {name}: {a2*100:.1f}% (по целому жесту {w2*100:.1f}%; "
                     f"жестов, записанных в нескольких сессиях: {len(shared)})")

    _, _, yt, yp = score(recs, pred)
    lines += ["", classification_report(yt, yp, labels=labels,
                                        target_names=[words.get(k, k) for k in labels],
                                        digits=3, zero_division=0)]
    report = "\n".join(lines)
    print("\n" + report)
    (out / "report.txt").write_text(report, encoding="utf-8")

    cm = confusion_matrix(yt, yp, labels=labels)
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(1 + 0.75 * len(labels), 0.8 + 0.65 * len(labels)))
        ax.imshow(cm, cmap="Blues")
        names = [words.get(k, k) for k in labels]
        ax.set_xticks(range(len(labels)), names, rotation=45, ha="right")
        ax.set_yticks(range(len(labels)), names)
        for i in range(len(labels)):
            for j in range(len(labels)):
                if cm[i, j]:
                    ax.text(j, i, cm[i, j], ha="center", va="center",
                            color="white" if cm[i, j] > cm.max() / 2 else "black")
        ax.set_xlabel("Модель таныды"); ax.set_ylabel("Шын мәнінде")
        ax.set_title(f"Дәлдік {acc*100:.1f}% ({len(recs)} жазба)")
        fig.tight_layout(); fig.savefig(out / "confusion.png", dpi=200)
        print(f"Матрица ошибок: {out/'confusion.png'}")
    except ImportError:
        print("matplotlib не установлен — картинку матрицы пропускаю")

    print("Обучаю итоговую модель на всех записях…", flush=True)
    X, y = stack(range(len(recs)), orig, extra, recs, aug)
    m = ALGOS[algo]().fit(X, y)
    joblib.dump({"model": m, "used": used, "words": words, "labels": labels,
                 "win": C.MODEL_WIN, "algo": algo, "aug": aug, "cv_acc": acc}, "model.joblib")
    print(f"Модель сохранена: model.joblib  ({algo}{' + аугментация' if aug else ''}, "
          f"{time.time()-t0:.0f} с)")


if __name__ == "__main__":
    main()
