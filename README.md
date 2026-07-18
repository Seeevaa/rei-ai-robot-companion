# Rei AI Robot

AI Companion robot berbasis ESP32 dengan wajah anime, emosi dinamis, memori jangka panjang, dan suara hasil kloning via GPT-SoVITS.

**Stack:** Python (Flask) · Google Gemini API · GPT-SoVITS · ESP32 · TFT ST7789 · Faster Whisper

---

## Struktur Project

```
rei-ai-robot/
├── server.py           # Server AI utama (Flask + Gemini + GPT-SoVITS)
├── stt_client.py       # Speech-to-Text client (Faster Whisper → ESP32)
├── esp_32.ino          # Firmware ESP32 (TFT avatar + lip sync + WiFi)
├── secrets.h           # ← BUAT SENDIRI dari secrets.h.example (tidak di-push)
├── secrets.h.example   # Template secrets.h
├── .env                # ← BUAT SENDIRI dari .env.example (tidak di-push)
├── .env.example        # Template .env
└── long_term_memory.json  # ← Dibuat otomatis saat server pertama jalan
```

---

## Setup Cepat

### 1. Clone dan siapkan credentials

```bash
git clone https://github.com/username/rei-ai-robot.git
cd rei-ai-robot

# Salin template dan isi nilainya
cp .env.example .env
```

Edit `.env`:
```
GEMINI_API_KEY=api-key-gemini-kamu
REF_AUDIO_PATH=C:/path/ke/audio-referensi.wav
PROMPT_TEXT=Transkripsi audio referensi
PROMPT_LANG=en
TEXT_LANG=en
```

Untuk ESP32, salin `secrets.h.example` → `secrets.h` dan isi WiFi:
```cpp
#define WIFI_SSID     "NamaWiFiKamu"
#define WIFI_PASSWORD "PasswordWiFiKamu"
```

### 2. Install dependensi Python

```bash
pip install flask requests pygame python-dotenv faster-whisper sounddevice numpy scipy pyserial
```

### 3. Jalankan GPT-SoVITS

Pastikan GPT-SoVITS API berjalan di `http://localhost:9880` sebelum menjalankan server.

### 4. Jalankan server

```bash
python server.py
```

### 5. Upload firmware ke ESP32

Buka `esp_32.ino` di Arduino IDE, pastikan `secrets.h` sudah ada di folder yang sama, lalu upload.

### 6. (Opsional) Jalankan STT client

```bash
python stt_client.py
```

---

## Konfigurasi Bahasa

Untuk mengubah bahasa Rei, edit 3 hal di `.env` dan 1 baris di `server.py`:

| Yang diubah | Jepang | Indonesia | Inggris |
|---|---|---|---|
| `.env` → `TEXT_LANG` | `ja` | `id` | `en` |
| `.env` → `PROMPT_LANG` | `en`* | `en`* | `en` |
| `long_term_memory.json` → `speech.language` | `Japanese` | `Indonesian` | `English` |
| `server.py` → rule di `system_instruction` | `CASUAL Japanese only` | `CASUAL Indonesian only` | `CASUAL English only` |

*Audio referensi tetap Inggris, tidak perlu diganti.

---

## Hardware

- ESP32 (4MB flash, tanpa PSRAM diperlukan)
- Layar TFT ST7789 240×240 (SPI)
- LED pada Pin 13 (lip sync)
- Mikrofon (untuk stt_client.py)

---

## Lisensi

Project ini dibuat untuk keperluan riset dan pembelajaran.
