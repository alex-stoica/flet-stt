import asyncio
import json
import logging
import math
from dataclasses import dataclass, field
from typing import Optional

import flet as ft
from flet.controls.control_event import ControlEventHandler

from .dictation import Dictation

logger = logging.getLogger("flet_stt")


class SttError(Exception):
    """Raised when a speech-to-text operation fails on the native side."""

    pass


@dataclass
class SttResult:
    """One segment and its running transcript."""

    text: str
    segment: str
    transcript: str
    final: bool
    confidence: float
    alternates: list[dict] = field(default_factory=list)

    def __init__(self, event):
        data = json.loads(event.data)
        self.text = data["text"]
        self.segment = data.get("segment", self.text)
        self.transcript = data.get("transcript", self.text)
        self.final = data["final"]
        self.confidence = data["confidence"]
        self.alternates = data.get("alternates", [])


@dataclass
class SttErrorData:
    """Parsed speech recognition error.

    Usage:
        def on_error(e):
            err = SttErrorData(e)
            print(err.error, err.permanent)
    """

    error: str
    permanent: bool

    def __init__(self, event):
        data = json.loads(event.data)
        self.error = data["error"]
        self.permanent = data["permanent"]


@dataclass
class SttStatus:
    """Session status, restart and fallback details."""

    status: str
    restarting: bool
    reason: str

    def __init__(self, event):
        data = json.loads(event.data)
        self.status = data["status"]
        self.restarting = data.get("restarting", False)
        self.reason = data.get("reason", "")

    @property
    def listening(self) -> bool:
        return self.status == "listening"

    @property
    def done(self) -> bool:
        return self.status == "done"


@dataclass
class SttSoundLevel:
    """Parsed microphone sound level.

    Usage:
        def on_sound_level(e):
            s = SttSoundLevel(e)
            print(s.level)  # raw dB, e.g. -6.5
    """

    level: float

    def __init__(self, event):
        data = json.loads(event.data)
        self.level = data["level"]


def _dispatch_session(event):
    event.control._receive(event)


@ft.control("flet_stt")
class FletStt(ft.Service):
    """Speech-to-text service using OS-native recognition.

    WARNING: do not add this to page.overlay, page.controls, or page.add().
    It registers itself automatically. Adding it to the UI tree causes a
    red crash screen on Android with no useful error message.

    Correct usage:
        stt = FletStt()
        stt.on_result = my_handler
        await stt.initialize()
        await stt.listen()

    Wraps the Flutter speech_to_text package. On Android this uses Google
    Speech Services (on-device for ~50 languages). On iOS it uses Apple's
    SFSpeechRecognizer.

    Events:
        on_result: Fires with recognition results.
            e.data is JSON: {"text": "hello", "final": true, "confidence": 0.95}
        on_sound_level: Fires with microphone dB level during listening.
            e.data is JSON: {"level": -6.5}
        on_error: Fires on recognition errors.
            e.data is JSON: {"error": "error_speech_timeout", "permanent": false}
        on_status: Fires on status changes.
            e.data is JSON: {"status": "listening"} or {"status": "notListening"} or {"status": "done"}
    """

    on_result: Optional[ControlEventHandler["FletStt"]] = None
    on_sound_level: Optional[ControlEventHandler["FletStt"]] = None
    on_error: Optional[ControlEventHandler["FletStt"]] = None
    on_status: Optional[ControlEventHandler["FletStt"]] = None

    on_session: Optional[ControlEventHandler["FletStt"]] = None

    def init(self):
        super().init()
        self._recognizer_ready = False
        self.on_session = _dispatch_session
        self._serial = 0
        self._final_wait = 2.0
        self._stop_timer = None
        self._cleanup = None
        self._pending = None
        self._draft = None

    def _receive(self, event):
        data = json.loads(event.data)
        if data["id"] != self._serial:
            return
        name = data["name"]
        if name == "result":
            if self._draft:
                self._draft.render(data["transcript"], data["final"])
            elif data["final"] and data["text"]:
                self._finish(text=data["text"])
        elif name == "error":
            self._finish(error=data["error"])
        elif name == "status" and data["status"] == "done" and not data.get("restarting"):
            self._finish(error="no_result")

    def _finish(self, *, text=None, error=None):
        self._serial += 1
        if self._stop_timer is not None:
            self._stop_timer.cancel()
            self._stop_timer = None
        pending, self._pending = self._pending, None
        draft, self._draft = self._draft, None
        if pending and not pending.done():
            if error:
                pending.set_exception(SttError(error))
            else:
                pending.set_result(text)
        if draft:
            draft.restore()

    async def _cancel_native(self):
        try:
            async with asyncio.timeout(2):
                await self._invoke_method(method_name="cancel")
        except Exception:
            logger.warning("Speech cancellation failed", exc_info=True)

    async def _prepare(self):
        if self._cleanup is not None:
            await asyncio.shield(self._cleanup)
        if self._pending or self._draft:
            raise SttError("recognizer_busy")
        if not self._recognizer_ready and not await self.initialize():
            raise SttError("speech recognition unavailable")
        if self._pending or self._draft:
            raise SttError("recognizer_busy")
        self._serial += 1
        return self._serial

    async def recognize_once(self, *, timeout: float = 15, **options) -> str:
        """Return the first final phrase or raise TimeoutError or SttError."""
        if not math.isfinite(timeout) or timeout <= 0 or options.pop("continuous", False):
            raise ValueError("use a positive timeout and one session")
        token = None
        try:
            async with asyncio.timeout(timeout):
                token = await self._prepare()
                pending = self._pending = asyncio.get_running_loop().create_future()
                await self.listen(_session_id=token, **options)
                return await pending
        except (TimeoutError, asyncio.CancelledError):
            if self._serial == token:
                pending.cancel()
                self._finish()
                self._cleanup = asyncio.create_task(self._cancel_native())
                await asyncio.sleep(0)
            raise
        finally:
            if self._serial == token:
                self._pending = None
                self._serial += 1

    async def dictate(
        self, field: ft.TextField, *, append: bool = True, continuous: bool = True, **options
    ) -> None:
        """Start live dictation at the selection or end. append=False replaces all."""
        token = await self._prepare()
        options.setdefault("listen_mode", "dictation")
        self._draft = Dictation(field, append)
        try:
            await self.listen(_session_id=token, continuous=continuous, **options)
        except asyncio.CancelledError:
            if token == self._serial:
                self._finish()
                self._cleanup = asyncio.create_task(self._cancel_native())
                await asyncio.sleep(0)
            raise
        except Exception:
            if token == self._serial:
                self._finish()
            raise

    async def offline_status(self, locale_id: str = "") -> str:
        """Android reports installed, pending or downloadable. iOS reports available."""
        return self._check_error(await self._invoke_method(
            method_name="offline_status", arguments=locale_id
        )) or "unknown"

    async def is_offline_available(self, locale_id: str = "") -> bool | None:
        """Return None when the platform cannot check."""
        status = await self.offline_status(locale_id)
        if status in {"unsupported", "unknown"}:
            return None
        return status in {"installed", "available"}

    async def download_model(self, locale_id: str = "") -> str:
        """Request Android 13+ installation. Recheck offline_status for completion."""
        return self._check_error(await self._invoke_method(
            method_name="download_model", arguments=locale_id
        )) or "unsupported"

    def _check_error(self, result):
        """Check if Dart returned an error and raise if so."""
        if isinstance(result, str) and result.startswith("error:"):
            raise SttError(result[6:])
        if result is None:
            logger.warning("service returned None (is the extension registered?)")
        return result

    async def initialize(
        self,
        *,
        debug_logging: bool = False,
        final_timeout_seconds: float = 2.0,
    ) -> bool:
        """Initialize the speech recognizer and check availability.

        Must be called before listen(). Requests microphone permission
        on first call.

        Args:
            debug_logging: Enable verbose logging from the native recognizer.
            final_timeout_seconds: How long to wait for a final result after
                recognition ends before giving up on it. Platform default is 2.

        Returns:
            True if speech recognition is available, False otherwise.
            Always False on web (recognition is unsupported there).

        Raises:
            SttError: If initialization fails on the native side.
        """
        if self.page.web:
            logger.warning(
                "flet-stt: speech recognition is unavailable on web "
                "(speech_to_text returns empty results, flutter#86621)"
            )
            return False
        result = await self._invoke_method(
            method_name="initialize",
            arguments={
                "debug_logging": debug_logging,
                "final_timeout_ms": int(final_timeout_seconds * 1000),
            },
        )
        checked = self._check_error(result)
        if checked == "true":
            self._final_wait = final_timeout_seconds
            self._recognizer_ready = True
            return True
        if result is None:
            return False
        perm = await self.has_permission()
        if not perm:
            raise SttError("microphone permission denied - grant RECORD_AUDIO permission and try again")
        logger.info("speech recognition unavailable on this device")
        return False

    async def listen(
        self,
        *,
        locale_id: str = "",
        listen_for_seconds: int = 0,
        pause_for_seconds: int = 0,
        partial_results: bool = True,
        on_device: bool = False,
        cancel_on_error: bool = False,
        sample_rate: int = 0,
        listen_mode: str = "confirmation",
        auto_punctuation: bool = False,
        enable_haptic_feedback: bool = False,
        cloud_timeout_seconds: int = 15,
        continuous: bool = False,
        cumulative: bool = False,
        deduplicate: bool = True,
        max_retries: int = 4,
        on_device_timeout_seconds: int = 15,
        fallback_to_online: bool = False,
        _session_id: int | None = None,
    ) -> None:
        """Start recognition after initialize(). Busy sessions raise SttError.

        locale_id defaults to the system locale. listen_for_seconds, pause_for_seconds
        and sample_rate default to platform settings. listen_mode accepts confirmation,
        search or dictation. Punctuation and haptics require iOS.

        partial_results enables drafts. continuous restarts after finals and backs
        off for up to max_retries consecutive failures unless cancel_on_error.
        cumulative returns the transcript in text. deduplicate trims overlapping words.
        stop() requests a final result. cancel() discards the draft.

        on_device requests local recognition. Only fallback_to_online permits switching
        to the default recognizer after model failure or inactivity. Both idle timers
        reset on partial results. Set the corresponding timeout to zero to disable it.
        """
        if not self._recognizer_ready:
            raise SttError("call initialize() before listen()")
        if min(max_retries, on_device_timeout_seconds, cloud_timeout_seconds) < 0:
            raise ValueError("timeouts and max_retries must be nonnegative")
        if _session_id is None and (self._pending or self._draft):
            raise SttError("recognizer_busy")
        result = await self._invoke_method(
            method_name="listen",
            arguments={
                "locale_id": locale_id,
                "listen_for_seconds": listen_for_seconds,
                "pause_for_seconds": pause_for_seconds,
                "partial_results": partial_results,
                "on_device": on_device,
                "cancel_on_error": cancel_on_error,
                "sample_rate": sample_rate,
                "listen_mode": listen_mode,
                "auto_punctuation": auto_punctuation,
                "enable_haptic_feedback": enable_haptic_feedback,
                "cloud_timeout_seconds": cloud_timeout_seconds,
                "continuous": continuous,
                "max_retries": max_retries,
                "on_device_timeout_seconds": on_device_timeout_seconds,
                "fallback_to_online": fallback_to_online,
                "cumulative": cumulative,
                "deduplicate": deduplicate,
                **({"session_id": _session_id} if _session_id is not None else {}),
            },
        )
        self._check_error(result)
        if result != "ok":
            raise SttError("listen_not_confirmed")

    async def stop(self) -> None:
        """Request final text, raising SttError on failure."""
        if not self._recognizer_ready:
            raise SttError("call initialize() before stop()")
        session = self._serial
        def expire():
            if session == self._serial:
                self._finish(error="stop_timeout")
                self._cleanup = asyncio.create_task(self._cancel_native())

        try:
            async with asyncio.timeout(2):
                result = await self._invoke_method(method_name="stop")
                self._check_error(result)
                if result != "ok":
                    raise SttError("stop_not_confirmed")
                if session == self._serial and (self._draft or self._pending) and self._stop_timer is None:
                    self._stop_timer = asyncio.get_running_loop().call_later(self._final_wait + 1, expire)
        except (Exception, asyncio.CancelledError) as exc:
            if session == self._serial:
                self._finish(error="stop_failed")
                self._cleanup = asyncio.create_task(self._cancel_native())
                await asyncio.shield(self._cleanup)
            if isinstance(exc, TimeoutError):
                raise SttError("stop_timeout") from exc
            raise

    async def cancel(self) -> None:
        """Discard the draft. Raise SttError if cancellation fails."""
        if not self._recognizer_ready:
            raise SttError("call initialize() before cancel()")
        self._finish(error="cancelled")
        async def cancel_native():
            try:
                async with asyncio.timeout(2):
                    result = await self._invoke_method(method_name="cancel")
                    self._check_error(result)
            except TimeoutError as exc:
                raise SttError("cancel_timeout") from exc
        operation = self._cleanup = asyncio.create_task(cancel_native())
        try:
            await asyncio.shield(operation)
        finally:
            if self._cleanup is operation:
                self._cleanup = None

    async def change_pause_for(self, seconds: int) -> None:
        """Change the silence timeout while listening.

        Restarts the pause timer with the new duration. Useful for allowing
        a long initial pause then shortening it once the user starts speaking.

        Must be called while actively listening (after listen(), before stop/cancel).

        Args:
            seconds: New silence timeout in seconds.

        Raises:
            SttError: If not initialized or not currently listening.
        """
        if not self._recognizer_ready:
            raise SttError("call initialize() before change_pause_for()")
        result = await self._invoke_method(method_name="change_pause_for", arguments=seconds)
        self._check_error(result)

    async def system_locale(self) -> dict:
        """Get the system's default speech recognition locale.

        Returns:
            Dict with "id" and "name" keys, e.g. {"id": "en_US", "name": "English (United States)"}.

        Raises:
            SttError: If the query fails.
        """
        result = await self._invoke_method(method_name="system_locale")
        self._check_error(result)
        if result is None:
            raise SttError("extension not registered - system_locale unavailable")
        return json.loads(result)

    async def is_listening(self) -> bool:
        """Check whether the speech recognizer is currently listening.

        Returns:
            True if actively listening, False otherwise.
        """
        result = await self._invoke_method(method_name="is_listening")
        self._check_error(result)
        return result == "true"

    async def has_permission(self) -> bool:
        """Check whether the app has microphone permission.

        Returns:
            True if permission is granted, False otherwise.
        """
        result = await self._invoke_method(method_name="has_permission")
        self._check_error(result)
        return result == "true"

    async def locales(self) -> list[dict]:
        """Get available speech recognition locales.

        Returns:
            List of dicts, each with "id" and "name" keys.
            Example: [{"id": "en_US", "name": "English (United States)"}, ...]

        Raises:
            SttError: If the query fails.
        """
        result = await self._invoke_method(method_name="locales")
        self._check_error(result)
        if result is None:
            raise SttError("extension not registered - locales unavailable")
        return json.loads(result)
