# Language Preference Policy (Phase 17)

## Core Principle

**Input language detection is decoupled from the committed output language.**

Tracked independently on `ConversationRuntimeState`:

- `detected_input_language`
- `requested_output_language`
- `committed_output_language`
- `previous_output_language`
- `pending_language_confirmation`
- `language_preference_source` (`default`, `explicit_customer_request`, `confirmed_switch`)

## Transition Policy

| Case | Trigger | Behaviour |
| --- | --- | --- |
| Explicit direct request | e.g. *"English lo maatladandi"* | `request_language_switch(target, explicit=True)` updates `committed_output_language` immediately and sets `language_preference_source = "explicit_customer_request"`. |
| Implicit / temporary language shift | Caller speaks another language without asking to switch | `request_language_switch(target, explicit=False)` leaves `committed_output_language` unchanged and sets `pending_language_confirmation = target`. |
| Caller accepts switch confirmation | `resolve_language_confirmation(True)` | Commits `target`, preserves `previous_output_language`, sets `language_preference_source = "confirmed_switch"`. |
| Caller rejects switch confirmation | `resolve_language_confirmation(False)` | Retains `committed_output_language` and clears `pending_language_confirmation`. |
| Short acknowledgements / proper nouns | `Avunu`, `Sare`, `Okay`, `Yes`, `Cardiology`, `Anirudh`, `Agrawal` | Must never mutate `committed_output_language`. |
| Voice consistency | Any language change | Voice ID stays pinned (`te-in-csagent-5` default); system never silently swaps voices. |

## Honesty Regarding Cross-Lingual Audio

`te-in-csagent-5` is verified for Telugu/Tenglish. Hindi and Tamil output uses model cross-lingual adaptation and is **not natively voice-certified**; transcript correctness does not prove spoken pronunciation accuracy. Live audio checks require an authorised `GEMINI_API_KEY` and human listening review.
