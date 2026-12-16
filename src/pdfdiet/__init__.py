# Copyright 2026 Pitch Software GmbH
# SPDX-License-Identifier: Apache-2.0
"""pdf-diet -- PDF compression on a permissively licensed stack.

An open-source implementation of the Pdftools SDK (3-Heights)
``Optimizer.optimizeDocument`` call, covering the Web and MinimalFileSize
profiles. Built on pikepdf (MPL-2.0), Pillow (MIT-CMU) and qpdf (Apache-2.0):
no Ghostscript, no MuPDF, nothing AGPL.

    >>> import pdfdiet
    >>> result = pdfdiet.optimize_document("in.pdf", "out.pdf", pdfdiet.MinimalFileSize())
    >>> print(result)  # doctest: +SKIP
    in.pdf: 26.41 MB -> out.pdf: 0.89 MB (29.7x smaller, 96.6% saved)
"""

from .metadata import AiAsset, declare_ai_assets, parse_ai_asset
from .optimizer import ImageResult, Optimizer, Result, declare_srgb, optimize_document
from .profiles import PROFILES, MinimalFileSize, Profile, RemovalOptions, Web
from .srgb import ForeignOutputIntent, tag_srgb

__version__ = "1.4.0"

__all__ = [
    "PROFILES",
    "AiAsset",
    "ForeignOutputIntent",
    "ImageResult",
    "MinimalFileSize",
    "Optimizer",
    "Profile",
    "RemovalOptions",
    "Result",
    "Web",
    "__version__",
    "declare_ai_assets",
    "declare_srgb",
    "optimize_document",
    "parse_ai_asset",
    "tag_srgb",
]
