from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
import json
import re
import tempfile
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    limit: float = 300
    silence: float = 1.2
    size: int = 22
    position: str = "bottom"
    color: str = "#FFFFFF"
    voiceprint: bool = True

    @classmethod
    def parse(cls, limit, silence, size, position, color, voiceprint=True):
        limit = cls.number(limit, "录音上限", 1, 600)
        silence = cls.number(silence, "静音停录时间", .4, 5)
        size = cls.number(size, "字幕字号", 12, 60)
        if not size.is_integer():
            raise ValueError("字幕字号请输入整数。")
        if position not in ("top", "bottom"):
            raise ValueError("请选择屏幕顶部或屏幕底部。")
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError("字幕颜色请输入六位十六进制值，例如 #FFFFFF。")
        if not isinstance(voiceprint, bool):
            raise ValueError("声纹分析开关的设置格式有误。")
        return cls(limit, silence, int(size), position, color.upper(), voiceprint)

    @staticmethod
    def number(value, label, low, high):
        try:
            parsed = Decimal(str(value))
            if parsed.is_finite() and Decimal(str(low)) <= parsed <= Decimal(str(high)):
                return float(parsed)
        except (InvalidOperation, ValueError):
            pass
        raise ValueError(f"{label}请输入 {low:g}–{high:g} 之间的数字。")

    @classmethod
    def load(cls, path):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("设置文件格式有误。")
        defaults = asdict(cls())
        return cls.parse(**{key: data.get(key, value) for key, value in defaults.items()})

    def save(self, path):
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as out:
                temp = Path(out.name)
                json.dump(asdict(self), out, ensure_ascii=False, indent=2)
                out.write("\n")
            temp.replace(path)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
