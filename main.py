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
    format_single_symbol_report,
    send_telegram_message,
)
from snr import _find_fvg_kl_snr_short, analyze_snr_data
from snr_snapshot import build_multi_snr_snapshot, save_snr_snapshot
from watchlist_loader import WatchlistStore

logger = logging.getLogger(__name__)

BINGX_MAX_CONCURRENT_REQUESTS = 6


def _build_client_session() -> aiohttp.ClientSession:
    """Создаёт aiohttp-сессию с ограниченным пулом соединений под лимит запросов к бирже."""
    connector = aiohttp.TCPConnector(limit=BINGX_MAX_CONCURRENT_REQUESTS)
    return aiohttp.ClientSession(connector=connector)


async def _send_error_alert(
    session: aiohttp.ClientSession,
    config: Mapping[str, Any],
    context: str,
    details: str,
) -> None:
    """Отправляет в Telegram короткое уведомление о нештатной ошибке."""
    token = config.get("telegram_token", "")
    chat_id = config.get("telegram_chat_id", "")
    if not token or not chat_id:
        return

    text = f"<b>SMC Bot Alert</b>\n<b>Context:</b> {context}\n<b>Details:</b> {details}"
    await send_telegram_message(
        session=session,
        token=token,
        chat_id=chat_id,
        text=text,
    )


async def process_symbol(
    session: aiohttp.ClientSession,
    formatted_symbol: str,
    timeframes: List[str],
    limit: int,
    config: Mapping[str, Any],
    bingx_semaphore: Optional[asyncio.Semaphore] = None,
) -> Dict[str, Dict[str, Any]]:
    tf_data_map = {}

    tasks = [
        fetch_bingx_ohlcv_async(
            session,
            formatted_symbol,
            tf,
            limit,
            semaphore=bingx_semaphore,
        )
        for tf in timeframes
    ]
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
                "error": str(df_candles),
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

                # Проверка поиска последнего KL SNR для Bearish FVG рейдов
                if bearish_fvgs:
                    latest_raid = bearish_fvgs[0]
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

            except (KeyError, TypeError, ValueError, OverflowError) as exc:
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
                    "error": str(exc),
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


async def run_analysis_cycle(
    session: aiohttp.ClientSession,
    config: Mapping[str, Any],
    symbols: List[str],
    send_telegram: bool = False,
    export_snapshot: bool = True,
) -> Dict[str, Any]:
    timeframes = config.get("timeframes", ["1h", "4h", "1d"])
    limit = config.get("limit", 100)
    bingx_semaphore = asyncio.Semaphore(BINGX_MAX_CONCURRENT_REQUESTS)

    print(f"\n[INFO] Starting analysis cycle for symbols: {symbols} | Timeframes: {timeframes}")
    start_time = time.time()

    symbol_tasks: List[Coroutine[Any, Any, Dict[str, Dict[str, Any]]]] = [
        process_symbol(
            session,
            sym,
            timeframes,
            limit,
            config,
            bingx_semaphore=bingx_semaphore,
        )
        for sym in symbols
    ]
    symbol_data_list = await asyncio.gather(*symbol_tasks)

    symbol_data_map = {
        sym: tf_map
        for sym, tf_map in zip(symbols, symbol_data_list)
    }

    # Собираем ошибки анализа или загрузки по символам и таймфреймам
    tf_errors: List[str] = []
    for sym, tf_map in symbol_data_map.items():
        for tf, info in tf_map.items():
            if info.get("error"):
                tf_errors.append(f"{sym} [{tf}]: {info['error']}")

    snapshot_payload: Dict[str, Any] = {}
    if export_snapshot:
        try:
            # Формируем снапшот на момент завершения анализа всех символов
            snapshot_payload = build_multi_snr_snapshot(
                symbol_data_map=symbol_data_map,
                timeframes=timeframes,
            )
            saved_path = save_snr_snapshot(snapshot_payload)
            total_pairs = sum(len(tfs) for tfs in snapshot_payload.get("snapshots", {}).values())
            print(
                f"[INFO] Multi-snapshot saved to {saved_path} | symbols={len(snapshot_payload.get('snapshots', {}))} | entries={total_pairs} | generated_at={snapshot_payload.get('generated_at')}"
            )
        except Exception as exc:
            logger.exception("Failed to build or save multi SNR snapshot")
            await _send_error_alert(
                session=session,
                config=config,
                context="snapshot_export",
                details=str(exc),
            )

    if tf_errors:
        await _send_error_alert(
            session=session,
            config=config,
            context="symbol_analysis",
            details="; ".join(tf_errors[:5]),
        )

    if send_telegram:
        queue = asyncio.Queue()
        for symbol in sorted(symbol_data_map.keys()):
            msg = format_single_symbol_report(symbol, symbol_data_map[symbol])
            if msg:
                await queue.put(msg)

        total_signals = queue.qsize()
        print(f"[INFO] Total symbol signals queued for Telegram: {total_signals}")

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
    return snapshot_payload


async def run_once(
    symbol: Optional[str] = None,
    send_telegram: bool = False,
) -> None:
    """Разовый запуск одного цикла анализа и генерации общего словаря снапшотов."""
    current_config = load_settings()
    watchlist_store = WatchlistStore(
        fallback_symbols=current_config.get("symbols", []),
        logger=logger,
    )
    watchlist_store.refresh(force=True)
    active_symbols, _ = watchlist_store.refresh()

    async with _build_client_session() as session:
        if symbol:
            symbols_to_scan = [symbol]
        elif active_symbols:
            symbols_to_scan = active_symbols
        else:
            msg = f"No valid symbols in watchlist ({watchlist_store.path}) and no fallback configured."
            logger.error(msg)
            await _send_error_alert(
                session=session,
                config=current_config,
                context="watchlist_empty",
                details=msg,
            )
            return

        await run_analysis_cycle(
            session=session,
            config=current_config,
            symbols=symbols_to_scan,
            send_telegram=send_telegram,
            export_snapshot=True,
        )


async def telegram_worker(
    session: aiohttp.ClientSession,
    token: str,
    chat_id: str,
    queue: asyncio.Queue,
    max_messages: int = 20,
):
    """Достаёт сообщения из очереди и отправляет в Telegram с паузой."""
    sent_count = 0
    while not queue.empty():
        if sent_count >= max_messages:
            logger.warning(
                "Reached max telegram messages limit (%d) for this cycle. Skipping remaining.",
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
    """Резервный часовой цикл (в основном используется разовый запуск --once)."""
    print("[INFO] Scheduler started. Bot will run every hour.")

    initial_config = load_settings()
    watchlist_store = WatchlistStore(
        fallback_symbols=initial_config.get("symbols", []),
        logger=logger,
    )
    watchlist_store.refresh(force=True)

    async with _build_client_session() as session:
        while True:
            now = datetime.datetime.now()
            if now.minute == 3:
                current_config = load_settings()
                active_symbols, _ = watchlist_store.refresh()
                if active_symbols:
                    await run_analysis_cycle(
                        session=session,
                        config=current_config,
                        symbols=active_symbols,
                        send_telegram=False,
                        export_snapshot=True,
                    )
                else:
                    await _send_error_alert(
                        session=session,
                        config=current_config,
                        context="scheduler_empty_watchlist",
                        details=f"No active symbols in {watchlist_store.path}",
                    )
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
        "--send-tg",
        action="store_true",
        help="Also send symbol reports to Telegram during --once run",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    try:
        if args.once or args.symbol:
            asyncio.run(
                run_once(
                    symbol=args.symbol,
                    send_telegram=args.send_tg,
                )
            )
        else:
            asyncio.run(scheduler_loop())
    except KeyboardInterrupt:
        print("\n[INFO] Bot stopped by user.")