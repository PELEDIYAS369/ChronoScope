# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — Historical Corpus Storage

Persists TelemetryPacket streams as partitioned Parquet files and provides
DuckDB-backed SQL query over them. See DEC-004 for the storage strategy
decision and DEC-005 for the ingester column-mapping verification.
"""
