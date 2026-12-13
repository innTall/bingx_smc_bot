# notifier.py
from typing import Any, Dict, List, Optional
import aiohttp

DEFAULT_REPORT_TIMEFRAMES = ["1h", "4h", "1d"]


def _clean_base_symbol(symbol: str) -> str:
    """Возвращает базовый тикер без разделителей и суффикса USDT."""
    return symbol.split("/")[0].split("-")[0].replace("USDT", "").strip().upper()


def _format_fvg_label(fvg_snr: Dict[str, Any], default_label: str) -> str:
    """Определяет короткую метку IMB / FF для FVG SNR."""
    raw_type = str(fvg_snr.get("type", default_label))
    if "IMB" in raw_type:
        return "IMB"
    if "FF" in raw_type:
        return "FF"
    return raw_type


def _format_tf_trading_lines(tf: str, snr_data: Dict[str, Any]) -> List[str]:
    """Формирует строки торговых уровней по одному таймфрейму."""
    tf_lower = tf.lower()
    signals: List[str] = []

    fh = snr_data.get("working_fh")
    fl = snr_data.get("working_fl")
    fvg_snr_long = snr_data.get("working_fvg_snr_long")
    fvg_snr_short = snr_data.get("working_fvg_snr_short")

    if fh:
        signals.append(
            f"  🔴 <b>{tf_lower}</b>_FH => <b>{fh['entry']}</b>_SL <b>{fh['stop_loss']}</b> ({fh['sl_percent']}%)"
        )
    if fl:
        signals.append(
            f"  🟢 <b>{tf_lower}</b>_FL => <b>{fl['entry']}</b>_SL <b>{fl['stop_loss']}</b> ({fl['sl_percent']}%)"
        )
    if fvg_snr_long:
        label = _format_fvg_label(fvg_snr_long, "IMB_bull")
        signals.append(
            f"  🟩 <b>{tf_lower}</b>_{label} => <b>{fvg_snr_long['entry']}</b>_SL <b>{fvg_snr_long['stop_loss']}</b> ({fvg_snr_long['sl_percent']}%)"
        )
    if fvg_snr_short:
        label = _format_fvg_label(fvg_snr_short, "IMB_bear")
        signals.append(
            f"  🟥 <b>{tf_lower}</b>_{label} => <b>{fvg_snr_short['entry']}</b>_SL <b>{fvg_snr_short['stop_loss']}</b> ({fvg_snr_short['sl_percent']}%)"
        )

    return signals


async def send_telegram_message(
    session: aiohttp.ClientSession,
    token: str,
    chat_id: str,
    text: str,
) -> bool:
    """Отправляет HTML-сообщение в Telegram через Bot API."""
    if not token or token == "YOUR_BOT_TOKEN_HERE":
        print("[WARNING] Telegram token is not set!")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
    }

    timeout = aiohttp.ClientTimeout(total=10)

    try:
        async with session.post(url, json=payload, timeout=timeout) as response:
            data = await response.json()
            if data.get("ok"):
                print("[INFO] Telegram message sent successfully.")
                return True
            print(f"[ERROR] Failed to send Telegram message: {data.get('description')}")
            return False
    except Exception as e:
        print(f"[ERROR] Network error while sending Telegram message: {e}")
        return False


def format_fractal_raid_message(symbol_data_map: Dict[str, Dict[str, Any]]) -> Optional[str]:
    """
    Форматирует Fractal Raid Report:
    - Группировка по символам.
    - Для каждого таймфрейма ищем самый свежий Raid (минимальный raid_candles_ago) среди FH и FL.
    """
    lines = ["<b>Fractal Raid Report</b>\n"]
    has_any_content = False

    for symbol in sorted(symbol_data_map.keys()):
        clean_symbol = _clean_base_symbol(symbol)
        tf_map = symbol_data_map[symbol]
        symbol_lines: List[str] = []

        for tf in DEFAULT_REPORT_TIMEFRAMES:
            tf_data = tf_map.get(tf)
            snr_data = tf_data.get("snr") if tf_data else None
            if not snr_data:
                continue

            fh = snr_data.get("working_fh")
            fl = snr_data.get("working_fl")
            candidates: List[Dict[str, Any]] = []

            if fh and fh.get("raid_candles_ago") is not None:
                candidates.append({
                    "type": "Fractal_H",
                    "emoji": "🔴",
                    "price": fh.get("price"),
                    "candles_ago": fh.get("candles_ago", 0),
                    "raid_candles": fh.get("raid_candles_ago"),
                })

            if fl and fl.get("raid_candles_ago") is not None:
                candidates.append({
                    "type": "Fractal_L",
                    "emoji": "🟢",
                    "price": fl.get("price"),
                    "candles_ago": fl.get("candles_ago", 0),
                    "raid_candles": fl.get("raid_candles_ago"),
                })

            if not candidates:
                continue

            best_raid = min(candidates, key=lambda x: x["raid_candles"])
            symbol_lines.append(
                f"  {best_raid['emoji']} <b>{tf.upper()}</b> | {best_raid['type']}: "
                f"<b>{best_raid['price']}</b> ({best_raid['candles_ago']}) | Raid ({best_raid['raid_candles']})"
            )

        if symbol_lines:
            has_any_content = True
            lines.append(f"<b>{clean_symbol}</b>")
            lines.extend(symbol_lines)
            lines.append("")

    if not has_any_content:
        return "<b>Fractal Raid Report</b>\n\nℹ️ Активных Raid не найдено."

    return "\n".join(lines)


def format_kl_snr_message(symbol_data_map: Dict[str, Dict[str, Any]]) -> Optional[str]:
    """
    Форматирует KL SNR Report:
    - Группировка по символам.
    - Для каждого таймфрейма выбирается самый свежий Raid (минимальный raid_candles_ago) между FH и FL.
    """
    lines = ["<b>KL SNR Report</b>\n"]
    has_content = False

    for symbol in sorted(symbol_data_map.keys()):
        clean_symbol = _clean_base_symbol(symbol)
        tf_map = symbol_data_map[symbol]
        symbol_lines: List[str] = []

        for tf in DEFAULT_REPORT_TIMEFRAMES:
            tf_data = tf_map.get(tf)
            snr_data = tf_data.get("snr") if tf_data else None
            if not snr_data:
                continue

            fh = snr_data.get("working_fh")
            fl = snr_data.get("working_fl")
            raid_candidates: List[Dict[str, Any]] = []

            if fh and fh.get("raid_candles_ago") is not None:
                raid_candidates.append({
                    "type": "FH",
                    "emoji": "🔴",
                    "item": fh,
                    "raid_candles": fh.get("raid_candles_ago"),
                })

            if fl and fl.get("raid_candles_ago") is not None:
                raid_candidates.append({
                    "type": "FL",
                    "emoji": "🟢",
                    "item": fl,
                    "raid_candles": fl.get("raid_candles_ago"),
                })

            if not raid_candidates:
                continue

            latest_raid = min(raid_candidates, key=lambda x: x["raid_candles"])
            item = latest_raid["item"]
            kl = item.get("kl_snr")
            emoji = latest_raid["emoji"]
            l_type = latest_raid["type"]

            if kl and kl.get("level_price") is not None:
                symbol_lines.append(
                    f"  {emoji} <b>{tf.upper()}</b> | {l_type} SNR: "
                    f"<b>{kl['level_price']}</b> ({kl.get('candles_ago_left', '-')})"
                )
            else:
                symbol_lines.append(f"  {emoji} <b>{tf.upper()}</b> | {l_type} SNR: -")

        if symbol_lines:
            has_content = True
            lines.append(f"<b>{clean_symbol}</b>")
            lines.extend(symbol_lines)
            lines.append("")

    if not has_content:
        return "<b>KL SNR Report</b>\n\nℹ️ No active KL SNR found."

    return "\n".join(lines)


def format_trading_levels_message(symbol_data_map: Dict[str, Dict[str, Any]]) -> Optional[str]:
    """Форматирует общий отчёт Trading Levels по всем символам."""
    lines = ["<b>Trading Levels Report</b>\n"]
    has_content = False

    for symbol in sorted(symbol_data_map.keys()):
        clean_symbol = _clean_base_symbol(symbol)
        tf_map = symbol_data_map[symbol]
        symbol_lines: List[str] = []

        for tf in DEFAULT_REPORT_TIMEFRAMES:
            tf_data = tf_map.get(tf)
            snr_data = tf_data.get("snr") if tf_data else None
            if not snr_data:
                continue
            symbol_lines.extend(_format_tf_trading_lines(tf, snr_data))

        if symbol_lines:
            has_content = True
            lines.append(f"<b>{clean_symbol}</b>")
            lines.extend(symbol_lines)
            lines.append("")

    if not has_content:
        return None

    return "\n".join(lines)


def format_single_symbol_report(symbol: str, tf_map: Dict[str, Any]) -> Optional[str]:
    """Формирует компактный персональный отчёт по конкретному символу."""
    clean_symbol = _clean_base_symbol(symbol)
    symbol_lines: List[str] = []

    for tf in DEFAULT_REPORT_TIMEFRAMES:
        tf_data = tf_map.get(tf)
        snr_data = tf_data.get("snr") if tf_data else None
        if not snr_data:
            continue
        symbol_lines.extend(_format_tf_trading_lines(tf, snr_data))

    if not symbol_lines:
        return None

    return f"<b>{clean_symbol}</b>\n" + "\n".join(symbol_lines)