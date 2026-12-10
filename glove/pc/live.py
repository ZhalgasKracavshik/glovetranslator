"""Экран для защиты: рука на экране, распознанный жест, казахское предложение, голос.

  python live.py --port COM3          # с моделью (после train.py)
  python live.py --port COM3 --raw    # только рука — проверка датчиков
  python live.py --fake --raw         # без перчатки
  python live.py --test-sound         # проверить звук

Клавиши:
  Пробел     очистить предложение          Backspace  убрать последний жест
  Enter      озвучить сейчас               R          повторить последнюю фразу
  C          калибровка заново             F11        полный экран      Esc  выход
"""
import argparse
import collections
import json
import math
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np

import common as C
import grammar as G

STEP = 5
SMOOTH = 0.55
ACCEPT = 0.40
RATIO = 1.6
HOLD = 1
FAST_P = 0.88
MIN_GAP = 0.45
CONTEXT = 0.25
PAUSE = 3.0
REST_MIN = 0.3
DEBUG = True

AUDIO = Path(__file__).resolve().parent / "audio"

BG, INK, GREY, LINE = "#f7f7f5", "#151515", "#8a8a86", "#dcdcd8"
SUF = "#1f4fd1"
FONT = "Segoe UI"


NOUNS = {"apteka", "darigar"}
VERBS = set(G.VERBS)


def segments(sentence):
    """Делит предложение на «түбір» (показано жестом) и «жалғау» (добавил автомат)."""
    roots = set()
    for w in G.WORDS.values():
        roots.update(w.lower().split())
    roots.update(G.VERBS.values())
    out = []
    for i, word in enumerate(sentence.split(" ")):
        if i:
            out.append((" ", "root"))
        core = word.rstrip("!?.,")
        tail = word[len(core):]
        low = core.lower()
        best = max((r for r in roots if low.startswith(r)), key=len, default="")
        if best:
            out.append((core[:len(best)], "root"))
            if len(core) > len(best):
                out.append((core[len(best):], "suf"))
        elif core:
            out.append((core, "suf"))
        if tail:
            out.append((tail, "root"))
    return out


class Decoder:
    """Превращает поток вероятностей модели (10 раз в секунду) в последовательность жестов.

    1. Сглаживание: одно случайное «мигание» модели не засчитывается.
    2. Жест засчитывается, когда он заметно опережает второй вариант.
       Пороги подобраны на записанных сессиях: модель обучалась без одной сессии
       и «смотрела» её как живой поток жестов.
    3. Грамматический контекст: +ға/+дан бывают только после места, +өткен/+жатыр — только после
       глагола, сәлем — только в начале. Невозможный в этом месте жест ослабляется.
    4. Один долгий жест не засчитывается дважды, сколько его ни держи.
    """

    def __init__(self, classes):
        self.classes = list(classes)
        self.idx = {k: i for i, k in enumerate(self.classes)}
        self.reset_sentence()
        self.ema = None
        self.hold_key, self.hold_n = None, 0
        self.last_key, self.last_t, self.armed = None, 0.0, True
        self.spoken = True
        self.top = []

    def reset_sentence(self):
        self.tokens = []

    def weights(self):
        w = np.ones(len(self.classes))
        prev = self.tokens[-1] if (self.tokens and not self.spoken) else None
        start = prev is None
        for k, i in self.idx.items():
            if k in ("ga", "dan") and prev not in NOUNS:
                w[i] = CONTEXT
            elif k in ("otken", "zhatyr") and prev not in VERBS:
                w[i] = CONTEXT
            elif k == "salem" and not start:
                w[i] = CONTEXT
        return w

    def step(self, p_raw, now):
        """Возвращает список событий: ('word', key, p) и/или ('end',)."""
        ev = []
        p = np.asarray(p_raw, float) * self.weights()
        p = p / max(p.sum(), 1e-9)
        self.ema = p if self.ema is None else SMOOTH * p + (1 - SMOOTH) * self.ema
        order = np.argsort(self.ema)[::-1]
        k, k2 = order[0], order[1] if len(order) > 1 else order[0]
        key, conf = self.classes[k], float(self.ema[k])
        self.top = [(self.classes[j], float(self.ema[j])) for j in order[:3]]
        lead = conf >= ACCEPT and conf >= RATIO * float(self.ema[k2])
        cand = key if lead else None
        if cand is not None and cand == self.hold_key:
            self.hold_n += 1
        else:
            self.hold_key, self.hold_n = cand, (1 if cand else 0)
        if cand is not None and cand != self.last_key:
            self.armed = True
        fast = cand is not None and float(p[k]) >= FAST_P
        if cand and cand != "rest" and (self.hold_n >= HOLD or fast):
            gap_ok = now - self.last_t >= MIN_GAP
            rep_ok = cand != self.last_key or self.armed
            if gap_ok and rep_ok:
                if self.spoken:
                    self.reset_sentence()
                    self.spoken = False
                self.tokens.append(cand)
                self.last_key, self.last_t, self.armed = cand, now, False
                self.hold_n = 0
                ev.append(("word", cand, conf))
        if not self.spoken and self.tokens:
            rest_done = cand == "rest" and self.hold_n >= HOLD and now - self.last_t > REST_MIN
            if rest_done or now - self.last_t > PAUSE:
                self.spoken = True
                ev.append(("end",))
        return ev

    def undo(self):
        if self.tokens and not self.spoken:
            self.tokens.pop()

    def end_now(self):
        if self.tokens and not self.spoken:
            self.spoken = True
            return True
        return False


class Player:
    """Озвучка без интернета: готовая запись предложения (make_audio.py),
    если её нет — склейка из записанных слов, если и их нет — онлайн edge-tts."""

    def __init__(self):
        self.ok = False
        self.q = collections.deque()
        self.cv = threading.Condition()
        self.sent = self._idx("sentences.json")
        self.words = self._idx("words.json")
        try:
            import pygame
            pygame.mixer.init()
            self.pg = pygame
            self.ok = True
            print(f"[звук] готов: {len(self.sent)} предложений, {len(self.words)} слов в {AUDIO}")
        except Exception as e:
            print("[звук] pygame НЕ запустился:", repr(e))
        threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _idx(name):
        f = AUDIO / name
        if not f.exists():
            print("[звук] нет файла", f)
            return {}
        return json.loads(f.read_text(encoding="utf-8"))

    def busy(self):
        try:
            return self.ok and (self.pg.mixer.music.get_busy() or bool(self.q))
        except Exception:
            return False

    def say(self, text):
        files = self.plan(text)
        with self.cv:
            self.q.clear()
            self.q.append((text, files))
            self.cv.notify()

    def plan(self, text):
        if text in self.sent:
            return [AUDIO / self.sent[text]]
        parts = G.split_words(text)
        if parts and all(p in self.words for p in parts):
            print("[звук] целой фразы нет — склеиваю из слов")
            return [AUDIO / self.words[p] for p in parts]
        return None

    def _play(self, f):
        try:
            self.pg.mixer.music.load(str(f))
            self.pg.mixer.music.play()
            while self.pg.mixer.music.get_busy():
                time.sleep(0.01)
            return True
        except Exception as e:
            print("[звук] ошибка воспроизведения:", repr(e))
            return False

    def _loop(self):
        while True:
            with self.cv:
                while not self.q:
                    self.cv.wait()
                text, files = self.q.popleft()
            print("[звук]", text)
            if not self.ok:
                continue
            if files is None:
                files = self._online(text)
            for f in files or []:
                if self.q:
                    break
                if Path(f).exists():
                    self._play(f)
                else:
                    print("[звук] нет файла:", f)

    @staticmethod
    def _online(text):
        try:
            import asyncio, edge_tts, hashlib
            f = AUDIO / ("tmp_" + hashlib.md5(text.encode()).hexdigest()[:8] + ".mp3")
            if not f.exists():
                asyncio.run(asyncio.wait_for(
                    edge_tts.Communicate(text, "kk-KZ-AigulNeural").save(str(f)), 4))
            return [f]
        except Exception as e:
            print("[звук] этой фразы нет в записях, а онлайн не получилось:", repr(e))
            return []


class App:
    FINGER = [(80, 400, -52, 110), (110, 315, -7, 150), (162, 305, -2, 168),
              (214, 312, 4, 155), (262, 330, 11, 124)]

    def __init__(self, glove, bundle, raw_only):
        self.g, self.b, self.raw_only = glove, bundle, raw_only
        self.buf = collections.deque(maxlen=C.WIN)
        self.win = (bundle or {}).get("win", C.WIN)
        self.words = {"salem": "сәлем", "baru": "бару", "kelu": "келу", **G.WORDS,
                      **((bundle or {}).get("words") or {})}
        self.calib = None
        self.mode, self.mode_t, self.collect = "calib_open", time.time(), []
        self.lock = threading.Lock()
        self.alive = True
        self.n_read, self.last_rx = 0, 0.0
        self.fps, self._fps_n, self._fps_t = 0.0, 0, time.time()
        self.dec = Decoder(bundle["model"].classes_) if bundle else None
        self.word, self.conf = "", 0.0
        self.last_text, self.history = "", collections.deque(maxlen=3)
        self.player = Player()

        r = self.root = tk.Tk()
        r.title("Сенсорлық қолғап")
        r.configure(bg=BG)
        r.geometry("1280x720")
        r.minsize(1000, 600)
        left = tk.Frame(r, bg=BG)
        left.pack(side="left", fill="y", padx=(40, 0), pady=30)
        self.cv = tk.Canvas(left, width=380, height=560, bg=BG, highlightthickness=0)
        self.cv.pack()
        self.status = tk.Label(left, bg=BG, fg=GREY, font=(FONT, 11), anchor="w")
        self.status.pack(fill="x", pady=(8, 0))

        right = tk.Frame(r, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(40, 50), pady=40)
        lab = dict(bg=BG, fg=GREY, font=(FONT, 12), anchor="w")
        self.hint = tk.Label(right, **lab)
        self.hint.pack(fill="x")
        tk.Frame(right, bg=LINE, height=1).pack(fill="x", pady=(10, 26))
        tk.Label(right, text="Ым", **lab).pack(fill="x")
        self.word_lbl = tk.Label(right, bg=BG, fg=INK, font=(FONT, 44), anchor="w")
        self.word_lbl.pack(fill="x", pady=(0, 24))
        tk.Label(right, text="Сөйлем", **lab).pack(fill="x")
        self.sent = tk.Text(right, height=2, bg=BG, fg=INK, font=(FONT, 34), bd=0,
                            highlightthickness=0, wrap="word", cursor="arrow", padx=0, pady=4)
        self.sent.tag_configure("root", foreground=INK)
        self.sent.tag_configure("suf", foreground=SUF)
        self.sent.pack(fill="x")
        self.voice = tk.Label(right, **lab)
        self.voice.pack(fill="x", pady=(4, 20))
        self.hist = tk.Label(right, bg=BG, fg=GREY, font=(FONT, 15), anchor="nw", justify="left")
        self.hist.pack(fill="x")
        tk.Label(right, text="Көк түспен — жүйе қосқан жалғау", **lab).pack(side="bottom", fill="x")
        self.shown_sent = None
        self.shown = {}

        r.bind("<F11>", lambda e: r.attributes("-fullscreen", not r.attributes("-fullscreen")))
        r.bind("<Escape>", lambda e: self.stop())
        r.bind("<space>", lambda e: self.clear_sentence())
        r.bind("<BackSpace>", lambda e: self.undo())
        r.bind("<Return>", lambda e: self.speak_now())
        r.bind("<Key>", self.on_key)

        threading.Thread(target=self.reader, daemon=True).start()
        if not raw_only:
            try:
                self.b["model"].set_params(n_jobs=1)
            except Exception:
                pass
            threading.Thread(target=self.predictor, daemon=True).start()
        self.draw()

    def on_key(self, e):
        ks = (e.keysym or "").lower()
        if ks in ("r", "cyrillic_ka") or e.keycode == 82:
            self.repeat()
        elif ks in ("c", "cyrillic_es") or e.keycode == 67:
            self.recalib()

    def clear_sentence(self):
        if self.dec:
            with self.lock:
                self.dec.reset_sentence(); self.dec.spoken = True
        self.last_text, self.word = "", ""

    def undo(self):
        if self.dec:
            with self.lock:
                self.dec.undo()
                self.word = self.words.get(self.dec.tokens[-1], "") if self.dec.tokens else ""

    def speak_now(self):
        if self.dec:
            with self.lock:
                if self.dec.end_now():
                    self.finish_sentence()

    def repeat(self):
        if self.last_text:
            self.player.say(self.last_text)

    def recalib(self):
        with self.lock:
            self.mode, self.mode_t, self.collect = "calib_open", time.time(), []

    def stop(self):
        self.alive = False
        self.root.destroy()

    def reader(self):
        while self.alive:
            try:
                _, v = self.g.read()
            except Exception as e:
                print("[порт] ошибка чтения:", repr(e))
                time.sleep(0.5)
                continue
            with self.lock:
                self.buf.append(v)
                self.n_read += 1
                self.last_rx = time.time()
                if self.mode.startswith("calib"):
                    self.calib_step(v)

    def predictor(self):
        last_n = 0
        while self.alive:
            time.sleep(0.005)
            with self.lock:
                ready = (self.mode == "run" and len(self.buf) >= self.win
                         and self.n_read - last_n >= STEP)
                if ready:
                    last_n = self.n_read
                    win = C.apply_calib(np.array(self.buf)[-self.win:], self.calib)
            if ready:
                self.predict(win)

    def calib_step(self, v):
        el = time.time() - self.mode_t
        if self.g.fake:
            self.g.set_fake_pose([0] * 5 if self.mode == "calib_open" else [1] * 5)
        if el > 1.5:
            self.collect.append(v)
        if el > 4.5:
            arr = np.array(self.collect)
            if self.mode == "calib_open":
                self.open_arr = arr
                self.mode, self.mode_t, self.collect = "calib_fist", time.time(), []
            else:
                self.calib = C.make_calib(self.open_arr, arr)
                self.mode = "run"
                if self.g.fake:
                    self.g.set_fake_pose([0.2, 0.8, 0.8, 0.1, 0.1])

    def predict(self, win):
        m = self.b
        p = m["model"].predict_proba(C.features(win, m["used"])[None])[0]
        with self.lock:
            ev = self.dec.step(p, time.time())
            if DEBUG:
                line = "  ".join(f"{self.words.get(k, k)} {v*100:3.0f}%" for k, v in self.dec.top)
                if line != getattr(self, "_dbg", ""):
                    print("[модель]", line)
                    self._dbg = line
            for e in ev:
                if e[0] == "word":
                    self.word, self.conf, self.last_text = self.words.get(e[1], e[1]), e[2], ""
                    print(f"[жест] {self.word}  ({e[2]*100:.0f}%)")
                elif e[0] == "end":
                    self.finish_sentence()

    def finish_sentence(self):
        text = G.compose(self.dec.tokens)
        self.last_text = text
        if text:
            self.history.appendleft(text)
            self.player.say(text)

    def draw_hand(self, fr):
        """Схема ладони: палец темнеет и укорачивается, когда сгибается."""
        cv = self.cv
        cv.delete("all")
        cv.create_polygon(70, 330, 88, 300, 300, 300, 312, 340, 306, 450, 272, 530,
                          110, 530, 76, 450, smooth=True, fill="", outline="#b9b9b4", width=2)
        for i, (x, y, ang, L) in enumerate(self.FINGER):
            f = 0.0 if fr is None else float(fr[i])
            a = math.radians(ang)
            l = L * (1 - 0.55 * f)
            x2, y2 = x + l * math.sin(a), y - l * math.cos(a)
            g = int(200 - 170 * f)
            cv.create_line(x, y, x2, y2, width=26, fill="#%02x%02x%02x" % (g, g, g - 4),
                           capstyle="round")

    def set_text(self, widget, key, **kw):
        if self.shown.get(key) != kw:
            self.shown[key] = kw
            widget.config(**kw)

    def draw(self):
        if not self.alive:
            return
        now = time.time()
        with self.lock:
            last = np.array(self.buf)[-5:] if len(self.buf) else None
            mode, calib, rx, n = self.mode, self.calib, self.last_rx, self.n_read
            tokens = list(self.dec.tokens) if self.dec else []
        if now - self._fps_t >= 1:
            self.fps, self._fps_n, self._fps_t = (n - self._fps_n) / (now - self._fps_t), n, now

        fr = None
        if last is not None:
            v = np.nanmean(last[:, :5], axis=0)
            fr = ((v - np.array(calib["open"][:5])) / np.array(calib["span"][:5])
                  if calib else (2.40 - v) / 0.40)
            fr = np.clip(fr, 0, 1)
        self.draw_hand(fr)

        ok = now - rx < 0.5
        self.set_text(self.status, "st", text=f"Қолғап қосулы · {self.fps:.0f} Гц" if ok
                      else "Қолғаптан дерек жоқ", fg=GREY if ok else "#b42318")
        hint = {"calib_open": "Калибровка: алақанды ашыңыз",
                "calib_fist": "Калибровка: жұдырықты түйіңіз"}.get(
            mode, "Датчиктерді тексеру" if self.raw_only else "Сенсорлық қолғап · ым тілінен қазақ тіліне")
        self.set_text(self.hint, "hint", text=hint, fg=INK if mode.startswith("calib") else GREY)
        self.set_text(self.word_lbl, "word", text=self.word or "—")

        text = self.last_text or (G.compose(tokens) if tokens else "")
        if text != self.shown_sent:
            self.shown_sent = text
            self.sent.config(state="normal")
            self.sent.delete("1.0", "end")
            for part, tag in (segments(text) if text else []):
                self.sent.insert("end", part, tag)
            self.sent.config(state="disabled")
        self.set_text(self.voice, "voice", text="айтылуда…" if self.player.busy() else "")
        hist = list(self.history)[1:3] if self.last_text else list(self.history)[:2]
        self.set_text(self.hist, "hist", text="\n".join(hist))
        self.root.after(40, self.draw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--raw", action="store_true", help="только рука, без модели")
    ap.add_argument("--test-sound", action="store_true", help="только проверить звук")
    ap.add_argument("--model", default="model.joblib")
    a = ap.parse_args()
    if a.test_sound:
        p = Player()
        for s in ["Сәлеметсіз бе!", "Мен аптекаға барамын."]:
            p.say(s)
            time.sleep(0.3)
            while p.busy():
                time.sleep(0.1)
        return
    if not a.fake and not a.port:
        raise SystemExit("Укажи --port COM3 или --fake")
    bundle = None
    if not a.raw:
        import joblib
        if not Path(a.model).exists():
            raise SystemExit("Нет model.joblib — сначала record.py и train.py, или запусти с --raw")
        bundle = joblib.load(a.model)
        print(f"[модель] {bundle.get('algo', 'RandomForest')}, жестов: {len(bundle['model'].classes_)}")
    g = C.Glove(a.port, a.fake)
    App(g, bundle, a.raw).root.mainloop()


if __name__ == "__main__":
    main()
