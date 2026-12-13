# flet-stt

Native Flet dictation for Android/iOS.

## Install

```bash
pip install flet-stt
```

### App pyproject.toml setup

APK dependencies and microphone permission

```toml
[project]
dependencies = ["flet>=0.82.0", "flet-stt"]

[tool.flet.android.permission]
"android.permission.RECORD_AUDIO" = true
```

Local development uses this repo's `tool.flet.dev_packages` and `tool.flet.app.exclude`.

## Quick start

```python
import flet as ft
from flet_stt import FletStt, SttResult

def main(page: ft.Page):
    stt = FletStt()  # do NOT add to page.overlay or page.controls

    def on_result(e):
        r = SttResult(e)
        if r.final:
            print(f"Recognized: {r.text} ({r.confidence:.0%})")

    stt.on_result = on_result

    async def start(e):
        await stt.initialize()
        await stt.listen(listen_mode="dictation")

    page.add(ft.Button(content="Listen", on_click=start))

ft.run(main)
```

More examples in [`examples/`](examples/).

## Common pitfalls

### 1. Automatic registration

Adding this service to `page.overlay`, `page.controls` or `page.add()` crashes Android without diagnostics. Instantiate directly.

### 2. Rebuild before reinstalling

Install the rebuilt APK with `adb install -r path/to/app.apk` to preserve app data.
After manually changing `app.zip`, regenerate its hash and rebuild the APK.

The `^7.4.0` dependency supports older SDKs; speech_to_text 7.5 requires
Flutter 3.44/Dart 3.12. CI checks both SDK generations.

### 3. Missing offline models

Silent sessions time out after 15 idle seconds. Check `await stt.offline_status(locale_id)` or `await stt.is_offline_available(locale_id)` (None if unknown). Android 13+ supports `await stt.download_model(locale_id)`. Recheck for `installed`. iOS reports capability only.

## API

### FletStt()

One active listener. Set handlers before `listen()`. Concurrent starts raise `recognizer_busy`.

### Events

| Event | e.data | Description |
|---|---|---|
| `on_result` | `{"text": "...", "final": true, "confidence": 0.95, "alternates": [...]}` | `final=false` marks drafts. |
| `on_error` | `{"error": "...", "permanent": false}` | Includes `cloud_recognition_timeout` and `on_device_timeout`. |
| `on_status` | `{"status": "listening"}` | `listening`, `notListening`, `done`, `retrying`, `fallback`. |
| `on_sound_level` | `{"level": -6.5}` | Mic dB level during listening. |

Typed wrappers decode JSON.

| Wrapper | Fields | Example |
|---|---|---|
| `SttResult(e)` | `.text`, `.segment`, `.transcript`, `.final`, `.confidence`, `.alternates` | `r = SttResult(e); print(r.text)` |
| `SttErrorData(e)` | `.error`, `.permanent` | `err = SttErrorData(e); print(err.error)` |
| `SttStatus(e)` | `.status`, `.listening`, `.done`, `.restarting`, `.reason` | `s = SttStatus(e); if s.listening: ...` |
| `SttSoundLevel(e)` | `.level` | `s = SttSoundLevel(e); print(s.level)` |

### Methods

- `await stt.recognize_once(timeout=15, **options)` returns final text.
- `await stt.dictate(field, append=True, continuous=True, **options)` starts at selection or end. `append=False` replaces all.
- `await stt.initialize(debug_logging=False, final_timeout_seconds=2.0)` requests mic access before `listen()`. Options control logs and final wait.

**`await listen(...)`**

| Parameter | Default | Description |
|---|---|---|
| `locale_id` | `""` | BCP-47 locale (e.g. `"en_US"`). Empty = system default. |
| `listen_for_seconds` | `0` | Max duration. 0 = platform default (~60s). |
| `pause_for_seconds` | `0` | Silence before auto-stop. 0 = platform default. |
| `partial_results` | `True` | Fire `on_result` for partial results. |
| `on_device` | `False` | Prefer offline over system default. |
| `cancel_on_error` | `False` | Cancel on error instead of continuing. |
| `sample_rate` | `0` | Hz. 0 = platform default. |
| `listen_mode` | `"confirmation"` | `"confirmation"`, `"search"`, or `"dictation"`. |
| `auto_punctuation` | `False` | iOS punctuation only. |
| `enable_haptic_feedback` | `False` | iOS listening haptics only. |
| `cloud_timeout_seconds` | `15` | Default recognizer idle seconds. Zero disables. |
| `continuous` | `False` | Restart between phrases. Gaps possible. Stops on stop/cancel, fatal errors or idle timeout. |
| `max_retries` | `4` | Consecutive retries with backoff. |
| `cumulative` | `False` | Return transcript as text. |
| `deduplicate` | `True` | Trim transcript overlaps. |
| `on_device_timeout_seconds` | `15` | Offline idle seconds. Zero disables. |
| `fallback_to_online` | `False` | Allow network-capable restart after offline failure. |

**`await stop()`** - stop and get final result.

**`await cancel()`** - stop without final result.

**`await locales() -> list[dict]`** - available locales.

**`await system_locale() -> dict`** - system default locale.

**`await is_listening() -> bool`** / **`await has_permission() -> bool`**

## Platform notes

- **Android** requires `RECORD_AUDIO`. Google Speech Services supports ~50 offline languages. Typical limits are ~5s silence / ~60s total.
- **iOS** uses Apple SFSpeechRecognizer (major languages offline since iOS 15). Set `NSSpeechRecognitionUsageDescription` and `NSMicrophoneUsageDescription` in Info.plist.
- **Desktop/Web** unsupported. Web transcripts are empty with `speech_to_text` 7.4.0 ([Dart-to-JS bug](https://github.com/flutter/flutter/issues/86621)).

## Building APK

```bash
flet build apk -v
```

On Windows, set `PYTHONIOENCODING=utf-8` before building to avoid Unicode crashes.

## License

MIT
