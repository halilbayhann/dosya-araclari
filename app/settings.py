"""Kullanıcı ayarları (JSON)."""
import json
from pathlib import Path

from .paths import data_dir

DEFAULTS = {
    "output_mode": "beside",  # beside | fixed
    "output_dir": str(Path.home() / "Documents" / "Dosya Araçları"),
    "open_folder_after": False,
    "theme": "system",  # system | light | dark
    "recent_tools": [],
    "pinned_tools": [],
    "workflows": [],
    "tool_options": {},
}


class Settings:
    def __init__(self):
        self.path = data_dir() / "ayarlar.json"
        self.data = dict(DEFAULTS)
        try:
            self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def get(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        self.data[key] = value
        self.save()

    def save(self):
        try:
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def fixed_output_dir(self) -> Path | None:
        if self.get("output_mode") == "fixed":
            return Path(self.get("output_dir"))
        return None

    def remember_tool(self, tool_id: str):
        recent = [t for t in self.get("recent_tools") if t != tool_id]
        self.set("recent_tools", [tool_id] + recent[:7])

    def is_pinned(self, tool_id: str) -> bool:
        return tool_id in self.get("pinned_tools")

    def toggle_pin(self, tool_id: str) -> bool:
        pins = [t for t in self.get("pinned_tools") if t != tool_id]
        on = tool_id not in self.get("pinned_tools")
        if on:
            pins.append(tool_id)
        self.set("pinned_tools", pins)
        return on

    def tool_options(self, tool_id: str) -> dict:
        return dict(self.get("tool_options").get(tool_id, {}))

    def save_tool_options(self, tool_id: str, values: dict):
        allopts = dict(self.get("tool_options"))
        allopts[tool_id] = values
        self.set("tool_options", allopts)


settings = Settings()
