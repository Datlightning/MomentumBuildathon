# Test audio clips

These WAV files are **generated locally** (they are not committed by default). Create them with:

```bash
pip install pyttsx3
python scripts/generate_test_audio.py
python scripts/generate_test_audio.py --angry-only   # only irate / hostile phrasing clips
```

**Angry clips** live in `test_audio/angry/` (generated text is irate; Windows TTS still sounds fairly neutral—run analysis on the **transcript** to see strong negative scores).

## Where you “select” a file

There is no menu in the app. You **pass the path on the command line** to the analysis script:

```bash
python scripts/test_audio_analysis.py --file test_audio/04_positive_short.wav
```

Or send a file to the Flask ingest API (server running):

```bash
python scripts/mock_esp32_client.py --file test_audio/02_coupon_complaint.wav --zone-id checkout-B-lane-4
```

## Included scenarios (after generation)

| File | Rough intent |
|------|----------------|
| `01_negative_checkout.wav` | Frustration + escalation |
| `02_coupon_complaint.wav` | Coupon + wait time |
| `03_payment_issue.wav` | Card / reader |
| `04_positive_short.wav` | Positive sentiment |
| `05_price_match.wav` | Price match keyword |

### `test_audio/angry/` (strongly negative language)

| File | Rough intent |
|------|----------------|
| `01_irate_manager.wav` | Furious + demand manager |
| `02_furious_refund.wav` | Refund + double charge |
| `03_waiting_rage.wav` | Long wait + escalation |
| `04_never_again.wav` | Worst service |
| `05_false_advertising.wav` | Supervisor demand |
| `06_broken_promise.wav` | Refund threat |

Edit phrases in `scripts/generate_test_audio.py` (`ANGRY_SCENARIOS`) to tune intensity or wording.
