import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "flet_stt" / "src"))

import main as demo


class DemoStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_initializes_without_a_connect_event(self):
        stt = SimpleNamespace(
            initialize=AsyncMock(return_value=True),
            system_locale=AsyncMock(return_value={"name": "English", "id": "en_US"}),
            has_permission=AsyncMock(return_value=True),
        )
        page = SimpleNamespace(add=Mock(), update=Mock(), run_task=Mock())
        with patch.object(demo, "FletStt", return_value=stt):
            demo.main(page)
        page.run_task.assert_called_once()
        await page.run_task.call_args.args[0]()
        stt.initialize.assert_awaited_once()
        stt.system_locale.assert_awaited_once()
        stt.has_permission.assert_awaited_once()
        page.update.assert_called_once()
