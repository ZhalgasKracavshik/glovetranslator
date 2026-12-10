"""Меняет местами две метки жестов в одной сессии (если при записи их перепутали).

  python fix_swap.py dataset\\P01\\S07 komek kerek

Делает копию meta.json (meta_before_swap.json), переименовывает папки и правит meta.json.
"""
import json
import shutil
import sys
from pathlib import Path


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    sess, a, b = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    meta_f = sess / "meta.json"
    meta = json.loads(meta_f.read_text(encoding="utf-8"))
    if (sess / "meta_before_swap.json").exists():
        raise SystemExit("В этой сессии уже меняли метки (есть meta_before_swap.json). Второй раз не меняю.")
    shutil.copy(meta_f, sess / "meta_before_swap.json")
    tmp = sess / "__swap_tmp__"
    (sess / a).rename(tmp)
    (sess / b).rename(sess / a)
    tmp.rename(sess / b)
    swap = {a: b, b: a}
    for r in meta["recordings"]:
        if r["gesture"] in swap:
            r["gesture"] = swap[r["gesture"]]
            name = r["file"].replace("\\", "/").split("/")[-1]
            r["file"] = f"{r['gesture']}/{name}"
    meta_f.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Готово: в {sess} метки «{a}» и «{b}» поменяны местами.")


if __name__ == "__main__":
    main()
