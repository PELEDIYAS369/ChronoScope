"""Tables (CSV, Parquet) -> one statement per column: what is in it, and where its extremes are."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.chronoscope.universal.language import Statement, iso


def _times(d: pd.DataFrame) -> str | None:
    """The first column that holds times all the way down."""
    for c in d:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            return c
        if not pd.api.types.is_numeric_dtype(d[c]) and d[c].notna().all() and len(d):
            try:
                d[c] = pd.to_datetime(d[c], format="ISO8601", utc=True).dt.tz_localize(None)
                return c
            except (ValueError, TypeError):
                continue
    return None


def read(source: str, path: Path) -> list[Statement]:
    d = pd.read_parquet(path) if path.suffix.lower() == ".parquet" else pd.read_csv(path, sep=None, engine="python")
    when = _times(d)
    out = []
    for c in d:
        x = d[c].dropna()
        more = {"count": str(len(x)), "empty": str(len(d) - len(x))}

        def at(i, c=c) -> str:
            return iso(d[when].loc[i]) if when and when != c else f"row {d.index.get_loc(i) + 1}"
        if c == when:
            more |= {"kind": "time", "from": iso(x.min()), "to": iso(x.max())}
        elif len(x) and pd.api.types.is_numeric_dtype(x) and not pd.api.types.is_bool_dtype(x):
            more |= {"kind": "number", "min": f"{x.min():.6g}", "min_at": at(x.idxmin()), "max": f"{x.max():.6g}", "max_at": at(x.idxmax()),
                     "mean": f"{x.mean():.6g}", "median": f"{x.median():.6g}", "first": f"{x.iloc[0]:.6g}", "last": f"{x.iloc[-1]:.6g}"}
        elif len(x):
            top = x.astype(str).value_counts()
            more |= {"kind": "words", "different": str(len(top)), "most_common": top.index[0], "times": str(top.iloc[0])}
        else:
            more |= {"kind": "empty"}
        out.append(Statement("column", source, str(c), more))
    return out
