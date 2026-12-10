"""Общие функции: чтение перчатки по USB, калибровка, признаки.

Строка прошивки glove_stream.ino: t_ms + 17 каналов
  0..4   флексы 1..5 (В)
  5..10  MPU ладони   ax ay az [g], gx gy gz [°/с]
  11..16 MPU предплечья ax ay az [g], gx gy gz [°/с]
"""
import json
import math
import time
from pathlib import Path

import numpy as np

BAUD = 921600
FS = 50
N_CH = 17
FLEX = list(range(0, 5))
CH_NAMES = (["F1", "F2", "F3", "F4", "F5"]
            + [f"palm_{k}" for k in ("ax", "ay", "az", "gx", "gy", "gz")]
            + [f"arm_{k}" for k in ("ax", "ay", "az", "gx", "gy", "gz")])
WIN_S = 2.0
WIN = int(WIN_S * FS)
MODEL_WIN_S = 1.2
MODEL_WIN = int(MODEL_WIN_S * FS)
WIN_HOP = 10
FINGERS = ["бас бармақ", "сұқ саусақ", "ортаңғы", "аты жоқ", "шынашақ"]


FLEX_ORDER = [1, 0, 2, 3, 4]


def parse_line(line):
    """Строка -> (t_ms, np.array[17]) или None. nan оставляем (нет датчика)."""
    parts = line.strip().split(",")
    if len(parts) != N_CH + 1 or not parts[0].isdigit():
        return None
    try:
        vals = np.array([float(p) for p in parts[1:]], dtype=np.float32)
    except ValueError:
        return None
    vals = vals[FLEX_ORDER + list(range(5, N_CH))]
    return int(parts[0]), vals


class Glove:
    """Источник данных: реальный порт или --fake (для проверки без железа)."""

    def __init__(self, port=None, fake=False):
        self.fake = fake
        if fake:
            self._t0 = time.time()
            self._pose = np.zeros(5)
            return
        import serial
        self.ser = serial.Serial(port, BAUD, timeout=1)
        time.sleep(0.3)
        self.ser.reset_input_buffer()

    def set_fake_pose(self, bend):
        """Только для --fake: сгиб пальцев 0..1."""
        self._pose = np.asarray(bend, dtype=float)

    def read(self):
        """Следующий отсчёт (t_ms, vals). Блокирует до прихода строки."""
        if self.fake:
            time.sleep(1 / FS)
            t = int((time.time() - self._t0) * 1000)
            straight = np.array([2.26, 2.34, 2.14, 2.32, 2.21])
            flex = straight - 0.12 * self._pose + np.random.normal(0, 0.002, 5)
            ph = t / 1000
            imu = [0.02 * math.sin(ph), 0.0, 1.0, 5 * math.sin(3 * ph), 0, 0]
            arm = [0.0, 0.0, 1.0, 0, 0, 0]
            v = np.array(list(flex) + imu + arm, dtype=np.float32)
            v[5:] += np.random.normal(0, 0.01, 12) + 0.3 * self._pose.mean()
            return t, v
        while True:
            raw = self.ser.readline().decode("utf-8", "ignore")
            p = parse_line(raw)
            if p is not None:
                return p

    def flush(self):
        """Выбросить всё, что накопилось в буфере порта, пока программа ждала
        (обратный отсчёт, Enter). Иначе grab() читает СТАРЫЕ данные."""
        if self.fake:
            return
        self.ser.reset_input_buffer()
        self.ser.readline()

    def grab(self, seconds):
        """Записать `seconds` секунд, начиная с ТЕКУЩЕГО момента."""
        self.flush()
        n = int(seconds * FS)
        out = np.zeros((n, N_CH), dtype=np.float32)
        for i in range(n):
            out[i] = self.read()[1]
        return out

    def close(self):
        if not self.fake:
            self.ser.close()


def save_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def make_calib(open_hand, fist):
    """По 3 с раскрытой ладони и кулака. Для флексов: 0 = прямо, 1 = кулак."""
    o = np.nanmedian(open_hand[:, FLEX], axis=0)
    f = np.nanmedian(fist[:, FLEX], axis=0)
    span = f - o
    span = np.where(np.abs(span) < 0.01, np.sign(span + 1e-9) * 0.01, span)
    return {"open": o.tolist(), "fist": f.tolist(), "span": span.tolist()}


def apply_calib(x, calib):
    """x: [n,17]. Флексы переводятся в долю сгиба 0..1, IMU не меняются."""
    y = np.array(x, dtype=np.float32, copy=True)
    o = np.array(calib["open"], dtype=np.float32)
    s = np.array(calib["span"], dtype=np.float32)
    y[:, FLEX] = (y[:, FLEX] - o) / s
    return y


def features(win, used):
    """win: [n, 17] после калибровки. used: список номеров каналов.
    Для каждого канала: форма жеста (10 точек) + mean, std, min, max, конец-начало."""
    w = np.nan_to_num(win[:, used], nan=0.0)
    n = w.shape[0]
    idx = np.linspace(0, n - 1, 10)
    shape = np.stack([np.interp(idx, np.arange(n), w[:, j]) for j in range(w.shape[1])], 1)
    stats = np.concatenate([w.mean(0), w.std(0), w.min(0), w.max(0), w[-5:].mean(0) - w[:5].mean(0)])
    return np.concatenate([shape.ravel(), stats]).astype(np.float32)


def channels_present(x):
    """Каналы, где датчик реально отвечал (не все nan)."""
    return [j for j in range(N_CH) if np.isfinite(x[:, j]).mean() > 0.9]
