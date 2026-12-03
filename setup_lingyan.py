"""Verify and provision speech dependencies for the current Windows user."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile


ROOT = Path(__file__).resolve().parent
INSTALLER = "Whisper_1.8.2_x64-setup.exe"
INSTALLER_URL = "https://github.com/sypsyp97/light-whisper/releases/download/v1.8.2/" + INSTALLER
INSTALLER_SHA = "4abfb7654e098ce37b6f10c3d18c80ed61da2848f997740ae08432d9c59bff97"
OLLAMA_URL = "https://github.com/ollama/ollama/releases/download/v0.40.19/ollama-windows-amd64.zip"
OLLAMA_SHA = "0114b9f103d783b96f14390cf7f11d0fa360040b3ee9941f370fdee503cca308"
OLLAMA_RUNTIME = Path("runtime/ollama")
OLLAMA_MODELS = Path("models/ollama")
REGISTRY = "https://registry.ollama.ai/v2/library/qwen3"
COMMAND_MODEL = ROOT / "assets" / "qwen3-4b.manifest.json"
COMMAND_MANIFEST = OLLAMA_MODELS / "manifests/registry.ollama.ai/library/qwen3/4b"
ZIP_MSI = "7z2606-x64.msi"
ZIP_URL = "https://github.com/ip7z/7zip/releases/download/26.06/" + ZIP_MSI
ZIP_SHA = "6dc822569e777d9a3ecd5ffcbc22b55600af87e6c5d9810a64e8566cf5a4af9f"
GGUF_REPO = "davidxifeng/Confucius4-R2T2-gguf"
GGUF_REV = "a8e6b385d7df7eae9519363e07034a209004797a"
GGUF = "r2t2-q8_0.gguf"
VOX_URL = "https://huggingface.co/arbazsiddiqui/voxlock/resolve/1df3074af3359070ec1c08d9627f3a28d711b9b9/onnx/v2/"
SHERPA_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
HUB = Path("models/r2t2-hub") / ("models--" + GGUF_REPO.replace("/", "--"))
SPEAKER = Path("models/target-speaker")
ENGINE = Path("runtime/engine-runtime")
DOWNLOADS = (
    ("听写模型", f"https://huggingface.co/{GGUF_REPO}/resolve/{GGUF_REV}/{GGUF}",
     HUB / "snapshots" / GGUF_REV / GGUF,
     "19f5ccd624484bcb5d44301437de41560b0ecc40c430e8850dfeefefbe82ccf5"),
    ("VoxLock 录入模型", VOX_URL + "enroll.onnx", SPEAKER / "voxlock-v2" / "enroll.onnx",
     "81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29"),
    ("VoxLock 人声分离", VOX_URL + "chunk_int8.onnx", SPEAKER / "voxlock-v2" / "chunk_int8.onnx",
     "c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172"),
    ("ERes2NetV2 声纹模型", SHERPA_URL + "speaker-recongition-models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
     SPEAKER / "eres2netv2.onnx", "eda0bf86422a9725a3523d5a1d3d75dedf340664e0ba65cfc1c7b2a78b6cf0b5"),
    ("Silero 语音检测", SHERPA_URL + "asr-models/silero_vad.onnx", SPEAKER / "silero_vad.onnx",
     "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
)


class Cancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled()


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download(url, path, digest, label, progress, cancel):
    check_cancel(cancel)
    if path.is_file() and sha256(path) == digest:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".part")
    offset = pending.stat().st_size if pending.exists() else 0
    if offset and sha256(pending) == digest:
        pending.replace(path)
        return
    headers = {"User-Agent": "LingYan setup", "Accept-Encoding": "identity"}
    progress("正在连接 " + label, 0, 0)
    while True:
        check_cancel(cancel)
        end = offset + 16 * 1024 * 1024 - 1
        headers["Range"] = f"bytes={offset}-{end}"
        try:
            response = urlopen(Request(url, headers=headers), timeout=20)
        except HTTPError as error:
            if error.code != 416 or not offset:
                raise
            error.close()
            pending.unlink()
            offset = 0
            continue
        with response:
            if response.status == 206:
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                if not match:
                    raise OSError("服务器没有返回有效的下载范围。")
                start, stop, total = map(int, match.groups())
                if start != offset or not start <= stop <= end or stop >= total:
                    raise OSError("服务器返回了不匹配的续传位置。")
                expected = stop + 1
            else:
                offset = 0
                expected = total = int(response.headers.get("Content-Length", 0))
            with pending.open("ab" if offset else "wb") as file:
                while chunk := response.read1(256 * 1024):
                    check_cancel(cancel)
                    file.write(chunk)
                    offset += len(chunk)
                    progress(label, offset, total)
            if expected and offset != expected:
                raise OSError("下载未完成。重试时将从已保存的位置继续。")
            if not total or offset == total:
                break
    check_cancel(cancel)
    progress("正在校验 " + label, 0, 0)
    if sha256(pending) != digest:
        pending.unlink()
        raise ValueError(f"{path.name} 的 SHA-256 校验失败。")
    pending.replace(path)


def run(command, cancel, log):
    check_cancel(cancel)
    with log.open("ab") as output:
        with subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT,
                              creationflags=subprocess.CREATE_NO_WINDOW) as process:
            while process.poll() is None:
                if cancel.wait(.2):
                    process.terminate()
                    raise Cancelled()
            if process.returncode:
                raise RuntimeError(f"依赖安装程序返回错误 {process.returncode}。")


def package_path(data):
    requirements = ROOT / "requirements.txt"
    return data / "packages" / sha256(requirements)[:16]


def install_packages(data, progress, cancel, log):
    packages = package_path(data)
    if (packages / ".ready").is_file():
        return
    progress("正在下载和安装 Python 组件", 0, 0)
    packages.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=packages.parent) as staging:
        folder = Path(staging) / "installed"
        run([sys.executable, "-I", "-m", "pip", "install", "--disable-pip-version-check",
             "--only-binary=:all:", "--target", str(folder), "-r", str(ROOT / "requirements.txt")], cancel, log)
        (folder / ".ready").touch()
        folder.rename(packages)


def install_engine(data, progress, cancel, log):
    destination = data / ENGINE
    if (destination / "engine.exe").is_file():
        return
    downloads = data / "cache" / "downloads"
    installer = downloads / INSTALLER
    msi = downloads / ZIP_MSI
    download(INSTALLER_URL, installer, INSTALLER_SHA, "Light-Whisper 引擎", progress, cancel)
    download(ZIP_URL, msi, ZIP_SHA, "7-Zip 解包工具", progress, cancel)
    progress("正在解包语音引擎", 0, 0)
    destination.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        folder = Path(staging)
        unpacker = folder / "7zip"
        msiexec = Path(os.environ["SystemRoot"]) / "System32" / "msiexec.exe"
        run(f'"{msiexec}" /a "{msi}" /qn TARGETDIR="{unpacker}"', cancel, log)
        seven_zip, = unpacker.rglob("7z.exe")
        run([str(seven_zip), "x", str(installer), f"-o{folder}", "-ir!engine.tar.xz", "-y"], cancel, log)
        archive, = folder.rglob("engine.tar.xz")
        engine = folder / "engine"
        with tarfile.open(archive, "r:xz") as source:
            for member in source:
                check_cancel(cancel)
                source.extract(member, engine, filter="data")
        if not (engine / "engine.exe").is_file():
            raise OSError("官方引擎安装包缺少 engine.exe。")
        engine.rename(destination)
    installer.unlink(missing_ok=True)
    msi.unlink(missing_ok=True)


def command_blobs():
    manifest = json.loads(COMMAND_MODEL.read_bytes())
    for item in (manifest["config"], *manifest["layers"]):
        algorithm, digest = item["digest"].split(":")
        if algorithm != "sha256" or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Qwen3 模型清单包含无效的校验值。")
        yield item["digest"], digest


def install_command_model(data, progress, cancel):
    destination = data / OLLAMA_RUNTIME
    if not (destination / "ollama.exe").is_file():
        archive = data / "cache" / "downloads" / "ollama-windows-amd64.zip"
        download(OLLAMA_URL, archive, OLLAMA_SHA, "Ollama 指令运行时", progress, cancel)
        progress("正在解包 Ollama", 0, 0)
        destination.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            folder = Path(temporary) / "unpacked"
            with zipfile.ZipFile(archive) as zipped:
                for member in zipped.infolist():
                    check_cancel(cancel)
                    zipped.extract(member, folder)
            launcher, = folder.rglob("ollama.exe")
            launcher.parent.rename(destination)
        archive.unlink(missing_ok=True)
    for key, digest in command_blobs():
        blob = data / OLLAMA_MODELS / "blobs" / key.replace(":", "-")
        download(f"{REGISTRY}/blobs/{key}", blob, digest, "Qwen3 4B 指令模型", progress, cancel)
    manifest = data / COMMAND_MANIFEST
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_bytes(COMMAND_MODEL.read_bytes())


def ready(data):
    return ((data / ".speech-ready").is_file() and (package_path(data) / ".ready").is_file()
            and (data / ENGINE / "engine.exe").is_file() and (data / HUB / "refs" / "main").is_file()
            and all((data / path).is_file() for _, _, path, _ in DOWNLOADS)
            and (data / OLLAMA_RUNTIME / "ollama.exe").is_file()
            and (data / COMMAND_MANIFEST).is_file()
            and all((data / OLLAMA_MODELS / "blobs" / key.replace(":", "-")).is_file()
                    for key, _ in command_blobs()))


def provision(data, progress, cancel):
    data.mkdir(parents=True, exist_ok=True)
    logs = data / "logs"
    logs.mkdir(exist_ok=True)
    log = logs / "setup.log"
    install_packages(data, progress, cancel, log)
    install_engine(data, progress, cancel, log)
    for label, url, path, digest in DOWNLOADS:
        download(url, data / path, digest, label, progress, cancel)
    refs = data / HUB / "refs"
    refs.mkdir(exist_ok=True)
    (refs / "main").write_text(GGUF_REV, encoding="ascii")
    install_command_model(data, progress, cancel)
    (data / ".speech-ready").touch()
