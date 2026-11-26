// Uno/Nano (ATmega328P). MAX31855 + SHT31 (0x44).
// Adafruit MAX31855 library と Adafruit BusIO を使用。
#include <Wire.h>
#include <Adafruit_MAX31855.h>

const byte PEDAL = 2, LED = 6;
Adafruit_MAX31855 probe(13, 10, 12); // CLK, CS, DO
bool rawPressed = false, pressed = false;
uint32_t changedAt = 0, sentAt = 0, probeAt = 0, roomAt = 0;
bool roomPending = false;
float probeC = NAN, roomC = NAN, rh = NAN;

byte crc8(const byte *p) {
  byte crc = 0xFF;
  for (byte i = 0; i < 2; i++) {
    crc ^= p[i];
    for (byte j = 0; j < 8; j++) crc = (crc & 0x80) ? (crc << 1) ^ 0x31 : crc << 1;
  }
  return crc;
}
void pedalTick(uint32_t now) {
  bool current = digitalRead(PEDAL) == LOW;
  if (current != rawPressed) { rawPressed = current; changedAt = now; }
  if (current != pressed && uint32_t(now - changedAt) >= 10) {
    pressed = current;
    digitalWrite(LED, pressed ? HIGH : LOW);
    Serial.print(F("P,")); Serial.print(now); Serial.print(','); Serial.println(pressed ? 1 : 0);
  }
}
void setup() {
  pinMode(PEDAL, INPUT_PULLUP); pinMode(LED, OUTPUT);
  Serial.begin(115200);
  Wire.begin();
  Wire.setWireTimeout(3000, true); // 断線時にもペダル処理へ戻る (AVR core >= 1.8.3)
  probe.begin();
  // 接続直後のペダル状態をホストへ通知。
  Serial.println(F("P,0,0"));
}
void loop() {
  uint32_t now = millis();
  pedalTick(now);
  if (uint32_t(now - probeAt) >= 100) {
    probeAt = now; probeC = probe.readCelsius(); // MAX31855 の更新周期は約100ms
  }
  // SHT31 single shot: 変換待ちを delay() にせずペダルを監視し続ける。
  if (!roomPending && uint32_t(now - roomAt) >= 1000) {
    roomAt = now;
    Wire.beginTransmission(0x44); Wire.write(0x24); Wire.write(0x00);
    if (Wire.endTransmission() == 0) roomPending = true;
    else { roomC = NAN; rh = NAN; }
  }
  if (roomPending && uint32_t(now - roomAt) >= 20) {
    roomPending = false;
    if (Wire.requestFrom(byte(0x44), byte(6)) == 6) {
      byte b[6]; for (byte i = 0; i < 6; i++) b[i] = Wire.read();
      if (crc8(b) == b[2] && crc8(b + 3) == b[5]) {
        roomC = -45.0 + 175.0 * ((uint16_t(b[0]) << 8) | b[1]) / 65535.0;
        rh = 100.0 * ((uint16_t(b[3]) << 8) | b[4]) / 65535.0;
      } else { roomC = NAN; rh = NAN; }
    } else { roomC = NAN; rh = NAN; }
  }
  now = millis(); pedalTick(now);
  if (uint32_t(now - sentAt) >= 50) {
    sentAt = now;
    Serial.print(F("T,")); Serial.print(now); Serial.print(',');
    Serial.print(probeC, 2); Serial.print(','); Serial.print(roomC, 2); Serial.print(','); Serial.println(rh, 2);
  }
}
