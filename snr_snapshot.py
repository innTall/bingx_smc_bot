# snr_snapshot.py
from datetime import datetime, timezone
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from fractals import Fractal
from snr import _safe_int_index, to_closed_candle_index

DEFAULT_SNAPSHOT_PATH = Path(__file__).resolve().parent / "snr_snapshot.json"


def _now_utc_iso() -> str:
    """Возвращает текущую метку времени в формате ISO-8601 (UTC)."""
    return datetime.now(timezone.utc).isoformat()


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
    """Собирает один элемент списка selected для снапшота."""
    kl = signal.get("kl_snr") or {}
    kl_left = _candle_ref(df, kl.get("left_index"))
    kl_right = _candle_ref(df, kl.get("right_index"))
    formation = _candle_ref(df, signal.get("formation_index"))

    if kl_left is None or kl_right is None or formation is None:
        return None

    snr_color = "blue" if side == "long" else "red"
    origin_color = "gray" if side == "long" else "yellow"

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
    include_generated_at: bool = False,
) -> Dict[str, Any]:
    """
    Формирует снапшот для одного символа и таймфрейма с самым свежим SNR
    (ближайшим к правому краю по наименьшему candles_ago).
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

    payload: Dict[str, Any] = {}
    if include_generated_at:
        payload["generated_at"] = _now_utc_iso()
    payload["symbol"] = symbol
    payload["timeframe"] = timeframe
    payload["unclosed_candle_excluded"] = True
    payload["selected"] = selected
    return payload


def build_multi_snr_snapshot(
    symbol_data_map: Dict[str, Dict[str, Dict[str, Any]]],
    timeframes: List[str],
    generated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Собирает единый словарь снапшотов по всем символам и таймфреймам:
    snapshots[symbol][timeframe] -> snapshot_entry.
    Общая метка времени размещается на верхнем уровне файла.
    """
    ts_iso = generated_at or _now_utc_iso()
    snapshots_by_symbol: Dict[str, Dict[str, Dict[str, Any]]] = {}

    for raw_symbol in sorted(symbol_data_map.keys()):
        # Нормализуем тикер под формат BASE-USDT
        norm_symbol = raw_symbol.strip().upper().replace("/", "-")
        tf_map = symbol_data_map.get(raw_symbol) or {}
        tf_entries: Dict[str, Dict[str, Any]] = {}

        for tf in timeframes:
            item = tf_map.get(tf) or {}
            df = item.get("df")
            snr_report = item.get("snr")

            if isinstance(df, pd.DataFrame) and not df.empty and isinstance(snr_report, dict):
                tf_entries[tf] = build_snr_snapshot(
                    df=df,
                    snr_report=snr_report,
                    symbol=norm_symbol,
                    timeframe=tf,
                    fractals=item.get("fractals"),
                    bullish_raids=item.get("bullish_fvgs"),
                    bearish_raids=item.get("bearish_fvgs"),
                    include_generated_at=False,
                )
            else:
                tf_entries[tf] = {
                    "symbol": norm_symbol,
                    "timeframe": tf,
                    "unclosed_candle_excluded": True,
                    "selected": [],
                }

        snapshots_by_symbol[norm_symbol] = tf_entries

    return {
        "generated_at": ts_iso,
        "unclosed_candle_excluded": True,
        "snapshots": snapshots_by_symbol,
    }


def save_snr_snapshot(snapshot: Dict[str, Any], output_path: Path = DEFAULT_SNAPSHOT_PATH) -> Path:
    """Атомарно сохраняет снапшот в JSON-файл в кодировке UTF-8 через временный файл."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None

    try:
        # Создаём временный файл в той же директории, чтобы os.replace работал без переноса между разделами
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = fh.name
            json.dump(snapshot, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())

        os.replace(tmp_path, target)
        return target
    except Exception:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise