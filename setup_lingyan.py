"""Install the pinned Windows x64 runtime and local speech models."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
INSTALLER = "Whisper_1.8.2_x64-setup.exe"
INSTALLER_URL = "https://github.com/sypsyp97/light-whisper/releases/download/v1.8.2/" + INSTALLER
INSTALLER_SHA = "4abfb7654e098ce37b6f10c3d18c80ed61da2848f997740ae08432d9c59bff97"
GGUF_REPO = "davidxifeng/Confucius4-R2T2-gguf"
GGUF_REV = "a8e6b385d7df7eae9519363e07034a209004797a"
GGUF = "r2t2-q8_0.gguf"
VOX_URL = "https://huggingface.co/arbazsiddiqui/voxlock/resolve/1df3074af3359070ec1c08d9627f3a28d711b9b9/onnx/v2/"
SHERPA_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
MODELS = ROOT / "models"
HUB = MODELS / "r2t2-hub" / ("models--" + GGUF_REPO.replace("/", "--"))
SPEAKER = MODELS / "target-speaker"
DOWNLOADS = (
    (f"https://huggingface.co/{GGUF_REPO}/resolve/{GGUF_REV}/{GGUF}",
     HUB / "snapshots" / GGUF_REV / GGUF,
     "19f5ccd624484bcb5d44301437de41560b0ecc40c430e8850dfeefefbe82ccf5"),
    (VOX_URL + "enroll.onnx", SPEAKER / "voxlock-v2" / "enroll.onnx",
     "81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29"),
    (VOX_URL + "chunk_int8.onnx", SPEAKER / "voxlock-v2" / "chunk_int8.onnx",
     "c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172"),
    (SHERPA_URL + "speaker-recongition-models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx",
     SPEAKER / "eres2netv2.onnx", "eda0bf86422a9725a3523d5a1d3d75dedf340664e0ba65cfc1c7b2a78b6cf0b5"),
    (SHERPA_URL + "asr-models/silero_vad.onnx", SPEAKER / "silero_vad.onnx",
     "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
)


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download(url, path, digest):
    if path.is_file() and sha256(path) == digest:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {path.name} ...", flush=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as file:
        pending = Path(file.name)
    try:
        with urlopen(Request(url, headers={"User-Agent": "LingYan setup"}), timeout=60) as response:
            with pending.open("wb") as file:
                shutil.copyfileobj(response, file, length=1024 * 1024)
        if sha256(pending) != digest:
            raise ValueError(f"SHA-256 mismatch: {path.name}")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def install_engine(installer, seven_zip):
    runtime = ROOT / "runtime"
    destination = runtime / "engine-runtime"
    if (destination / "engine.exe").is_file():
        return
    seven_zip = seven_zip or shutil.which("7z") or Path(os.environ.get("ProgramFiles", "")) / "7-Zip" / "7z.exe"
    if not Path(seven_zip).is_file():
        raise FileNotFoundError("Install 7-Zip x64 first, or pass --seven-zip PATH.")
    if installer is None:
        installer = ROOT / "cache" / "downloads" / INSTALLER
        download(INSTALLER_URL, installer, INSTALLER_SHA)
    elif sha256(installer) != INSTALLER_SHA:
        raise ValueError(f"Use the official Light-Whisper v1.8.2 Windows x64 installer: {INSTALLER}")
    runtime.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime) as temporary:
        folder = Path(temporary)
        subprocess.run([str(seven_zip), "x", str(installer.resolve()), f"-o{folder}", "-ir!engine.tar.xz", "-y"],
                       check=True)
        archive, = folder.rglob("engine.tar.xz")
        unpacked = folder / "unpacked"
        with tarfile.open(archive, "r:xz") as engine:
            engine.extractall(unpacked, filter="data")
        binary, = unpacked.rglob("engine.exe")
        if destination.exists():
            raise FileExistsError(f"Remove or rename incomplete runtime first: {destination}")
        binary.parent.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", type=Path, help="Use an already downloaded official installer")
    parser.add_argument("--seven-zip", type=Path, help="Path to 7z.exe")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13) or sys.maxsize <= 2**32:
        parser.error("Use Python 3.13 x64 on Windows.")
    if sys.prefix == sys.base_prefix:
        parser.error("Run Setup.cmd to install into the local virtual environment.")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")], check=True)
    install_engine(args.installer, args.seven_zip)
    for url, path, digest in DOWNLOADS:
        download(url, path, digest)
    refs = HUB / "refs"
    refs.mkdir(exist_ok=True)
    (refs / "main").write_text(GGUF_REV, encoding="ascii")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as error:
        sys.exit(f"Setup failed: {error}")
