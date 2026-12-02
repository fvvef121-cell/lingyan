"""Audio-reactive playback of LingYan's Muse clip."""
import logging
import math
import time
from pathlib import Path
from tkinter import Canvas

import av
from PIL import Image, ImageColor, ImageTk

from ui_theme import BRAND


CLIP = Path(__file__).resolve().parents[1] / "assets" / "听写声波.mp4"


def load_frames(path):
    frames = []
    with av.open(str(path)) as movie:
        stream = movie.streams.video[0]
        stream.thread_type = "AUTO"
        fps = float(stream.average_rate or 30)
        for frame in movie.decode(stream):
            # Only the middle half of this clip contains artwork. Keep it at 2x UI size.
            art = frame.reformat(width=408, height=204, format="rgb24").to_image()
            art = art.crop((0, 51, 408, 153))
            if not frames:
                background = art.getpixel((12, 4))
                shifts = [out - src for out, src in zip(ImageColor.getrgb(BRAND), background)]
                lut = [max(0, min(255, i + shift)) for shift in shifts for i in range(256)]
            frames.append(art.point(lut))
    if not frames:
        raise ValueError("声波视频中没有画面")
    return frames, fps


class VoiceRibbon(Canvas):
    def __init__(self, parent, px):
        self.nominal_width = px(204)
        super().__init__(parent, width=self.nominal_width, height=px(104),
                         bg=BRAND, highlightthickness=0)
        try:
            self.frames, self.fps = load_frames(CLIP)
        except (OSError, ValueError, IndexError):
            logging.getLogger(__name__).exception("无法读取本地声波视频")
            self.frames, self.fps = [], 30
        self.item = self.create_image(0, 0)
        self.photo = None
        self.size = None
        self.shown = None
        self.listening = False
        self.level = 0.0
        self.gain = .5
        self.elapsed = 0.0
        self.previous = None
        self.next_tick = None
        self.timer = None
        self.bind("<Configure>", self.resize)
        self.bind("<Map>", self.mapped)
        self.bind("<Unmap>", self.pause)
        self.bind("<Destroy>", self.pause)

    def resize(self, event):
        width = max(1, min(self.nominal_width, event.width, 2 * event.height))
        self.size = (width, max(1, width // 2))
        self.coords(self.item, event.width // 2, event.height // 2)
        self.draw()

    def mapped(self, _event):
        self.draw()
        if self.listening:
            self.wake()

    def measure(self, rms):
        if self.listening:
            db = 20 * math.log10(max(1e-6, rms))
            target = min(1.0, max(0.0, (db + 56) / 43))
            self.level += (.84 if target > self.level else .52) * (target - self.level)
            if self.level > .012 or abs(self.gain - .19) > .002:
                self.wake()

    def wake(self):
        if self.timer is None and self.frames and self.winfo_ismapped():
            self.previous = self.next_tick = time.perf_counter()
            self.tick()

    def tick(self):
        self.timer = None
        now = time.perf_counter()
        dt = min(.15, now - self.previous)
        self.previous = now
        if self.level > .012:
            self.elapsed += dt
        gain = .19 + .78 * self.level
        self.gain += (gain - self.gain) * (1 - math.exp(-dt / .055))
        self.draw()
        if self.level > .012 or abs(self.gain - gain) > .001:
            period = 1 / self.fps
            self.next_tick += period
            if self.next_tick <= now:
                self.next_tick += (1 + math.floor((now - self.next_tick) / period)) * period
            self.timer = self.after(max(1, round(1000 * (self.next_tick - time.perf_counter()))), self.tick)

    def pause(self, _event=None):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None

    def rest(self):
        self.pause()
        self.listening = False
        self.level = self.elapsed = 0.0
        self.gain = .5
        self.draw()

    def draw(self):
        if not self.frames or not self.size or not self.winfo_ismapped():
            return
        # Reverse at the endpoints to preserve continuity when the last and first poses differ.
        last = len(self.frames) - 1
        position = int(self.elapsed * self.fps + .5) % max(1, 2 * last)
        index = min(position, 2 * last - position)
        width, height = self.size
        height = max(1, round(height * self.gain))
        key = (index, width, height) if self.listening else -1
        if key == self.shown and self.photo and self.photo.width() == width and self.photo.height() == height:
            return
        art = self.frames[index].resize((width, height), Image.Resampling.BILINEAR)
        self.photo = ImageTk.PhotoImage(art, master=self)
        self.itemconfigure(self.item, image=self.photo)
        self.shown = key
