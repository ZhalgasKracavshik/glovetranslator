# KazSignGlove — сенсорлық қолғап деректер жиынтығы / sensor-glove dataset

Автор / author: Данил Жалғас, Binom School (Астана). Жарияланған күні / published: 2026-12-10.
Лицензия / license: CC BY 4.0 (сілтеме көрсетіп, еркін қолдануға болады).

## Қазақша
Қазақ ым тілінің (KRSL) жеке сөздері мен жүйеге арналған 4 грамматикалық маркер-ымның
сенсорлық қолғаппен жазылған деректері.

- Қатысушылар: 1 (P01); сессиялар: 12; жазбалар: 398; кластар: 16.
- Әр жазба — 2 секунд, 50 Гц, 17 арна: t_ms, F1..F5 (флекс, В), palm_ax, palm_ay, palm_az, palm_gx, palm_gy, palm_gz, arm_ax, arm_ay, arm_az, arm_gx, arm_gy, arm_gz.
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
| apteka | аптека | 28 |
| at | ат (есім) | 28 |
| baru | бару | 28 |
| dan | +дан | 6 |
| darigar | дәрігер | 22 |
| ga | +ға | 6 |
| kelu | келу | 28 |
| kerek | керек | 22 |
| komek | көмек | 22 |
| men | мен | 28 |
| otken | +өткен шақ | 6 |
| qaida | қайда | 28 |
| rest | тыныш | 84 |
| salem | сәлем | 28 |
| zhalgas | Жалғас | 28 |
| zhatyr | +жатыр | 6 |
