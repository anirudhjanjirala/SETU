# Telephony Media Architecture (Phase 21, Revision 0017)

## Pure-Python Media Bridge (`server/media_bridge.py`)

Implemented with zero dependency on deprecated stdlib `audioop` (fully compatible with Python 3.14 on Windows 11):

- **G.711 μ-law:** `linear_to_ulaw(pcm16)` and `ulaw_to_linear(bytes)` (ITU-T G.711 little-endian PCM16 ↔ 8-bit μ-law).
- **G.711 A-law:** `linear_to_alaw(pcm16)` and `alaw_to_linear(bytes)` (ITU-T G.711 little-endian PCM16 ↔ 8-bit A-law).
- **Sample-Rate Conversion:** `resample_pcm16(pcm16, src_rate, dst_rate)` supporting `8000`, `16000`, and `24000` Hz with exact duration preservation.
- **Bounded Queue (`MediaFrameQueue`):**
  - Enforces strict `max_frames` bound (drops oldest on overflow, increments `dropped_frames`).
  - Rejects duplicate/out-of-order frame sequence numbers (`frame.seq <= last_seq`).
  - Supports instant barge-in cancellation via `flush()` (tracks `flushed_frames`).

## Important Honesty Note

No external PSTN/SIP carrier is activated. Local media codec and resampling tests validate internal DSP correctness only; they do not establish live carrier audio quality or Gemini Live latency.
