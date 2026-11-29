import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

import build


IMPORT = "import 'package:flet_stt/flet_stt.dart' as flet_stt;\n"
FLET = "import 'package:flet/flet.dart';\n"
GENERATED = "import 'flet_generated.dart';\n"


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(build, "BUILD_FLUTTER", root))
        lib = root / "lib"
        lib.mkdir()
        self.main = lib / "main.dart"
        self.generated = lib / "flet_generated.dart"

    def test_generated_registry_already_complete(self):
        self.main.write_text(GENERATED)
        self.generated.write_text(FLET + IMPORT.replace("as flet_stt", "as speech") +
                                  "List<FletExtension> extensions = [other.Extension(), speech.Extension()];\n")
        files = {p: p.read_bytes() for p in (self.main, self.generated)}
        build.register_stt()
        for path, data in files.items():
            self.assertEqual(path.read_bytes(), data)

    def test_missing_or_partial_generated_registration(self):
        self.main.write_text(GENERATED)
        for imported, registered in ((False, False), (True, False), (False, True)):
            with self.subTest(imported=imported, registered=registered):
                entries = "flet_stt.Extension(), " if registered else ""
                self.generated.write_text(FLET + IMPORT * imported +
                                          f"List<FletExtension> extensions = [{entries}other.Extension()];\n")
                build.register_stt()
                result = self.generated.read_bytes()
                self.assertEqual(result.count(b"package:flet_stt/flet_stt.dart"), 1)
                self.assertEqual(result.count(b"flet_stt.Extension()"), 1)
                self.assertIn(b"other.Extension()", result)
                build.register_stt()
                self.assertEqual(self.generated.read_bytes(), result)
                self.assertEqual(self.main.read_text(), GENERATED)

    def test_legacy_project_with_unused_generated_file(self):
        self.main.write_text(FLET + 'import "python.dart";\nList<FletExtension> extensions = [];\n')
        self.generated.write_text("unused")
        build.register_stt()
        result = self.main.read_bytes()
        build.register_stt()
        self.assertEqual(self.main.read_bytes(), result)
        self.assertIn(IMPORT.strip().encode(), result)
        self.assertIn(b"flet_stt.Extension()", result)
        self.assertEqual(self.generated.read_text(), "unused")

    def test_unknown_registry_fails_without_editing(self):
        self.main.write_text(GENERATED)
        for data in (None, FLET + IMPORT):
            with self.subTest(data=data):
                if data is not None:
                    self.generated.write_text(data)
                with self.assertRaisesRegex(SystemExit, "registry|extension list"):
                    build.register_stt()
                self.assertEqual(self.main.read_text(), GENERATED)
                if data is not None:
                    self.assertEqual(self.generated.read_text(), data)


class PythonStagingTests(unittest.TestCase):
    def test_build_keeps_the_project_and_uses_the_local_package(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        project = root / "pyproject.toml"
        project.write_bytes(b"project settings\r\n")
        with patch.object(build, "ROOT", root), patch.dict(os.environ, PIP_CONSTRAINT="base.txt"):
            def check(command, cwd, env):
                self.assertEqual(command[:3], ["flet", "build", "apk"])
                self.assertEqual(Path(cwd), root)
                self.assertEqual(project.read_bytes(), b"project settings\r\n")
                prior, local = env["PIP_CONSTRAINT"].split()
                self.assertEqual(prior, "base.txt")
                with urlopen(local) as constraint:
                    expected = f"flet-stt @ {(root / 'flet_stt').as_uri()}"
                    self.assertEqual(constraint.read().decode().strip(), expected)

            with patch.object(build, "run", side_effect=check) as run:
                build.step_flet_build()
                run.assert_called_once()

    def test_refreshes_current_staging_without_a_legacy_archive(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        flutter = root / "build/flutter"
        flutter.mkdir(parents=True)
        (flutter / "pubspec.yaml").write_text("flutter:\n  uses-material-design: true\n")
        staging = root / "build/python-app"
        staging.mkdir()
        (staging / "main.pyc").write_bytes(b"old")
        (root / "main.py").write_text("print('current')\n")
        packages = root / "build/site-packages/arm64-v8a"
        packages.mkdir(parents=True)
        with patch.object(build, "ROOT", root), patch.object(build, "BUILD_FLUTTER", flutter):
            build.step_refresh_python()
        self.assertEqual((staging / "main.py").read_bytes(), (root / "main.py").read_bytes())
        self.assertFalse((staging / "main.pyc").exists())
        self.assertTrue((packages / "flet_stt/__init__.py").is_file())

    def test_legacy_asset_ignores_leftover_staging(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "build/python-app").mkdir(parents=True)
        (root / "pubspec.yaml").write_text("flutter:\n  assets:\n    - app/app.zip\n")
        with patch.object(build, "ROOT", root), patch.object(build, "BUILD_FLUTTER", root):
            self.assertIsNone(build.staged_python_app())
