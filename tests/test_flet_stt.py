import asyncio
import json
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "flet_stt" / "src"))

import flet as ft
from flet_stt import FletStt, SttError, SttErrorData, SttResult, SttSoundLevel, SttStatus


class Event:
    def __init__(self, data):
        self.data = json.dumps(data)


class EventWrapperTests(unittest.TestCase):
    def test_result_wrapper_parses_payload(self):
        result = SttResult(
            Event(
                {
                    "text": "hello",
                    "final": True,
                    "confidence": 0.9,
                    "alternates": [{"text": "yellow", "confidence": 0.2}],
                }
            )
        )

        self.assertEqual(result.text, "hello")
        self.assertTrue(result.final)
        self.assertEqual(result.confidence, 0.9)
        self.assertEqual(result.alternates[0]["text"], "yellow")

    def test_error_status_and_sound_level_wrappers(self):
        error = SttErrorData(Event({"error": "error_speech_timeout", "permanent": False}))
        status = SttStatus(Event({"status": "done"}))
        sound_level = SttSoundLevel(Event({"level": -6.5}))

        self.assertEqual(error.error, "error_speech_timeout")
        self.assertFalse(error.permanent)
        self.assertTrue(status.done)
        self.assertFalse(status.listening)
        self.assertEqual(sound_level.level, -6.5)


class FletSttMethodTests(unittest.IsolatedAsyncioTestCase):
    async def test_unconfirmed_stop_releases_only_the_current_draft(self):
        stt = FletStt()
        stt._recognizer_ready = True
        field = ft.TextField(value="draft")
        for reply in (None, "error:stop_failed"):
            with patch.object(FletStt, "_invoke_method", side_effect=["ok", reply, "ok", "ok", "ok"]):
                await stt.dictate(field)
                with self.assertRaises(SttError):
                    await stt.stop()
                await stt.dictate(field)
                await stt.cancel()
                self.assertEqual(field.value, "draft")

    def test_handler_does_not_retain_service(self):
        import weakref
        service = FletStt()
        ref = weakref.ref(service)
        handler = service.on_session
        del service
        self.assertIsNone(ref())
        self.assertTrue(callable(handler))

    async def test_real_registration_preserves_readiness_and_event_binding(self):
        import msgpack
        from flet.controls.base_control import BaseControl
        from flet.controls.object_patch import ObjectPatch
        from flet.messaging.protocol import configure_encode_object_for_msgpack

        service = FletStt()
        ObjectPatch.from_diff(None, service, BaseControl)
        encoder = configure_encode_object_for_msgpack(BaseControl)
        payload = msgpack.unpackb(msgpack.packb(service, default=encoder))
        self.assertIs(payload["on_session"], True)
        with self.assertRaisesRegex(SttError, "initialize"):
            await service.listen()

    def test_check_error_raises_stt_error(self):
        stt = FletStt()

        with self.assertRaisesRegex(SttError, "boom"):
            stt._check_error("error:boom")

    async def test_listen_passes_current_speech_options_to_dart(self):
        stt = FletStt()
        stt._recognizer_ready = True
        calls = []

        async def invoke_method(**kwargs):
            calls.append(kwargs)
            return "ok"

        stt._invoke_method = invoke_method

        await stt.listen(
            locale_id="ro_RO",
            listen_for_seconds=30,
            pause_for_seconds=4,
            partial_results=False,
            on_device=True,
            cancel_on_error=True,
            sample_rate=44100,
            listen_mode="dictation",
            auto_punctuation=True,
            enable_haptic_feedback=True,
            cloud_timeout_seconds=0,
            continuous=True,
        )

        self.assertEqual(calls[0]["method_name"], "listen")
        self.assertEqual(
            calls[0]["arguments"],
            {
                "locale_id": "ro_RO",
                "listen_for_seconds": 30,
                "pause_for_seconds": 4,
                "partial_results": False,
                "on_device": True,
                "cancel_on_error": True,
                "sample_rate": 44100,
                "listen_mode": "dictation",
                "auto_punctuation": True,
                "enable_haptic_feedback": True,
                "cloud_timeout_seconds": 0,
                "continuous": True,
                "fallback_to_online": False,
                "on_device_timeout_seconds": 15,
                "max_retries": 4,
                "cumulative": False,
                "deduplicate": True,
            },
        )

    async def test_listen_requires_initialize(self):
        stt = FletStt()

        with self.assertRaisesRegex(SttError, "initialize"):
            await stt.listen()

    async def test_initialize_passes_options_to_dart(self):
        stt = FletStt()
        calls = []

        async def invoke_method(**kwargs):
            calls.append(kwargs)
            return "true"

        stt._invoke_method = invoke_method

        with patch.object(FletStt, "page", new_callable=PropertyMock) as page:
            page.return_value = SimpleNamespace(web=False)
            available = await stt.initialize(debug_logging=True, final_timeout_seconds=1.5)

        self.assertTrue(available)
        self.assertTrue(stt._recognizer_ready)
        self.assertEqual(calls[0]["method_name"], "initialize")
        self.assertEqual(
            calls[0]["arguments"],
            {"debug_logging": True, "final_timeout_ms": 1500},
        )


class HelperTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stt = FletStt()
        self.stt._recognizer_ready = True
        self.calls = []
        self.ready = asyncio.Event()

        async def invoke(method_name, arguments=None):
            self.calls.append((method_name, arguments))
            if method_name == "listen":
                self.token = arguments["session_id"]
                self.ready.set()
            return "ok"

        self.stt._invoke_method = invoke

    def send(self, name, **data):
        event = Event({"name": name, "id": self.token, **data})
        event.control = self.stt
        self.stt.on_session(event)

    def words(self, text, final=False):
        self.send("result", text=text, transcript=text, final=final)

    async def once(self):
        self.ready.clear()
        task = asyncio.create_task(self.stt.recognize_once(locale_id="ro_RO"))
        await asyncio.wait_for(self.ready.wait(), 1)
        return task

    async def test_final_only_and_user_handlers_untouched(self):
        handler = self.stt.on_result = lambda e: None
        task = await self.once()
        self.words("salut")
        self.assertFalse(task.done())
        self.words("salut lume", True)
        self.assertEqual(await task, "salut lume")
        self.assertIs(self.stt.on_result, handler)

    async def test_busy_and_error(self):
        task = await self.once()
        with self.assertRaisesRegex(SttError, "busy"):
            await self.stt.dictate(ft.TextField())
        self.send("error", error="permission")
        with self.assertRaisesRegex(SttError, "permission"):
            await task

    async def test_no_result(self):
        task = await self.once()
        self.send("status", status="done")
        with self.assertRaisesRegex(SttError, "no_result"):
            await task

    async def test_timeout_bounds_startup_and_cleanup(self):
        for stalled in ("initialize", "cancel"):
            called = asyncio.Event()
            release = asyncio.Event()

            async def invoke(method_name, **kwargs):
                if method_name == stalled:
                    called.set()
                    await release.wait()
                return True if method_name == "initialize" else "ok"

            self.stt._recognizer_ready = stalled == "cancel"
            self.stt.initialize = lambda: invoke("initialize")
            self.stt._invoke_method = invoke
            task = asyncio.create_task(self.stt.recognize_once(timeout=0.02))
            try:
                done, _ = await asyncio.wait([task], timeout=0.5)
                self.assertIn(task, done)
                self.assertTrue(called.is_set())
                with self.assertRaises(TimeoutError):
                    await task
                self.assertIsNone(self.stt._pending)
            finally:
                release.set()
                if self.stt._cleanup:
                    await self.stt._cleanup

    async def test_invalid_utf16_boundary_preserves_text(self):
        for start, end in [(2, 2), (1, 2), (3, 2)]:
            field = ft.TextField(value="A\U0001f642B", selection=ft.TextSelection(start, end))
            await self.stt.dictate(field)
            self.words("ok")
            self.assertEqual(field.value, "A\U0001f642B ok")
            await self.stt.cancel()
            self.assertEqual(field.value, "A\U0001f642B")

    async def test_dictation_requires_confirmation_and_preserves_cancellation(self):
        field = ft.TextField(value="draft")

        async def unconfirmed(**kwargs):
            return None

        self.stt._invoke_method = unconfirmed
        with self.assertRaisesRegex(SttError, "listen_not_confirmed"):
            await self.stt.dictate(field)
        self.assertIsNone(self.stt._draft)

        async def stalled(method_name, **kwargs):
            if method_name == "listen":
                self.ready.set()
                await asyncio.Event().wait()
            raise RuntimeError("cancel failed")

        self.stt._invoke_method = stalled
        task = asyncio.create_task(self.stt.dictate(field))
        await asyncio.wait_for(self.ready.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        self.assertIsNone(self.stt._draft)
        self.assertEqual(field.value, "draft")

    async def test_timeout_and_cancel_propagate(self):
        with self.assertRaises(TimeoutError):
            await self.stt.recognize_once(timeout=0.01)
        self.assertEqual(self.calls[-1][0], "cancel")
        task = await self.once()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.calls[-1][0], "cancel")
        task = await self.once()
        await self.stt.cancel()
        with self.assertRaisesRegex(SttError, "cancelled"):
            await task

    async def test_selection_utf16_and_draft_rollback(self):
        f = ft.TextField(value="🙂 Ana vine", selection=ft.TextSelection(6, 3))
        await self.stt.dictate(f)
        self.words("Ion")
        self.assertEqual(f.value, "🙂 Ion vine")
        self.words("Ioana", True)
        self.assertEqual(f.selection.base_offset, 8)
        self.send("status", status="done", restarting=True)
        self.words("Ioana sigur")
        self.assertEqual(f.value, "🙂 Ioana sigur vine")
        await self.stt.cancel()
        self.assertEqual(f.value, "🙂 Ioana vine")

    async def test_manual_edit_survives(self):
        f = ft.TextField(value="Text")
        await self.stt.dictate(f)
        self.words("nou")
        self.assertEqual(f.value, "Text nou")
        f.value = "manual"
        self.words("nou final", True)
        self.send("status", status="done")
        self.assertEqual(f.value, "manual")

    async def test_stale_and_replace(self):
        f = ft.TextField(value="vechi")
        await self.stt.dictate(f, append=False)
        old = self.token
        self.words("nou")
        await self.stt.cancel()
        self.assertEqual(f.value, "vechi")
        await self.stt.dictate(f, append=False, continuous=False)
        self.send("result", id=old, text="stale", transcript="stale", final=True)
        self.assertEqual(f.value, "vechi")
        self.words("azi", True)
        self.send("status", status="done")
        self.assertEqual(f.value, "azi")

    async def test_model_api(self):
        from unittest.mock import AsyncMock
        invoke = self.stt._invoke_method = AsyncMock(
            side_effect=["installed", "unknown", "downloadable", "requested"]
        )
        self.assertTrue(await self.stt.is_offline_available("ro_RO"))
        self.assertIsNone(await self.stt.is_offline_available())
        self.assertFalse(await self.stt.is_offline_available())
        self.assertEqual(await self.stt.download_model("ro_RO"), "requested")
        invoke.assert_awaited_with(method_name="download_model", arguments="ro_RO")

    async def test_bad_options(self):
        with self.assertRaises(ValueError):
            await self.stt.listen(max_retries=-1)
        with self.assertRaises(ValueError):
            await self.stt.recognize_once(continuous=True)
        self.assertFalse(self.calls)
