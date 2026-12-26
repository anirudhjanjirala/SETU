# Employee Version A/B Experiments (Phase 23)

Source of truth: `intel_experiments` & `intel_experiment_assignments` (`migrations/versions/0019_conversation_intelligence.py`) and `assign_experiment_variant()` in `server/intelligence_engine.py`.

## Guarantees

- **Stable Assignment:** Deterministic SHA-256 hash of `"{experiment_id}:{subject_key}"` mapped modulo 100 against `traffic_pct`. Once persisted in `intel_experiment_assignments`, subsequent lookups return the exact pinned variant (`existing: true`) so active conversations never flip versions.
- **Insufficient Sample Warning:** `GET /intelligence/experiments` returns `sufficient_sample: false` and `winner: null` whenever `sample_count < min_sample_size`.
- **No Auto-Publishing:** Experiments never automatically publish a winning employee version.
