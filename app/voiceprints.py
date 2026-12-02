"""Local storage for LingYan's named voiceprints and selected profile."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import logging
from pathlib import Path
import sqlite3
import unicodedata
from uuid import uuid4
import wave

import numpy as np

from target_speaker import RATE


SELF_ID = "self"
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Voiceprint:
    id: str
    name: str


@dataclass(frozen=True)
class Sample:
    pcm: bytes
    embedding: bytes


class VoiceprintStore:
    def __init__(self, path, legacy_dir):
        self.path = Path(path)
        self.legacy_dir = Path(legacy_dir)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            version, = db.execute("PRAGMA user_version").fetchone()
            if version == 0:
                self.create(db)
            elif version != 1:
                raise ValueError("此版本的灵言无法读取声纹资料。")
            migrated = db.execute("SELECT pcm, embedding FROM voiceprints WHERE id = ?", (SELF_ID,)).fetchone()
        if migrated:
            try:
                self.retire_legacy(Sample(*migrated))
            except (OSError, ValueError):
                logger.warning("旧版声纹副本暂未清理，声纹资料已保存。", exc_info=True)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA secure_delete = ON")
            with db:
                yield db

    def create(self, db):
        db.execute("""
            CREATE TABLE voiceprints (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL UNIQUE,
                pcm BLOB NOT NULL,
                embedding BLOB NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE selection (
                slot INTEGER PRIMARY KEY CHECK (slot = 1),
                voiceprint_id TEXT REFERENCES voiceprints(id) ON DELETE SET NULL
            )
        """)
        pcm, template = self.legacy_paths()
        selected = None
        if pcm.exists() or template.exists():
            sample = Sample(self.read_pcm(pcm), self.read_template(template))
            self.insert(db, SELF_ID, "自己", sample)
            selected = SELF_ID
        db.execute("INSERT INTO selection VALUES (1, ?)", (selected,))
        db.execute("PRAGMA user_version = 1")

    def legacy_paths(self):
        return self.legacy_dir / "enrollment.wav", self.legacy_dir / "template.npy"

    @staticmethod
    def read_pcm(path):
        try:
            with wave.open(str(path), "rb") as audio:
                if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
                    raise ValueError("旧版参考录音需要为 16 kHz 单声道 PCM16。")
                return audio.readframes(audio.getnframes())
        except (EOFError, wave.Error) as error:
            raise ValueError("无法读取旧版声纹参考录音。") from error

    @staticmethod
    def read_template(path):
        template = np.load(path, allow_pickle=False).astype("<f4", copy=False)
        if template.ndim != 1 or not np.isfinite(template).all() or abs(float(np.linalg.norm(template)) - 1) > 1e-5:
            raise ValueError("旧版声纹模板无效。")
        return template.tobytes()

    def retire_legacy(self, sample):
        pcm, template = self.legacy_paths()
        matches = [
            (path, read(path) == expected)
            for path, read, expected in (
                (pcm, self.read_pcm, sample.pcm), (template, self.read_template, sample.embedding)
            )
            if path.exists()
        ]
        if any(not match for _, match in matches):
            raise ValueError("旧版参考文件与已迁入的资料不一致，请先检查声纹资料。")
        for path, _ in matches:
            path.unlink(missing_ok=True)

    @staticmethod
    def name_fields(name):
        name = name.strip()
        if not name or len(name) > 32 or not name.isprintable():
            raise ValueError("请输入 1 到 32 个可显示字符作为声纹名称。")
        return name, unicodedata.normalize("NFKC", name).casefold()

    def validate_new_name(self, name, except_id=None):
        name, key = self.name_fields(name)
        with self.connect() as db:
            row = db.execute("SELECT id FROM voiceprints WHERE name_key = ?", (key,)).fetchone()
        if row is not None and row[0] != except_id:
            raise ValueError("这个声纹名称已存在，请换一个名称。")
        return name

    @classmethod
    def insert(cls, db, profile_id, name, sample):
        name, key = cls.name_fields(name)
        if len(sample.pcm) < 3 * RATE * 2 or len(sample.pcm) % 2 or not sample.embedding:
            raise ValueError("声纹资料不完整，请重新录入。")
        db.execute("INSERT INTO voiceprints VALUES (?, ?, ?, ?, ?)",
                   (profile_id, name, key, sample.pcm, sample.embedding))

    def snapshot(self):
        with self.connect() as db:
            db.execute("BEGIN")
            profiles = [Voiceprint(*row) for row in db.execute(
                "SELECT id, name FROM voiceprints ORDER BY id != ?, rowid", (SELF_ID,))]
            selected_id, = db.execute("SELECT voiceprint_id FROM selection WHERE slot = 1").fetchone()
        return profiles, selected_id

    def load(self, profile_id):
        with self.connect() as db:
            row = db.execute("SELECT pcm, embedding FROM voiceprints WHERE id = ?", (profile_id,)).fetchone()
        if row is None:
            raise ValueError("所选声纹已不存在，请选择其他声纹。")
        return Sample(*row)

    def add(self, name, sample):
        name = self.validate_new_name(name)
        profile_id = uuid4().hex
        with self.connect() as db:
            self.insert(db, profile_id, name, sample)
            db.execute("UPDATE selection SET voiceprint_id = ? WHERE slot = 1", (profile_id,))
        return Voiceprint(profile_id, name)

    def select(self, profile_id):
        with self.connect() as db:
            if db.execute("SELECT id FROM voiceprints WHERE id = ?", (profile_id,)).fetchone() is None:
                raise ValueError("声纹已不存在，请重新选择。")
            db.execute("UPDATE selection SET voiceprint_id = ? WHERE slot = 1", (profile_id,))

    def rename(self, profile_id, name):
        name = self.validate_new_name(name, except_id=profile_id)
        display, key = self.name_fields(name)
        with self.connect() as db:
            if db.execute("UPDATE voiceprints SET name = ?, name_key = ? WHERE id = ?",
                          (display, key, profile_id)).rowcount != 1:
                raise ValueError("声纹已不存在，请重新选择。")

    def delete(self, profile_id):
        if profile_id == SELF_ID:
            self.retire_legacy(self.load(profile_id))
        with self.connect() as db:
            if db.execute("DELETE FROM voiceprints WHERE id = ?", (profile_id,)).rowcount != 1:
                raise ValueError("声纹已不存在。")
            db.execute("""
                UPDATE selection
                SET voiceprint_id = (SELECT id FROM voiceprints WHERE id = ?)
                WHERE slot = 1 AND voiceprint_id IS NULL
            """, (SELF_ID,))
