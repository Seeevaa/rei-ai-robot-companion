from flask import Flask, request, jsonify
import requests
import json
import socket
import threading
import pygame
import os
import time
import wave
import hashlib
import logging
import sys
from dotenv import load_dotenv

load_dotenv()  # baca dari .env di folder yang sama

app = Flask(__name__)
pygame.mixer.init()

# =====================================================
# LOGGING SETUP
# =====================================================
class BlockFormatter(logging.Formatter):
    W = 56  # block width
    LEVEL_PREFIX = {
        logging.DEBUG:    "dbg",
        logging.INFO:     "   ",
        logging.WARNING:  "wrn",
        logging.ERROR:    "err",
        logging.CRITICAL: "!!!",
    }

    def format(self, record):
        msg = record.getMessage()
        if msg == "__REQ_START__" or msg == "__REQ_END__":
            return ""

        prefix = self.LEVEL_PREFIX.get(record.levelno, "   ")
        tag    = getattr(record, "tag", "")
        val    = getattr(record, "val", "")

        if tag:
            line = f"  {tag:<10}{val}"
        else:
            line = f"  {msg}"

        if record.levelno >= logging.ERROR:
            return f"  [{prefix}] {msg}"
        return line

handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(BlockFormatter())

log = logging.getLogger("rei")
log.setLevel(logging.DEBUG)
log.addHandler(handler)
log.propagate = False

def _bar(char="="):
    return char * 58

def req_start(pesan):
    waktu = time.strftime("%H:%M:%S")
    print(_bar("="))
    print(f">> INCOMING REQUEST [{waktu}]")
    print(f"   \"{pesan}\"")
    print(_bar("-"))

def req_end():
    print(_bar("="))
    print()

def log_console_row(label, value):
    print(f"    {label:<13}: {value}")

# =====================================================
# KONFIGURASI UTAMA (INTEGRASI GPT-SoVITS & GEMINI)
# Semua nilai sensitif dibaca dari file .env
# Salin .env.example → .env dan isi nilainya
# =====================================================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

GEMINI_MODELS = [
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3-flash",
    "gemini-3.5-flash",
]

# PENGATURAN MESIN SUARA GPT-SoVITS
SOVITS_URL      = os.getenv("SOVITS_URL",      "http://localhost:9880/tts")
REF_AUDIO_PATH  = os.getenv("REF_AUDIO_PATH")   # path ke file WAV referensi 3-5 detik
PROMPT_TEXT     = os.getenv("PROMPT_TEXT")       # transkripsi akurat dari audio referensi
PROMPT_LANG     = os.getenv("PROMPT_LANG",      "en")   # bahasa audio referensi
TEXT_LANG       = os.getenv("TEXT_LANG",        "en")   # bahasa output TTS

MEMORY_FILE          = "long_term_memory.json"
UDP_PORT             = 8888
MAX_EVENTS           = 30
CHAT_HISTORY         = 10
LIP_SYNC_INTERVAL_MS = 60

DEBUG_MODE      = False
RIWAYAT_CHAT    = []
_RESPONSE_CACHE = {}

# =====================================================
# TEMPLATE DEFAULT
# =====================================================
TEMPLATE_MEMORI = {
    "ai_info": {"name": "Rei", "display_name": "レイ", "version": "1.0"},
    "user_info": {"nama": "Seva", "status": "Mahasiswa", "hobi": ["IoT", "Robotika AI"]},
    "relationship": {"affection": 61, "trust": 60, "comfort": 71, "embarrassment": 83, "jealousy": 8},
    "emotion": {"current_mood": "tenang", "energy": 70, "stress": 2},
    "personality": {"type": "introvert", "kindness": 95, "tsundere": 18,
                    "playfulness": 42, "curiosity": 81, "romantic": 48, "initiative": 22},
    "internal_state": {"sleepiness": 30, "loneliness": 20, "desire_to_talk": 68,
                       "desire_for_attention": 57, "confidence": 45},
    "speech": {"language": "English", "politeness": "casual",
               "emoji_probability": 0.08, "max_sentence": 4, "nickname": "Seva"},
    "memory": {
        "favorite_topic": ["AI", "ESP32", "Programming", "Japan"],
        "important_events": [
            "Seva sedang membangun AI Companion robot.",
            "Seva ingin magang dan bekerja di Jepang.",
            "Seva sering kehabisan API token karena riset IoT.",
            "Seva menyukai percakapan yang tenang.",
            "Seva senang berdiskusi tentang filosofi."
        ],
        "shared_memories": []
    },
    "last_interaction": time.time()
}

# =====================================================
# MEMORY FUNCTIONS
# =====================================================
def load_memory():
    if not os.path.exists(MEMORY_FILE):
        log.warning("memory file not found — creating from template")
        save_memory(TEMPLATE_MEMORI)
        return TEMPLATE_MEMORI.copy()
    with open(MEMORY_FILE, 'r', encoding='utf-8') as f:
        return json.load(f)

def save_memory(data):
    with open(MEMORY_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def tambah_memori(db_memori, fakta):
    fakta = fakta.strip()
    if not fakta or fakta in db_memori["important_events"]:
        return
    evicted = None
    if len(db_memori["important_events"]) >= MAX_EVENTS:
        evicted = db_memori["important_events"].pop(0)
    db_memori["important_events"].append(fakta)
    return evicted

# =====================================================
# AUDIO SYSTEM
# =====================================================
def eksekusi_audio(filename):
    try:
        pygame.mixer.music.load(filename)
        pygame.mixer.music.set_volume(1.0)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
        pygame.mixer.music.stop()
        pygame.mixer.music.unload()
        os.remove(filename)
    except Exception as e:
        log.error(f"audio playback failed: {e}")

# =====================================================
# UDP DISCOVERY
# =====================================================
def udp_discovery():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("", UDP_PORT))
    log.info(f"udp discovery active on port {UDP_PORT}")
    while True:
        try:
            data, addr = sock.recvfrom(1024)
            if data.decode().strip() == "SIAPA_SERVER_AI":
                sock.sendto(b"SERVER_AI", addr)
        except:
            pass

# =====================================================
# GEMINI — ROTATION + CACHE
# =====================================================
def buat_url_gemini(model):
    return (f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={GEMINI_API_KEY}")

def panggil_gemini_dengan_rotasi(payload, headers):
    for model in GEMINI_MODELS:
        try:
            r = requests.post(buat_url_gemini(model), json=payload,
                              headers=headers, timeout=45)
            if r.status_code == 200:
                return r, model
            else:
                print(f"   [Rotation] Skip model: {model} (Status: {r.status_code})")
                continue
        except Exception as e:
            print(f"   [Rotation] Skip model: {model} (Error: {e})")
            continue
    return None, None

def panggil_gemini_cached(pesan, payload, headers):
    key = hashlib.md5(pesan.strip().lower().encode()).hexdigest()
    if key in _RESPONSE_CACHE:
        return _RESPONSE_CACHE[key], True, "[cache]"
    r, model_used = panggil_gemini_dengan_rotasi(payload, headers)
    if r is None:
        return None, False, None
    try:
        raw  = r.json()['candidates'][0]['content']['parts'][0]['text']
        data = json.loads(raw)
        _RESPONSE_CACHE[key] = data
        return data, False, model_used
    except Exception as e:
        log.error(f"parse error: {e} | raw: {r.text[:200]}")
        return None, False, None

# =====================================================
# DEBUG SIMULATION
# =====================================================
def buat_respons_debug(pesan, mood_saat_ini):
    p = pesan.lower()
    if any(k in p for k in ["sedih", "nangis", "galau", "down"]):
        return {"jawaban": "セヴァ…悲しいの？そっか。ここにいるよ。",
                "delta_affection": 3, "delta_trust": 2, "delta_comfort": 4,
                "delta_embarrassment": 0, "delta_stress": -2,
                "mood_baru": "khawatir", "memori_baru": "Seva merasa sedih."}
    elif any(k in p for k in ["halo", "hai", "hello", "ohayou"]):
        return {"jawaban": "…あ。来たんだ。うん。",
                "delta_affection": 1, "delta_trust": 1, "delta_comfort": 1,
                "delta_embarrassment": 5, "delta_stress": 0,
                "mood_baru": "malu", "memori_baru": ""}
    else:
        return {"jawaban": "…うん。聞いてるよ。",
                "delta_affection": 1, "delta_trust": 0, "delta_comfort": 1,
                "delta_embarrassment": 2, "delta_stress": 0,
                "mood_baru": mood_saat_ini, "memori_baru": ""}

# =====================================================
# CORE FLASK ENDPOINT
# =====================================================
@app.route('/chat', methods=['POST'])
def terima_pesan():
    global RIWAYAT_CHAT

    M         = load_memory()
    ai_inf    = M["ai_info"]
    user      = M["user_info"]
    rel       = M["relationship"]
    emo       = M["emotion"]
    pers      = M["personality"]
    ist       = M["internal_state"]
    db_memori = M["memory"]

    data           = request.json
    pesan_dari_esp = data.get('pesan', '')

    req_start(pesan_dari_esp)

    # --------------------------------------------------
    # ATRIBUT PASIF (WAKTU BERLALU)
    # --------------------------------------------------
    now   = time.time()
    lalu  = M.get("last_interaction", now)
    menit = min((now - lalu) / 60.0, 1440.0)

    ist["loneliness"] = max(0, min(100, int(ist["loneliness"] + menit * 0.2)))
    emo["energy"]     = max(0, min(100, int(emo["energy"]     + menit * 0.5)))
    emo["energy"]     = max(0, min(100, emo["energy"] - 2))
    ist["loneliness"] = max(0, min(100, ist["loneliness"] - 5))

    jam = time.localtime(now).tm_hour
    if 22 <= jam or jam < 5:
        ist["sleepiness"] = max(0, min(100, int(ist["sleepiness"] + 15)))
    elif 12 <= jam <= 14:
        ist["sleepiness"] = max(0, min(100, int(ist["sleepiness"] + 5)))
    else:
        ist["sleepiness"] = max(0, min(100, int(ist["sleepiness"] - 10)))

    # --------------------------------------------------
    # SYSTEM PROMPT
    # --------------------------------------------------
    hobi_str   = ", ".join(user["hobi"])
    memori_str = ("\n".join(f"- {e}" for e in db_memori["important_events"])
                  if db_memori["important_events"] else "Belum ada.")

    system_instruction = (
        f"You are {ai_inf['name']} ({ai_inf['display_name']}), "
        f"the AI soul of a physical companion robot.\n"
        f"Your user is {user['nama']}, a {user['status']} who likes {hobi_str}.\n\n"
        f"PERSONALITY:\n"
        f"- Type: {pers['type']} | Kindness: {pers['kindness']}/100 "
        f"| Tsundere: {pers['tsundere']}/100 | Playfulness: {pers['playfulness']}/100\n"
        f"- Curiosity: {pers['curiosity']}/100 | Romantic: {pers['romantic']}/100 "
        f"| Initiative: {pers['initiative']}/100\n\n"
        f"CURRENT STATE:\n"
        f"- Affection: {rel['affection']}/100 | Trust: {rel['trust']}/100 "
        f"| Comfort: {rel['comfort']}/100 | Embarrassment: {rel['embarrassment']}/100\n"
        f"- Mood: {emo['current_mood']} | Energy: {emo['energy']}/100 "
        f"| Sleepiness: {ist['sleepiness']}/100 | Loneliness: {ist['loneliness']}/100\n\n"
        f"STATE-DRIVEN BEHAVIOR:\n"
        f"- sleepiness > 70 → shorter, quieter responses\n"
        f"- loneliness > 60 → warmer, more present\n"
        f"- embarrassment > 80 → quieter, avoids direct expression\n"
        f"- comfort > 70 → more relaxed, may ask a genuine question\n\n"
        f"LONG-TERM MEMORY:\n{memori_str}\n\n"
        f"SPEECH RULES:\n"
        f"- CASUAL English only. No desu/masu. Address user as 'Seva'.\n" 
        f"- Natural sentence length. Let her express her thoughts fully, warmly, and emotionally without forcing the answer to be short.\n"
        f"- Uses fillers: um, well, like when appropriate.\n\n"
        "{\n"
        "  \"jawaban\": \"(English, max 25 words)\",\n"  
        "  \"delta_affection\": 0,\n"
        "  \"delta_trust\": 0,\n"
        "  \"delta_comfort\": 0,\n"
        "  \"delta_embarrassment\": 0,\n"
        "  \"delta_stress\": 0,\n"
        "  \"mood_baru\": \"(mood in English, one word)\",\n"
        "  \"memori_baru\": \"(new fact or empty string)\"\n"
        "}"
    )

    RIWAYAT_CHAT.append({"role": "user", "parts": [{"text": pesan_dari_esp}]})
    if len(RIWAYAT_CHAT) > CHAT_HISTORY:
        RIWAYAT_CHAT = RIWAYAT_CHAT[-CHAT_HISTORY:]

    balasan_jepang = "…ごめん、うまく整理できなかった。"
    durasi_ms      = 0
    lip_sync       = []
    mood_baru      = emo["current_mood"]

    try:
        # --------------------------------------------------
        # PANGGIL AI (GEMINI ENGINE)
        # --------------------------------------------------
        if DEBUG_MODE:
            ai_data    = buat_respons_debug(pesan_dari_esp, emo["current_mood"])
            model_used = "[debug]"
            from_cache = False
        else:
            payload = {
                "contents": RIWAYAT_CHAT,
                "systemInstruction": {"parts": [{"text": system_instruction}]},
                "safetySettings": [
                    {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT",  "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_HATE_SPEECH",         "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_HARASSMENT",          "threshold": "BLOCK_NONE"},
                    {"category": "HARM_CATEGORY_DANGEROUS_CONTENT",   "threshold": "BLOCK_NONE"}
                ],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "temperature": 0.75,
                    "maxOutputTokens": 240
                }
            }
            headers = {"Content-Type": "application/json"}
            ai_data, from_cache, model_used = panggil_gemini_cached(pesan_dari_esp, payload, headers)

            if ai_data is None:
                ai_data = {
                    "jawaban": "ごめん、今ちょっと…少し待って。",
                    "delta_affection": 0, "delta_trust": 0,
                    "delta_comfort": 0, "delta_embarrassment": 0, "delta_stress": 3,
                    "mood_baru": emo["current_mood"], "memori_baru": ""
                }
                model_used = "[fallback]"

        # --------------------------------------------------
        # PARSING DATA RESPONS
        # --------------------------------------------------
        balasan_jepang = ai_data.get("jawaban", "…")
        mood_baru      = ai_data.get("mood_baru", emo["current_mood"])
        fakta_baru     = ai_data.get("memori_baru", "")

        d_aff = ai_data.get("delta_affection",    0)
        d_tru = ai_data.get("delta_trust",         0)
        d_com = ai_data.get("delta_comfort",       0)
        d_emb = ai_data.get("delta_embarrassment", 0)
        d_str = ai_data.get("delta_stress",        0)

        # SECTOR 1: COGNITIVE CORE
        print("[⚡] COGNITIVE CORE")
        log_console_row("Model", f"{model_used} [OK]")
        status_cache = "HIT (0ms latency)" if from_cache else "MISS (API Call)"
        log_console_row("Cache Status", status_cache)
        print()

        # SECTOR 2: MEMORY STORAGE
        print("[🧠] MEMORY STORAGE")
        if fakta_baru:
            evicted = tambah_memori(db_memori, fakta_baru)
            if evicted:
                log_console_row("Evicted Segment", f"'{evicted}'")
            log_console_row("New Segment", f"'{fakta_baru}'")
        else:
            log_console_row("New Segment", "None detected")
        log_console_row("Total Slots", f"{len(db_memori['important_events'])} / {MAX_EVENTS} Active Fact Blocks")
        print()

        # Update database emosi
        rel["affection"]     = max(0, min(100, int(rel["affection"]     + d_aff * 0.2)))
        rel["trust"]         = max(0, min(100, int(rel["trust"]         + d_tru * 0.1)))
        rel["comfort"]       = max(0, min(100, int(rel["comfort"]       + d_com * 0.8)))
        rel["embarrassment"] = max(0, min(100, int(rel["embarrassment"] + d_emb)))
        emo["stress"]        = max(0, min(100, int(emo["stress"]        + d_str)))
        emo["current_mood"]  = mood_baru
        M["last_interaction"] = now
        save_memory(M)

        # SECTOR 3: OUTPUT GENERATED
        print("[💬] OUTPUT GENERATED")
        log_console_row("Rei Verbal", balasan_jepang)
        log_console_row("Internal Mood", mood_baru)
        print()

        # SECTOR 4: INTERNAL STATS
        print("[📊] INTERNAL STATS")
        print(f"    Psychology   |  Aff: {rel['affection']}  |  Tru: {rel['trust']}  |  Com: {rel['comfort']}  |  Emb: {rel['embarrassment']}")
        print(f"    Vitals       |  Nrg: {emo['energy']}  |  Slp: {ist['sleepiness']}  |  Lon: {ist['loneliness']}  |  Str: {emo['stress']}")
        print()

        # --------------------------------------------------
        # GPT-SoVITS AUDIO + SIMULATED LIP SYNC PIPELINE
        # --------------------------------------------------
        print("[🔊] HARDWARE EMISSION")
        try:
            sovits_params = {
                "text": balasan_jepang,
                "text_lang": TEXT_LANG,
                "ref_audio_path": REF_AUDIO_PATH,
                "prompt_text": PROMPT_TEXT,
                "prompt_lang": PROMPT_LANG,
                "speed": 2
            }

            s_res = requests.get(SOVITS_URL, params=sovits_params, timeout=45)
            
            # --- VALIDASI CRITIQUE 2: Cek tipe konten respon SoVITS ---
            if s_res.status_code != 200 or s_res.headers.get('Content-Type', '') not in ['audio/wav', 'audio/x-wav']:
                raise Exception(f"SoVITS return bukan WAV (Status {s_res.status_code}): {s_res.text[:200]}")

            fname = f"rei_{int(now)}.wav"
            with open(fname, "wb") as f:
                f.write(s_res.content)
                
            with wave.open(fname, "rb") as wf:
                durasi_ms = int((wf.getnframes() / float(wf.getframerate())) * 1000) + 500

            # SIMULASI PEMBANGKIT LIP SYNC ADAPTIF
            num_frames = int(durasi_ms / LIP_SYNC_INTERVAL_MS) + 1
            for idx in range(num_frames):
                if idx % 4 == 0:
                    lip_sync.append(0)    
                elif idx % 4 == 2:
                    lip_sync.append(140)  
                else:
                    lip_sync.append(220)  
            lip_sync.extend([0] * 5)      

            threading.Thread(target=eksekusi_audio, args=(fname,), daemon=True).start()
            log_console_row("GPT-SoVITS", f"{durasi_ms} ms standalone WAV compiled by CPUFast")
            log_console_row("LipSync", f"{len(lip_sync)} simulated frame structures pushed to ESP32")

        except Exception as ve:
            log.error(f"gpt-sovits pipeline failure: {ve}")
            log_console_row("GPT-SoVITS", "Failed — audio bypass active")
            log_console_row("LipSync", "0 frames generated")
            durasi_ms = 3000
            lip_sync  = []

        RIWAYAT_CHAT.append({"role": "model", "parts": [{"text": balasan_jepang}]})

    except Exception as e:
        log.error(f"critical processing exception: {e}")
        balasan_jepang = "…エラー。ごめんね。"

    req_end()

    return jsonify({
        "jawaban":         balasan_jepang,
        "durasi_ms":       durasi_ms,
        "lip_sync":        lip_sync,
        "lip_interval_ms": LIP_SYNC_INTERVAL_MS,
        "mood":            mood_baru,
        "affection":       rel["affection"]
    })

# =====================================================
# STATUS ENDPOINT
# =====================================================
@app.route('/status', methods=['GET'])
def status():
    M = load_memory()
    return jsonify({
        "server":      "Rei AI Server v1 (SoVITS Core)",
        "debug_mode":  DEBUG_MODE,
        "models":      GEMINI_MODELS,
        "mood":        M["emotion"]["current_mood"],
        "affection":   M["relationship"]["affection"],
        "trust":       M["relationship"]["trust"],
        "comfort":     M["relationship"]["comfort"],
        "sleepiness":  M["internal_state"]["sleepiness"],
        "loneliness":  M["internal_state"]["loneliness"],
        "total_memori":len(M["memory"]["important_events"]),
        "max_memori":  MAX_EVENTS,
        "cache_size":  len(_RESPONSE_CACHE)
    })

@app.route('/reset_cache', methods=['POST'])
def reset_cache():
    global _RESPONSE_CACHE
    n = len(_RESPONSE_CACHE)
    _RESPONSE_CACHE = {}
    log.info(f"cache cleared — {n} entries removed")
    return jsonify({"ok": True, "cleared": n})

# =====================================================
# MAIN INITIALIZATION
# =====================================================
if __name__ == '__main__':
    print(_bar("="))
    print(">> INITIALIZING TACTICAL REI AI SERVER v1 (GPT-SoVITS)")
    print(_bar("-"))

    # --- VALIDASI ENV VARIABLES ---
    _missing = [k for k, v in {
        "GEMINI_API_KEY": GEMINI_API_KEY,
        "REF_AUDIO_PATH": REF_AUDIO_PATH,
        "PROMPT_TEXT":    PROMPT_TEXT,
    }.items() if not v]
    if _missing:
        print(f"[FATAL] Variabel berikut belum diisi di .env: {', '.join(_missing)}")
        print("Salin .env.example → .env dan lengkapi nilainya.")
        sys.exit(1)

    # --- VALIDASI CRITIQUE 1: Cek path audio referensi saat startup ---
    if not os.path.exists(REF_AUDIO_PATH):
        print(f"[FATAL] Ref audio tidak ditemukan: {REF_AUDIO_PATH}")
        print("Sistem dihentikan. Tolong perbaiki path audio sebelum menjalankan server.")
        sys.exit(1)

    log_console_row("Core Status", "ONLINE")
    log_console_row("Debug Engine", "ACTIVE" if DEBUG_MODE else "off")
    log_console_row("Active Model", GEMINI_MODELS[0])
    log_console_row("SoVITS URL", SOVITS_URL)
    log_console_row("Target Storage", os.path.basename(MEMORY_FILE))
    print(_bar("="))
    print()

    threading.Thread(target=udp_discovery, daemon=True).start()
    app.run(host='0.0.0.0', port=5000, debug=True, use_reloader=False)