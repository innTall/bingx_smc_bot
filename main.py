# main.py
import argparse
import asyncio
import datetime
import logging
import time
from typing import Any, Coroutine, Dict, List, Mapping, Optional

import aiohttp
import pandas as pd

from config import load_settings
from exchange import fetch_bingx_ohlcv_async
from fractals import Fractal, analyze_fractals_v3
from fvg import detect_bearish_fvg_and_raids, detect_bullish_fvg_and_raids
from notifier import (
    format_fractal_raid_message,
    format_kl_snr_message,
    format_single_symbol_report,
    format_trading_levels_message,
    send_telegram_message,
)
from snr import _find_fvg_kl_snr_short, analyze_snr_data
from snr_snapshot import build_snr_snapshot, save_snr_snapshot
from watchlist_loader import WatchlistStore

logger = logging.getLogger(__name__)


async def process_symbol(
    session: aiohttp.ClientSession,
    formatted_symbol: str,
    timeframes: List[str],
    limit: int,
    config: Mapping[str, Any],
) -> Dict[str, Dict[str, Any]]:
    tf_data_map = {}

    tasks = [fetch_bingx_ohlcv_async(session, formatted_symbol, tf, limit) for tf in timeframes]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    fvg_history_limit = config.get("limit", 25)

    for tf, df_candles in zip(timeframes, results):
        if isinstance(df_candles, BaseException):
            logger.error(
                "Unable to fetch candles for %s (%s): %s",
                formatted_symbol,
                tf,
                df_candles,
            )
            tf_data_map[tf] = {
                "fractals": [],
                "snr": None,
                "fvgs": [],
                "bullish_fvgs": [],
                "bearish_fvgs": [],
                "df": pd.DataFrame(),
            }
            continue

        if isinstance(df_candles, pd.DataFrame) and not df_candles.empty:
            try:
                # 1. Анализ фракталов
                report_fractals: List[Fractal] = analyze_fractals_v3(
                    df_candles,
                    symbol=formatted_symbol,
                )

                # 2. Анализ Bullish FVG и их Raid
                bullish_fvgs = detect_bullish_fvg_and_raids(
                    df=df_candles,
                    symbol=formatted_symbol,
                    tf=tf,
                    limit=fvg_history_limit,
                )

                # Анализ Bearish FVG и их Raid
                bearish_fvgs = detect_bearish_fvg_and_raids(
                    df=df_candles,
                    symbol=formatted_symbol,
                    tf=tf,
                    limit=fvg_history_limit,
                )

                # ТЕСТ ШАГ 1: Проверяем поиск ПОСЛЕДНЕГО KL SNR для Bearish FVG рейдов
                if bearish_fvgs:
                    latest_raid = bearish_fvgs[0]  # Берем единственный самый свежий рейд
                    raid_idx = latest_raid.get("break_idx")
                    c1_idx = latest_raid.get("c1_idx")

                    if raid_idx is not None and c1_idx is not None:
                        _find_fvg_kl_snr_short(
                            df=df_candles,
                            c1_idx=int(c1_idx),
                            raid_index=int(raid_idx),
                            snr_candles=config.get("SNR_candles", 10),
                        )

                # 3. Анализ SNR
                snr_report = analyze_snr_data(
                    df_candles,
                    symbol=formatted_symbol,
                    fractals=report_fractals,
                    snr_candles=config.get("SNR_candles", 5),
                    sl_max=config.get("SL_max", 5),
                    SNR_history=config.get("SNR_history", 10),
                    bullish_raids=bullish_fvgs,
                    bearish_raids=bearish_fvgs,
                )

            except (KeyError, TypeError, ValueError, OverflowError):
                logger.exception(
                    "Unable to analyze candles for %s (%s)",
                    formatted_symbol,
                    tf,
                )
                tf_data_map[tf] = {
                    "fractals": [],
                    "snr": None,
                    "fvgs": [],
                    "bullish_fvgs": [],
                    "bearish_fvgs": [],
                    "df": df_candles,
                }
                continue

            tf_data_map[tf] = {
                "fractals": report_fractals,
                "snr": snr_report,
                "fvgs": bullish_fvgs,
                "bullish_fvgs": bullish_fvgs,
                "bearish_fvgs": bearish_fvgs,
                "df": df_candles,
            }
        else:
            tf_data_map[tf] = {
                "fractals": [],
                "snr": None,
                "fvgs": [],
                "bullish_fvgs": [],
                "bearish_fvgs": [],
                "df": df_candles,
            }

    return tf_data_map


def _export_snapshot_from_symbol_data(
    symbol: str,
    tf_map: Dict[str, Dict[str, Any]],
    timeframes: List[str],
    preferred_tf: Optional[str] = None,
) -> Dict[str, Any]:
    """Формирует и сохраняет snr_snapshot.json для одного символа."""
    ordered_tfs: List[str] = []
    if preferred_tf and preferred_tf in tf_map:
        ordered_tfs.append(preferred_tf)
    for tf in timeframes:
        if tf in tf_map and tf not in ordered_tfs:
            ordered_tfs.append(tf)

    chosen_tf = ordered_tfs[0] if ordered_tfs else (preferred_tf or "1h")
    chosen_snapshot: Optional[Dict[str, Any]] = None

    for tf in ordered_tfs:
        item = tf_map.get(tf) or {}
        df = item.get("df")
        snr_report = item.get("snr")
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(snr_report, dict):
            continue

        snap = build_snr_snapshot(
            df=df,
            snr_report=snr_report,
            symbol=symbol,
            timeframe=tf,
            fractals=item.get("fractals"),
            bullish_raids=item.get("bullish_fvgs"),
            bearish_raids=item.get("bearish_fvgs"),
        )
        if chosen_snapshot is None:
            chosen_snapshot = snap
            chosen_tf = tf
        if snap.get("selected"):
            chosen_snapshot = snap
            chosen_tf = tf
            break

    if chosen_snapshot is None:
        chosen_snapshot = build_snr_snapshot(
            df=pd.DataFrame(),
            snr_report={},
            symbol=symbol,
            timeframe=chosen_tf,
        )

    saved_path = save_snr_snapshot(chosen_snapshot)
    print(
        f"[INFO] Snapshot saved to {saved_path} | symbol={symbol} | tf={chosen_tf} | selected={len(chosen_snapshot.get('selected', []))}"
    )
    return chosen_snapshot


async def run_analysis_cycle(
    session: aiohttp.ClientSession,
    config: Mapping[str, Any],
    symbols: List[str],
    send_telegram: bool = True,
    export_snapshot: bool = False,
    snapshot_symbol: Optional[str] = None,
    snapshot_tf: Optional[str] = None,
) -> None:
    timeframes = config.get("timeframes", ["1h", "4h", "1d"])
    limit = config.get("limit", 25)

    print(f"\n[INFO] Starting analysis cycle for symbols: {symbols} | Timeframes: {timeframes}")
    start_time = time.time()

    symbol_tasks: List[Coroutine[Any, Any, Dict[str, Dict[str, Any]]]] = [
        process_symbol(session, sym, timeframes, limit, config) for sym in symbols
    ]
    symbol_data_list = await asyncio.gather(*symbol_tasks)

    symbol_data_map = {
        sym: tf_map
        for sym, tf_map in zip(symbols, symbol_data_list)
    }

    if export_snapshot and symbol_data_map:
        target_sym = snapshot_symbol if snapshot_symbol in symbol_data_map else sorted(symbol_data_map.keys())[0]
        _export_snapshot_from_symbol_data(
            symbol=target_sym,
            tf_map=symbol_data_map[target_sym],
            timeframes=timeframes,
            preferred_tf=snapshot_tf,
        )

    if send_telegram:
        # --- БЛОК: Безопасная отправка раздельных отчетов по символам через Producer-Consumer очередь ---
        queue = asyncio.Queue()

        # Сначала собираем сообщения в очередь (Producer)
        for symbol in sorted(symbol_data_map.keys()):
            msg = format_single_symbol_report(symbol, symbol_data_map[symbol])
            if msg:
                await queue.put(msg)

        total_signals = queue.qsize()
        print(f"[INFO] Total symbol signals queued for Telegram: {total_signals}")

        # Запускаем воркер (Consumer) с лимитом и паузой 3.5с
        if total_signals > 0:
            await telegram_worker(
                session=session,
                token=config["telegram_token"],
                chat_id=config["telegram_chat_id"],
                queue=queue,
                max_messages=35,
            )

    elapsed = time.time() - start_time
    print(f"[INFO] Analysis cycle finished in {elapsed:.2f} seconds.")


async def run_once(
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    send_telegram: bool = False,
) -> None:
    """Разовый ручной запуск анализа с экспортом snr_snapshot.json."""
    current_config = load_settings()
    watchlist_store = WatchlistStore(
        fallback_symbols=current_config.get("symbols", ["BTC-USDT"]),
        logger=logger,
    )
    watchlist_store.refresh(force=True)

    active_symbols, _ = watchlist_store.refresh()
    symbols_to_scan = [symbol] if symbol else active_symbols

    async with aiohttp.ClientSession() as session:
        await run_analysis_cycle(
            session=session,
            config=current_config,
            symbols=symbols_to_scan,
            send_telegram=send_telegram,
            export_snapshot=True,
            snapshot_symbol=symbol,
            snapshot_tf=timeframe,
        )


async def telegram_worker(
    session: aiohttp.ClientSession,
    token: str,
    chat_id: str,
    queue: asyncio.Queue,
    max_messages: int = 20,
):
    """
    Consumer: достает сообщения из очереди, отправляет с задержкой и ограничивает лимит до max_messages.
    """
    sent_count = 0
    while not queue.empty():
        if sent_count >= max_messages:
            logger.warning(
                "[WARNING] Reached max telegram messages limit (%d) for this cycle. Skipping remaining.",
                max_messages,
            )
            print(f"[INFO] Reached max telegram messages limit ({max_messages}).")
            while not queue.empty():
                queue.get_nowait()
                queue.task_done()
            break

        message_text = await queue.get()
        try:
            await send_telegram_message(
                session=session,
                token=token,
                chat_id=chat_id,
                text=message_text,
            )
            sent_count += 1
        except Exception as e:
            logger.error("Failed to send queued message: %s", e)
        finally:
            queue.task_done()

        if not queue.empty():
            await asyncio.sleep(3.5)


async def scheduler_loop():
    print("[INFO] Scheduler started. Bot will run every hour.")

    initial_config = load_settings()
    watchlist_store = WatchlistStore(
        fallback_symbols=initial_config.get("symbols", ["BTC-USDT"]),
        logger=logger,
    )
    watchlist_store.refresh(force=True)

    async with aiohttp.ClientSession() as session:
        while True:
            now = datetime.datetime.now()
            if now.minute == 20:
                current_config = load_settings()
                if not watchlist_store.symbols and current_config.get("symbols"):
                    watchlist_store = WatchlistStore(
                        fallback_symbols=current_config["symbols"],
                        logger=logger,
                    )

                active_symbols, _ = watchlist_store.refresh()
                await run_analysis_cycle(session, current_config, active_symbols)
                print("[INFO] Waiting for the next hour...")
                await asyncio.sleep(60)
            else:
                await asyncio.sleep(15)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="BingX SMC Bot")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run single scan on demand and export snr_snapshot.json",
    )
    parser.add_argument(
        "--symbol",
        type=str,
        default=None,
        help="Target symbol for single scan, e.g. BTC-USDT",
    )
    parser.add_argument(
        "--tf",
        type=str,
        default=None,
        help="Preferred timeframe for snapshot, e.g. 1h",
    )
    parser.add_argument(
        "--send-tg",
        action="store_true",
        help="Also send Telegram report during --once run",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    try:
        if args.once or args.symbol or args.tf:
            asyncio.run(
                run_once(
                    symbol=args.symbol,
                    timeframe=args.tf,
                    send_telegram=args.send_tg,
                )
            )
        else:
            asyncio.run(scheduler_loop())
    except KeyboardInterrupt:
        print("\n[INFO] Bot stopped by user.")