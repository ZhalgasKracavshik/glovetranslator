// glove_stream.ino: ESP32-S3 + 2x ADS1115 + 2x MPU6050 -> USB-Serial, CSV 50 Гц
// Формат строки (совпадает с pc/common.py): t_ms, затем 17 каналов:
//   0..4   flex 1..5 (В, делитель 3V3 -> флекс -> узел -> 47 кОм -> GND)
//          F1..F4 = ADS 0x49 A0..A3, F5 = ADS 0x48 A0 (перфоплата)
//   5..10  MPU6050 ладони  (0x68): ax ay az [g], gx gy gz [°/с]
//   11..16 MPU6050 предплечья (0x69): ax ay az [g], gx gy gz [°/с]
// 921600 бод. Если датчик не ответил, на его месте печатается nan (python такую строку пропускает).
#include <Wire.h>

#define SDA_PIN 17
#define SCL_PIN 7
#define FS_HZ   50

static const uint8_t ADS_A = 0x48;   // ADDR на GND: флекс 5 (A0)
static const uint8_t ADS_B = 0x49;   // ADDR на 3V3: флексы 1..4 (A0..A3)
static const uint8_t MPU_PALM = 0x68; // AD0 на GND
static const uint8_t MPU_ARM  = 0x69; // AD0 на 3V3

static const float ADS_LSB = 4.096f / 32768.0f;  // ±4,096 В, 125 мкВ на отсчёт
static const float ACC_LSB = 1.0f / 4096.0f;     // ±8 g
static const float GYR_LSB = 1.0f / 32.8f;       // ±1000 °/с

static bool wr8(uint8_t a, uint8_t reg, uint8_t v) {
  Wire.beginTransmission(a); Wire.write(reg); Wire.write(v);
  return Wire.endTransmission() == 0;
}

static bool wr16(uint8_t a, uint8_t reg, uint16_t v) {
  Wire.beginTransmission(a); Wire.write(reg);
  Wire.write((uint8_t)(v >> 8)); Wire.write((uint8_t)(v & 0xFF));
  return Wire.endTransmission() == 0;
}

static bool rd16(uint8_t a, uint8_t reg, uint16_t &v) {
  Wire.beginTransmission(a); Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)a, 2) != 2) return false;
  uint8_t hi = Wire.read(), lo = Wire.read();
  v = ((uint16_t)hi << 8) | lo;
  return true;
}

static bool present(uint8_t a) {
  Wire.beginTransmission(a);
  return Wire.endTransmission() == 0;
}

// Одиночное измерение ADS1115, вход AINch относительно GND, 860 отсчётов/с
static float adsRead(uint8_t addr, uint8_t ch) {
  uint16_t cfg = 0x8000;                    // OS=1: старт
  cfg |= (uint16_t)(4 + ch) << 12;          // MUX: AINch / GND
  cfg |= (uint16_t)0x1 << 9;                // PGA ±4,096 В
  cfg |= (uint16_t)1 << 8;                  // одиночный режим
  cfg |= (uint16_t)0x7 << 5;                // 860 SPS
  cfg |= 0x0003;                            // компаратор выключен
  if (!wr16(addr, 0x01, cfg)) return NAN;
  delayMicroseconds(1100);
  uint32_t t0 = micros();
  uint16_t st = 0;
  while (true) {
    if (rd16(addr, 0x01, st) && (st & 0x8000)) break;
    if (micros() - t0 > 6000) return NAN;
  }
  uint16_t raw;
  if (!rd16(addr, 0x00, raw)) return NAN;
  return (int16_t)raw * ADS_LSB;
}

static bool mpuInit(uint8_t a) {
  bool ok = wr8(a, 0x6B, 0x01);   // выйти из сна, тактирование от гироскопа X
  delay(50);
  ok &= wr8(a, 0x19, 4);          // 1 кГц / (1+4) = 200 Гц
  ok &= wr8(a, 0x1A, 4);          // фильтр ~21 Гц
  ok &= wr8(a, 0x1B, 0x10);       // гироскоп ±1000 °/с
  ok &= wr8(a, 0x1C, 0x10);       // акселерометр ±8 g
  return ok;
}

static bool mpuRead(uint8_t a, float *out) {
  Wire.beginTransmission(a); Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)a, 14) != 14) return false;
  uint8_t b[14];
  for (int i = 0; i < 14; i++) b[i] = Wire.read();
  int16_t ax = (b[0] << 8) | b[1], ay = (b[2] << 8) | b[3], az = (b[4] << 8) | b[5];
  int16_t gx = (b[8] << 8) | b[9], gy = (b[10] << 8) | b[11], gz = (b[12] << 8) | b[13];
  out[0] = ax * ACC_LSB; out[1] = ay * ACC_LSB; out[2] = az * ACC_LSB;
  out[3] = gx * GYR_LSB; out[4] = gy * GYR_LSB; out[5] = gz * GYR_LSB;
  return true;
}

static void report(const char *name, uint8_t a) {
  Serial.printf("%s 0x%02X: %s\n", name, a, present(a) ? "OK" : "НЕТ ОТВЕТА");
}

void setup() {
  Serial.begin(921600);
  delay(1500);
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(400000);
  Wire.setTimeOut(20);
  Serial.println("glove_stream: старт");
  report("ADS1115 №1", ADS_A);
  report("ADS1115 №2", ADS_B);
  report("MPU6050 ладонь", MPU_PALM);
  report("MPU6050 предплечье", MPU_ARM);
  Serial.printf("MPU init: ладонь=%d предплечье=%d\n", mpuInit(MPU_PALM), mpuInit(MPU_ARM));
}

void loop() {
  static uint32_t next = micros();
  const uint32_t period = 1000000UL / FS_HZ;
  while ((int32_t)(micros() - next) < 0) { }
  next += period;

  float v[17];
  for (int i = 0; i < 4; i++) v[i] = adsRead(ADS_B, i);   // F1..F4 = ADS №2 (0x49) A0..A3
  v[4] = adsRead(ADS_A, 0);                               // F5 = ADS №1 (0x48) A0

  float m[6];
  if (mpuRead(MPU_PALM, m)) for (int i = 0; i < 6; i++) v[5 + i] = m[i];
  else for (int i = 0; i < 6; i++) v[5 + i] = NAN;
  if (mpuRead(MPU_ARM, m)) for (int i = 0; i < 6; i++) v[11 + i] = m[i];
  else for (int i = 0; i < 6; i++) v[11 + i] = NAN;

  char buf[256];
  int n = snprintf(buf, sizeof(buf), "%lu", (unsigned long)millis());
  for (int i = 0; i < 17; i++) n += snprintf(buf + n, sizeof(buf) - n, ",%.4f", v[i]);
  buf[n++] = '\n';
  Serial.write((const uint8_t *)buf, n);
}
