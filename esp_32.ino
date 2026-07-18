

// =====================================================
// REI AI ROBOT — ESP32 + ST7789 240x240 (AVATAR SYSTEM)
// =====================================================
// Pin Layout:
//   ST7789  → SPI (sesuai User_Setup.h TFT_eSPI)
//   Pin 13  → LED Lip Sync (dinamis sinkron audio)
//
// Fix: TFT mutex — semua akses tft.pushImage() dari
//      Core 0 (lip sync) dan Core 1 (loop/kedip) kini
//      dijaga SemaphoreHandle agar tidak crash / glitch.
// =====================================================

#include <WiFi.h>
#include <WiFiUdp.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <SPI.h>
#include <TFT_eSPI.h>

#define COL_BG TFT_BLACK

// =====================================================
// ASET VISUAL ANIME REI (PROGMEM)
// !!! PASTE DATA HEX HASIL GENERATE DI DALAM KURUNG KURAWAL !!!
// =====================================================
const uint16_t base_wajah[] PROGMEM = {

};

const uint16_t mata_melek[] PROGMEM = {

};

const uint16_t mata_merem[] PROGMEM = {

};

const uint16_t sprite_mulut[] PROGMEM = {

};

// =====================================================
// KONFIGURASI
// =====================================================
#include "secrets.h"

// WIFI_SSID dan WIFI_PASSWORD didefinisikan di secrets.h
// Salin secrets.h.example → secrets.h dan isi nilainya

const int    PIN_LED_BICARA = 13;
const int    UDP_PORT       = 8888;
const int    HTTP_TIMEOUT   = 65000;
const String SERVER_PATH    = "/chat";

// =====================================================
// KONFIGURASI MATA & MULUT
// =====================================================
const int MATA_X      = 75;
const int MATA_Y      = 91;
const int LEBAR_MATA  = 76;
const int TINGGI_MATA = 24;

const int MULUT_X      = 108;
const int MULUT_Y      = 138;
const int LEBAR_MULUT  = 15;
const int TINGGI_MULUT = 15;
const int POTONG_ATAS  = 3;

unsigned long waktuKedipTerakhir = 0;
unsigned long intervalKedipAcak  = 4000;

// =====================================================
// OBJEK & VARIABEL GLOBAL
// =====================================================
WiFiUDP    udp;
WiFiClient wifiClient;
IPAddress  serverIP;
String     serverURL      = "";
TFT_eSPI   tft            = TFT_eSPI();

SemaphoreHandle_t tftMutex = NULL;

String currentMood      = "unknown";
int    currentAffection = 0;
volatile bool sedangBerbicara = false;

// =====================================================
// LIP SYNC
// =====================================================
#define MAX_LIP_FRAMES 400

struct LipSyncData {
  uint8_t frames[MAX_LIP_FRAMES];
  int     count;
  int     interval_ms;
};
LipSyncData lipData;

// =====================================================
// TFT WRAPPER — semua pushImage wajib lewat sini
// =====================================================
void tftPush(int x, int y, int w, int h, const uint16_t* data) {
  if (tftMutex == NULL) return;
  if (xSemaphoreTake(tftMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
    tft.pushImage(x, y, w, h, data);
    xSemaphoreGive(tftMutex);
  }
}

// =====================================================
// RENDER SPRITE
// =====================================================
void renderMulutMingkem() {
  for (int y = 0; y < (TINGGI_MULUT - POTONG_ATAS); y++) {
    const uint16_t* row = sprite_mulut + ((y + POTONG_ATAS) * LEBAR_MULUT * 2) + 0;
    tftPush(MULUT_X, MULUT_Y + y, LEBAR_MULUT, 1, row);
  }
}

void renderMulutMangap() {
  for (int y = 0; y < (TINGGI_MULUT - POTONG_ATAS); y++) {
    const uint16_t* row = sprite_mulut + ((y + POTONG_ATAS) * LEBAR_MULUT * 2) + LEBAR_MULUT;
    tftPush(MULUT_X, MULUT_Y + y, LEBAR_MULUT, 1, row);
  }
}

void renderMukaAwal() {
  if (tftMutex != NULL &&
      xSemaphoreTake(tftMutex, portMAX_DELAY) == pdTRUE) {
    tft.fillScreen(COL_BG);
    tft.setSwapBytes(true);
    tft.pushImage(0, 0, 240, 240, base_wajah);
    xSemaphoreGive(tftMutex);
  }
  renderMulutMingkem();
}

// =====================================================
// KEDIP MATA — hanya dari Core 1
// =====================================================
void pemicuKedipMata() {
  if (sedangBerbicara) return;
  tftPush(MATA_X, MATA_Y, LEBAR_MATA, TINGGI_MATA, mata_merem);
  delay(150);
  tftPush(MATA_X, MATA_Y, LEBAR_MATA, TINGGI_MATA, mata_melek);
}

// =====================================================
// SERIAL LOG HELPER
// =====================================================
#define W_LOG 52

void serialBar(char c = '-') {
  for (int i = 0; i < W_LOG; i++) Serial.print(c);
  Serial.println();
}

void serialRow(const char* tag, String val) {
  char buf[80];
  snprintf(buf, sizeof(buf), "  %-10s%s", tag, val.c_str());
  Serial.println(buf);
}

// =====================================================
// TASK FREERTOS: LIP SYNC (Core 0)
// =====================================================
void taskLipSync(void* pvParameters) {
  LipSyncData* d = (LipSyncData*) pvParameters;
  sedangBerbicara = true;

for (int i = 0; i < d->count; i++) {
    uint8_t b = d->frames[i];
    analogWrite(PIN_LED_BICARA, b);
    if (b > 60) renderMulutMangap();
    else        renderMulutMingkem();

    // Kedip singkat saat jeda bicara (brightness rendah)
    if (b == 0 && random(100) < 15) {   // 15% chance tiap frame jeda
        tftPush(MATA_X, MATA_Y, LEBAR_MATA, TINGGI_MATA, mata_merem);
        delay(100);
        tftPush(MATA_X, MATA_Y, LEBAR_MATA, TINGGI_MATA, mata_melek);
    }

    delay(d->interval_ms);
}

  // Fade out
  int last = (d->count > 0) ? d->frames[d->count - 1] : 0;
  for (int b = last; b > 0; b -= 20) {
    analogWrite(PIN_LED_BICARA, max(b, 0));
    delay(20);
  }
  analogWrite(PIN_LED_BICARA, 0);
  renderMulutMingkem();

  free(d);
  sedangBerbicara = false;
  serialRow("lipsync", "done");
  vTaskDelete(NULL);
}

void jalankanLipSync() {
  if (lipData.count == 0) return;
  LipSyncData* copy = (LipSyncData*) malloc(sizeof(LipSyncData));
  if (!copy) { Serial.println("  [err]  malloc gagal"); return; }
  memcpy(copy, &lipData, sizeof(LipSyncData));
  xTaskCreatePinnedToCore(taskLipSync, "LipSync", 4096, copy, 1, NULL, 0);
}

void jalankanLipSyncFallback(int durasi_ms) {
  if (durasi_ms <= 0) return;
  struct FP { int dur; };
  FP* p = (FP*) malloc(sizeof(FP));
  p->dur = durasi_ms;
  xTaskCreatePinnedToCore([](void* pv) {
    FP* fp = (FP*) pv;
    unsigned long start = millis();
    while (millis() - start < (unsigned long)fp->dur) {
      int pulse = random(40, 230);
      analogWrite(PIN_LED_BICARA, pulse);
      if (pulse > 75) renderMulutMangap();
      else            renderMulutMingkem();
      delay(random(60, 100));
      if (random(10) > 7) {
        analogWrite(PIN_LED_BICARA, 0);
        renderMulutMingkem();
        delay(80);
      }
    }
    analogWrite(PIN_LED_BICARA, 0);
    renderMulutMingkem();
    free(fp);
    vTaskDelete(NULL);
  }, "LipFallback", 2048, p, 1, NULL, 0);
}

// =====================================================
// WIFI — pendekatan konvensional dari versi lama
// blocking, tidak restart otomatis, bersih
// =====================================================
void koneksiWiFi() {
  Serial.printf("\n[WiFi] Menghubungkan ke: %s\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int percobaan = 0;
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
    percobaan++;
    if (percobaan > 30) {
      // Gagal 15 detik — berhenti coba, tidak restart
      // Loop() akan coba lagi saat dipanggil berikutnya
      Serial.println("\n[WiFi] Gagal konek, akan coba lagi nanti.");
      return;
    }
  }
  Serial.printf("\n[WiFi] Terhubung! IP: %s\n",
                WiFi.localIP().toString().c_str());
}

// =====================================================
// UDP DISCOVERY — sama persis dengan versi lama
// =====================================================
bool cariServer() {
  Serial.println("\n[UDP] Mencari Server Rei...");
  udp.begin(UDP_PORT);
  udp.beginPacket(IPAddress(255, 255, 255, 255), UDP_PORT);
  udp.print("SIAPA_SERVER_AI");
  udp.endPacket();

  unsigned long start = millis();
  while (millis() - start < 5000) {
    int packetSize = udp.parsePacket();
    if (packetSize > 0) {
      char incoming[32];
      int len = udp.read(incoming, sizeof(incoming) - 1);
      if (len > 0) {
        incoming[len] = '\0';
        if (String(incoming) == "SERVER_AI") {
          serverIP  = udp.remoteIP();
          serverURL = "http://" + serverIP.toString() + ":5000" + SERVER_PATH;
          Serial.printf("[UDP] Server ditemukan: %s\n", serverURL.c_str());
          udp.stop();
          return true;
        }
      }
    }
    delay(100);
  }
  udp.stop();
  Serial.println("[UDP] Server tidak ditemukan.");
  return false;
}

// =====================================================
// KIRIM PESAN — sama strukturnya dengan versi lama
// =====================================================
void kirimPesanKeRei(String pesanUser) {
  if (WiFi.status() != WL_CONNECTED) {
    koneksiWiFi();
    if (WiFi.status() != WL_CONNECTED) {
      Serial.println("[ERR] WiFi tidak tersedia.");
      return;
    }
  }
  if (serverURL == "") {
    if (!cariServer()) {
      Serial.println("[ERR] Server tidak ditemukan.");
      return;
    }
  }

  Serial.printf("\n[Kamu] : %s\n", pesanUser.c_str());
  Serial.println("[-] Mengirim ke Rei...");

  pesanUser.replace("\\", "\\\\");
  pesanUser.replace("\"", "\\\"");

  HTTPClient http;
  wifiClient.setTimeout(HTTP_TIMEOUT);
  http.begin(wifiClient, serverURL);
  http.setTimeout(HTTP_TIMEOUT);
  http.addHeader("Content-Type", "application/json");

  String jsonPayload = "{\"pesan\":\"" + pesanUser + "\"}";
  int httpCode = http.POST(jsonPayload);

  if (httpCode > 0) {
    String responseBody = http.getString();
    Serial.printf("[Rei JSON]: %s\n", responseBody.c_str());

    DynamicJsonDocument doc(8192);
    DeserializationError err = deserializeJson(doc, responseBody);
    if (err) {
      Serial.printf("[JSON ERR] %s\n", err.c_str());
      http.end();
      return;
    }

    const char* jawaban  = doc["jawaban"]         | "(...)";
    int         dur_ms   = doc["durasi_ms"]       | 0;
    int         interval = doc["lip_interval_ms"] | 60;
    const char* moodRaw  = doc["mood"]            | "";
    int         affRaw   = doc["affection"]       | currentAffection;
    JsonArray   lipArr   = doc["lip_sync"].as<JsonArray>();

    if (strlen(moodRaw) > 0) currentMood = String(moodRaw);
    currentAffection = affRaw;

    Serial.printf("[Rei]  : %s\n", jawaban);
    Serial.printf("[Mood] : %s | Aff: %d\n", currentMood.c_str(), currentAffection);

    lipData.count       = 0;
    lipData.interval_ms = interval;

    if (!lipArr.isNull() && lipArr.size() > 0) {
      int cnt = min((int)lipArr.size(), MAX_LIP_FRAMES);
      for (int i = 0; i < cnt; i++) {
        lipData.frames[i] = (uint8_t) constrain((int)lipArr[i], 0, 255);
      }
      lipData.count = cnt;
      Serial.printf("[LIP] %d frames @ %dms\n", cnt, interval);
      jalankanLipSync();
    } else {
      Serial.println("[LIP] Array kosong, pakai fallback.");
      jalankanLipSyncFallback(dur_ms);
    }

  } else {
    Serial.printf("[HTTP ERR] %d — %s\n",
                  httpCode, http.errorToString(httpCode).c_str());
    serverURL = "";
  }

  http.end();
}

// =====================================================
// SETUP
// =====================================================
void setup() {
  Serial.begin(115200);
  delay(500);

  // Mutex sebelum TFT init
  tftMutex = xSemaphoreCreateMutex();

  // Init TFT
  tft.init();
  tft.setRotation(0);
  tft.setSwapBytes(true);
  renderMukaAwal();

  // Init LED
  pinMode(PIN_LED_BICARA, OUTPUT);
  analogWrite(PIN_LED_BICARA, 0);

  // Startup blink
  for (int i = 0; i < 3; i++) {
    analogWrite(PIN_LED_BICARA, 200); delay(120);
    analogWrite(PIN_LED_BICARA, 0);   delay(120);
  }

  serialBar('=');
  Serial.println("  REI AI ROBOT — AVATAR ONLINE");
  serialBar('-');
  serialRow("tft",   "st7789 240x240");
  serialRow("led",   "pin 13 lip sync");
  serialRow("mutex", "ready");

  // WiFi & server — sama dengan versi lama
  koneksiWiFi();
  cariServer();

  serialBar('=');
  Serial.println("  ready — ketik pesan + enter");
  Serial.println("  /status  info koneksi");
  Serial.println("  /cari    cari ulang server");
  serialBar('=');
  Serial.println();

  intervalKedipAcak  = random(3000, 7000);
  waktuKedipTerakhir = millis();
}

// =====================================================
// LOOP
// =====================================================
void loop() {
  // Cek WiFi — kalau putus, coba reconnect
  // Tidak restart, tidak loop tak terbatas
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[WiFi] Terputus, reconnecting...");
    koneksiWiFi();
    serverURL = "";
    return;
  }

  // Input dari Serial Monitor
  if (Serial.available() > 0) {
    String msg = Serial.readStringUntil('\n');
    msg.trim();
    if (msg.length() == 0) return;

    if (msg == "/status") {
      serialBar('-');
      serialRow("wifi",   WiFi.localIP().toString());
      serialRow("server", serverURL == "" ? "not found" : serverURL);
      serialRow("mood",   currentMood);
      serialRow("aff",    String(currentAffection));
      serialRow("speak",  sedangBerbicara ? "yes" : "no");
      serialBar('-');
      return;
    }
    if (msg == "/cari") { serverURL = ""; cariServer(); return; }

    kirimPesanKeRei(msg);
  }

  // Kedip mata otomatis
  if (millis() - waktuKedipTerakhir > intervalKedipAcak) {
    pemicuKedipMata();
    waktuKedipTerakhir = millis();
    intervalKedipAcak  = random(3000, 7000);
  }
}