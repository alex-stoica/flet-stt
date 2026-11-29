"""Build, patch, and install the demo while preserving app data."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD_FLUTTER = ROOT / "build" / "flutter"
APP_ZIP = BUILD_FLUTTER / "app" / "app.zip"
APP_ZIP_HASH = BUILD_FLUTTER / "app" / "app.zip.hash"
PACKAGE_SRC = ROOT / "flet_stt" / "src" / "flet_stt"
PACKAGE_ID = "com.flet.flet_stt_demo"

SITE_PKG_PREFIX = ".venv/Lib/site-packages/flet_stt/"
FLUTTER_BIN_ENV = "FLUTTER_BIN"


def run(cmd, cwd=None, env=None):
    """Run a command, stream output, and raise on failure."""
    print(f"\n>>> {cmd if isinstance(cmd, str) else ' '.join(str(c) for c in cmd)}")
    result = subprocess.run(cmd, cwd=cwd, env=env, shell=isinstance(cmd, str))
    if result.returncode != 0:
        print(f"FAILED with exit code {result.returncode}")
        sys.exit(1)


def flutter_executable_name():
    return "flutter.bat" if os.name == "nt" else "flutter"


def flutter_from_generated_project():
    """Return the Flutter SDK selected by Flet build, if the generated app has one."""
    local_properties = BUILD_FLUTTER / "android" / "local.properties"
    if not local_properties.exists():
        return None

    for line in local_properties.read_text(encoding="utf-8").splitlines():
        if not line.startswith("flutter.sdk="):
            continue
        flutter_sdk = Path(line.split("=", 1)[1].strip())
        flutter_bin = flutter_sdk / "bin" / flutter_executable_name()
        if flutter_bin.exists():
            return str(flutter_bin)
        print(f"  WARNING: generated Flutter SDK not found at {flutter_bin}")
        return None
    return None


def flutter_cmd():
    """Resolve Flutter without pinning this repo to one local SDK."""
    if os.environ.get(FLUTTER_BIN_ENV):
        return [os.environ[FLUTTER_BIN_ENV]]

    generated_flutter = flutter_from_generated_project()
    if generated_flutter:
        return [generated_flutter]

    path_flutter = shutil.which("flutter")
    if path_flutter:
        return [path_flutter]

    print(
        "ERROR: Flutter executable not found. Run flet build first, put flutter "
        f"on PATH, or set {FLUTTER_BIN_ENV}."
    )
    sys.exit(1)


def step_flet_build():
    """Build with local STT."""
    print("\n=== Step 1: flet build apk ===")
    with tempfile.TemporaryDirectory() as temp:
        constraint = Path(temp) / "stt.txt"
        constraint.write_text(f"flet-stt @ {(ROOT / 'flet_stt').as_uri()}\n", encoding="utf-8")
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        env["PIP_CONSTRAINT"] = " ".join(filter(None, (env.get("PIP_CONSTRAINT"), constraint.as_uri())))
        run(["flet", "build", "apk", "-v"], cwd=str(ROOT), env=env)


def step_patch_app_zip():
    """Refresh the legacy app archive."""
    if not APP_ZIP.is_file():
        sys.exit(f"Missing {APP_ZIP}. Run flet build first.")

    tmp_zip = APP_ZIP.with_suffix(".tmp")
    with zipfile.ZipFile(APP_ZIP, "r") as zin, zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if "__editable__" in item.filename and "flet_stt" in item.filename:
                print(f"  removing: {item.filename}")
                continue
            if "flet_stt-" in item.filename and "dist-info" in item.filename:
                if "demo" not in item.filename:
                    print(f"  removing: {item.filename}")
                    continue
            if item.filename.startswith(SITE_PKG_PREFIX):
                print(f"  removing: {item.filename}")
                continue
            if item.filename == "main.py":
                print(f"  replacing: main.py")
                continue
            zout.writestr(item, zin.read(item.filename))

        main_py = ROOT / "main.py"
        if main_py.exists():
            print(f"  adding: main.py (from project root)")
            zout.write(main_py, "main.py")

    tmp_zip.replace(APP_ZIP)
    print("  app.zip patched")

    step_update_hash()


def staged_python_app():
    staging = ROOT / "build" / "python-app"
    if not staging.is_dir():
        return None
    pubspec = (BUILD_FLUTTER / "pubspec.yaml").read_text(encoding="utf-8")
    if re.search(r"""(?m)^\s*-\s*['"]?app/(?:app\.zip)?['"]?\s*$""", pubspec):
        return None
    return staging


def step_refresh_python():
    if staging := staged_python_app():
        shutil.copy2(ROOT / "main.py", staging / "main.py")
        (staging / "main.pyc").unlink(missing_ok=True)
    else:
        step_patch_app_zip()

    py_files = list(PACKAGE_SRC.glob("*.py"))
    site_packages = ROOT / "build" / "site-packages"
    if not site_packages.exists():
        print("  WARNING: build/site-packages not found, skipping injection")
        return

    for abi_dir in site_packages.iterdir():
        if not abi_dir.is_dir():
            continue
        pkg_dir = abi_dir / "flet_stt"
        pkg_dir.mkdir(exist_ok=True)
        for py_file in py_files:
            shutil.copy2(py_file, pkg_dir / py_file.name)
            (pkg_dir / (py_file.stem + ".pyc")).unlink(missing_ok=True)
        print(f"  injected flet_stt into site-packages/{abi_dir.name}/")


def step_update_hash():
    """Step 3: regenerate app.zip.hash."""
    print("\n=== Step 3: regenerate app.zip.hash ===")
    sha256 = hashlib.sha256(APP_ZIP.read_bytes()).hexdigest()
    APP_ZIP_HASH.write_text(sha256)
    print(f"  hash: {sha256}")


def register_stt():
    lib = BUILD_FLUTTER / "lib"
    path = lib / "main.dart"
    original = path.read_text(encoding="utf-8")
    if re.search(r"""(?m)^\s*import\s+['"]flet_generated\.dart['"]""", original):
        path = lib / "flet_generated.dart"
        if not path.is_file():
            sys.exit(f"Missing extension registry: {path}")
        original = path.read_text(encoding="utf-8")
    registry = re.search(r"\bList<FletExtension>\s+extensions\s*=\s*\[(?P<body>[^\]]*)\]", original)
    if not registry:
        sys.exit(f"Could not find the Flet extension list in {path.name}")

    uri = "package:flet_stt/flet_stt.dart"
    imported = re.search(rf"""(?m)^\s*import\s+['"]{re.escape(uri)}['"](?:\s+as\s+(\w+))?\s*;""", original)
    alias = imported[1] if imported else "flet_stt"
    constructor = f"{alias}.Extension()" if alias else "Extension()"
    entries = re.sub(r"//[^\n]*|/\*.*?\*/", "", registry["body"], flags=re.DOTALL)
    text = original
    if not re.search(rf"(?:^|,)\s*(?:const\s+)?{re.escape(constructor)}\s*(?=,|$)", entries):
        start = registry.start("body")
        text = text[:start] + f"\n  {constructor},\n" + text[start:].lstrip("\r\n")
    if not imported:
        first_import = re.search(r"(?m)^import\s+", text)
        if not first_import:
            sys.exit(f"Could not find Dart imports in {path.name}")
        start = first_import.start()
        text = text[:start] + f"import '{uri}' as {alias};\n" + text[start:]
    if text != original:
        path.write_text(text, encoding="utf-8")


def step_inject_dart_extension():
    """Stage and register STT."""
    print("\n=== Step 3b: inject flet_stt Dart extension ===")

    # Copy Dart source
    dart_src = ROOT / "flet_stt" / "src" / "flutter" / "flet_stt"
    dart_dest = BUILD_FLUTTER / "packages" / "flet_stt"
    if dart_dest.exists():
        shutil.rmtree(dart_dest)
    shutil.copytree(dart_src, dart_dest)
    print(f"  copied Dart extension to {dart_dest}")

    # Patch pubspec.yaml - add or normalize flet_stt dependency
    pubspec = BUILD_FLUTTER / "pubspec.yaml"
    pubspec_text = pubspec.read_text(encoding="utf-8")

    extension_dependency = "  flet_stt:\n    path: packages/flet_stt"
    if re.search(r"(?m)^  flet_stt:\r?\n    path: .*(?:\r?\n)?", pubspec_text):
        pubspec_text, count = re.subn(
            r"(?m)^  flet_stt:\r?\n    path: .*(?:\r?\n)?",
            extension_dependency + "\n",
            pubspec_text,
            count=1,
        )
        if count:
            pubspec.write_text(pubspec_text, encoding="utf-8")
            print("  normalized flet_stt dependency in pubspec.yaml")
    else:
        pubspec_text, count = re.subn(
            r"(  serious_python:\s+\S+)",
            r"\1\n  flet_stt:\n    path: packages/flet_stt",
            pubspec_text,
            count=1,
        )
        if count == 0:
            print("  ERROR: could not find serious_python dependency in pubspec.yaml")
            sys.exit(1)
        pubspec.write_text(pubspec_text, encoding="utf-8")
        print("  added flet_stt dependency to pubspec.yaml")
    run([*flutter_cmd(), "pub", "get"], cwd=str(BUILD_FLUTTER))

    register_stt()


def step_flutter_build():
    """Step 4: flutter build apk --release."""
    print("\n=== Step 4: flutter build apk --release ===")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}

    if staging := staged_python_app():
        env["SERIOUS_PYTHON_APP"] = str(staging)
        version_file = staging.parent / ".python-version"
        if version_file.is_file():
            env["SERIOUS_PYTHON_VERSION"] = version_file.read_text().strip()
    site_packages = ROOT / "build" / "site-packages"
    if site_packages.exists():
        env["SERIOUS_PYTHON_SITE_PACKAGES"] = str(site_packages)
        print(f"  SERIOUS_PYTHON_SITE_PACKAGES={site_packages}")

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    run([*flutter_cmd(), "build", "apk", "--release", "--build-name", project["version"]],
        cwd=str(BUILD_FLUTTER), env=env)
    apk = BUILD_FLUTTER / "build/app/outputs/flutter-apk/app-release.apk"
    output = ROOT / "build/apk" / f"{project['name']}.apk"
    output.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", ".sha1"):
        target = output.with_name(output.name + suffix)
        temp = target.with_suffix(target.suffix + ".tmp")
        shutil.copyfile(apk.with_name(apk.name + suffix), temp)
        temp.replace(target)


def step_install():
    """Install and launch without clearing data."""
    print("\n=== Step 5: install on device ===")
    apk = BUILD_FLUTTER / "build" / "app" / "outputs" / "flutter-apk" / "app-release.apk"
    if not apk.exists():
        print(f"ERROR: APK not found at {apk}")
        sys.exit(1)

    run(["adb", "install", "-r", str(apk)])
    print("  installed successfully")

    run(["adb", "shell", "monkey", "-p", PACKAGE_ID, "-c", "android.intent.category.LAUNCHER", "1"])
    print("  launched app")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Build and deploy flet-stt demo")
    parser.add_argument("--skip-flet", action="store_true", help="skip flet build apk (reuse existing build dir)")
    parser.add_argument("--skip-install", action="store_true", help="skip adb install + launch")
    args = parser.parse_args()

    if not args.skip_flet:
        step_flet_build()

    step_refresh_python()
    step_inject_dart_extension()
    step_flutter_build()

    if not args.skip_install:
        step_install()

    print("\n=== DONE ===")


if __name__ == "__main__":
    main()
