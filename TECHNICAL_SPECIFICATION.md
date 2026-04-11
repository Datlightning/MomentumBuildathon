# Technical specification — Retail audio intelligence (Mometum)

**Source of truth for product intent:** [`masterclass.md`](./masterclass.md)

**Scope:** End-to-end design for a **Python**-centric pipeline (audio ingest → ASR → NLP/sentiment → fusion → alerts), a **Flask** web application with a **Tailwind CSS** UI, and **ESP32** remote modules.

**Processing modes (pick one; hybrid supported):**

| Mode | When to use |
|------|-------------|
| **Google Cloud APIs (free tiers)** | Prefer **Google Cloud Speech-to-Text** for ASR and **Cloud Natural Language API** for sentiment—both have **ongoing monthly free allowances** (see §12). Best quality with minimal local GPU. |
| **Fully local (zero cloud AI spend)** | **`faster-whisper`** + local **transformers** / VADER—no per-request cloud cost; higher server CPU/GPU load. |

**Document status:** Implementation-ready. **Confirm current free-tier limits** on [Speech-to-Text pricing](https://cloud.google.com/speech-to-text/pricing) and [Natural Language pricing](https://cloud.google.com/natural-language/pricing) before production; Google may change quotas.

---

## 1. Goals and constraints

| Goal | Technical implication |
|------|----------------------|
| Minimize recurring **API spend** | Prefer **Google STT + Natural Language** while staying inside **free tiers**; enforce **VAD**, **clip length caps**, and **monthly quotas** in code. Fall back to **local ASR/sentiment** when quota is exhausted or `ASR_BACKEND=local`. |
| Python for audio + NLP + sentiment | Single language for batch jobs, streaming workers, and glue to hardware. |
| ESP32 remote modules | Ingest **telemetry + optional audio chunks** over **Wi-Fi**; Python receives via **HTTP** and/or **MQTT**. |
| Flask + Tailwind frontend | Flask serves HTML; Tailwind via **CDN** (zero Node build) or optional **Tailwind CLI** for production CSS purging. |
| Privacy-by-design (see masterclass) | Short audio retention, aggregate dashboards, configurable redaction. |

---

## 2. System architecture

### 2.1 Logical view

```
┌─────────────────┐     Wi-Fi / LAN      ┌──────────────────────────────────────┐
│  ESP32 module   │ ──────────────────► │           Ingest layer (Python)       │
│  (per lane/zone)│   HTTP and/or MQTT │  auth, validation, dedupe, queue      │
└─────────────────┘                    └───────────────────┬──────────────────┘
                                                         │
                        ┌────────────────────────────────┼────────────────────────────────┐
                        ▼                                ▼                                ▼
              ┌──────────────────┐            ┌────────────────────┐            ┌─────────────────┐
              │  Audio worker    │            │  NLP / sentiment   │            │  Alert engine   │
              │  VAD, resample,  │            │  Google Language   │            │  thresholds,    │
              │  ASR (Google/local)│          │  or local models   │            │  cooldowns,     │
              └────────┬─────────┘            └─────────┬──────────┘            │  escalation     │
                         │                              │                       └────────┬────────┘
                         └──────────────┬───────────────┘                                │
                                        ▼                                                ▼
                              ┌─────────────────────┐                         ┌──────────────────┐
                              │  Fusion + storage   │                         │  Flask web app   │
                              │  SQLite + files     │                         │  Tailwind UI     │
                              └─────────────────────┘                         └──────────────────┘
```

### 2.2 Process model (recommended)

| Process | Role |
|---------|------|
| **`ingest` service** | Flask (or hypercorn/waitress) exposes `/api/ingest/*`; validates device tokens; pushes work to a **queue** (see §6). |
| **`worker` process(es)** | Consumes queue items: run VAD → ASR → NLP → write DB; emits **alert events** to alert engine. |
| **`web` process** | Same Flask app or separate worker thread: dashboards, alert list, zone map, admin. |

For hackathons and small pilots, **single process Flask + background thread + `queue.Queue`** is acceptable; for production, split workers (Celery/RQ) or at least separate systemd units.

---

## 3. Technology stack (decisions)

### 3.1 Core runtime

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Language | **Python 3.11+** | Ecosystem for audio, ML, and hardware glue. |
| Web framework | **Flask 3.x** | Lightweight, explicit routes, easy Jinja2 templates. |
| WSGI server | **Waitress** (Windows-friendly) or **Gunicorn** (Linux) | Production-grade; avoid `flask run` in prod. |
| DB | **SQLite** (v1); **PostgreSQL** optional later | Zero ops cost; SQLAlchemy ORM for portability. |
| Queue (minimal) | **`queue.Queue` + threads** or **RQ + Redis** | RQ/Redis when you need restarts and multiple workers. |
| Config | **Pydantic Settings** + `.env` | Typed config; secrets not in repo. |

### 3.2 Audio processing (Python, free)

| Concern | Library / approach | Notes |
|---------|-------------------|--------|
| Decode / I/O | **`soundfile`** (libsndfile), **`numpy`** | WAV/FLAC preferred from ESP32 or edge recorder. |
| Resampling | **`soxr`** or **`librosa`** | ASR models expect 16 kHz mono often. |
| Voice activity detection | **`webrtcvad`** (wrapper) or **energy + spectral gate** in pure NumPy | Reduces ASR cost by skipping silence. |
| Format conversion | **`ffmpeg`** (CLI) optional | If ESP32 sends compressed audio; call subprocess with care. |

Pre-ASR **VAD** still recommended so you do not burn **STT minutes** on silence.

### 3.3 Speech-to-text (ASR) — Google Cloud (free tier) + local fallback

#### Option A — **Google Cloud Speech-to-Text** (recommended for quality on modest hardware)

| Topic | Detail |
|-------|--------|
| **Why** | Strong multilingual models, good noisy-environment behavior, managed scaling. |
| **Free tier (always-on)** | **Speech-to-Text V1 API:** Google’s published pricing includes **no charge for the first 60 minutes** of standard recognition **per billing account per month** (same monthly clock; verify SKU “with/without data logging” on the [pricing page](https://cloud.google.com/speech-to-text/pricing)). **Beyond that**, per-minute fees apply—your worker must **track `stt_minutes_used_month`** and **stop or fall back** before overrun. |
| **V2 API** | Priced differently; for **free-tier alignment** use **V1** `Recognize` / `LongRunningRecognize` unless you explicitly opt into V2 and accept cost. |
| **Python** | Official client: **`google-cloud-speech`** (`google.cloud.speech_v1`). Use **application default credentials** locally (`gcloud auth application-default login`) or a **service account JSON** on the server (`GOOGLE_APPLICATION_CREDENTIALS`). |
| **Audio** | Send **LINEAR16**, **16 kHz** mono when possible; match `Encoding` and `sample_rate_hertz` in `RecognitionConfig`. |

**Implementation sketch:** `SpeechClient` → build `RecognitionAudio` from bytes or GCS URI → read `results[0].alternatives[0].transcript` → pass to sentiment + topics.

#### Option B — **Fully local ASR** (zero cloud STT cost)

| Option | When to use | Python integration |
|--------|-------------|-------------------|
| **[`faster-whisper`](https://github.com/SYSTRAN/faster-whisper)** | Default when `ASR_BACKEND=local` | `from faster_whisper import WhisperModel`; load once per worker. |
| **`vosk`** | Very constrained CPU | Lightweight models. |
| **Whisper.cpp** subprocess | Prebuilt binary | Parse JSON stdout. |

**Language:** Start **English-only**; STT can set `language_code` or use auto-detect where supported.

### 3.4 NLP and sentiment — Google Natural Language API (free tier) + local fallback

#### Option A — **Google Cloud Natural Language API** (sentiment)

| Topic | Detail |
|-------|--------|
| **Endpoint** | `documents.analyzeSentiment` — returns **`documentSentiment.score`** (−1…+1) and **`magnitude`**, plus per-sentence scores. See [Analyzing sentiment](https://cloud.google.com/natural-language/docs/analyzing-sentiment). |
| **Free tier** | Published pricing: **Sentiment analysis** bills in **1,000-character units**; the **first 5,000 units per month** are **free**, then tiered per-character pricing applies ([pricing](https://cloud.google.com/natural-language/pricing)). **Batch short transcripts** into one request when it makes sense (respect max request size), and **truncate** very long text to control units. |
| **Python** | **`google-cloud-language`** (`google.cloud.language_v2` or v1) with the same credentials as STT. |
| **Why pair with Google STT** | One GCP project, one billing account, unified quotas dashboard, IAM for service accounts. |

#### Option B — **Local sentiment** (no Natural Language API calls)

| Task | Approach | Libraries |
|------|----------|-----------|
| Sentiment | **Hugging Face `transformers`** + **DistilBERT** SST-2 or similar | `pipeline("sentiment-analysis", ...)` on CPU/GPU. |
| Lightweight | **VADER** (`vaderSentiment`) | Fast baseline. |
| Keyword / “why” topics | **Retail lexicon** (YAML/JSON) + **regex** | *coupon*, *manager*, *price match*, *declined*, etc. |
| Optional NER | **spaCy** **`en_core_web_sm`** | Redaction of names/amounts. |

**Fusion rule (product logic):** Combine ASR text → sentiment score + **topic hits** + **duration of negative streak** per `zone_id` to raise alerts (see §8). Sentiment alone never triggers without corroborating text or sustained score.

### 3.5 Google Cloud setup (both APIs)

1. Create a **GCP project**, enable **Speech-to-Text API** and **Cloud Natural Language API**.  
2. Create a **service account** with roles minimally including access to those APIs; download JSON key for the app server.  
3. Set **`GOOGLE_APPLICATION_CREDENTIALS`** to the key path (never commit the file).  
4. Implement **`QuotaTracker`** (SQLite or Redis) for **monthly STT minutes** and optionally **NL character units**; **alert + fallback** before free tier exhaustion.  
5. New accounts often receive **$300 trial credit** (time-limited); **do not** rely on it for “free forever”—design around **always-free tier** limits.

### 3.6 Frontend — Tailwind + Flask

| Piece | Choice |
|-------|--------|
| Templates | **Jinja2** (Flask default) |
| Styling | **Tailwind CSS v3** via **Play CDN** for development and demos: one `<script src="https://cdn.tailwindcss.com">` in `base.html`. |
| Production (optional) | **Tailwind CLI** static build into `app/static/css/` for purged CSS and no CDN dependency. |
| Interactivity | **HTMX** (optional) or minimal **Vanilla JS** for polling alerts | Avoid heavy SPA to keep stack simple. |
| Charts | **Chart.js** (MIT) from CDN | Trend of alerts per zone. |

**No React/Vue required** for v1 unless you prefer a separate SPA later.

### 3.7 ESP32 ↔ Python interface

**Design assumption:** Each ESP32 represents one **zone** (e.g., checkout lane ID `lane-4`) and sends:

- **Telemetry:** RSSI, uptime, optional PIR/motion, **dB estimate** (if you add a cheap I2S mic).
- **Audio:** Either **raw PCM chunks** (base64 in JSON, low rate) or **pre-recorded event clips** (WAV) after local VAD fires.

**Transport (pick one primary; both can coexist):**

| Transport | Python side | ESP32 side | Best for |
|-----------|-------------|------------|----------|
| **HTTP POST** | Flask route `POST /api/ingest/audio`, `POST /api/ingest/telemetry` | `WiFiClientSecure` or `HTTPClient` | Simplest debugging, firewall-friendly |
| **MQTT** | **`paho-mqtt`** client subscribing to `store/{id}/zone/{z}/#` | PubSubClient / ESP-IDF MQTT | Many devices, low overhead |

**Authentication:** Per-device **HMAC** (shared secret + timestamp) or **TLS client certs** for production; hackathon: static **Bearer token** in header.

**Serial (USB):** **`pyserial`** only for **bench development** when ESP32 is tethered; production uses network.

---

## 4. Component specifications

### 4.1 ESP32 remote module

**Responsibilities**

1. Maintain Wi-Fi connection; NTP sync for timestamps.
2. Sample microphone (I2S) at 16 kHz mono (or lower with agreement upstream).
3. Optional **on-device VAD** (energy threshold or small model) to **only upload speech segments**.
4. POST JSON payloads to Flask ingest or publish MQTT messages.

**Payload shape (example)**

```json
{
  "device_id": "esp32-lane-4",
  "store_id": "store-001",
  "zone_id": "checkout-B-lane-4",
  "ts_ms": 1712851200000,
  "audio_encoding": "pcm_s16le",
  "sample_rate": 16000,
  "audio_b64": "<base64 optional>",
  "telemetry": { "mic_dbfs": -42.0, "motion": true }
}
```

**Firmware stack (your choice on device):** Arduino framework or ESP-IDF; keep protocol documented here so Python stays the source of truth.

### 4.2 Ingest layer (Flask)

**Endpoints (illustrative)**

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/api/ingest/audio` | Accept chunk or clip; validate; enqueue processing. |
| `POST` | `/api/ingest/telemetry` | Heartbeat / environment; update last-seen for zone. |
| `GET` | `/health` | Load balancer + ESP32 connectivity checks. |

**Validation:** JSON schema (e.g. **`jsonschema`**), max body size, rate limit per `device_id` (**`Flask-Limiter`** using in-memory or Redis).

### 4.3 Audio worker

**Pipeline per clip**

1. **Decode** → mono `float32` numpy array (or pass raw PCM bytes to Google if already LINEAR16).
2. **Resample** to **16 kHz** mono for STT when using Google V1 standard models.
3. **VAD:** discard leading/trailing silence; reject if speech &lt; N ms (**saves STT minutes** on Google path).
4. **ASR:**
   - **`ASR_BACKEND=google`:** Call Speech-to-Text V1 `Recognize` (sync clips ≤ ~1 min) or `LongRunningRecognize` for longer files; increment **monthly minute counter** on success.
   - **`ASR_BACKEND=local`:** `faster-whisper` (or vosk) → transcript + optional segment timestamps.
   - **If Google returns quota/rate errors:** log, optionally **retry with backoff**, then **fallback** to local if configured.
5. **Pass transcript** to NLP pipeline.

**Failure modes:** Empty transcript → log and exit; corrupt audio → 400 at ingest or dead-letter queue.

### 4.4 NLP and sentiment worker

**Input:** Single utterance or concatenated segments for one clip.

**Steps**

1. **Normalize text** (lowercase, strip, optional profanity mask for storage policy).
2. **Sentiment:**
   - **`SENTIMENT_BACKEND=google`:** `language.googleapis.com` **analyzeSentiment** (v1 or v2 client); store **`score`**, **`magnitude`**, and optional sentence-level breakdown for UI/debug.
   - **`SENTIMENT_BACKEND=local`:** `transformers` pipeline or VADER → label + float score.
3. **Topic keywords:** scan retail lexicon; output `topics: ["payment", "coupon"]` (always local; no API cost).
4. **Optional:** spaCy NER for `PERSON`/`MONEY` → **redact** before persisting if policy requires.

**Output record**

```text
zone_id, ts, transcript_redacted, sentiment_score, sentiment_magnitude (if Google),
sentiment_label (if local), topics[], backends_used{}
```

### 4.5 Fusion and alert engine

**Inputs:** Rolling window per `zone_id` (e.g., last **5 minutes**) of NLP outputs.

**Rules (configurable YAML)**

- **Tension score** = weighted sum of negative sentiment rate, max negative confidence, keyword severity weights.
- **Alert** if tension &gt; `T_high` for **`D` consecutive windows** OR single utterance with **high negative** + **critical keyword** (`911`, `sue`, `discrimination` — configurable).
- **Cooldown:** minimum **120 s** between duplicate alerts for same zone unless severity increases.

**Outputs:** Row in `alerts` table; optional **Server-Sent Events** or polling for UI.

### 4.6 Flask web UI (Tailwind)

**Pages**

| Route | Description |
|-------|-------------|
| `/` | Dashboard: open alerts, zone list, severity colors. |
| `/zones` | Map or table of zones with last sentiment snapshot. |
| `/alerts` | Filterable history. |
| `/settings` | Thresholds, retention days, API tokens for ESP32 (admin). |

**Templates:** `templates/base.html` (Tailwind CDN, nav), child templates per page. **Static:** `static/js/alerts_poll.js` if using polling.

---

## 5. Data model (SQLite / SQLAlchemy)

**Tables (minimal)**

- **`devices`:** `id`, `store_id`, `zone_id`, `secret_hash`, `last_seen`.
- **`audio_clips`:** metadata only if you avoid storing raw audio; optional `path` to encrypted file with TTL.
- **`nlp_results`:** transcript (redacted), sentiment, topics, `zone_id`, `created_at`.
- **`alerts`:** `zone_id`, `severity`, `summary`, `topics_json`, `created_at`, `acknowledged_at`.

**Retention job:** nightly cron or APScheduler — delete `audio_clips` files and old rows per policy.

---

## 6. Queuing and concurrency

| Stage | Mechanism |
|-------|-----------|
| Ingest → ASR | `multiprocessing.Queue` or **Redis list** + RQ job `process_clip(clip_id)` |
| Model loading | **One** local ASR model per worker when using `faster-whisper` (heavy) |

**Rule:** Do not run **blocking STT** (Google client calls or Whisper) inside the Flask **request** thread; always **offload** to a worker. Google STT calls are **network I/O** and still belong in the worker for latency and retries.

---

## 7. Security

| Topic | Measure |
|-------|---------|
| Transport | **TLS** in production (reverse proxy: Caddy/nginx). |
| ESP32 auth | HMAC or Bearer token; rotate secrets. |
| Admin UI | Session login (**Flask-Login**) or HTTP basic auth behind VPN for pilot. |
| Data at rest | SQLite on encrypted volume; optional **SQLCipher** later. |

---

## 8. Configuration

**Environment variables (examples)**

```env
FLASK_SECRET_KEY=...
DATABASE_URL=sqlite:///./data/app.db

# ASR: google | local
ASR_BACKEND=google
GOOGLE_APPLICATION_CREDENTIALS=/path/to/service-account.json
GCP_PROJECT_ID=your-project-id
# STT: use v1 for free-tier alignment; confirm in console
GOOGLE_STT_API_VERSION=v1

# Local ASR (when ASR_BACKEND=local)
ASR_MODEL=small
ASR_DEVICE=cpu

# Sentiment: google | local
SENTIMENT_BACKEND=google
SENTIMENT_MODEL=distilbert-base-uncased-finetuned-sst-2-english

# Quota guards (enforce in app; align with current Google free tiers)
STT_FREE_TIER_MINUTES_PER_MONTH=60
NL_FREE_TIER_CHAR_UNITS_PER_MONTH=5000

RETENTION_DAYS_AUDIO=1
RETENTION_DAYS_TRANSCRIPT=30
MQTT_HOST=localhost
MQTT_TOPIC_PREFIX=store
```

---

## 9. Python dependencies

Pin versions in `requirements.txt` during implementation.

**Core + Google Cloud APIs**

```
flask>=3.0
waitress
sqlalchemy
pydantic-settings
python-dotenv
google-cloud-speech
google-cloud-language
numpy
soundfile
soxr
pyyaml
jsonschema
flask-limiter
paho-mqtt
requests
```

**Local fallback (optional but recommended for quota / offline)**

```
faster-whisper
transformers
torch
vaderSentiment
```

**Optional:** `spacy` + `en_core_web_sm` (install model via `python -m spacy download en_core_web_sm`).

---

## 10. Repository layout (suggested)

```
app/
  __init__.py          # create_app(), blueprints
  ingest/              # routes + validation
  web/                 # dashboard routes
  workers/             # audio_nlp.py, alerts.py
  models/              # SQLAlchemy models
  services/
    asr_service.py       # google STT vs faster-whisper
    nlp_service.py         # Natural Language API vs transformers
    quota_service.py       # monthly STT minutes / NL units
    fusion_service.py
    esp32_protocol.py    # verify HMAC, parse payloads
templates/
static/
tests/
requirements.txt
.env.example
```

---

## 11. Testing strategy

| Layer | Test type |
|-------|-----------|
| Ingest validation | Unit tests with sample JSON fixtures |
| ASR | Golden files: short WAVs → expected transcript substring |
| Sentiment + topics | Fixed strings → expected label/topics |
| Alerts | Synthetic timeline → alert fires / cooldown |

---

## 12. Cost summary (operating assumptions)

### 12.1 Google Cloud — “free API” reality

Google’s APIs are **not unlimited free**; they offer **monthly free allowances**, then **metered pricing**. Treat published limits as **budgets** and **verify** on Google’s sites.

| API | Typical free allowance (confirm on pricing page) | After free tier |
|-----|---------------------------------------------------|-----------------|
| **Speech-to-Text (V1, standard)** | **~60 minutes / month / billing account** (standard models) | Per-minute charge |
| **Natural Language — sentiment** | **~First 5,000 units / month** (1,000-character units each) | Per-unit charge |

**Cost-control tactics:** VAD to skip silence; **short clips**; **cap** concurrent zones in dev; **`quota_service`** tracks usage and **switches to local** `faster-whisper` + local sentiment when limits approach; **billing alerts** in GCP Console (e.g., email at 50% of a small budget).

### 12.2 Fully local stack

| Item | Cost |
|------|------|
| ASR (faster-whisper) | **$0** cloud API; **electricity / hardware** only |
| Sentiment (transformers/VADER) | **$0** cloud API |
| Dashboard | **$0** (self-hosted Flask) |
| ESP32 | Hardware only |
| MQTT | **$0** (self-host Mosquitto) |

**Other:** VPS egress, domain, optional managed DB—orthogonal to STT/NL API units.

---

## 13. Traceability to masterclass

| Masterclass capability | Implemented by |
|------------------------|----------------|
| Lane/zone sentiment | `zone_id` on ESP32 + rolling fusion |
| Transcription + keywords | Google STT (within quota) or `faster-whisper` + lexicon / optional spaCy |
| Time-bounded alerts | Alert engine windows + cooldown |
| Historical trends | SQL queries + Chart.js |

---

## 14. Open decisions (log as you implement)

- [ ] **`ASR_BACKEND` / `SENTIMENT_BACKEND`:** Google-only, local-only, or hybrid with automatic fallback.
- [ ] Exact **local** ASR model size vs. hardware budget when fallback triggers.
- [ ] Whether raw audio is stored at all or processed ephemerally.
- [ ] MQTT vs HTTP-only for ESP32 fleet size.

---

*This specification is the engineering counterpart to [`masterclass.md`](./masterclass.md) and should be updated when the stack or compliance posture changes.*
