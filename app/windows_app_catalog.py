"""Discover and resolve Windows app launch entries for the voice assistant."""
import argparse
import base64
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import unicodedata


ROOT = Path(__file__).resolve().parent
BLOCKLIST_PATH = ROOT / "软件黑名单.json"
logger = logging.getLogger(__name__)
AUMID = re.compile(r"[\w.-]+_[a-zA-Z0-9]+![\w.-]+", re.ASCII)
LOCAL_ALIASES = {
    "chrome.exe": ("Chrome", "谷歌浏览器"),
    "msedge.exe": ("Edge", "Edge 浏览器"),
    "code.exe": ("VS Code", "VSCode"),
    "wechat.exe": ("微信", "WeChat"),
    "weixin.exe": ("微信", "WeChat"),
    "excel.exe": ("Excel", "微软表格"),
    "powerpnt.exe": ("PowerPoint", "PPT", "微软幻灯片"),
    "winword.exe": ("Word", "微软 Word"),
}


def name_key(name):
    return "".join(ch for ch in unicodedata.normalize("NFKC", name).casefold() if ch.isalnum())


def is_pe(path):
    try:
        with path.open("rb") as stream:
            header = stream.read(64)
            if len(header) != 64 or header[:2] != b"MZ":
                return False
            stream.seek(int.from_bytes(header[60:64], "little"))
            return stream.read(4) == b"PE\0\0"
    except OSError:
        return False


@dataclass(frozen=True)
class App:
    name: str
    kind: str
    target: str
    source: str
    origin: str
    arguments: str
    working: str
    publisher: str
    aliases: tuple

    @property
    def identity(self):
        return self.kind, self.target.casefold(), self.arguments

    def available(self):
        if self.kind == "aumid":
            return AUMID.fullmatch(self.target) is not None
        target = Path(self.target)
        return (
            target.is_absolute() and target.suffix.casefold() == ".exe"
            and target.is_file() and (not self.source or Path(self.source).is_file())
            and (self.origin != "下载" or is_pe(target))
        )

    def launch(self):
        if not self.available():
            raise RuntimeError(f"「{self.name}」的启动入口已失效，请刷新软件列表后重试。")
        if self.kind == "aumid":
            os.startfile("shell:AppsFolder\\" + self.target)
        else:
            directory = self.working if Path(self.working).is_dir() and self.working else str(Path(self.target).parent)
            os.startfile(self.target, "open", self.arguments, directory)
        return f"已请求打开「{self.name}」。"


def scan_apps():
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = (ROOT / "scan_windows_apps.ps1").read_text(encoding="utf-8-sig")
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    process = subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True, encoding="utf-8-sig", timeout=25, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if process.returncode:
        raise RuntimeError("Windows 软件扫描失败：" + process.stderr.strip())
    apps = []
    for item in json.loads(process.stdout):
        aliases = set(filter(None, item["aliases"]))
        if item["kind"] == "exe" and not item["arguments"]:
            aliases.update(LOCAL_ALIASES.get(Path(item["target"]).name.casefold(), ()))
        item["aliases"] = tuple(sorted(aliases - {item["name"]}, key=str.casefold))
        app = App(**item)
        if name_key(app.name) and app.available():
            apps.append(app)
    if not apps:
        raise RuntimeError("Windows 软件扫描未返回有效应用。")
    return sorted(set(apps), key=lambda app: (app.name.casefold(), app.identity, app.source, app.origin))


def read_blocklist(path):
    rules = json.loads(path.read_text(encoding="utf-8-sig"))
    names = tuple(filter(None, (name_key(name) for name in rules["名称关键词"])))
    files = {name_key(Path(name).stem) for name in rules["程序文件名"]}
    return names, files


def blocked_app(app, rules):
    names, files = rules
    fields = (app.name, app.publisher, app.source, app.target, *app.aliases)
    return (
        name_key(Path(app.target).stem) in files
        or any(term in name_key(field) for field in fields for term in names)
    )


class AppCatalog:
    def __init__(self, blocklist=BLOCKLIST_PATH):
        self.blocklist = blocklist
        self.lock = threading.Lock()
        self.apps = []
        self.index = {}
        self.last_refresh = 0

    def start(self):
        threading.Thread(target=self.scan_on_start, name="windows-app-scan", daemon=True).start()

    def scan_on_start(self):
        try:
            self.refresh()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            logger.exception("Windows 软件启动扫描失败。")

    def refresh(self, *, force=False):
        with self.lock:
            if not force and self.apps and time.monotonic() - self.last_refresh < 3:
                return
            apps = scan_apps()
            self.last_refresh = time.monotonic()
            if apps == self.apps:
                return
            index = {}
            for app in apps:
                for name in (app.name, *app.aliases):
                    key = name_key(name)
                    if key:
                        index.setdefault(key, []).append(app)
            self.apps = apps
            self.index = index
            logger.info("Windows 软件目录已同步，共 %d 个启动入口。", len({app.identity for app in apps}))

    def check_request(self, text):
        names, files = read_blocklist(self.blocklist)
        normalized = name_key(text)
        if normalized in files or any(term in normalized for term in names):
            raise ValueError("这条指令提到了软件黑名单中的程序。")

    def require_allowed(self, app):
        if blocked_app(app, read_blocklist(self.blocklist)):
            raise ValueError(f"「{app.name}」位于软件黑名单中。")

    def resolve(self, name):
        self.check_request(name)
        key = name_key(name)
        entries = [app for app in self.index.get(key, ()) if app.available()]
        if not entries:
            self.refresh()
            entries = [app for app in self.index.get(key, ()) if app.available()]
        if not entries:
            raise ValueError(f"Windows 软件目录中未找到「{name}」。")
        rules = read_blocklist(self.blocklist)
        allowed = [app for app in entries if not blocked_app(app, rules)]
        if not allowed:
            raise ValueError(f"「{name}」位于软件黑名单中。")
        exact = [app for app in allowed if name_key(app.name) == key]
        candidates = exact or allowed
        installed = [app for app in candidates if app.origin != "下载"]
        matches = {app.identity: app for app in installed or candidates}
        if len(matches) != 1:
            raise ValueError(f"「{name}」匹配了多个软件，请说完整名称。")
        return next(iter(matches.values()))

    def launch(self, app):
        self.require_allowed(app)
        return app.launch()


def main():
    parser = argparse.ArgumentParser(description="扫描 Windows 软件，按本地黑名单筛选可启动应用。")
    parser.add_argument("--check", metavar="软件名", help="查找软件和启动入口")
    args = parser.parse_args()
    catalog = AppCatalog()
    try:
        catalog.refresh(force=True)
        if args.check:
            app = catalog.resolve(args.check)
            print(f"{app.name} | {app.origin} | {app.target}")
        else:
            rules = read_blocklist(catalog.blocklist)
            for name in sorted({app.name for app in catalog.apps if not blocked_app(app, rules)}, key=str.casefold):
                print(name)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
