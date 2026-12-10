# snr_snapshot.py
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from fractals import Fractal
from snr import _safe_int_index, to_closed_candle_index

DEFAULT_SNAPSHOT_PATH = Path(__file__).resolve().parent / "snr_snapshot.json"


def _candle_ref(df: pd.DataFrame, idx: Any) -> Optional[Dict[str, Any]]:
    """Формирует привязку свечи по позиции в df, отрицательному индексу закрытой свечи и timestamp."""
    frame_len = len(df)
    pos = _safe_int_index(idx, frame_len)
    if pos is None:
        return None

    raw_ts = df.iloc[pos]["timestamp"] if "timestamp" in df.columns else None
    ts: Optional[int]
    if raw_ts is None or pd.isna(raw_ts):
        ts = None
    else:
        ts = int(raw_ts)

    return {
        "index": pos,
        "closed_index": to_closed_candle_index(pos, frame_len),
        "timestamp": ts,
    }


def _match_working_fractal(
    fractals: Optional[List[Fractal]],
    fractal_type: str,
    target_price: Any,
    raid_candles_ago: Any,
    frame_len: int,
) -> Optional[Fractal]:
    """Подбирает рабочий фрактал источника для FH / FL SNR."""
    if not fractals:
        return None

    expected_raid_idx = None
    if isinstance(raid_candles_ago, (int, float)) and not isinstance(raid_candles_ago, bool):
        candidate_idx = frame_len - 1 - int(raid_candles_ago)
        expected_raid_idx = _safe_int_index(candidate_idx, frame_len)

    for item in fractals:
        if item.get("status") != "Working" or item.get("type") != fractal_type:
            continue
        if expected_raid_idx is not None and item.get("broken_at") != expected_raid_idx:
            continue
        if target_price is not None and item.get("price") is not None:
            try:
                if abs(float(item["price"]) - float(target_price)) > 1e-9:
                    continue
            except (TypeError, ValueError):
                pass
        return item

    for item in fractals:
        if item.get("status") == "Working" and item.get("type") == fractal_type:
            return item

    return None


def _match_fvg_raid(
    raids: Optional[List[Dict[str, Any]]],
    signal_type: str,
    formation_idx: Any,
    frame_len: int,
) -> Optional[Dict[str, Any]]:
    """Подбирает соответствующий FVG-рейд для извлечения индекса средней свечи C2."""
    if not raids:
        return None

    form_pos = _safe_int_index(formation_idx, frame_len)
    if form_pos is not None:
        for raid in raids:
            b_idx = _safe_int_index(raid.get("break_idx"), frame_len)
            if b_idx is not None and b_idx <= form_pos:
                return raid

    return raids[-1]


def _build_selected_entry(
    df: pd.DataFrame,
    signal: Dict[str, Any],
    source_kind: str,
    signal_label: str,
    side: str,
    fractals: Optional[List[Fractal]] = None,
    raids: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Собирает один элемент списка selected для snr_snapshot.json."""
    kl = signal.get("kl_snr") or {}
    kl_left = _candle_ref(df, kl.get("left_index"))
    kl_right = _candle_ref(df, kl.get("right_index"))
    formation = _candle_ref(df, signal.get("formation_index"))

    if kl_left is None or kl_right is None or formation is None:
        return None

    snr_color = "blue" if side == "long" else "red"
    origin_color = "cyan" if side == "long" else "pink"

    origin_candle: Optional[Dict[str, Any]] = None
    if source_kind == "fractal":
        matched_fractal = _match_working_fractal(
            fractals=fractals,
            fractal_type=signal_label,
            target_price=signal.get("price"),
            raid_candles_ago=signal.get("raid_candles_ago"),
            frame_len=len(df),
        )
        if matched_fractal is not None:
            ref = _candle_ref(df, matched_fractal.get("index"))
            if ref is not None:
                origin_candle = {
                    "role": "fractal_pivot",
                    "color": origin_color,
                    **ref,
                }
    elif source_kind == "fvg":
        matched_raid = _match_fvg_raid(
            raids=raids,
            signal_type=signal_label,
            formation_idx=signal.get("formation_index"),
            frame_len=len(df),
        )
        if matched_raid is not None:
            ref = _candle_ref(df, matched_raid.get("c2_idx"))
            if ref is not None:
                origin_candle = {
                    "role": "fvg_c2",
                    "color": origin_color,
                    **ref,
                }

    candles_ago_raw = signal.get("candles_ago")
    candles_ago = int(candles_ago_raw) if candles_ago_raw is not None else None

    return {
        "source_kind": source_kind,
        "signal_type": signal_label,
        "detail_type": signal.get("type"),
        "side": side,
        "candles_ago": candles_ago,
        "entry": float(signal["entry"]) if signal.get("entry") is not None else None,
        "stop_loss": float(signal["stop_loss"]) if signal.get("stop_loss") is not None else None,
        "sl_percent": signal.get("sl_percent"),
        "snr_candles": {
            "color": snr_color,
            "kl_left": kl_left,
            "kl_right": kl_right,
            "formation": formation,
        },
        "origin_candle": origin_candle,
    }


def build_snr_snapshot(
    df: pd.DataFrame,
    snr_report: Dict[str, Any],
    symbol: str,
    timeframe: str,
    fractals: Optional[List[Fractal]] = None,
    bullish_raids: Optional[List[Dict[str, Any]]] = None,
    bearish_raids: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Формирует снапшот с самым свежим SNR (ближайшим к правому краю по наименьшему candles_ago).
    При редком совпадении candles_ago сохраняет все совпавшие сигналы.
    """
    candidates: List[Dict[str, Any]] = []

    mapping = [
        ("working_fl", "fractal", "FL", "long", fractals, None),
        ("working_fh", "fractal", "FH", "short", fractals, None),
        ("working_fvg_snr_long", "fvg", "FVG Long", "long", None, bullish_raids),
        ("working_fvg_snr_short", "fvg", "FVG Short", "short", None, bearish_raids),
    ]

    for key, source_kind, label, side, fr_list, raid_list in mapping:
        sig = snr_report.get(key)
        if not sig:
            continue
        entry = _build_selected_entry(
            df=df,
            signal=sig,
            source_kind=source_kind,
            signal_label=label,
            side=side,
            fractals=fr_list,
            raids=raid_list,
        )
        if entry is not None and entry.get("candles_ago") is not None:
            candidates.append(entry)

    selected: List[Dict[str, Any]] = []
    if candidates:
        min_candles_ago = min(item["candles_ago"] for item in candidates)
        selected = [item for item in candidates if item["candles_ago"] == min_candles_ago]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "timeframe": timeframe,
        "unclosed_candle_excluded": True,
        "selected": selected,
    }


def save_snr_snapshot(snapshot: Dict[str, Any], output_path: Path = DEFAULT_SNAPSHOT_PATH) -> Path:
    """Сохраняет снапшот в JSON-файл в кодировке UTF-8."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as fh:
        json.dump(snapshot, fh, ensure_ascii=False, indent=2)
    return target