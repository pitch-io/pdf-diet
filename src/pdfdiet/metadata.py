# Copyright 2026 Pitch Software GmbH
# SPDX-License-Identifier: Apache-2.0
"""Declare the AI-generated images a document contains, in its XMP metadata.

Two properties on the catalog's ``/Metadata`` packet:

- ``Iptc4xmpExt:DigitalSourceType``, set to the IPTC term for a composite
  that includes trained-algorithmic media.
- ``pitchai:assets``, an ``rdf:Bag`` of one struct per image: the caller's
  asset id, the page it is on, and when it was uploaded.

The packet is written with lxml rather than ``pikepdf.open_metadata()``:
pikepdf's API flattens a list of dicts into a bag of their values, so an
array of structs cannot go through it. An existing packet is kept and the
declaration added to it; the two properties are replaced, so a second run
leaves one declaration. A packet that does not parse as XMP, or has a DTD,
is replaced as a whole.
"""

import re
from dataclasses import dataclass
from datetime import datetime

import pikepdf
from lxml import etree
from pikepdf import Name
from pikepdf.models.metadata import PdfMetadata

__all__ = [
    "DIGITAL_SOURCE_TYPE",
    "IPTC_EXT_NS",
    "PITCH_AI_NS",
    "AiAsset",
    "declare_ai_assets",
    "parse_ai_asset",
]

X_NS = "adobe:ns:meta/"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
IPTC_EXT_NS = "http://iptc.org/std/Iptc4xmpExt/2008-02-29/"
PITCH_AI_NS = "http://ns.pitch.com/ai-media/1.0/"
DIGITAL_SOURCE_TYPE = (
    "http://cv.iptc.org/newscodes/digitalsourcetype/compositeWithTrainedAlgorithmicMedia"
)

_RDF = f"{{{RDF_NS}}}RDF"
_DESCRIPTION = f"{{{RDF_NS}}}Description"
_ABOUT = f"{{{RDF_NS}}}about"
_SOURCE_TYPE = f"{{{IPTC_EXT_NS}}}DigitalSourceType"

# pikepdf resolves a property's prefix through this registry, so a reader
# asking ``meta["Iptc4xmpExt:DigitalSourceType"]`` gets the value.
PdfMetadata.register_xml_namespace(IPTC_EXT_NS, "Iptc4xmpExt")

# Do not expand the input's entities while parsing; a packet with a DTD is
# dropped below.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True)

_PACKET_HEAD = b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
_PACKET_TAIL = b'\n<?xpacket end="w"?>\n'

# The XMP date form; fromisoformat alone also takes 20261201T100000 and a
# +0100 zone on 3.11+.
_XMP_DATE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?", re.ASCII)


@dataclass(frozen=True)
class AiAsset:
    """One AI-generated image: the caller's id, its 1-based page, and the
    ISO 8601 time it was uploaded."""

    asset_id: str
    page: int
    uploaded_at: str


def parse_ai_asset(text: str) -> AiAsset:
    """``"ID,PAGE,TIMESTAMP"`` as the CLI takes it. Raises ``ValueError``
    naming the field that is wrong."""
    parts = text.split(",")
    if len(parts) != 3:
        raise ValueError(f"{text!r}: expected ID,PAGE,TIMESTAMP")
    asset_id, page, uploaded_at = (part.strip() for part in parts)
    if not asset_id:
        raise ValueError(f"{text!r}: the asset id is blank")
    if not (page.isascii() and page.isdigit()) or int(page) < 1:
        raise ValueError(f"{text!r}: the page must be a positive integer")
    try:
        if not _XMP_DATE.fullmatch(uploaded_at):
            raise ValueError
        # Python 3.10's fromisoformat does not take a trailing Z.
        datetime.fromisoformat(uploaded_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{text!r}: the timestamp is not ISO 8601") from exc
    return AiAsset(asset_id, int(page), uploaded_at)


def _rdf_root(pdf: pikepdf.Pdf) -> etree._Element | None:
    """The ``rdf:RDF`` element of the existing packet, or None when there is
    no packet or it does not parse as XMP."""
    stream = pdf.Root.get("/Metadata")
    if not isinstance(stream, pikepdf.Stream):
        return None
    try:
        # Padding NULs and leading whitespace: pikepdf's own reader takes both.
        root = etree.fromstring(stream.read_bytes().strip(b"\x00 \t\r\n"), _PARSER)
    except Exception:
        return None
    # An XMP packet has no DTD. One that declares entities is not worth
    # keeping: unresolved, they would make the written packet invalid.
    if root.getroottree().docinfo.doctype:
        return None
    if root.tag == _RDF:
        return root
    # xapmeta is the root's name from before XMP was called XMP.
    if root.tag in (f"{{{X_NS}}}xmpmeta", f"{{{X_NS}}}xapmeta"):
        return root.find(_RDF)
    return None


def _ours(name: str) -> bool:
    return name.startswith(f"{{{PITCH_AI_NS}}}") or name == _SOURCE_TYPE


def _drop_previous(rdf: etree._Element) -> None:
    """Remove the properties this module writes, however an earlier writer
    spelled them: as child elements or as attributes of a description."""
    for desc in rdf.findall(_DESCRIPTION):
        for child in list(desc):
            if _ours(child.tag):
                desc.remove(child)
        for attr in list(desc.attrib):
            if _ours(attr):
                del desc.attrib[attr]
        if len(desc) == 0 and set(desc.attrib) <= {_ABOUT}:
            rdf.remove(desc)


def _about(rdf: etree._Element) -> str:
    """XMP wants one ``rdf:about`` on every top-level description, so a new
    one takes the value the packet already uses."""
    return next((d.get(_ABOUT) for d in rdf.findall(_DESCRIPTION) if d.get(_ABOUT)), "")


def _description(assets: list[AiAsset], about: str) -> etree._Element:
    nsmap = {"rdf": RDF_NS, "Iptc4xmpExt": IPTC_EXT_NS, "pitchai": PITCH_AI_NS}
    desc = etree.Element(_DESCRIPTION, nsmap=nsmap)
    desc.set(_ABOUT, about)
    etree.SubElement(desc, _SOURCE_TYPE).text = DIGITAL_SOURCE_TYPE
    bag = etree.SubElement(etree.SubElement(desc, f"{{{PITCH_AI_NS}}}assets"), f"{{{RDF_NS}}}Bag")
    for asset in assets:
        li = etree.SubElement(bag, f"{{{RDF_NS}}}li")
        li.set(f"{{{RDF_NS}}}parseType", "Resource")
        etree.SubElement(li, f"{{{PITCH_AI_NS}}}assetId").text = asset.asset_id
        etree.SubElement(li, f"{{{PITCH_AI_NS}}}page").text = str(asset.page)
        etree.SubElement(li, f"{{{PITCH_AI_NS}}}uploadedAt").text = asset.uploaded_at
    return desc


def declare_ai_assets(pdf: pikepdf.Pdf, assets: list[AiAsset]) -> int:
    """Write the declaration for ``assets`` into ``pdf``'s XMP, in place.

    Returns how many records were declared. An empty list writes nothing:
    a document without AI-generated images makes no claim either way. A
    page the document does not have raises ``ValueError``.
    """
    if not assets:
        return 0
    if beyond := [a.page for a in assets if a.page > len(pdf.pages)]:
        raise ValueError(f"page {beyond[0]} of a {len(pdf.pages)}-page document")
    rdf = _rdf_root(pdf)
    if rdf is None:
        xmpmeta = etree.Element(f"{{{X_NS}}}xmpmeta", nsmap={"x": X_NS})
        xmpmeta.set(f"{{{X_NS}}}xmptk", "pdf-diet")
        rdf = etree.SubElement(xmpmeta, _RDF, nsmap={"rdf": RDF_NS})
    about = _about(rdf)
    _drop_previous(rdf)
    rdf.append(_description(assets, about))
    root = rdf.getroottree().getroot()
    packet = _PACKET_HEAD + etree.tostring(root, encoding="utf-8") + _PACKET_TAIL
    stream = pdf.make_stream(packet)
    stream.Type = Name.Metadata
    stream.Subtype = Name.XML
    pdf.Root.Metadata = pdf.make_indirect(stream)
    return len(assets)
