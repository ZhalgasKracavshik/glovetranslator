"""Собирает папку dataset в архив для публикации (GitHub / Google Drive / Kaggle).

  python export_dataset.py              -> release/KazSignGlove_dataset.zip
  python export_dataset.py --author "Данил Жалғас"

Внутри архива: все CSV и meta.json как есть, README.md (қаз + eng),
summary.csv (сколько записей каждого жеста в каждой сессии), LICENSE.txt (CC BY 4.0).
Исходная папка dataset не меняется.
"""
import argparse, csv, datetime, json, os, shutil, zipfile
from collections import defaultdict

CHANNELS = ("t_ms, F1..F5 (флекс, В), palm_ax, palm_ay, palm_az, palm_gx, palm_gy, palm_gz, "
            "arm_ax, arm_ay, arm_az, arm_gx, arm_gy, arm_gz")


def scan(root):
    counts = defaultdict(int)
    for person in sorted(os.listdir(root)):
        pdir = os.path.join(root, person)
        if not os.path.isdir(pdir):
            continue
        for sess in sorted(os.listdir(pdir)):
            sdir = os.path.join(pdir, sess)
            if not os.path.isdir(sdir):
                continue
            for g in sorted(os.listdir(sdir)):
                gdir = os.path.join(sdir, g)
                if os.path.isdir(gdir):
                    n = sum(1 for f in os.listdir(gdir) if f.endswith(".csv"))
                    if n:
                        counts[(person, sess, g)] = n
    return counts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="dataset")
    ap.add_argument("--out", default="release")
    ap.add_argument("--author", default="Данил Жалғас")
    a = ap.parse_args()

    counts = scan(a.data)
    if not counts:
        raise SystemExit(f"В папке {a.data} нет записей")
    persons = sorted({p for p, _, _ in counts})
    sessions = sorted({(p, s) for p, s, _ in counts})
    gestures = sorted({g for _, _, g in counts})
    total = sum(counts.values())
    names = {}
    for mp in __import__("glob").glob(os.path.join(a.data, "*", "*", "meta.json")):
        try:
            for g in json.load(open(mp, encoding="utf-8")).get("gestures", []):
                names[g["key"]] = g["word"]
        except Exception:
            pass
    per_g = defaultdict(int)
    for (_, _, g), n in counts.items():
        per_g[g] += n

    name = "KazSignGlove_dataset"
    dst = os.path.join(a.out, name)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(a.data, os.path.join(dst, "data"))

    with open(os.path.join(dst, "summary.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["person", "session", "gesture", "recordings"])
        for (p, s, g), n in sorted(counts.items()):
            w.writerow([p, s, g, n])

    today = datetime.date.today().isoformat()
    rows = "\n".join(f"| {g} | {names.get(g, '')} | {per_g[g]} |" for g in gestures)
    readme = f"""# KazSignGlove — сенсорлық қолғап деректер жиынтығы / sensor-glove dataset

Автор / author: {a.author}, Binom School (Астана). Жарияланған күні / published: {today}.
Лицензия / license: CC BY 4.0 (сілтеме көрсетіп, еркін қолдануға болады).

## Қазақша
Қазақ ым тілінің (KRSL) жеке сөздері мен жүйеге арналған 4 грамматикалық маркер-ымның
сенсорлық қолғаппен жазылған деректері.

- Қатысушылар: {len(persons)} ({", ".join(persons)}); сессиялар: {len(sessions)}; жазбалар: {total}; кластар: {len(gestures)}.
- Әр жазба — 2 секунд, 50 Гц, 17 арна: {CHANNELS}.
- Құрылғы: ESP32-S3, 2× ADS1115 (16 бит), 5 иілу датчигі (бөлгіш 3,3 В → датчик → 47 кОм → GND),
  2× MPU6050 (алақан және білек).
- Әр сессияның meta.json файлында калибровка (ашық алақан / жұдырық) бар.
- Шектеулер: деректер бір адамнан жиналған; +ға, +дан, +өткен, +жатыр — KRSL ымдары емес,
  жүйенің интерфейстік ымдары; мимика жазылмаған.

## English
Sensor-glove recordings of Kazakh-Russian Sign Language words plus 4 interface gestures
for Kazakh grammar markers. 2 s per recording, 50 Hz, 17 channels (5 flex voltages, 2 IMUs).
Single signer — a proof-of-concept dataset, not a population sample.

## Структура / layout
data/<person>/<session>/meta.json
data/<person>/<session>/<gesture>/<nn>.csv
summary.csv — жазбалар саны / counts per person, session, gesture

## Жазбалар саны / recordings per class
| кілт / key | сөз / word | жазба / recordings |
|---|---|---|
{rows}
"""
    with open(os.path.join(dst, "README.md"), "w", encoding="utf-8") as f:
        f.write(readme)
    with open(os.path.join(dst, "LICENSE.txt"), "w", encoding="utf-8") as f:
        f.write(f"Copyright (c) {datetime.date.today().year} {a.author}\n"
                "Licensed under Creative Commons Attribution 4.0 International (CC BY 4.0).\n"
                "https://creativecommons.org/licenses/by/4.0/\n")

    zpath = os.path.join(a.out, name + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for r, _, files in os.walk(dst):
            for fn in files:
                full = os.path.join(r, fn)
                z.write(full, os.path.relpath(full, a.out))
    print(f"Готово: {zpath}")
    print(f"Людей {len(persons)}, сессий {len(sessions)}, записей {total}, классов {len(gestures)}")
    for g in gestures:
        print(f"  {g:12s} {per_g[g]}")


if __name__ == "__main__":
    main()
