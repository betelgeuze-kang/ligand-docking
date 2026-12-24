"""Thin re-export of the bounded mmCIF receptor parser.

The implementation lives in :mod:`betelgeuze_engine_v2.io.mmcif_receptor` so
the I/O package remains the single ingest boundary.
"""

from betelgeuze_engine_v2.io.mmcif_receptor import (
    MMCIFParseError,
    MMCIFReceptorParseError,
    MMCIFReceptorParserLimits,
    MMCIF_RECEPTOR_PARSER_NAME,
    MMCIF_RECEPTOR_PARSER_VERSION,
    parse_mmcif_receptor,
)

__all__ = [
    "MMCIFParseError",
    "MMCIFReceptorParseError",
    "MMCIFReceptorParserLimits",
    "MMCIF_RECEPTOR_PARSER_NAME",
    "MMCIF_RECEPTOR_PARSER_VERSION",
    "parse_mmcif_receptor",
]
