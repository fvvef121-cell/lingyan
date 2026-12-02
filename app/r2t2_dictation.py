"""Local R2T2 dictation through the Light-Whisper native engine."""
import base64
import json
import logging
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import Thread


MODEL_DIR = Path(__file__).resolve().parent / "models" / "r2t2-dictation"
ENGINE_NAME = "confucius4-r2t2"
BLOCK_FRAMES = 2560
logger = logging.getLogger(__name__)


class R2T2Dictation:
    def __init__(self):
        self.process = None
        self.responses = None
        self.request_id = 0
        self.session_id = 0

    @staticmethod
    def read_responses(stdout, responses):
        try:
            for line in stdout:
                responses.put(line)
        except (OSError, UnicodeError):
            logger.exception("R2T2 响应读取失败。")
        finally:
            responses.put(None)

    def receive(self, request_id=None, timeout=15):
        try:
            line = self.responses.get(timeout=timeout)
        except Empty as error:
            raise RuntimeError("等待 R2T2 响应超时。") from error
        if line is None:
            raise RuntimeError("R2T2 引擎已退出。")
        response = json.loads(line)
        if (
            not isinstance(response, dict) or response.get("success") is not True
            or (request_id is not None and response.get("request_id") != request_id)
        ):
            raise RuntimeError("R2T2 引擎返回失败或响应编号不匹配。")
        return response

    def request(self, action, **fields):
        self.request_id += 1
        message = {"action": action, "request_id": self.request_id, **fields}
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        return self.receive(self.request_id)

    def start(self):
        if self.process is not None and self.process.poll() is None:
            return
        self.close()
        runtime = MODEL_DIR / "engine-runtime"
        data = MODEL_DIR / "engine-data"
        environment = {
            **os.environ, "HF_HUB_CACHE": str(MODEL_DIR / "hub"), "HF_HUB_OFFLINE": "1",
            "LIGHT_WHISPER_AUDIO_PROCESSING": "0", "LIGHT_WHISPER_DATA_DIR": str(data),
            "LIGHT_WHISPER_GPU_IDLE_SECONDS": "0", "PYTHONIOENCODING": "utf-8",
            "LIGHT_WHISPER_NATIVE_THREADS": "6", "OMP_NUM_THREADS": "6",
        }
        with (data / "engine.log").open("ab") as log:
            self.process = subprocess.Popen(
                [str(runtime / "engine.exe"), "serve", "--engine", ENGINE_NAME],
                cwd=runtime, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=log, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
            )
        self.responses = Queue()
        Thread(target=self.read_responses, args=(self.process.stdout, self.responses), daemon=True).start()
        status = self.receive(timeout=30)
        if not status.get("model_loaded") or not status.get("native_streaming") or status.get("engine") != ENGINE_NAME:
            raise RuntimeError("R2T2 原生流式模型加载失败。")
        logger.info("R2T2 引擎已就绪，后端 %s。", status.get("backend", "未知"))

    def close(self):
        process, self.process = self.process, None
        self.responses = None
        if process is None:
            return
        try:
            try:
                process.stdin.close()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        finally:
            process.stdout.close()

    def transcribe(self, samples, rate, stopping):
        from transcribe_mic import prepare_audio

        pcm = self.to_pcm(prepare_audio(samples, rate))
        return self.decode((pcm,), stopping.is_set)

    def transcribe_stream(self, blocks, rate, is_stopping, on_preview):
        return self.decode(self.stream_pcm(blocks, rate), is_stopping, on_preview)

    @staticmethod
    def to_pcm(audio):
        import numpy as np

        return np.rint(np.clip(audio, -1, 32767 / 32768) * 32768).astype("<i2").tobytes()

    def stream_pcm(self, blocks, rate):
        for mono in self.stream_mono(blocks, rate):
            yield self.to_pcm(mono)

    @staticmethod
    def stream_mono(blocks, rate):
        import av
        import numpy as np
        from transcribe_mic import WHISPER_RATE

        if rate == WHISPER_RATE:
            for samples in blocks:
                yield samples.mean(axis=1, dtype=np.float32)
            return

        resampler = av.AudioResampler(format="fltp", layout="mono", rate=WHISPER_RATE)
        for samples in blocks:
            mono = samples.mean(axis=1, dtype=np.float32)
            frame = av.AudioFrame.from_ndarray(mono[np.newaxis, :], format="fltp", layout="mono")
            frame.sample_rate = rate
            for output in resampler.resample(frame):
                yield output.to_ndarray().ravel()
        for output in resampler.resample(None):
            yield output.to_ndarray().ravel()

    @staticmethod
    def packetize(chunks):
        packet_bytes = BLOCK_FRAMES * 2
        pending = b""
        for chunk in chunks:
            audio = pending + chunk
            length = len(audio) - len(audio) % packet_bytes
            for start in range(0, length, packet_bytes):
                yield audio[start:start + packet_bytes]
            pending = audio[length:]
        if pending:
            yield pending

    def cancel_stream(self, session, samples):
        response = self.request("stream_cancel", session_id=session)
        if (response.get("session_id") != session or response.get("sample_count") != samples
                or response.get("final") is not True):
            raise RuntimeError("R2T2 取消录音时未结束流式会话。")

    def decode(self, pcm, is_stopping, on_preview=None):
        from transcribe_mic import WHISPER_RATE

        try:
            if is_stopping():
                return ""
            self.start()
            self.session_id += 1
            session = self.session_id
            self.request("stream_start", session_id=session)
            offset = 0
            preview = ""
            for block in self.packetize(pcm):
                if is_stopping():
                    self.cancel_stream(session, offset)
                    return ""
                response = self.request(
                    "stream_feed", session_id=session, offset=offset,
                    sample_rate=WHISPER_RATE, audio_format="pcm_s16le",
                    audio_base64=base64.b64encode(block).decode("ascii"),
                )
                offset += len(block) // 2
                if response.get("session_id") != session or response.get("sample_count") != offset:
                    raise RuntimeError("R2T2 引擎接收的音频不完整。")
                if on_preview is not None:
                    text = (response["text"] + response["tentative_text"]).strip()
                    if text != preview:
                        preview = text
                        on_preview(preview)
            if is_stopping():
                self.cancel_stream(session, offset)
                return ""
            response = self.request("stream_finish", session_id=session)
            if (
                response.get("session_id") != session or response.get("sample_count") != offset
                or response.get("final") is not True or not isinstance(response.get("text"), str)
            ):
                raise RuntimeError("R2T2 引擎未返回完整的最终转写。")
            return response["text"].strip()
        except (OSError, RuntimeError, ValueError, KeyError, TypeError):
            self.close()
            raise
