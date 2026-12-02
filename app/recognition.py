"""Independent capture with optional target-speaker screening."""
import logging
import os
from pathlib import Path
from queue import Empty, Full, Queue, SimpleQueue
import subprocess
import sys
from threading import Thread
import time

HERE = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("LINGYAN_DATA", HERE))
sys.dont_write_bytecode = True

CACHE = DATA / "cache"
LOGS = DATA / "logs"
RUNTIME = DATA / "runtime" / "engine-runtime"
SPEAKER_MODELS = DATA / "models" / "target-speaker"


def setup_paths():
    locations = {
        "TMP": CACHE / "tmp", "TEMP": CACHE / "tmp",
        "HF_HOME": CACHE / "hf", "HF_HUB_CACHE": DATA / "models" / "r2t2-hub",
        "TORCH_HOME": CACHE / "torch", "XDG_CACHE_HOME": CACHE,
        "LIGHT_WHISPER_DATA_DIR": CACHE / "engine",
    }
    for key, path in locations.items():
        path.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(path)
    LOGS.mkdir(exist_ok=True)


setup_paths()

import av
import numpy as np
import sounddevice as sd

from r2t2_dictation import ENGINE_NAME, R2T2Dictation
from target_speaker import BLOCK, FLOOR, HOLD, RATE, SPAN, TargetSpeaker, VoiceGate, speaker_embedding
from transcribe_mic import G10S_SPEECH_RMS, choose_g10s_input, choose_input
from voiceprints import Sample
from windows_typing import _simplified_chinese


logger = logging.getLogger(__name__)
START_WAIT_SECONDS = 12
ENROLL_SECONDS = 12
CHUNK = RATE // 50


class IndependentR2T2(R2T2Dictation):
    """Reuse the production stream protocol with isolated process paths."""

    def start(self):
        if self.process is not None and self.process.poll() is None:
            return
        self.close()
        env = {
            **os.environ, "HF_HUB_OFFLINE": "1",
            "LIGHT_WHISPER_AUDIO_PROCESSING": "0",
            "LIGHT_WHISPER_GPU_IDLE_SECONDS": "0",
            "LIGHT_WHISPER_NATIVE_THREADS": "6", "OMP_NUM_THREADS": "6",
            "PYTHONIOENCODING": "utf-8",
        }
        try:
            with (LOGS / "engine.log").open("ab") as log:
                self.process = subprocess.Popen(
                    [str(RUNTIME / "engine.exe"), "serve", "--engine", ENGINE_NAME],
                    cwd=CACHE / "engine", env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=log, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW,
                )
            self.responses = Queue()
            Thread(target=self.read_responses, args=(self.process.stdout, self.responses), daemon=True).start()
            status = self.receive(timeout=45)
            if not status.get("model_loaded") or not status.get("native_streaming") or status.get("engine") != ENGINE_NAME:
                raise RuntimeError("R2T2 原生流式模型加载失败。")
            self.backend = status.get("backend", "未知")
            logger.info("独立 R2T2 已就绪，后端 %s。", self.backend)
        except BaseException:
            self.close()
            raise


class OpeningVoiceGate(VoiceGate):
    def score(self, audio):
        score = super().score(audio)
        # Background-only opening windows in the mixed fixture reached 0.436.
        # Keep the existing 0.40 gate for continuation after the first match.
        if not self.matched and score is not None and score < .46:
            return None
        return score


class IndependentSpeaker(TargetSpeaker):
    gate_type = OpeningVoiceGate

    def enroll(self, audio):
        self.start()
        import sherpa_onnx
        from voxlock import loud_sample

        if audio.ndim != 1 or not len(audio) or not np.isfinite(audio).all():
            raise ValueError("录入音频无效，请重新录制。")
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(self.model_dir / "silero_vad.onnx")
        if not Path(config.silero_vad.model).is_file():
            raise FileNotFoundError("缺少声纹录入所需的 Silero VAD 模型。")
        config.sample_rate = RATE
        config.num_threads = 1
        config.silero_vad.min_silence_duration = .2
        config.silero_vad.min_speech_duration = .18
        config.silero_vad.max_speech_duration = ENROLL_SECONDS + 1
        window = config.silero_vad.window_size
        vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=ENROLL_SECONDS + 2)
        for offset in range(0, len(audio), window):
            vad.accept_waveform(audio[offset:offset + window])
        vad.flush()
        segments = []
        while not vad.empty():
            segment = vad.front
            start = segment.start
            end = min(len(audio), start + len(segment.samples))
            if end > start:
                segments.append(audio[start:end])
            vad.pop()
        if sum(map(len, segments)) < 3 * RATE:
            raise ValueError("有效语音不足 3 秒。请在安静环境里让要录入的人连续说话。")
        speech = np.concatenate(segments)
        length = 3 * RATE
        vectors = []
        for offset in range(0, len(speech), length):
            part = speech[offset:offset + length]
            if len(part) < RATE:
                break
            result = speaker_embedding(self.extractor, part)
            if result is not None:
                vector, norm = result
                vectors.append(vector / norm)
        if not vectors:
            raise ValueError("无法提取清晰声纹，请靠近麦克风重新录入。")
        template = np.mean(vectors, axis=0)
        norm = float(np.linalg.norm(template))
        if not np.isfinite(norm) or norm < 1e-7:
            raise ValueError("声纹模板无效，请重新录入。")
        reference = loud_sample(speech, within=ENROLL_SECONDS)
        return Sample(R2T2Dictation.to_pcm(reference), (template / norm).astype("<f4").tobytes())


class OwnerEndpoint:
    """Track verified owner activity on the input sample clock."""

    def __init__(self, silence_seconds, listen_from=0):
        self.silence = round(silence_seconds * RATE)
        self.listen_from = round(listen_from * RATE)
        self.last_owner = None

    def observe(self, gate):
        end = gate.received // BLOCK * BLOCK
        lower = max(self.listen_from, self.last_owner or 0, end - SPAN - HOLD)
        lower = (lower + BLOCK - 1) // BLOCK * BLOCK
        for start in range(end - BLOCK, lower - 1, -BLOCK):
            stop = start + BLOCK
            mask = gate.approved[start:stop]
            if np.count_nonzero(mask) * 2 >= BLOCK:
                owned = np.where(mask, gate.audio[start:stop], 0)
                if float(np.sqrt(np.mean(owned * owned))) >= FLOOR:
                    self.last_owner = stop
                    return

    def decide(self, gate, consumed):
        self.observe(gate)
        deadline = (self.listen_from + START_WAIT_SECONDS * RATE if self.last_owner is None
                    else self.last_owner + self.silence)
        if consumed < deadline:
            return None
        # A score for the last few frames can still be running at the deadline.
        gate.harvest(wait=True)
        gate.analyse()
        gate.harvest(wait=True)
        self.observe(gate)
        if self.last_owner is None:
            return "no_owner"
        if consumed - self.last_owner >= self.silence:
            return "owner_silence"
        return None


def transcribe(engine, speaker, source, config, *, sample=None, stop, cancel, on_preview, on_stop, listen_from=0):
    limit = round(config.limit * RATE)
    session = speaker.stream(config.limit, sample) if config.voiceprint else None
    gate = session.gate if session is not None else None
    endpoint = OwnerEndpoint(config.silence, listen_from) if gate is not None else None
    block_size = BLOCK if gate is not None else CHUNK
    silence_samples = round(config.silence * RATE)
    last_speech = None
    consumed = 0
    decision = None
    activity_at_stop = None
    last_before_stop = ""
    count_before_stop = 0
    stop_at = None

    def notify(reason):
        nonlocal decision, stop_at, activity_at_stop
        decision = reason
        stop_at = time.perf_counter()
        activity_at_stop = endpoint.last_owner if endpoint is not None else last_speech
        on_stop(reason)

    def feed(block):
        nonlocal last_speech
        if gate is not None:
            return gate.consume(session.extractor.push(block))
        rms = float(np.sqrt(np.mean(block * block)))
        if not np.isfinite(rms):
            raise ValueError("录音包含无效采样。")
        if rms >= G10S_SPEECH_RMS:
            last_speech = consumed
        return block

    def stop_reason():
        if consumed == limit:
            return "limit"
        if endpoint is not None:
            return endpoint.decide(gate, consumed)
        if last_speech is None:
            return "no_speech" if consumed >= START_WAIT_SECONDS * RATE else None
        return "silence" if consumed - last_speech >= silence_samples else None

    def has_speech():
        return gate.permitted > 0 if gate is not None else last_speech is not None

    def audio_blocks():
        nonlocal consumed
        pending = np.empty(0, dtype=np.float32)
        for chunk in source:
            if stop.is_set() or cancel.is_set():
                break
            remaining = limit - consumed - len(pending)
            pending = np.concatenate((pending, chunk[:remaining]))
            while len(pending) >= block_size:
                block, pending = pending[:block_size], pending[block_size:]
                consumed += len(block)
                ready = feed(block)
                reason = stop_reason()
                if reason:
                    notify(reason)
                if len(ready):
                    yield ready[:, None]
                if decision or stop.is_set() or cancel.is_set():
                    break
            if decision or consumed + len(pending) == limit or stop.is_set() or cancel.is_set():
                break
        if cancel.is_set():
            return
        if decision is None:
            consumed += len(pending)
            reason = "limit" if consumed == limit else "manual" if stop.is_set() else "input_end"
            notify(reason)
            if len(pending):
                yield feed(pending)[:, None]
        if gate is not None:
            yield gate.consume(session.extractor.flush())[:, None]
            yield gate.finish()[:, None]
            endpoint.observe(gate)
            if gate.received != consumed or gate.sent != consumed:
                raise RuntimeError("筛选后样本数与实际录音长度不一致。")

    def preview(text):
        nonlocal last_before_stop, count_before_stop
        if has_speech():
            text = _simplified_chinese(text)
            if decision is None and text:
                last_before_stop = text
                count_before_stop += 1
            on_preview(text)

    # Capture and close the mic on the audio clock even if the decoder is slow.
    ready = SimpleQueue()
    producer_errors = []

    def produce():
        try:
            for block in audio_blocks():
                if len(block):
                    ready.put(block)
        except BaseException as error:
            producer_errors.append(error)
        finally:
            ready.put(None)

    def filtered_audio():
        while (block := ready.get()) is not None:
            yield block

    producer = Thread(target=produce, name="灵言录音处理")
    producer.start()
    try:
        result = engine.transcribe_stream(filtered_audio(), RATE, cancel.is_set, preview)
        if producer_errors:
            raise producer_errors[0]
    finally:
        if producer.is_alive():
            stop.set()
        producer.join()
        if gate is not None:
            gate.harvest(wait=True)
    denom = RATE
    return {
        "reason": "cancelled" if cancel.is_set() else decision,
        "input_s": consumed / denom,
        "voiceprint": config.voiceprint,
        "activity_at_stop_s": None if activity_at_stop is None else activity_at_stop / denom,
        "owner_after_flush_s": (endpoint.last_owner / denom
                                if endpoint is not None and endpoint.last_owner is not None else None),
        "stop_to_final_s": None if stop_at is None else time.perf_counter() - stop_at,
        "preview_updates_before_stop": count_before_stop,
        "last_preview_before_stop": last_before_stop,
        "final": _simplified_chinese(result) if has_speech() else "",
        "approved_s": gate.permitted / denom if gate is not None else None,
    }


def device_spec(device_choice):
    index, device, host = choose_g10s_input() if device_choice == "G10S" else choose_input(None)
    sd.check_input_settings(device=index, channels=1, samplerate=RATE, dtype="float32")
    return index, f'{device["name"]} · {host}'


class Microphone:
    def __init__(self, index, limit):
        self.index = index
        self.remaining = round(limit * RATE)
        self.queue = Queue(maxsize=150)
        self.stream = None
        self.error = None

    def receive(self, data, frames, _time, status):
        if status.input_overflow:
            self.error = "麦克风采集发生溢出，请重试。"
            raise sd.CallbackAbort
        size = min(self.remaining, frames)
        self.remaining -= size
        try:
            self.queue.put_nowait(data[:size, 0].copy())
        except Full:
            self.error = "本机处理速度落后于录音，请重试。"
            raise sd.CallbackAbort
        if self.remaining == 0:
            raise sd.CallbackStop

    def open(self):
        self.stream = sd.InputStream(
            device=self.index, samplerate=RATE, channels=1, dtype="float32",
            blocksize=CHUNK, latency="high", callback=self.receive,
        )
        self.stream.start()

    def close(self):
        if self.stream is not None:
            stream, self.stream = self.stream, None
            try:
                if stream.active:
                    stream.abort()
            finally:
                stream.close()

    def blocks(self, stop, cancel):
        while not (stop.is_set() or cancel.is_set()):
            if self.error:
                raise RuntimeError(self.error)
            try:
                yield self.queue.get(timeout=.06)
            except Empty:
                if self.remaining == 0:
                    return
                if not self.stream.active:
                    raise RuntimeError("麦克风采集已中断。")


def paced(audio_blocks, stop, cancel):
    start = time.perf_counter()
    frames = 0
    for audio in audio_blocks:
        for offset in range(0, len(audio), CHUNK):
            block = audio[offset:offset + CHUNK]
            frames += len(block)
            delay = start + frames / RATE - time.perf_counter()
            if stop.is_set() or cancel.wait(max(0, delay)) or stop.is_set():
                return
            yield block


def metered(blocks, publish):
    """Publish the input RMS every 40 ms without changing the original samples."""
    energy = 0.0
    frames = 0
    for block in blocks:
        energy += float(np.dot(block, block))
        frames += len(block)
        if frames >= RATE // 25:
            publish("input_rms", (energy / frames) ** .5)
            energy, frames = 0.0, 0
        yield block


def wav_blocks(container):
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=RATE)
    for frame in container.decode(audio=0):
        for output in resampler.resample(frame):
            yield output.to_ndarray().ravel()
    for output in resampler.resample(None):
        yield output.to_ndarray().ravel()


class Recognizer:
    def __init__(self):
        self.engine = IndependentR2T2()
        self.speaker = IndependentSpeaker(model_dir=SPEAKER_MODELS)

    def warmup(self, voiceprint):
        if voiceprint:
            self.speaker.start()
        self.engine.start()
        return self.engine.backend

    def run(self, config, *, sample, path, device_choice, stop, cancel, publish):
        if config.voiceprint and sample is None:
            raise ValueError("请先选择一个声纹，或关闭声纹分析后再录音。")
        publish("model", self.warmup(config.voiceprint))
        if stop.is_set() or cancel.is_set():
            return {"reason": "cancelled", "final": ""}
        microphone = None
        options = dict(sample=sample, stop=stop, cancel=cancel,
                       on_preview=lambda text: publish("preview", text))

        def stopped(reason):
            if microphone is not None:
                microphone.close()
            publish("stopped", reason)

        try:
            if path is not None:
                with av.open(str(path), format="wav") as wav:
                    if not wav.streams.audio:
                        raise ValueError("WAV 文件中没有音频。")
                    publish("started", "正在按原速回放")
                    source = paced(wav_blocks(wav), stop, cancel)
                    return transcribe(self.engine, self.speaker, metered(source, publish), config, on_stop=stopped, **options)
            index, name = device_spec(device_choice)
            microphone = Microphone(index, config.limit)
            microphone.open()
            publish("started", name)
            source = microphone.blocks(stop, cancel)
            result = transcribe(self.engine, self.speaker, metered(source, publish), config, on_stop=stopped, **options)
            if microphone.error and not cancel.is_set():
                raise RuntimeError(microphone.error)
            return result
        finally:
            if microphone is not None:
                microphone.close()

    def enroll(self, device_choice, cancel, publish):
        if cancel.is_set():
            return None
        index, _ = device_spec(device_choice)
        microphone = Microphone(index, ENROLL_SECONDS)
        chunks = []
        samples = 0
        seconds = 0
        try:
            microphone.open()
            publish("enroll_progress", 0)
            for chunk in microphone.blocks(cancel, cancel):
                chunks.append(chunk)
                samples += len(chunk)
                elapsed = samples // RATE
                if elapsed != seconds:
                    seconds = elapsed
                    publish("enroll_progress", seconds)
            if microphone.error and not cancel.is_set():
                raise RuntimeError(microphone.error)
        finally:
            microphone.close()
        if cancel.is_set():
            return None
        if samples != ENROLL_SECONDS * RATE:
            raise RuntimeError("录入音频不完整，请重新录制。")
        sample = self.speaker.enroll(np.concatenate(chunks))
        return None if cancel.is_set() else sample

    def close(self):
        try:
            self.engine.close()
        finally:
            self.speaker.close()
