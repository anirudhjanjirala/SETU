# Phase 1 compatibility baseline

Captured before edits from Desktop voice-agent at 581f4a0. The Phase 0 documentation was present as untracked files.

## Startup and settings

Run from the project root in PowerShell.

```powershell
.\.venv\Scripts\python.exe -m uvicorn server.main:app --host 127.0.0.1 --port 8000
```

FastAPI loads .env, warms the doctor index and serves /, /static, /api/config and /ws. Existing environment takes precedence over dotenv. GEMINI_API_KEY is needed for calls, GEMINI_MODEL defaults to gemini-live-1. APP_ENV selects development, testing or production. HOSPITAL_BOOKING_API_URL and HOSPITAL_BOOKING_API_KEY signal configuration only. HOST and PORT are example inputs. The command sets the actual bind address.

config/business.yaml supplies Sravani, Yashoda Hospitals, Secunderabad, address, purpose, voice and options, te/hi/ta/en, vocabulary, VAD, contacts, timings and policies. The system prompt uses these details and the current IST date. The 09:00–20:00 demo booking window belongs to booking_engine.py. Individual doctor hours remain separate.

## Call contract

Answer simulates outbound. Call hospital simulates inbound. The browser sends mono PCM16 at 16 kHz in 512-sample frames and JSON control events. /ws accepts voice and direction. The server creates a per-call ID, CallState, recorder and health monitor. Gemini Live v1beta uses te-in-csagent-5 by default, audio output, both transcriptions, vocabulary, high start and low end sensitivity, 250 ms prefix, 1000 ms silence, activity-only turns, interruption, sliding compression and session resumption.

The bridge sends one direction-specific greeting, forwards microphone audio and schedules 24 kHz responses in the browser. Raw script drives language negotiation. Conversation state tracks provisional and confirmed preferences, waits and unfinished turns. Interruptions clear playback and trim the recording. Reconnects reuse the handle where available. Hangup, disconnect or end_call terminates the session.

tools.py supplies 16 model declarations and a handler map with four additional compatibility aliases. Doctor search and other lookups read data/hospital.json. Booking operations use data/records.json with process locking and atomic replacement. Follow-up requests are local. Finalization saves logs/call-<id>.mp3 via FFmpeg or WAV fallback. The corresponding JSON contains state, transcripts, language audit and timing when there is a transcript or recording.

## Offline evidence

From an isolated source copy with docs and hospital knowledge, no .env, no production records, empty credentials and development mode, run each script with the existing Python executable and -B. Use --local-only for multilingual turn ownership. Some scripts auto-connect when credentials exist.

|Script under tests/|Before|After|
|---|---|---|
|test_integration.py|Passed|Passed|
|test_consent_and_production.py|25 passed|25 passed|
|test_p0_audio_regression.py|22 passed|22 passed|
|test_multilingual_turn_ownership.py --local-only|276 passed|276 passed|
|test_multilingual.py|42 passed|42 passed|
|test_appointment_desk_audit.py|35 passed|35 passed|
|test_regression_and_100.py|129 passed|129 passed|

Initial audit run missed docs/DATABASE_AUDIT.md in the copy. Including it resolved the single missing-file failure. All 23 original Python files parsed and both browser scripts passed node --check. Live branches, check_setup.py, voice benchmarks and remote stress suites were excluded.

## Phase 1 verification

Run all eight suites from the repository root with the existing environment.

```powershell
.\.venv\Scripts\python.exe -B scripts/run_offline.py
```

The runner copies source, config, hospital knowledge and the database audit document into a temporary directory. It clears provider and booking credentials and runs only the selected local scripts. The initial runner passed --local-only to unittest, which rejected the option. The runner now supplies that flag only to the turn ownership suite. The WebSocket fixture also needed to consume the initial conv_state event before asserting close.

All eight suites passed. Seven new unittest cases cover YAML, session setup, tool grants, context isolation, storage, validation and an outbound WebSocket using a test-only session stub. The bridge forwarded one synthetic PCM frame and finalized a WAV and JSON log after hangup. All 29 Python files parsed and both browser scripts passed node --check. The documented Uvicorn command started in the isolated copy. GET / and GET /api/config returned HTTP 200 with the original default voice. The three fingerprints below matched after implementation.

The tests exercise local contracts. Live provider behavior, microphone capture, listening quality and actual MP3 encoding remain unverified.

## Comparison fixtures

SHA-256 of UTF-8 json.dumps(value, sort_keys=True) with default environment and clock fixed at 2026-01-01 10:30 IST. Session values use model_dump(mode="json") with default voice and empty state. These fingerprints are specific to the installed SDK.

- /api/config `d977e2c4013d7aae11a797613feba6b15366e2e1c5bf9831868caa4ab5e05b8e`
- Inbound `14f479382b7c38942904fb5da457e3da9650ce3234c68c96a7c9560911c6764e`
- Outbound `70f8ca189ffb538bab4ccd7a48bc36fec3c21bfeb9c33663761775251c6b451e` 
