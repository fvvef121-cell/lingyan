"""Local target-speaker extraction and voiceprint screening for streaming audio."""
from concurrent.futures import ThreadPoolExecutor
import ctypes
from importlib import import_module
from importlib.util import find_spec
import logging
from pathlib import Path
import sys

import numpy as np


MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "target-speaker"
RATE = 16_000
BLOCK = round(.04 * RATE)
SPAN = round(1.16 * RATE)
HOLD = round(.84 * RATE)
STEP = round(.24 * RATE)
MIN_VOICE = round(.48 * RATE)
THRESHOLD = .40
FLOOR = .0004
logger = logging.getLogger(__name__)


def speaker_embedding(extractor, audio):
    stream = extractor.create_stream()
    stream.accept_waveform(RATE, np.ascontiguousarray(audio, dtype=np.float32))
    stream.input_finished()
    if not extractor.is_ready(stream):
        return None
    vector = np.asarray(extractor.compute(stream), dtype=np.float32)
    length = float(np.linalg.norm(vector))
    if not np.isfinite(length) or length < 1e-7:
        return None
    return vector, length


class VoiceGate:
    def __init__(self, capacity, extractor, template, worker):
        self.audio = np.zeros(capacity, dtype=np.float32)
        self.approved = np.zeros(capacity, dtype=bool)
        self.received = 0
        self.sent = 0
        self.permitted = 0
        self.scored = 0
        self.matched = 0
        self.best_score = None
        self.next_analysis = MIN_VOICE
        self.pending = None
        self.extractor = extractor
        self.template = template
        self.worker = worker

    def score(self, audio):
        embedding = speaker_embedding(self.extractor, audio)
        if embedding is None:
            return None
        vector, length = embedding
        return float(np.dot(self.template, vector) / length)

    def harvest(self, *, wait=False):
        if self.pending is None or (not wait and not self.pending[0].done()):
            return
        (future, regions), self.pending = self.pending, None
        score = future.result()
        if score is not None:
            self.scored += 1
            self.best_score = score if self.best_score is None else max(self.best_score, score)
        if score is not None and score >= THRESHOLD:
            self.matched += 1
            for start, end in regions:
                self.approved[max(0, start - BLOCK):min(len(self.audio), end + BLOCK)] = True

    def analyse(self):
        if self.pending is not None or self.received < self.next_analysis:
            return
        start = max(0, self.received - SPAN)
        voiced = []
        for offset in range(start, self.received, BLOCK):
            end = min(offset + BLOCK, self.received)
            segment = self.audio[offset:end]
            if float(np.sqrt(np.mean(segment * segment))) >= FLOOR:
                voiced.append((offset, end))
        if sum(end - offset for offset, end in voiced) < MIN_VOICE:
            return
        sample = np.concatenate([self.audio[a:b] for a,b in voiced])
        self.pending = self.worker.submit(self.score, sample), voiced
        self.next_analysis = self.received + STEP

    def consume(self, samples):
        end = self.received + len(samples)
        if end > len(self.audio) or not np.isfinite(samples).all():
            raise ValueError("人声分离输出样本异常。")
        self.audio[self.received:end] = samples
        self.received = end
        self.harvest()
        self.analyse()
        return self.release(max(self.sent, self.received - HOLD))

    def release(self, end):
        allow = self.approved[self.sent:end]
        output = np.where(allow, self.audio[self.sent:end], np.float32(0))
        self.permitted += int(np.count_nonzero(allow))
        self.sent = end
        return output

    def finish(self):
        self.harvest(wait=True)
        self.analyse()
        self.harvest(wait=True)
        return self.release(self.received)


class TargetSpeaker:
    gate_type = VoiceGate

    def __init__(self, model_dir=MODEL_DIR):
        self.model_dir = Path(model_dir)
        self.model = None
        self.extractor = None
        self.runtime_dll = None
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="声纹核对")

    def start(self):
        if self.model is not None:
            return
        runtime = str(self.model_dir / "runtime")
        if runtime not in sys.path:
            sys.path.insert(0, runtime)
        # The Windows system DLL can have an older ONNX Runtime API.
        runtime_spec = find_spec("onnxruntime")
        if runtime_spec is None or not runtime_spec.origin:
            raise RuntimeError("找不到项目的 ONNX Runtime。")
        dll = Path(runtime_spec.origin).parent / "capi" / "onnxruntime.dll"
        self.runtime_dll = ctypes.WinDLL(str(dll))
        sherpa = import_module("sherpa_onnx")
        voxlock = import_module("voxlock")

        config = sherpa.SpeakerEmbeddingExtractorConfig(
            model=str(self.model_dir / "eres2netv2.onnx"), num_threads=1, provider="cpu")
        if not config.validate():
            raise ValueError("ERes2NetV2 声纹模型配置无效。")
        extractor = sherpa.SpeakerEmbeddingExtractor(config)
        model_dir = self.model_dir / "voxlock-v2"
        if not all((model_dir / name).is_file() for name in ("enroll.onnx", "chunk_int8.onnx")):
            raise FileNotFoundError("找不到 VoxLock v2 INT8 权重。")
        model = voxlock.VoxLock(model_dir=model_dir, precision="int8", threads=4)
        self.extractor = extractor
        self.model = model
        logger.info("VoxLock v2 INT8 和 ERes2NetV2 已就绪。声纹通过线 %.2f，缓冲 %.2f 秒。",
                    THRESHOLD, HOLD / RATE)

    def stream(self, seconds, sample):
        self.start()
        reference = np.frombuffer(sample.pcm, dtype="<i2").astype(np.float32) / 32768
        template = np.frombuffer(sample.embedding, dtype="<f4")
        if len(reference) < RATE * 3 or template.shape != (self.extractor.dim,):
            raise ValueError("所选声纹资料不完整，请重新录入。")
        if not np.isfinite(template).all() or abs(float(np.linalg.norm(template)) - 1.0) > 1e-5:
            raise ValueError("所选声纹模板无效，请重新录入。")
        gate = self.gate_type(round(seconds * RATE) + BLOCK, self.extractor, template, self.worker)
        return FilteredAudio(self.model.stream(reference), gate)

    def close(self):
        self.worker.shutdown(wait=True)
        self.model = None
        self.extractor = None


class FilteredAudio:
    def __init__(self, extractor, gate):
        self.extractor = extractor
        self.gate = gate

    @property
    def approved_samples(self):
        return self.gate.permitted

    def blocks(self, source, stopping):
        pending = np.empty(0, dtype=np.float32)
        received = 0
        gate = self.gate
        try:
            for samples in source:
                if stopping():
                    return
                received += len(samples)
                batch = np.concatenate((pending, samples))
                whole = len(batch) // BLOCK * BLOCK
                for start in range(0, whole, BLOCK):
                    output = gate.consume(self.extractor.push(batch[start:start + BLOCK]))
                    if len(output):
                        yield output[:, None]
                pending = batch[whole:]
            if stopping():
                return
            if len(pending):
                output = gate.consume(self.extractor.push(pending))
                if len(output):
                    yield output[:, None]
            output = gate.consume(self.extractor.flush())
            if len(output):
                yield output[:, None]
            tail = gate.finish()
            if len(tail):
                yield tail[:, None]
            if gate.received != received or gate.sent != received:
                raise RuntimeError("筛选后音频长度与录音不一致。")
            best = "无" if gate.best_score is None else f"{gate.best_score:.3f}"
            logger.info("本人语音筛选通过 %d/%d 个打分窗口，最高分 %s，送出 %.2f/%.2f 秒音频。",
                        gate.matched, gate.scored, best, gate.permitted / RATE, received / RATE)
        finally:
            gate.harvest(wait=True)
