# Settings Reference

This document records the configuration values and operational limits currently present in the repository. Values from `settings.json` are the active JSON configuration; `config.py` supplies fallback defaults when a key is missing or invalid. Environment variables override only the Telegram credentials.

## Config & Environment Overrides

| File path | Variable / Constant / Key / Function | Current value | Description |
|---|---|---|---|
| `settings.json` | `symbols` | 35 symbols: `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `AAVEUSDT`, `ADAUSDT`, `ALGOUSDT`, `ATOMUSDT`, `AVAXUSDT`, `BCHUSDT`, `BNBUSDT`, `DASHUSDT`, `DOGEUSDT`, `DOTUSDT`, `ETCUSDT`, `FETUSDT`, `FILUSDT`, `HYPEUSDT`, `INJUSDT`, `JTOUSDT`, `JUPUSDT`, `LDOUSDT`, `LINKUSDT`, `LTCUSDT`, `NEARUSDT`, `POLUSDT`, `SUIUSDT`, `TAOUSDT`, `UNIUSDT`, `WIFUSDT`, `WLDUSDT`, `XLMUSDT`, `XMRUSDT`, `XRPUSDT`, `ZECUSDT`, `ZROUSDT` | Active configured symbols; used as fallback symbols if the external watchlist is unavailable. Symbols are normalized to `BASE/USDT` by the config loader. |
| `config.py` | `DEFAULT_CONFIG["symbols"]` | `["BTC/USDT", "ETH/USDT", "SOL/USDT"]` | Fallback symbols when the settings file is missing, invalid, or the configured list contains no valid entries. |
| `settings.json` | `timeframes` | `["1h", "4h", "1d"]` | Candle intervals requested for each symbol. |
| `config.py` | `DEFAULT_CONFIG["timeframes"]` | `["1h", "4h", "1d"]` | Fallback candle intervals. The singular key `timeframe` is also accepted as a compatibility alias. |
| `settings.json` | `limit` | `25` | Candles requested per symbol/timeframe; also passed as the historical lookback limit for bullish and bearish FVG detection. |
| `config.py` | `DEFAULT_CONFIG["limit"]` | `25` | Fallback candle and FVG history limit. `run_analysis_cycle` has a local fallback of `100`, but `load_settings()` always supplies `limit`. |
| `settings.json` | `timezone_offset_hours` | `3` | Validated UTC-hour offset setting, accepted in the inclusive range `-12` to `14`. Current runtime modules do not use it to convert or format timestamps. |
| `config.py` | `DEFAULT_CONFIG["timezone_offset_hours"]` | `3` | Fallback timezone offset. Invalid, non-integer, or out-of-range values revert to this default. |
| `settings.json` | `send_fractal_raid_report` | `false` | Report toggle parsed by configuration loading. The current main runtime does not reference this key to send reports. |
| `settings.json` | `send_kl_snr_report` | `false` | Report toggle parsed by configuration loading. The current main runtime does not reference this key to send reports. |
| `settings.json` | `send_trading_levels_report` | `true` | Report toggle parsed by configuration loading. The current main runtime does not reference this key to send reports. |
| `config.py` | Report-toggle defaults | `false`, `false`, `true` respectively | Fallbacks for the three report-toggle keys. These values do not currently activate/deactivate report sending in `main.py`. |
| `config.py` | `load_settings(settings_path="settings.json")` | Relative path `settings.json` | Loads a JSON object, merges in fallback values, then validates known keys. Missing, unreadable, malformed, or non-object files are logged and defaults are used. |
| `config.py` | `_parse_str_list` / `_normalize_symbol` | Comma-separated string or list/tuple; duplicates removed | Trims entries, removes duplicates, normalizes symbol case and `-` to `/`, and converts a bare USDT ticker such as `BTCUSDT` to `BTC/USDT`. If no usable entries remain, the default list is used. |
| `config.py` | `_parse_positive_int` | Positive integer required | Used for `limit`, `SNR_candles`, and `SNR_history`. Invalid, boolean, missing, or non-positive values use the corresponding default. |
| `config.py` | `_parse_positive_float` | Positive finite number required | Used for `SL_max`; invalid, boolean, non-finite, or non-positive values use the default. |
| `config.py` | `_parse_bool` | Booleans or strings `1/true/yes/on`, `0/false/no/off` | Other values use the configured default. |
| `config.py` | `load_dotenv()` | Loads `.env` at module import | Makes dotenv-defined environment variables available to the process. |
| `config.py` | Telegram credential resolution | Environment first, then JSON, else empty string | `TELEGRAM_TOKEN` overrides JSON `telegram_token`, then JSON `TELEGRAM_TOKEN`; `TELEGRAM_CHAT_ID` overrides JSON `telegram_chat_id`, then JSON `TELEGRAM_CHAT_ID`. Environment values must be nonempty after trimming. |
| `settings.json` / `config.py` | Telegram credential keys | No credential keys in current JSON; defaults are `""` | JSON may provide lowercase or uppercase credential keys. Avoid storing secrets in source-controlled JSON; use environment variables or `.env`. |

## Exchange & Concurrency

| File path | Variable / Constant / Key / Function | Current value | Description |
|---|---|---|---|
| `exchange.py` | `APIURL` | `https://open-api.bingx.com/openApi/swap/v3/quote/klines` | BingX swap OHLCV endpoint. |
| `exchange.py` | `fetch_bingx_ohlcv_async(..., limit=100)` | Function fallback `100`; active value `25` from settings | Request candle count. `main.py` passes the configured value explicitly. |
| `exchange.py` | `max_retries` | `3` | Maximum total request attempts, including the first attempt. Retries apply to network/timeouts, HTTP 5xx responses, and selected temporary BingX API errors. |
| `exchange.py` | `retry_delay` | `1.0` seconds | Initial retry wait. Delay doubles after each retry: normally `1`, then `2` seconds before the final attempt. |
| `exchange.py` | Request `ClientTimeout(total=10)` | `10` seconds | Total timeout for an individual BingX HTTP request. |
| `main.py` | `BINGX_MAX_CONCURRENT_REQUESTS` | `6` | Maximum in-flight BingX requests. Applied both to the shared semaphore and the HTTP connector pool. |
| `main.py` | `_build_client_session()` / `TCPConnector(limit=...)` | Connector limit `6` | Caps pooled connections in the shared `aiohttp` session. |
| `main.py` | `process_symbol()` | Concurrent fetch of all configured timeframes per symbol | Uses `asyncio.gather` for a symbol's timeframe requests; the shared semaphore and connector enforce the global exchange cap. |

## SMC & SNR Analysis

| File path | Variable / Constant / Key / Function | Current value | Description |
|---|---|---|---|
| `settings.json` | `SNR_candles` | `5` | Maximum candle window used for KL SNR lookup and for waiting for an SNR formation after a raid. |
| `config.py` | `DEFAULT_CONFIG["SNR_candles"]` | `5` | Fallback for the SNR candle window. `snr.py` helper defaults also use `5`. |
| `settings.json` | `SNR_history` | `5` | Maximum age, in candles, of a formed SNR signal for it to be retained. |
| `config.py` | `DEFAULT_CONFIG["SNR_history"]` | `5` | Active fallback from settings loading. Note: `analyze_snr_data()` and internal FVG-SNR helpers have a function fallback of `10`; `main.py` passes the loaded setting, so the active normal configuration is `5`. |
| `settings.json` | `SL_max` | `5` | Maximum allowed stop-loss distance, as a percentage of entry price. Signals exceeding this limit are discarded. |
| `config.py` | `DEFAULT_CONFIG["SL_max"]` | `5.0` | Fallback maximum stop-loss percent. Must be positive and finite. |
| `main.py` | `fvg_history_limit` | `config["limit"]` (currently `25`) | Passed to both FVG detectors as their lookback bound. |
| `fvg.py` | `detect_bullish_fvg_and_raids(..., limit=25)` | `25` | Searches no earlier than `max(0, candle_count - limit)` and returns at most the latest bullish raid per symbol/timeframe. |
| `fvg.py` | `detect_bearish_fvg_and_raids(..., limit=25)` | `25` | Uses the same configured lookback bound; returns only the most recent bearish raid candidate. |
| `fractals.py` | `analyze_fractals_v3()` | 3-candle pivot | A high fractal requires the middle high to exceed the previous high and meet/exceed the next; low fractals use the inverse comparisons. Raid checks start two candles after the pivot. Only the latest broken FH and latest broken FL cascade representatives are marked `Working`. |
| `fvg.py` | `detect_bullish_fvg_and_raids()` | Minimum frame length `5`; three-candle pattern | Requires the middle candle to close above its open and the first candle's high to be below the third candle's low. A raid breaks below the IMB/FF level; FF takes precedence when found. |
| `fvg.py` | `detect_bearish_fvg_and_raids()` | Minimum frame length `5`; three-candle pattern | Requires the third candle's high to be below the first candle's low. A raid breaks above the IMB/FF level; FF takes precedence when found. |
| `fvg.py` | Closed-candle exclusion | Last row excluded | Both FVG detectors exclude index `n - 1` from FVG formation and raid-break scans. |
| `snr.py` | `_find_kl_snr()` / FVG KL SNR helpers | Adjacent candle pairs, bounded by `SNR_candles` | Fractal FH KL uses a down-then-up pair; FL uses up-then-down. Bullish FVG KL uses up-then-down and bearish FVG KL uses down-then-up. The level is the left candle close. |
| `snr.py` | `to_closed_candle_index()` and SNR formation/invalidation scans | Last row is treated as unclosed | SNR formation and subsequent invalidation checks stop at `len(df) - 2`; the last row is excluded. Snapshot closed-candle indexes encode the same convention. |
| `fractals.py` | Fractal analysis candle inclusion | No explicit last-row exclusion | Fractal detection and raid scanning use the complete frame; unlike the FVG and SNR formation paths, this module does not explicitly remove the final row. |
| `snr.py` | `_calculate_sl_percent()` | `abs(entry - stop_loss) / entry * 100` | Rejects invalid/nonpositive prices and signals above `SL_max`; accepted percentage is rounded to one decimal place in the report. |
| `snr.py` | Signal selection | Minimum `candles_ago` per category | Retains the freshest FH, FL, bullish FVG-SNR, and bearish FVG-SNR independently. |

## Snapshot & Watchlist

| File path | Variable / Constant / Key / Function | Current value | Description |
|---|---|---|---|
| `snr_snapshot.py` | `DEFAULT_SNAPSHOT_PATH` | `snr_snapshot.json` beside `snr_snapshot.py` | Default output path for the consolidated SNR snapshot. |
| `main.py` | `run_analysis_cycle(..., export_snapshot=True)` | `True` | Normal cycles, including `--once`, export a snapshot after analysis. |
| `snr_snapshot.py` | `build_multi_snr_snapshot()` | One entry per configured symbol and timeframe | Builds the top-level `generated_at` UTC ISO-8601 timestamp, `unclosed_candle_excluded: true`, and nested `snapshots[symbol][timeframe]` entries. Entries without analyzable data have an empty `selected` list. |
| `snr_snapshot.py` | `build_snr_snapshot()` | Selects all entries tied for minimum `candles_ago` | From FH, FL, bullish FVG-SNR, and bearish FVG-SNR candidates, includes the freshest result(s) in `selected`. |
| `snr_snapshot.py` | `save_snr_snapshot()` | UTF-8 JSON, 2-space indentation; atomic replacement | Creates the destination directory if needed, writes a temporary file in that same directory, flushes it, then replaces the target. |
| `watchlist_loader.py` | `get_default_watchlist_path()` | `../bingx-chart-terminal/watchlist.json` relative to the bot root | Shared watchlist path in the sibling `bingx-chart-terminal` project. |
| `watchlist_loader.py` | `WatchlistStore.refresh()` | Reload on file mtime change; `force=True` bypasses mtime check | Accepts a JSON array, normalizes valid `BASE-QUOTE` tickers to uppercase, removes duplicates, and keeps the previous valid list if the file is absent/invalid/temporarily empty. |
| `main.py` | `run_once()` | External watchlist first, `settings.json` symbols as fallback | Performs a forced initial watchlist read, then uses the active list. `--symbol` overrides the watchlist for that run. |
| `main.py` | `scheduler_loop()` | Polls every `15` seconds; scans when local minute is `3` | Reloads configuration each hourly scan, refreshes the watchlist, and waits `60` seconds after a scan before checking again. Uses system local time. |

## Telegram & Runner Scripts

| File path | Variable / Constant / Key / Function | Current value | Description |
|---|---|---|---|
| `main.py` | CLI `--once` | Off unless supplied | Runs one scan and writes the SNR snapshot. |
| `main.py` | CLI `--symbol` | `None` | If supplied, runs a one-shot scan for only that symbol. |
| `main.py` | CLI `--send-tg` | Off unless supplied | Sends per-symbol trading-level reports during `--once`; it is independent of the three parsed report-toggle settings. |
| `notifier.py` | `DEFAULT_REPORT_TIMEFRAMES` | `["1h", "4h", "1d"]` | Timeframes included in formatted Telegram reports. This list is hard-coded and does not follow a customized `timeframes` setting. |
| `notifier.py` | `send_telegram_message()` | `ClientTimeout(total=10)` seconds | Telegram Bot API `sendMessage` request timeout. Messages are sent as HTML. |
| `notifier.py` | `send_telegram_message()` | Token must be present and not `YOUR_BOT_TOKEN_HERE` | Missing/placeholder token causes the function to return `False` without making a request. |
| `main.py` | `telegram_worker(..., max_messages=20)` | Function default `20`; cycle passes `35` | Maximum messages sent per worker invocation. The normal analysis cycle overrides the default with a cap of `35`; remaining queued messages are discarded after the cap. |
| `main.py` | `telegram_worker()` | `3.5` seconds between messages | Waits between queued sends when more messages remain. |
| `main.py` | Telegram report message size | No application-level character cap or splitting | The worker limits message count, but the code does not truncate or split long report text. |
| `main.py` | Error alert details | First `5` timeframe errors | Joins at most five symbol/timeframe analysis errors into an alert. |
| `scripts/run-bot.ps1` | Runner directory / Python | Project root derived from script location; activates `venv\Scripts\Activate.ps1` | Sets process execution policy to `RemoteSigned`, activates the `venv` environment, then runs `python main.py` in scheduler mode. |
| `scripts/run-bot-once-auto-exit.ps1` | `$ProjectDir`, Python, main script | Hard-coded `C:\Users\srana\bingx_smc_bot`; prefers `venv\Scripts\python.exe`, then `.venv\Scripts\python.exe` | Sets working directory and invokes `main.py --once`. Fails with exit code `1` when neither virtual environment executable exists. |
| `scripts/run-bot-once-auto-exit.ps1` | `$FastScanThresholdSec` | `10` seconds | Script parameter. If the scan exits successfully in less than this duration, the runner holds the console before exiting. |
| `scripts/run-bot-once-auto-exit.ps1` | `$HoldAfterFastScanSec` | `30` seconds | Script parameter controlling the post-scan hold for a successful fast scan. |
| `scripts/run-bot-once-auto-exit.ps1` | Exit behavior | Scan's exit code | After the optional fast-scan hold, exits with `0`; otherwise propagates the Python process exit code. |
| `scripts/stop-bot.ps1` | Process match | `python.exe` command line contains `main.py` and project folder name | Finds matching bot processes in the project and force-stops each by process ID; prints an informational message if none are found. |

## Configuration Notes

- The checked-in `settings.json` is the active source for ordinary runs. Values in `DEFAULT_CONFIG` are fallbacks, not overrides.
- `load_settings()` reads only recognized setting keys into its returned configuration. Telegram secrets are resolved separately using environment-first precedence.
- `timezone_offset_hours` and the three report-toggle settings are validated and returned by `load_settings()`, but the current runtime paths do not apply them.
- Candle indexing assumes the exchange data is oldest-first after `exchange.py` sorts by timestamp.
