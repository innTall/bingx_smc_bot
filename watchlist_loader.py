import json
import re
from pathlib import Path
from typing import Iterable

# Регулярка для нормализованного спотового/своп-тикера в формате BASE-USDT
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]+-[A-Z0-9]+$")


def get_default_watchlist_path() -> Path:
    """Возвращает путь к общему watchlist.json в соседнем проекте."""
    bot_root = Path(__file__).resolve().parent
    return bot_root.parent / "bingx-chart-terminal" / "watchlist.json"


def normalize_symbols(raw_items: Iterable[object]) -> list[str]:
    """Нормализует список символов, убирает дубликаты и проверяет формат."""
    result: list[str] = []
    seen: set[str] = set()

    for item in raw_items:
        if not isinstance(item, str):
            continue
        cleaned = item.strip().upper()
        if not cleaned or not SYMBOL_PATTERN.match(cleaned):
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)

    return result


class WatchlistStore:
    """Хранит актуальный список символов и безопасно перечитывает watchlist.json."""

    def __init__(
        self,
        watchlist_path: Path | None = None,
        fallback_symbols: list[str] | None = None,
        logger=None,
    ) -> None:
        self.path = watchlist_path or get_default_watchlist_path()
        self.logger = logger
        self._last_mtime_ns: int | None = None
        self._current_symbols: list[str] = normalize_symbols(fallback_symbols or [])

    @property
    def symbols(self) -> list[str]:
        return list(self._current_symbols)

    def _log_warning(self, message: str) -> None:
        if self.logger is not None:
            self.logger.warning(message)
        else:
            print(f"[WARNING] {message}")

    def _log_info(self, message: str) -> None:
        if self.logger is not None:
            self.logger.info(message)
        else:
            print(f"[INFO] {message}")

    def refresh(self, force: bool = False) -> tuple[list[str], bool]:
        """
        Перечитывает watchlist.json при изменении файла или при force=True.
        Возвращает (актуальный список, изменился_ли_список).
        """
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            self._log_warning(
                f"Watchlist file not found: {self.path}. Keeping active symbols ({len(self._current_symbols)})."
            )
            return self.symbols, False
        except OSError as exc:
            self._log_warning(
                f"Failed to stat watchlist file {self.path}: {exc}. Keeping active symbols."
            )
            return self.symbols, False

        if not force and self._last_mtime_ns == stat.st_mtime_ns:
            return self.symbols, False

        try:
            raw_text = self.path.read_text(encoding="utf-8-sig")
            if not raw_text.strip():
                raise ValueError("Watchlist file is empty")

            parsed = json.loads(raw_text)
            if not isinstance(parsed, list):
                raise ValueError("Watchlist root must be a JSON array")

            normalized = normalize_symbols(parsed)
            if not normalized:
                raise ValueError("No valid symbols found after normalization")

        except (OSError, json.JSONDecodeError, ValueError) as exc:
            # Не обновляем _last_mtime_ns, чтобы при исправлении файла он подхватился на следующем цикле
            self._log_warning(
                f"Invalid or temporary watchlist state in {self.path}: {exc}. Keeping previous valid list."
            )
            return self.symbols, False

        self._last_mtime_ns = stat.st_mtime_ns
        changed = normalized != self._current_symbols
        self._current_symbols = normalized

        if changed:
            self._log_info(
                f"Watchlist updated ({len(self._current_symbols)} symbols): {', '.join(self._current_symbols)}"
            )

        return self.symbols, changed