# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""Event/label ingestion for the ChronoScope corpus.

Labels (geomagnetic indices, ICME intervals) are fetched from external
catalogs and stored in a sibling `labels/` tree next to the telemetry corpus,
joinable by timestamp. See docs/DECISIONS.md (DEC-008) for the design.
"""
