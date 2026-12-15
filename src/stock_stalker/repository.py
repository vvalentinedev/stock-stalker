import contextlib
import json
import os
import tempfile
from pathlib import Path

from platformdirs import user_data_dir

DEFAULT_TICKERS = ("AAPL", "NVDA", "GOOG")
APP_NAME = "Stock Stalker"
THEME_NAME_MAX_LEN = 20
THEME_PATH_SEP = "/"

# Set this to keep a separate data dir (e.g. for development) instead of the
# platform user-data dir: STOCK_STALKER_DATA_DIR=./.devdata stock-stalker
DATA_DIR_ENV = "STOCK_STALKER_DATA_DIR"


def data_dir_override() -> Path | None:
    override = os.environ.get(DATA_DIR_ENV, "").strip()
    return Path(override).expanduser() if override else None


def user_data_path() -> Path:
    data_dir = data_dir_override() or Path(
        user_data_dir(appname=APP_NAME, appauthor=False)
    )
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def default_csv_path() -> Path:
    return user_data_path() / "my_stock_list.csv"


def default_themes_path() -> Path:
    return user_data_path() / "themes.json"


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def write_atomic(path: Path, text: str, backup: bool = True) -> None:
    """Replace ``path`` with ``text`` without ever leaving it half-written.

    Writes a temp file in the same directory and renames it over the target
    (atomic on the same filesystem). With ``backup``, the previous non-empty
    content is kept as ``<name>.bak`` whenever it changes, so one bad save is
    always recoverable.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    if backup:
        with contextlib.suppress(OSError):
            previous = path.read_bytes()
            if previous and previous != data:
                backup_path(path).write_bytes(previous)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def normalize_ticker(ticker: str) -> str:
    return ticker.strip().upper()


# A sanity bound, not a Yahoo rule: real symbols run past 12 characters
# (TLEVISACPO.MX, LIVEPOLC-1.MX) and option contracts reach ~21.
TICKER_MAX_LEN = 32

# Allowed after the first character. '&' appears in real symbols such as
# Penoles (PE&OLES.MX); it is safe because symbols travel in URL paths,
# never in query strings, and themes are split on ':' and ','.
_TICKER_PUNCT = ".-=&"


def is_valid_ticker(symbol: str) -> bool:
    """Yahoo-style symbols: letters/digits with '.', '-', '=' and '&'.

    Covers equities (AAPL, BRK-B), exchange suffixes (VOD.L, MEGACPO.MX,
    PE&OLES.MX), crypto (BTC-USD), futures/FX (ES=F, EURUSD=X) and indices,
    which carry a single leading '^' (^GSPC).
    """
    if not symbol or len(symbol) > TICKER_MAX_LEN:
        return False
    body = symbol.removeprefix("^")
    if not body or body[0] in _TICKER_PUNCT:
        return False
    return all(c.isalnum() or c in _TICKER_PUNCT for c in body)


def validate_ticker(ticker: str) -> str:
    symbol = normalize_ticker(ticker)
    if not is_valid_ticker(symbol):
        raise ValueError(f"invalid ticker {ticker!r}")
    return symbol


def normalize_theme_name(name: str) -> str:
    return name.strip().upper()


def validate_theme_name(name: str) -> str:
    normalized = normalize_theme_name(name)
    if not normalized or len(normalized) > THEME_NAME_MAX_LEN:
        raise ValueError(f"invalid theme name {name!r}")
    if not all(c.isalnum() or c in "_-" for c in normalized):
        raise ValueError(f"invalid theme name {name!r}")
    return normalized


def split_theme_path(key: str) -> list[str]:
    """Split a stored ``TECH/FAANG`` key into ``["TECH", "FAANG"]``."""
    return [seg for seg in str(key).split(THEME_PATH_SEP) if seg.strip()]


def validate_theme_path(path: str | list[str]) -> list[str]:
    """Normalize a theme path (str ``"TECH/FAANG"`` or list) to validated segments."""
    segments = split_theme_path(path) if isinstance(path, str) else [str(s) for s in path]
    validated = [validate_theme_name(s) for s in segments if str(s).strip()]
    if not validated:
        raise ValueError(f"invalid theme path {path!r}")
    return validated


def format_theme_path(segments: list[str]) -> str:
    """Join validated path segments into the stored ``TECH/FAANG`` key."""
    return THEME_PATH_SEP.join(segments)


def parse_theme_spec(spec: str) -> tuple[list[str], list[str]]:
    """Parse a ``TECH:FAANG:GOOG,NVDA`` spec into ``(path, members)``.

    The final ``:``-separated segment holds the members; the segments before it
    form the theme path (i.e. subfolders). ``=`` may be used in place of the
    final ``:`` to disambiguate, e.g. ``TECH:FAANG=GOOG,NVDA``.
    Members may be comma- and/or whitespace-separated. An empty member list
    (e.g. ``"TECH:"`` or ``"TECH:FAANG:"``) means "delete this (sub)theme".
    """
    if "=" in spec:
        path_part, members_part = spec.split("=", 1)
        path_segments = path_part.split(":")
    else:
        if ":" not in spec:
            raise ValueError(
                f"invalid theme spec {spec!r}, expected 'NAME:TICKER,TICKER,...'"
            )
        parts = spec.split(":")
        path_segments, members_part = parts[:-1], parts[-1]
    path = validate_theme_path(path_segments)
    raw_members = members_part.replace(",", " ").split()
    members: list[str] = []
    for raw in raw_members:
        symbol = normalize_ticker(raw)
        if not is_valid_ticker(symbol):
            raise ValueError(f"invalid ticker {raw!r} in theme spec {spec!r}")
        if symbol not in members:
            members.append(symbol)
    return path, members


class TickerRepository:
    def __init__(self, path: Path | None = None):
        self.path = path or default_csv_path()

    def load(self) -> list[str]:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return list(DEFAULT_TICKERS)
        tickers: list[str] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            symbol = normalize_ticker(line)
            if symbol and symbol not in tickers:
                tickers.append(symbol)
        return tickers or list(DEFAULT_TICKERS)

    def save(self, tickers: list[str]) -> list[str]:
        cleaned = [normalize_ticker(t) for t in tickers if t.strip()]
        deduped = list(dict.fromkeys(cleaned))
        write_atomic(self.path, "\n".join(deduped))
        return deduped


class ThemeRepository:
    """Persist ``{theme_name: [tickers...]}`` to ``themes.json``.

    Insertion order of the dict defines theme display order.
    Each ticker may belong to at most one theme (enforced here).
    """

    def __init__(self, path: Path | None = None):
        self.path = path or default_themes_path()

    def load(self) -> dict[str, list[str]]:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        themes: dict[str, list[str]] = {}
        if isinstance(payload, dict) and isinstance(payload.get("themes"), dict):
            raw_themes = payload["themes"]
            order = payload.get("order")
            names: list[str] = []
            if isinstance(order, list):
                names.extend(str(n) for n in order)
            names.extend(str(n) for n in raw_themes if str(n) not in names)
            for raw_name in names:
                raw_members = raw_themes.get(raw_name, [])
                if not isinstance(raw_members, list):
                    continue
                try:
                    theme = format_theme_path(validate_theme_path(str(raw_name)))
                except ValueError:
                    continue
                members: list[str] = []
                for raw in raw_members:
                    symbol = normalize_ticker(str(raw))
                    if not is_valid_ticker(symbol):
                        continue
                    # Enforce single membership on load: first theme wins.
                    if symbol not in members and not any(
                        symbol in existing for existing in themes.values()
                    ):
                        members.append(symbol)
                if members and theme not in themes:
                    themes[theme] = members
        return themes

    def save(self, themes: dict[str, list[str]]) -> dict[str, list[str]]:
        cleaned: dict[str, list[str]] = {}
        for raw_name, raw_members in themes.items():
            theme = format_theme_path(validate_theme_path(raw_name))
            members: list[str] = []
            for raw in raw_members:
                symbol = normalize_ticker(str(raw))
                if not symbol:
                    continue
                if symbol not in members and not any(
                    symbol in existing for existing in cleaned.values()
                ):
                    members.append(symbol)
            if members and theme not in cleaned:
                cleaned[theme] = members
        payload = {"order": list(cleaned.keys()), "themes": cleaned}
        write_atomic(self.path, json.dumps(payload, indent=2))
        return cleaned

    @staticmethod
    def _remove_members_from_others(
        themes: dict[str, list[str]], key: str, member_set: set[str]
    ) -> None:
        """Enforce single membership: drop these tickers from every other leaf."""
        for other in list(themes.keys()):
            if other == key:
                continue
            remaining = [t for t in themes[other] if t not in member_set]
            if remaining:
                themes[other] = remaining
            else:
                del themes[other]

    def _delete_subtree(
        self, themes: dict[str, list[str]], key: str
    ) -> dict[str, list[str]]:
        prefix = key + THEME_PATH_SEP
        for other in list(themes.keys()):
            if other == key or other.startswith(prefix):
                del themes[other]
        return self.save(themes)

    def set_theme(
        self, path: str | list[str], members: list[str]
    ) -> dict[str, list[str]]:
        themes = self.load()
        key = format_theme_path(validate_theme_path(path))
        cleaned_members = list(
            dict.fromkeys(normalize_ticker(m) for m in members if str(m).strip())
        )
        if not cleaned_members:
            return self._delete_subtree(themes, key)
        self._remove_members_from_others(themes, key, set(cleaned_members))
        # Re-assigning an existing key keeps its position; new keys append.
        themes[key] = cleaned_members
        return self.save(themes)

    def append_to_theme(
        self, path: str | list[str], members: list[str]
    ) -> dict[str, list[str]]:
        themes = self.load()
        key = format_theme_path(validate_theme_path(path))
        cleaned_members = list(
            dict.fromkeys(normalize_ticker(m) for m in members if str(m).strip())
        )
        if not cleaned_members:
            return self.save(themes)
        self._remove_members_from_others(themes, key, set(cleaned_members))
        existing = themes.get(key, [])
        themes[key] = list(dict.fromkeys([*existing, *cleaned_members]))
        return self.save(themes)

    def delete_theme(self, path: str | list[str]) -> dict[str, list[str]]:
        themes = self.load()
        key = format_theme_path(validate_theme_path(path))
        return self._delete_subtree(themes, key)

    def clear(self) -> dict[str, list[str]]:
        return self.save({})

    def remove_ticker(self, ticker: str) -> dict[str, list[str]]:
        symbol = normalize_ticker(ticker)
        themes = self.load()
        changed = False
        for name in list(themes.keys()):
            if symbol in themes[name]:
                themes[name] = [t for t in themes[name] if t != symbol]
                changed = True
                if not themes[name]:
                    del themes[name]
        if changed:
            return self.save(themes)
        return themes
