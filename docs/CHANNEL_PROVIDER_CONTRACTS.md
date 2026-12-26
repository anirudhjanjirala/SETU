# Channel Provider Contracts (Phase 19)

Source of truth: `server/channel_providers.py`.

## Protocol

```python
class ChannelProvider(Protocol):
    name: str
    mode: str
    def send(self, *, channel: str, recipient: str, subject: str, body: str, metadata: dict) -> SendResult: ...
```

## Implemented Providers

| Provider | Mode | Behaviour |
| --- | --- | --- |
| `MockChannelProvider` | `MOCK` | Returns `SendResult(status="sent", provider="mock", is_simulated=True)`. Never sends real external messages. |
| `UnconfiguredChannelProvider` | `PROVIDER_BLOCKED` | Returns `SendResult(status="provider_blocked", is_simulated=False)` whenever no external provider is authorised. |

## Safety Helpers

- `render_template(body, context)` — Substitutes `{{dotted.key}}` placeholders and returns `(rendered, missing_variables)`. Prevents sending unresolved placeholders.
- `estimate_sms_segments(text)` — GSM-7 (`160`/`153` chars) vs UCS-2 Unicode (`70`/`67` chars) segment estimation for English, Telugu, Hindi, and Tamil messages.
- `sanitize_html(raw_html)` — Strips `<script>`, `<iframe>`, `<object>`, `<embed>`, `<style>`, inline `on*` event handlers, and `javascript:` URIs before persistence/display.
