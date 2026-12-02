import argparse
from collections import deque
import json
import logging
import math
from pathlib import Path
import queue
import re
import sys
import time

import av
import numpy as np
import sounddevice as sd


WHISPER_RATE = 16000
G10S_BLOCK_SECONDS = 0.02
G10S_SILENCE_SECONDS = 0.60
G10S_START_TIMEOUT_SECONDS = 3.0
G10S_SPEECH_RMS = 0.004
logger = logging.getLogger(__name__)


def input_devices():
    host_apis = sd.query_hostapis()
    return [
        (device["index"], device, host_apis[device["hostapi"]]["name"])
        for device in sd.query_devices()
        if device["max_input_channels"] > 0
    ]


def choose_input(index):
    devices = input_devices()
    if index is not None:
        for entry in devices:
            if entry[0] == index:
                return entry
        raise ValueError("找不到该录音设备，请用 --list-devices 查看当前编号。")

    microphones = [
        entry for entry in devices
        if "realtek" in entry[1]["name"].casefold()
        and any(word in entry[1]["name"].casefold() for word in ("麦克风", "麥克風", "microphone"))
    ]
    if not microphones:
        raise ValueError("未发现 Realtek 麦克风，请用 --list-devices 查看可用输入设备。")

    # The Realtek array was verified at 16 kHz through MME on this machine.
    host_priority = {"MME": 2, "Windows WASAPI": 1}
    default_index = sd.default.device[0]
    return max(
        microphones,
        key=lambda entry: (host_priority.get(entry[2], 0), entry[0] == default_index),
    )


def choose_g10s_input():
    # PortAudio's Windows device list is a snapshot. The resident opens one
    # stream at a time, so it can refresh after a receiver is reconnected.
    if sd._initialized:
        sd._terminate()
    sd._initialize()
    devices = [
        entry for entry in input_devices()
        if entry[2] == "MME" and re.search(r"\((?:\d+\s*-\s*)?Mic Device\)$", entry[1]["name"].strip(), re.I)
    ]
    if len(devices) != 1:
        raise ValueError("需要一个独立的 G10S 麦克风 (Mic Device)。请检查接收器是否连接。")
    return devices[0]


def choose_format(index, device):
    native_rate = round(device["default_samplerate"])
    for channels in dict.fromkeys((1, device["max_input_channels"])):
        for rate in dict.fromkeys((WHISPER_RATE, native_rate)):
            try:
                sd.check_input_settings(device=index, channels=channels, dtype="float32", samplerate=rate)
                return rate, channels
            except sd.PortAudioError:
                continue
    raise ValueError("录音设备不接受可用的采样格式，请检查设备状态。")


def record(index, rate, channels, seconds, on_start=None):
    frames = round(rate * seconds)
    samples = sd.rec(
        frames, samplerate=rate, channels=channels, dtype="float32",
        device=index, latency="high",
    )
    print(f"正在录音（{seconds} 秒），请说中文。", flush=True)
    if on_start:
        try:
            on_start()
        except BaseException:
            sd.stop()
            raise
    status = sd.wait()

    if status and status.input_overflow:
        print("录音输入有丢帧，本次识别可能漏字。", file=sys.stderr)

    peak = float(np.max(np.abs(samples)))
    if not math.isfinite(peak):
        raise ValueError("录音包含无效采样，请重新打开麦克风后重试。")
    if peak == 0:
        raise ValueError("录音为全静音，请检查麦克风是否静音或被系统禁用。")
    peak_dbfs = 20 * math.log10(peak)
    print(f"录音完成，采集 {len(samples) / rate:.1f} 秒，峰值 {peak_dbfs:.1f} dBFS。", flush=True)

    return samples


def record_until_silence(
    index, rate, channels, seconds, stopping, on_start, *,
    on_audio=None, silence_seconds=G10S_SILENCE_SECONDS,
):
    block_frames = round(rate * G10S_BLOCK_SECONDS)
    silence_frames = round(rate * silence_seconds)
    max_frames = round(rate * seconds)
    blocks = queue.SimpleQueue()
    recent_voice = deque(maxlen=7)
    captured = []
    frame_count = 0
    silent_frames = 0
    heard_speech = False
    last_voice = None
    peak_rms = 0.0
    reason = "录音上限"

    def collect(audio, frames, timing, status):
        blocks.put((audio.copy(), time.perf_counter(), status.input_overflow))

    with sd.InputStream(
        device=index, samplerate=rate, channels=channels, dtype="float32",
        latency="high", blocksize=block_frames, callback=collect,
    ):
        started = time.perf_counter()
        on_start()
        ready = time.perf_counter()
        start_deadline = ready + G10S_START_TIMEOUT_SECONDS
        onset_deadline = start_deadline
        recording_deadline = started + seconds
        while frame_count < max_frames and not stopping.is_set():
            deadline = recording_deadline if heard_speech else min(recording_deadline, onset_deadline)
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            try:
                audio, received, overflow = blocks.get(timeout=min(0.05, remaining))
            except queue.Empty:
                continue
            if received > deadline:
                break
            if overflow:
                raise RuntimeError("G10S 录音丢帧，请重试。")
            audio = audio[:max_frames - frame_count]
            captured.append(audio)
            frame_count += len(audio)
            # Keep the startup audio in the clip, but exclude the cue from
            # the silence detector's speech history.
            if received <= ready:
                continue
            if on_audio is not None:
                on_audio(audio)
            rms = float(np.sqrt(np.mean(audio ** 2)))
            if not math.isfinite(rms):
                raise ValueError("G10S 录音包含无效采样。")
            peak_rms = max(peak_rms, rms)
            voiced = rms >= G10S_SPEECH_RMS
            recent_voice.append(voiced)
            if voiced:
                if not heard_speech and received <= start_deadline:
                    # Finish checking speech that began just before the timeout.
                    onset_deadline = max(onset_deadline, received + recent_voice.maxlen * G10S_BLOCK_SECONDS)
                silent_frames = 0
                last_voice = received
            else:
                silent_frames += len(audio)
            heard_speech = heard_speech or sum(recent_voice) >= 5
            if heard_speech and silent_frames >= silence_frames:
                reason = "连续静音"
                break

    if stopping.is_set():
        return None
    if not heard_speech:
        logger.info("G10S 开口检测未通过，原音最高块 RMS %.5f，阈值 %.5f。", peak_rms, G10S_SPEECH_RMS)
        raise RuntimeError("G10S 未检测到语音，请在提示音后靠近遥控器说话。")
    logger.info(
        "G10S 停录（%s），采集 %.2f 秒，最后一个超阈音频块到关闭录音流 %.3f 秒。",
        reason, frame_count / rate, time.perf_counter() - last_voice,
    )
    return np.concatenate(captured, axis=0)


def prepare_audio(samples, rate):
    mono = samples.mean(axis=1, dtype=np.float32)
    if rate == WHISPER_RATE:
        return mono

    frame = av.AudioFrame.from_ndarray(mono[np.newaxis, :], format="fltp", layout="mono")
    frame.sample_rate = rate
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=WHISPER_RATE)
    frames = resampler.resample(frame) + resampler.resample(None)
    return np.concatenate([part.to_ndarray().ravel() for part in frames])


def transcribe(args):
    index, device, host = choose_input(args.device)
    rate, channels = choose_format(index, device)
    print(f"输入设备 [{index}] {device['name']} / {host} / {rate} Hz / {channels} 声道", flush=True)

    from r2t2_dictation import R2T2Dictation
    import threading
    model = R2T2Dictation()

    if args.dictate:
        from windows_typing import current_typing_target, type_text

        print("请切换到目标窗口，将光标放入文本框，并保持焦点。", flush=True)
    countdown = 5 if args.dictate else 3
    for second in range(countdown, 0, -1):
        print(f"{second} 秒后开始录音", flush=True)
        time.sleep(1)
    typing_target = current_typing_target() if args.dictate else None
    samples = record(index, rate, channels, args.seconds)

    started = time.perf_counter()
    try:
        text = model.transcribe(samples, rate, threading.Event())
    finally:
        model.close()
    elapsed = time.perf_counter() - started
    if not text:
        print("未识别到中文语音。请靠近麦克风，在开始录音的提示后说一句完整的话。", file=sys.stderr)
        return 2
    print(f"转写结果：{text}")
    print(f"R2T2 转写耗时 {elapsed:.2f} 秒。")
    if typing_target is not None:
        count = type_text(text, typing_target)
        print(f"已向目标窗口发送 {count} 个字符。")
    if args.parse_command or args.execute:
        from parse_command import parse_command

        preview = parse_command(text)
        print(json.dumps(preview, ensure_ascii=False), flush=True)
        if args.execute:
            from windows_actions import execute_preview

            print(execute_preview(preview))
    return 0


def main():
    parser = argparse.ArgumentParser(description="通过本机麦克风录音，使用本地 R2T2 转写中文。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list-devices", action="store_true", help="列出当前可用的录音设备")
    mode.add_argument("--parse-command", action="store_true", help="将转写结果交给 Ollama，输出指令 JSON 预览")
    mode.add_argument("--execute", action="store_true", help="将转写结果交给 Ollama，执行白名单内的 Windows 操作")
    mode.add_argument("--dictate", action="store_true", help="将转写文字输入当前活动窗口的文本框")
    parser.add_argument("--device", type=int, help="指定录音设备编号，默认选用 Realtek 麦克风")
    parser.add_argument("--seconds", type=int, default=8, help="录音秒数，默认 8 秒")
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30:
        parser.error("--seconds 必须在 1 到 30 之间")

    try:
        if args.list_devices:
            for index, device, host in input_devices():
                print(f"[{index}] {device['name']} / {host}")
        else:
            return transcribe(args)
    except (OSError, RuntimeError, ValueError, sd.PortAudioError) as error:
        print(f"执行失败：{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n操作已取消。", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
