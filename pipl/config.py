from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEEPSEEK_URL = "https://api.deepseek.com"


def load_settings():
    try:
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8-sig"))
        if not isinstance(cfg["api_key"], str) or not isinstance(cfg["model"], str) or not cfg["model"].strip():
            raise ValueError
        return cfg["api_key"].strip(), cfg["model"].strip()
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError("请检查 config.json，其中应包含字符串 api_key 和 model。") from None


def dump(value):
    return json.dumps(value, ensure_ascii=False)


