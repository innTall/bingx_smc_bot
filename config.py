# config.py
import json
import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional
import os

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: Dict[str, Any] = {
    "symbols": ["BTC/USDT", "ETH/USDT", "SOL/USDT"],
    "timeframes": ["1h", "4h", "1d"],
    "limit": 25,
    "timezone_offset_hours": 3,
    "send_fractal_raid_report": False,
    "send_kl_snr_report": False,
    "send_trading_levels_report": True,
    "SNR_candles": 5,
    "SNR_history": 5,
    "SL_max": 5.0,
    "telegram_token": "",
    "telegram_chat_id": "",
}


def _normalize_symbol(raw: Any) -> Optional[str]:
    """Нормализует тикер в формат BASE/USDT при наличии суффикса USDT."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().upper().replace("-", "/")
    if not cleaned:
        return None
    if "/" not in cleaned and cleaned.endswith("USDT") and len(cleaned) > 4:
        return f"{cleaned[:-4]}/USDT"
    return cleaned


def _parse_str_list(raw: Any, default: List[str], is_symbol: bool = False) -> List[str]:
    """Преобразует строку или список в список непустых строк без дублей."""
    items: List[Any]
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",")] if "," in raw else [raw]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        return list(default)

    result: List[str] = []
    seen = set()
    for item in items:
        val = _normalize_symbol(item) if is_symbol else (item.strip() if isinstance(item, str) else None)
        if val and val not in seen:
            seen.add(val)
            result.append(val)

    return result if result else list(default)


def _parse_positive_int(raw: Any, default: int, field_name: str) -> int:
    """Проверяет и возвращает положительное целое число или значение по умолчанию."""
    if isinstance(raw, bool) or raw is None:
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError, OverflowError):
        logger.warning("Invalid integer for '%s': %r. Using default %d.", field_name, raw, default)
        return default
    if val <= 0:
        logger.warning("Non-positive integer for '%s': %d. Using default %d.", field_name, val, default)
        return default
    return val


def _parse_positive_float(raw: Any, default: float, field_name: str) -> float:
    """Проверяет и возвращает положительное конечное число с плавающей точкой."""
    if isinstance(raw, bool) or raw is None:
        return default
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        logger.warning("Invalid float for '%s': %r. Using default %s.", field_name, raw, default)
        return default
    if not math.isfinite(val) or val <= 0.0:
        logger.warning("Invalid range for '%s': %s. Using default %s.", field_name, val, default)
        return default
    return val


def _parse_offset_hours(raw: Any, default: int) -> int:
    """Проверяет смещение часового пояса в допустимом диапазоне [-12..14]."""
    if isinstance(raw, bool) or raw is None:
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError, OverflowError):
        logger.warning("Invalid timezone_offset_hours: %r. Using default %d.", raw, default)
        return default
    if val < -12 or val > 14:
        logger.warning("Out-of-range timezone_offset_hours: %d. Using default %d.", val, default)
        return default
    return val


def _parse_bool(raw: Any, default: bool) -> bool:
    """Безопасно приводит значение к bool."""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        lowered = raw.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


def _resolve_telegram_value(env_key: str, json_data: Dict[str, Any], json_keys: List[str]) -> str:
    """Возвращает значение из env, если оно задано и не пусто, иначе из JSON-конфига."""
    env_val = os.getenv(env_key)
    if isinstance(env_val, str) and env_val.strip():
        return env_val.strip()

    for key in json_keys:
        raw = json_data.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()

    return ""


def load_settings(settings_path: str = "settings.json") -> Dict[str, Any]:
    """Загружает и валидирует конфигурацию бота из settings.json и переменных окружения."""
    file_data: Dict[str, Any] = {}
    path = Path(settings_path)

    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                file_data = loaded
            else:
                logger.warning("Config file '%s' must contain a JSON object. Using defaults.", settings_path)
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Failed to read or parse '%s': %s. Using defaults.", settings_path, exc)

    merged: Dict[str, Any] = dict(DEFAULT_CONFIG)
    merged.update(file_data)

    raw_symbols = file_data.get("symbols", file_data.get("symbol", DEFAULT_CONFIG["symbols"]))
    raw_tfs = file_data.get("timeframes", file_data.get("timeframe", DEFAULT_CONFIG["timeframes"]))

    config: Dict[str, Any] = {
        "symbols": _parse_str_list(raw_symbols, DEFAULT_CONFIG["symbols"], is_symbol=True),
        "timeframes": _parse_str_list(raw_tfs, DEFAULT_CONFIG["timeframes"], is_symbol=False),
        "limit": _parse_positive_int(
            file_data.get("limit", DEFAULT_CONFIG["limit"]),
            DEFAULT_CONFIG["limit"],
            "limit",
        ),
        "timezone_offset_hours": _parse_offset_hours(
            file_data.get("timezone_offset_hours", DEFAULT_CONFIG["timezone_offset_hours"]),
            DEFAULT_CONFIG["timezone_offset_hours"],
        ),
        "send_fractal_raid_report": _parse_bool(
            file_data.get("send_fractal_raid_report", DEFAULT_CONFIG["send_fractal_raid_report"]),
            DEFAULT_CONFIG["send_fractal_raid_report"],
        ),
        "send_kl_snr_report": _parse_bool(
            file_data.get("send_kl_snr_report", DEFAULT_CONFIG["send_kl_snr_report"]),
            DEFAULT_CONFIG["send_kl_snr_report"],
        ),
        "send_trading_levels_report": _parse_bool(
            file_data.get("send_trading_levels_report", DEFAULT_CONFIG["send_trading_levels_report"]),
            DEFAULT_CONFIG["send_trading_levels_report"],
        ),
        "SNR_candles": _parse_positive_int(
            file_data.get("SNR_candles", DEFAULT_CONFIG["SNR_candles"]),
            DEFAULT_CONFIG["SNR_candles"],
            "SNR_candles",
        ),
        "SNR_history": _parse_positive_int(
            file_data.get("SNR_history", DEFAULT_CONFIG["SNR_history"]),
            DEFAULT_CONFIG["SNR_history"],
            "SNR_history",
        ),
        "SL_max": _parse_positive_float(
            file_data.get("SL_max", DEFAULT_CONFIG["SL_max"]),
            DEFAULT_CONFIG["SL_max"],
            "SL_max",
        ),
        "telegram_token": _resolve_telegram_value(
            "TELEGRAM_TOKEN",
            file_data,
            ["telegram_token", "TELEGRAM_TOKEN"],
        ),
        "telegram_chat_id": _resolve_telegram_value(
            "TELEGRAM_CHAT_ID",
            file_data,
            ["telegram_chat_id", "TELEGRAM_CHAT_ID"],
        ),
    }

    return config