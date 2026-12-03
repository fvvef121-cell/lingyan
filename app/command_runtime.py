"""Run the local Qwen3 command parser in a private loopback Ollama process."""
import http.client
import logging
import os
from pathlib import Path
import socket
import subprocess
import time

from parse_command import parse_commands
from windows_actions import prepare_commands
from windows_app_catalog import AppCatalog


logger = logging.getLogger(__name__)


class CommandRuntime:
    def __init__(self, executable, models, logs, blocklist=None):
        self.executable = executable
        self.models = models
        self.logs = logs
        self.catalog = AppCatalog(blocklist) if blocklist else AppCatalog()
        self.process = None
        self.port = None

    def open(self, cancel):
        if self.process is not None and self.process.poll() is None:
            return
        if not self.executable.is_file():
            raise FileNotFoundError("找不到灵言的 Ollama 组件。请重新运行首次准备。")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        env = os.environ | {
            "OLLAMA_HOST": f"127.0.0.1:{self.port}", "OLLAMA_MODELS": str(self.models),
            "OLLAMA_NO_CLOUD": "1", "OLLAMA_NUM_PARALLEL": "1",
        }
        try:
            with (self.logs / "ollama.log").open("ab") as log:
                self.process = subprocess.Popen(
                    [str(self.executable), "serve"], env=env, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
                )
            deadline = time.monotonic() + 30
            while not cancel.is_set() and time.monotonic() < deadline and self.process.poll() is None:
                connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=1)
                try:
                    connection.request("GET", "/api/tags")
                    response = connection.getresponse()
                    if response.status == 200:
                        return
                except OSError:
                    pass
                finally:
                    connection.close()
                cancel.wait(.2)
            raise RuntimeError("Ollama 未就绪。")
        except BaseException:
            self.close()
            raise

    def plan(self, text, cancel):
        self.catalog.check_request(text)
        self.open(cancel)
        if cancel.is_set():
            raise RuntimeError("语音指令已取消。")
        return prepare_commands(parse_commands(text, timeout=70, port=self.port), self.catalog)

    def close(self):
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=8)
        except (OSError, subprocess.TimeoutExpired):
            logger.exception("结束灵言 Ollama 子进程失败")
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)
