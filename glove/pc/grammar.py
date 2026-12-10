"""Казахская грамматика для перчатки: из последовательности жестов строим правильное предложение.

Жесты бывают двух видов:
  • слова (лексические жесты): сәлем, мен, ат, жалғас, аптека, қайда, бару, келу
  • грамматические маркеры (интерфейсные жесты, придуманы для перчатки,
    в самом жестовом языке их нет): +ға (куда), +дан (откуда), өткен (прошедшее), жатыр (сейчас)

Пример:  мен аптека +ға бару жатыр  →  «Мен аптекаға бара жатырмын.»
Окончания подбираются по законам казахского сингармонизма, а не заучены целиком.
"""

BACK = set("аоұыя")
FRONT = set("әөүіеэи")
VOWELS = BACK | FRONT | set("ую")
VOICELESS = set("пфктшсщхцчқһ")
SONORANT = set("ймнңлрўу")


def is_back(word):
    for ch in reversed(word.lower()):
        if ch in BACK:
            return True
        if ch in FRONT:
            return False
    return True


def last(word):
    return word.lower()[-1]


def dative(word):
    b = is_back(word)
    if last(word) in VOICELESS:
        return word + ("қа" if b else "ке")
    return word + ("ға" if b else "ге")


def ablative(word):
    b = is_back(word)
    c = last(word)
    if c in "мнң":
        return word + ("нан" if b else "нен")
    if c in VOICELESS:
        return word + ("тан" if b else "тен")
    return word + ("дан" if b else "ден")


VERBS = {"baru": "бар", "kelu": "кел"}


def past_1sg(stem):
    b = is_back(stem)
    if last(stem) in VOICELESS:
        return stem + ("тым" if b else "тім")
    return stem + ("дым" if b else "дім")


def progressive_1sg(stem):
    b = is_back(stem)
    if last(stem) in VOWELS:
        return stem + "п жатырмын"
    return stem + ("а" if b else "е") + " жатырмын"


def present_1sg(stem):
    b = is_back(stem)
    return stem + ("амын" if b else "емін")


WORDS = {"salem": "сәлеметсіз бе", "men": "мен", "at": "ат",
         "zhalgas": "Жалғас", "apteka": "аптека", "qaida": "қайда",
         "komek": "көмек", "kerek": "керек", "darigar": "дәрігер"}
MARKERS = {"ga", "dan", "otken", "zhatyr"}
NOUNS = {"apteka", "darigar"}


def compose(tokens):
    """tokens: список ключей жестов (без 'rest'). Возвращает казахское предложение."""
    toks = [t for t in tokens if t != "rest"]
    if not toks:
        return ""
    if toks[0] == "salem" and len(toks) > 1:
        rest = compose(toks[1:])
        return "Сәлеметсіз бе!" + (" " + rest if rest else "")
    out = []
    question = False
    i = 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if t == "men" and nxt == "at":
            out += ["менің", "атым"]
            i += 2
            continue
        if t == "men" and "kerek" in toks[i + 1:]:
            out.append("маған")
        elif t == "at":
            out.append("атым")
        elif t in VERBS:
            stem = VERBS[t]
            prev = toks[i - 1] if i > 0 else None
            if prev in NOUNS and out:
                out[-1] = dative(out[-1])
            if nxt == "otken":
                out.append(past_1sg(stem)); i += 1
            elif nxt == "zhatyr":
                out.append(progressive_1sg(stem)); i += 1
            else:
                out.append(present_1sg(stem))
        elif t in ("ga", "dan"):
            if out:
                out[-1] = dative(out[-1]) if t == "ga" else ablative(out[-1])
        elif t in ("otken", "zhatyr"):
            pass
        elif t in WORDS:
            if t == "qaida":
                question = True
            out.append(WORDS[t])
        i += 1
    s = " ".join(out).strip()
    if not s:
        return ""
    s = s[0].upper() + s[1:]
    if s.lower().startswith("сәлеметсіз бе"):
        return s + "!"
    return s + ("?" if question else ".")


def gloss(tokens, words):
    """Подпись под словами: МЕН АПТЕКА +ға БАРУ +жатыр"""
    out = []
    for t in tokens:
        if t == "rest":
            continue
        w = words.get(t, t).split(" (")[0]
        out.append(w if t in MARKERS else w.upper())
    return " ".join(out)


def phrasebook():
    """Все осмысленные предложения из словаря перчатки — для заранее записанной озвучки.
    Возвращает отсортированный список уникальных предложений."""
    places = ["apteka", "darigar"]
    verbs = ["baru", "kelu"]
    tenses = [[], ["otken"], ["zhatyr"]]
    seqs = [["salem"], ["men", "at", "zhalgas"], ["zhalgas"], ["men"], ["qaida"],
            ["komek"], ["kerek"], ["darigar"], ["apteka"]]
    for p in places:
        seqs += [[p, "qaida"], [p, "kerek"], ["men", p, "kerek"]]
        for v in verbs:
            cases = [[], ["ga"]] + ([["dan"]] if v == "kelu" else [])
            for c in cases:
                for t in tenses:
                    seqs += [["men", p] + c + [v] + t, [p] + c + [v] + t]
    for v in verbs:
        for t in tenses:
            seqs += [["men", v] + t, [v] + t]
    seqs += [["men", "komek", "kerek"], ["komek", "kerek"], ["komek", "qaida"],
             ["men", "darigar", "kerek"], ["men", "apteka", "kerek"]]
    out = set()
    for s in seqs:
        out.add(compose(s))
        if s != ["salem"]:
            out.add(compose(["salem"] + s))
    return sorted(x for x in out if x)


def split_words(sentence):
    """Предложение -> озвучиваемые куски (для запасной пословной озвучки)."""
    s = sentence.replace("!", " ").replace("?", " ").replace(".", " ").replace(",", " ")
    s = " ".join(s.split()).lower()
    out = []
    parts = s.split(" ")
    i = 0
    while i < len(parts):
        if parts[i] == "сәлеметсіз" and i + 1 < len(parts) and parts[i + 1] == "бе":
            out.append("сәлеметсіз бе"); i += 2; continue
        if i + 1 < len(parts) and parts[i + 1] == "жатырмын":
            out.append(parts[i] + " жатырмын"); i += 2; continue
        out.append(parts[i]); i += 1
    return out


DEMO = [
    (["salem"], "Сәлеметсіз бе!"),
    (["apteka", "qaida"], "Аптека қайда?"),
    (["men", "apteka", "ga", "baru", "zhatyr"], "Мен аптекаға бара жатырмын."),
    (["men", "apteka", "dan", "kelu", "otken"], "Мен аптекадан келдім."),
    (["men", "apteka", "dan", "kelu", "zhatyr"], "Мен аптекадан келе жатырмын."),
    (["men", "at", "zhalgas"], "Менің атым Жалғас."),
    (["men", "apteka", "ga", "baru", "otken"], "Мен аптекаға бардым."),
    (["men", "apteka", "baru"], "Мен аптекаға барамын."),
    (["salem", "apteka", "qaida"], "Сәлеметсіз бе! Аптека қайда?"),
    (["men", "apteka", "kelu"], "Мен аптекаға келемін."),
    (["men", "komek", "kerek"], "Маған көмек керек."),
    (["men", "darigar", "kerek"], "Маған дәрігер керек."),
    (["komek", "kerek"], "Көмек керек."),
    (["darigar", "qaida"], "Дәрігер қайда?"),
    (["men", "darigar", "baru"], "Мен дәрігерге барамын."),
    (["salem", "men", "komek", "kerek"], "Сәлеметсіз бе! Маған көмек керек."),
]

if __name__ == "__main__":
    ok = True
    for toks, want in DEMO:
        got = compose(toks)
        print(("✓" if got == want else "✗"), " ".join(toks), "→", got)
        ok &= got == want
    for w, d, a in [("мектеп", "мектепке", "мектептен"), ("үй", "үйге", "үйден"),
                    ("дүкен", "дүкенге", "дүкеннен"), ("қала", "қалаға", "қаладан")]:
        good = dative(w) == d and ablative(w) == a
        ok &= good
        print(("✓" if good else "✗"), w, dative(w), ablative(w))
    print("ВСЁ ВЕРНО" if ok else "ЕСТЬ ОШИБКИ")
