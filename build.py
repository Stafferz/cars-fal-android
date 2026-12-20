# Build only from the known 1.3.4d input set. No connected device required.
from pathlib import Path
import argparse
import hashlib
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import layout

HERE = Path(__file__).resolve().parent
GAME = "com.gameloft.android.ANMP.GloftCAHM"
APP = "local.cars.fal20"
APK = "Cars-Fast-as-Lightning-1.3.4d-Android.apk"
CACHE = "Cars-Fast-as-Lightning-1.3.4d-OBB.zip"
EXTRA = "1.3.4d Offline Skip.zip"
OUTPUT = "Cars-1.3.4d-Android16-ARM64.apk"
UPDATED = ("files/swfs.bar", "files/Buildings_night.bar", "files/Roads_night.bar")
INPUTS = {
    APK: "246cadd28794cb4dffb891da0daa7f7c2de51c49988e24ff4993a6005c3c255d",
    CACHE: "82f1d868fa32ea4e8b9a9ff9fc7527cb574c781e9518c5abd96d86dec92260dc",
    EXTRA: "c195f6e44d0ff126a5b3217ea9db28ddb7cf1c86397097ea34808b2681e2e8a6",
}
TOOLS = {
    "tool.jar": ("iBotPeaches/Apktool/releases/download/v3.0.3/apktool_3.0.3.jar",
                 "dbf930b076c6b9be08d57c449cacefc3bdd6b71ebd59b3066fc0e1f5b14f9423"),
    "armbat.apk": ("dima-xd/armbat/releases/download/v0.2.2/armbat-0.2.2-9.apk",
                   "712747e679a20cbdea87586cbaaaaf3ff07eeba495f04fc26d359af137e36ead"),
}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(path, expected):
    if not path.is_file() or digest(path) != expected:
        raise ValueError(f"Missing file or different SHA-256: {path}")


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def prepare_tools(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for name, (release, sha) in TOOLS.items():
        dest = folder / name
        if not dest.exists():
            print("Downloading", name, flush=True)
            partial = dest.with_suffix(".part")
            urllib.request.urlretrieve("https://github.com/" + release, partial)
            check(partial, sha)
            partial.replace(dest)
        check(dest, sha)


def replace_once(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise ValueError(f"Unexpected version of {path}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def adapt_host():
    # Keep Armbat's resource IDs and guest loader. Only our activity is exported
    # as a launcher. No external files, guest selection, network or installer.
    ns = "http://schemas.android.com/apk/res/android"
    ET.register_namespace("android", ns)
    a = "{" + ns + "}"
    manifest = Path("host/AndroidManifest.xml")
    tree = ET.parse(manifest)
    root = tree.getroot()
    root.set("package", APP)
    allowed = {"ACCESS_NETWORK_STATE", "ACCESS_WIFI_STATE", "WAKE_LOCK",
               "VIBRATE", "MODIFY_AUDIO_SETTINGS", "FOREGROUND_SERVICE",
               "FOREGROUND_SERVICE_SPECIAL_USE"}
    for node in list(root):
        name = node.get(a + "name", "")
        if name.startswith("dev.armbat.DYNAMIC"):
            node.set(a + "name", name.replace("dev.armbat", APP))
        elif node.tag == "uses-permission" and name.split(".")[-1] not in allowed:
            root.remove(node)
    app = root.find("application")
    app.attrib.update({a+"label": "Тачки", a+"icon": "@drawable/carsicon",
                       a+"roundIcon": "@drawable/carsicon", a+"extractNativeLibs": "true"})
    for provider in app.findall("provider"):
        key = a + "authorities"
        provider.set(key, provider.get(key).replace("dev.armbat", APP))
    for activity in app.findall("activity"):
        activity.set(a+"screenOrientation", "sensorLandscape")
        if activity.get(a+"name") == "dev.armbat.MainActivity":
            activity.set(a+"name", "local.cars.fal.Start")
            activity.set(a+"theme", "@android:style/Theme.Material.NoActionBar.Fullscreen")
            activity.attrib.pop(a+"launchMode", None)
            for item in list(activity):
                activity.remove(item)
            intent = ET.SubElement(activity, "intent-filter")
            ET.SubElement(intent, "action", {a+"name": "android.intent.action.MAIN"})
            ET.SubElement(intent, "category", {a+"name": "android.intent.category.LAUNCHER"})
        else:
            activity.set(a+"taskAffinity", APP+".guest")
    tree.write(manifest, encoding="utf-8", xml_declaration=True)
    meta = Path("host/apktool.yml")
    replace_once(meta, "versionCode: 9", "versionCode: 1342304")
    replace_once(meta, "versionName: 0.2.2", "versionName: 1.3.4d-wide4")
    smali = Path("host/smali_classes2/dev/armbat")
    init = "invoke-super {p0}, Landroid/app/Application;->onCreate()V"
    replace_once(smali/"ArmbatApp.smali", init, init +
                 "\n    invoke-static {p0}, Llocal/cars/fal/Start;->init(Landroid/content/Context;)V")
    log = "invoke-virtual {v0, v1}, Ldev/armbat/ArmbatLog;->init(Landroid/content/Context;)V"
    replace_once(smali/"ArmbatApp.smali", log, log +
                 "\n    invoke-static {}, Llocal/cars/fal/Start;->cleanLogs()V")
    replace_once(smali/"GuestService.smali",
                 "invoke-virtual {p1}, Landroid/net/wifi/WifiManager$MulticastLock;->acquire()V",
                 "nop")
    created = "invoke-super {p0, p1}, Landroidx/activity/ComponentActivity;->onCreate(Landroid/os/Bundle;)V"
    replace_once(smali/"GuestActivity.smali", created, created +
                 "\n    invoke-static {p0}, Llocal/cars/fal/Start;->bindKeyboard(Landroid/app/Activity;)V")
    storage = smali/"GuestStorage.smali"
    replace_once(storage, "Landroid/os/Environment;->getExternalStorageDirectory()",
                 "Llocal/cars/fal/Start;->home()")
    method = re.search(r"(?s)\.method public final isAvailable\(\)Z.*?\.end method",
                       storage.read_text(encoding="utf-8")).group()
    replace_once(storage, method, """.method public final isAvailable()Z
    .locals 1
    const/4 v0, 0x1
    return v0
.end method""")


def prepare_game(folder):
    with zipfile.ZipFile(folder/APK) as src, zipfile.ZipFile("unsigned.apk", "w") as dst:
        icon = src.read("res/drawable-xxxhdpi-v4/icon.png")
        Path("host/res/drawable/carsicon.png").write_bytes(icon)
        for entry in src.infolist():
            if entry.filename.startswith(("META-INF/", "lib/x86/")):
                continue
            data = src.read(entry)
            if entry.filename == "lib/armeabi-v7a/libCars.so":
                # Use the engine's regular texture upload path for ETC1 on Mali.
                if data.count(b"GL_EXT_texture_storage") != 1:
                    raise ValueError("Unsupported libCars.so")
                data = data.replace(b"GL_EXT_texture_storage", b"GL_OFF_texture_storage")
                data = layout.marker_paths(data)
            dst.writestr(entry, data)
    Path("cache").mkdir()
    # The archive named OBB.zip in this distribution is actually RAR5.
    run("tar", "-xf", folder/CACHE, "-C", "cache")
    with zipfile.ZipFile(folder/EXTRA) as extra:
        extra.extractall("cache/" + GAME)
    data = Path("cache") / GAME
    layout.patch(data / "files")
    files = sorted(p for p in data.rglob("*") if p.is_file())
    if len(files) != 109 or not (data/"files/prefs/gl_ver").read_bytes().startswith(b"13423"):
        raise ValueError("Incomplete cache")
    # Never package push registration, installation timestamps or online state.
    excluded = {"PN.db", "InsTime", "time_log", "OLSDataCache.dat", "OLSEventLocCache.dat"}
    files = [p for p in files if p.name not in excluded]
    if len(files) != 104:
        raise ValueError("Unexpected cache contents")
    # Keep the migration small on existing installs without duplicating assets.
    updates = [data/name for name in UPDATED]
    files = updates + [p for p in files if p not in updates]
    if len(files) != 104 or sum(p.stat().st_size for p in files) != 893606509:
        raise ValueError("Unexpected update archive or cache size")
    with zipfile.ZipFile("cache.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=2) as z:
        for path in files:
            z.write(path, path.relative_to(data).as_posix())


def build(args):
    tools = args.tools
    sdk = args.sdk
    bt = sdk/"build-tools"/args.build_tools
    android = sdk/"platforms"/args.platform/"android.jar"
    if not android.exists() or not (bt/"lib/apksigner.jar").exists():
        raise FileNotFoundError("Check --sdk, --platform and --build-tools")
    keys = args.keys
    keys.mkdir(parents=True, exist_ok=True)
    password, key = keys/"pass.txt", keys/"cars.p12"
    if not key.exists() and not password.exists():
        password.write_text(secrets.token_hex(24), encoding="ascii")
        run("keytool", "-genkeypair", "-keystore", key, "-alias", "cars",
            "-storepass:file", password, "-keyalg", "RSA", "-keysize", 3072,
            "-validity", 10000, "-dname", "CN=Cars Local")
    if not (key.exists() and password.exists()):
        raise FileNotFoundError("Restore both signing files before building")
    signer = ["java", "-jar", bt/"lib/apksigner.jar"]
    def sign(src, dest):
        run(bt/"zipalign.exe", "-f", "-P", 16, 4, src, "aligned.apk")
        run(*signer, "sign", "--ks", key, "--ks-pass", "file:"+str(password),
            "--out", dest, "aligned.apk")
        run(*signer, "verify", dest)

    run("java", "-jar", tools/"tool.jar", "d", tools/"armbat.apk", "-p", "fw", "-o", "host")
    adapt_host()
    prepare_game(args.input)
    sign("unsigned.apk", "game.apk")
    run("java", "-jar", tools/"tool.jar", "b", "host", "-p", "fw", "-o", "base.apk")
    Path("out").mkdir()
    run("javac", "--release", 11, "-encoding", "UTF-8", "-cp", android,
        "-d", ".", HERE/"Start.java")
    run("java", "-cp", bt/"lib/d8.jar", "com.android.tools.r8.D8", "--min-api", 31,
        "--lib", android, "--output", "out", "local/cars/fal/Start.class")
    with zipfile.ZipFile("base.apk", "a") as apk:
        apk.write("out/classes.dex", "classes3.dex")
        apk.write("game.apk", "assets/game.bin")
        apk.write("cache.zip", "assets/cache.bin")
        apk.write(HERE/"LICENSE", "assets/armbat-license.txt")
        apk.write(HERE/"NOTICE", "assets/armbat-notice.txt")
    sign("base.apk", OUTPUT)
    with zipfile.ZipFile(OUTPUT) as apk:
        if apk.testzip() is not None:
            raise ValueError("Corrupt output")
    args.output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(OUTPUT, args.output/OUTPUT)
    print(args.output/OUTPUT, digest(args.output/OUTPUT))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    default_sdk = os.getenv("ANDROID_HOME") or os.getenv("ANDROID_SDK_ROOT") or Path.home()/"AppData/Local/Android/Sdk"
    for name, default in [("input", HERE/"input"), ("sdk", default_sdk), ("keys", HERE/"signing"),
                          ("tools", HERE/"tools-local"), ("output", HERE/"dist")]:
        parser.add_argument("--"+name, type=Path, default=default)
    parser.add_argument("--platform", default="android-37.0")
    parser.add_argument("--build-tools", default="36.0.0")
    args = parser.parse_args()
    for name in ("input", "sdk", "keys", "tools", "output"):
        setattr(args, name, getattr(args, name).resolve())
    for name, sha in INPUTS.items():
        check(args.input/name, sha)
    prepare_tools(args.tools)
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        old = Path.cwd()
        try:
            os.chdir(temp)
            build(args)
        finally:
            os.chdir(old)
