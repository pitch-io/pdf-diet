# Copyright 2026 Pitch Software GmbH
# SPDX-License-Identifier: Apache-2.0
"""AI assets declaration: the XMP structs naming the AI-generated images.

The structs are read back by parsing the packet out of the saved file; the
source type also through pikepdf's own reader, as any XMP-aware tool would.
"""

from pathlib import Path

import pikepdf
import pytest
from lxml import etree

from pdfdiet import MinimalFileSize, Web, declare_srgb, optimize_document
from pdfdiet.cli import main
from pdfdiet.metadata import (
    _PARSER,
    DIGITAL_SOURCE_TYPE,
    IPTC_EXT_NS,
    PITCH_AI_NS,
    AiAsset,
    declare_ai_assets,
    parse_ai_asset,
)
from test_srgb import _declaration, _images

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DC_NS = "http://purl.org/dc/elements/1.1/"

# Both on page 1: every fixture is a one-page PDF.
ONE = AiAsset("6a2b6d3e-4f50-4b6c-8d7e-8f9a0b1c2d04", 1, "2026-12-01T10:00:00Z")
TWO = AiAsset("7b3c7e4f-5061-4c7d-9e8f-9a0b1c2d3e05", 1, "2026-12-02T11:30:00Z")
ASSETS = [ONE, TWO]
FLAGS = ["--ai-asset", f"{ONE.asset_id},{ONE.page},{ONE.uploaded_at}",
         "--ai-asset", f"{TWO.asset_id},{TWO.page},{TWO.uploaded_at}"]  # fmt: skip


def _packet(path: Path) -> etree._Element | None:
    with pikepdf.open(path) as pdf:
        if pdf.Root.get("/Metadata") is None:
            return None
        assert pdf.Root.Metadata.get("/Filter") is None, "readable by a byte search too"
        return etree.fromstring(pdf.Root.Metadata.read_bytes())


def _declared(path: Path) -> dict | None:
    """``{"source_type", "assets"}`` as read back, or None without a packet.

    Asserts that the declaration occurs once, whatever an earlier writer did.
    """
    root = _packet(path)
    if root is None:
        return None
    source_type = f"{{{IPTC_EXT_NS}}}DigitalSourceType"
    descriptions = root.findall(f".//{{{RDF_NS}}}Description")
    occurrences = len(root.findall(f".//{source_type}")) + sum(
        source_type in d.attrib for d in descriptions
    )
    assert occurrences == 1, "one source type, however many runs"
    assert len(root.findall(f".//{{{PITCH_AI_NS}}}assets")) == 1, "one bag, however many runs"
    assert len({d.get(f"{{{RDF_NS}}}about") for d in descriptions}) == 1, "one rdf:about"
    assets = []
    for li in root.findall(f".//{{{PITCH_AI_NS}}}assets/{{{RDF_NS}}}Bag/{{{RDF_NS}}}li"):
        assert li.get(f"{{{RDF_NS}}}parseType") == "Resource"
        assets.append(
            AiAsset(
                li.findtext(f"{{{PITCH_AI_NS}}}assetId"),
                int(li.findtext(f"{{{PITCH_AI_NS}}}page")),
                li.findtext(f"{{{PITCH_AI_NS}}}uploadedAt"),
            )
        )
    source_types = [e.text for e in root.iter(source_type)] + [
        d.get(source_type) for d in descriptions if source_type in d.attrib
    ]
    return {"source_type": source_types[0], "assets": assets}


EXPECTED = {"source_type": DIGITAL_SOURCE_TYPE, "assets": ASSETS}


def _title(path: Path) -> str | None:
    with pikepdf.open(path) as pdf, pdf.open_metadata() as meta:
        return meta.get("dc:title")


def _declare_onto(src: Path, out: Path, packet: bytes | None) -> int:
    """Declares ASSETS on a copy of ``src`` whose /Metadata is ``packet``."""
    with pikepdf.open(src) as pdf:
        if packet is not None:
            pdf.Root.Metadata = pdf.make_stream(packet)
        n = declare_ai_assets(pdf, ASSETS)
        pdf.save(out)
    return n


def test_fixture_has_no_packet(vector_pdf: Path) -> None:
    """Otherwise the tests below prove nothing."""
    assert _declared(vector_pdf) is None


class TestParse:
    def test_reads_the_three_fields(self) -> None:
        assert parse_ai_asset(f" {ONE.asset_id} , 1 , {ONE.uploaded_at} ") == ONE

    @pytest.mark.parametrize(
        "text, problem",
        [
            ("a,1", "expected ID,PAGE,TIMESTAMP"),
            ("a,1,2026-12-01T10:00:00Z,x", "expected ID,PAGE,TIMESTAMP"),
            (" ,1,2026-12-01T10:00:00Z", "asset id is blank"),
            ("a,0,2026-12-01T10:00:00Z", "positive integer"),
            ("a,three,2026-12-01T10:00:00Z", "positive integer"),
            ("a,²,2026-12-01T10:00:00Z", "positive integer"),
            ("a,1,yesterday", "not ISO 8601"),
            ("a,1,20261201T100000", "not ISO 8601"),
            ("a,1,2026-12-01T10:00:00+0100", "not ISO 8601"),
        ],
    )
    def test_names_the_wrong_field(self, text: str, problem: str) -> None:
        with pytest.raises(ValueError, match=problem):
            parse_ai_asset(text)


class TestDeclare:
    def test_the_parser_does_not_expand_entities(self) -> None:
        root = etree.fromstring(b'<!DOCTYPE x [<!ENTITY e "boom">]><x>&e;</x>', _PARSER)
        assert b"boom" not in etree.tostring(root)

    def test_refuses_a_page_the_document_does_not_have(self, vector_pdf: Path) -> None:
        with pikepdf.open(vector_pdf) as pdf:
            with pytest.raises(ValueError, match="page 5 of a 1-page"):
                declare_ai_assets(pdf, [ONE, AiAsset(TWO.asset_id, 5, TWO.uploaded_at)])
            assert pdf.Root.get("/Metadata") is None, "nothing written"

    def test_pikepdf_reads_the_source_type_back(self, vector_pdf: Path) -> None:
        """A reader that resolves the IPTC namespace sees a plain property."""
        with pikepdf.open(vector_pdf) as pdf:
            declare_ai_assets(pdf, ASSETS)
            with pdf.open_metadata() as meta:
                assert meta["Iptc4xmpExt:DigitalSourceType"] == DIGITAL_SOURCE_TYPE

    def test_writes_the_source_type_and_one_struct_per_record(
        self, vector_pdf: Path, tmp_path: Path
    ) -> None:
        out = tmp_path / "out.pdf"
        with pikepdf.open(vector_pdf) as pdf:
            assert declare_ai_assets(pdf, [ONE]) == 1
            assert declare_ai_assets(pdf, ASSETS) == 2
            pdf.save(out)
        assert _declared(out) == EXPECTED

    def test_empty_list_writes_nothing(self, vector_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        with pikepdf.open(vector_pdf) as pdf:
            assert declare_ai_assets(pdf, []) == 0
            pdf.save(out)
        assert _declared(out) is None

    def test_replaces_a_declaration_in_a_packet_another_writer_rewrote(
        self, vector_pdf: Path, tmp_path: Path
    ) -> None:
        out = tmp_path / "out.pdf"
        with pikepdf.open(vector_pdf) as pdf:
            declare_ai_assets(pdf, [ONE])
            with pdf.open_metadata() as meta:
                meta["dc:title"] = "Deck"
            declare_ai_assets(pdf, ASSETS)
            pdf.save(out)
        assert _declared(out) == EXPECTED
        assert _title(out) == "Deck"

    def test_replaces_a_declaration_spelled_as_attributes(
        self, vector_pdf: Path, tmp_path: Path
    ) -> None:
        """XMP allows a simple property as an attribute of the description."""
        packet = (
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="' + RDF_NS.encode() + b'">'
            b'<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="' + IPTC_EXT_NS.encode() + b'" '
            b'xmlns:dc="' + DC_NS.encode() + b'" '
            b'Iptc4xmpExt:DigitalSourceType="http://cv.iptc.org/newscodes/'
            b'digitalsourcetype/trainedAlgorithmicMedia" '
            b'dc:format="application/pdf"/></rdf:RDF></x:xmpmeta>'
        )
        out = tmp_path / "out.pdf"
        _declare_onto(vector_pdf, out, packet)
        assert _declared(out) == EXPECTED
        with pikepdf.open(out) as pdf, pdf.open_metadata() as meta:
            assert meta["dc:format"] == "application/pdf"

    def test_takes_the_rdf_about_of_the_existing_packet(
        self, vector_pdf: Path, tmp_path: Path
    ) -> None:
        packet = (
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="' + RDF_NS.encode() + b'">'
            b'<rdf:Description rdf:about="uuid:7c3e" xmlns:dc="' + DC_NS.encode() + b'">'
            b'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">Deck</rdf:li></rdf:Alt></dc:title>'
            b"</rdf:Description></rdf:RDF></x:xmpmeta>"
        )
        out = tmp_path / "out.pdf"
        _declare_onto(vector_pdf, out, packet)
        assert _declared(out) == EXPECTED
        abouts = {
            d.get(f"{{{RDF_NS}}}about") for d in _packet(out).iter(f"{{{RDF_NS}}}Description")
        }
        assert abouts == {"uuid:7c3e"}

    @pytest.mark.parametrize(
        "wrap",
        [
            lambda rdf: rdf,
            lambda rdf: b'<x:xapmeta xmlns:x="adobe:ns:meta/">' + rdf + b"</x:xapmeta>",
            lambda rdf: (
                b"\n  " + b'<x:xmpmeta xmlns:x="adobe:ns:meta/">' + rdf + b"</x:xmpmeta>\x00\x00"
            ),
        ],
        ids=["bare rdf:RDF", "x:xapmeta", "padded"],
    )
    def test_keeps_packets_in_the_shapes_pikepdf_reads(
        self, vector_pdf: Path, tmp_path: Path, wrap
    ) -> None:
        rdf = (
            b'<rdf:RDF xmlns:rdf="' + RDF_NS.encode() + b'"><rdf:Description rdf:about="" '
            b'xmlns:dc="' + DC_NS.encode() + b'"><dc:title><rdf:Alt>'
            b'<rdf:li xml:lang="x-default">Deck</rdf:li></rdf:Alt></dc:title>'
            b"</rdf:Description></rdf:RDF>"
        )
        out = tmp_path / "out.pdf"
        _declare_onto(vector_pdf, out, wrap(rdf))
        assert _declared(out) == EXPECTED
        assert _title(out) == "Deck"

    @pytest.mark.parametrize(
        "packet",
        [b"<not xml", b'<x:xmpmeta xmlns:x="adobe:ns:meta/"/>'],
        ids=["malformed", "no rdf:RDF"],
    )
    def test_replaces_a_packet_it_cannot_use(
        self, vector_pdf: Path, tmp_path: Path, packet: bytes
    ) -> None:
        out = tmp_path / "out.pdf"
        _declare_onto(vector_pdf, out, packet)
        assert _declared(out) == EXPECTED

    def test_replaces_a_metadata_entry_that_is_not_a_stream(
        self, vector_pdf: Path, tmp_path: Path
    ) -> None:
        out = tmp_path / "out.pdf"
        with pikepdf.open(vector_pdf) as pdf:
            pdf.Root.Metadata = pikepdf.Dictionary()
            assert declare_ai_assets(pdf, ASSETS) == 2
            pdf.save(out)
        assert _declared(out) == EXPECTED

    def test_replaces_a_packet_with_a_dtd(self, vector_pdf: Path, tmp_path: Path) -> None:
        secret = tmp_path / "secret.txt"
        secret.write_text("leaked")
        packet = (
            b'<!DOCTYPE x [<!ENTITY e SYSTEM "file://' + str(secret).encode() + b'">]>'
            b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="' + RDF_NS.encode() + b'">'
            b'<rdf:Description rdf:about="" xmlns:dc="' + DC_NS.encode() + b'">'
            b'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">&e;</rdf:li></rdf:Alt></dc:title>'
            b"</rdf:Description></rdf:RDF></x:xmpmeta>"
        )
        out = tmp_path / "out.pdf"
        _declare_onto(vector_pdf, out, packet)
        assert _declared(out) == EXPECTED
        with pikepdf.open(out) as pdf:
            written = pdf.Root.Metadata.read_bytes()
        assert b"leaked" not in written
        assert b"&e;" not in written, "replaced, not written with a dangling entity"


class TestOptimizer:
    def test_off_by_default(self, vector_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        result = optimize_document(vector_pdf, out, Web())
        assert result.ai_assets_declared == 0 and result.ai_assets_skipped is None
        assert "ai-assets" not in result.timings
        assert _declared(out) is None

    def test_survives_the_web_profile_which_removes_metadata(
        self, gradient_pdf: Path, tmp_path: Path
    ) -> None:
        profile = Web(declare_srgb=True)
        assert profile.removal.remove_metadata
        out = tmp_path / "out.pdf"
        result = optimize_document(gradient_pdf, out, profile, ai_assets=ASSETS)
        assert result.ai_assets_declared == 2 and result.ai_assets_skipped is None
        assert result.images, "the image must have been recompressed"
        assert _declared(out) == EXPECTED
        assert len(_declaration(out)["intents"]) == 1, "the sRGB declaration is still there"

    def test_survives_minimal_file_size(self, vector_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        optimize_document(vector_pdf, out, MinimalFileSize(), ai_assets=ASSETS)
        assert _declared(out) == EXPECTED

    def test_a_failure_is_reported_and_the_file_still_delivered(
        self, vector_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(pdf, assets):
            raise RuntimeError("no room")

        monkeypatch.setattr("pdfdiet.optimizer.declare_ai_assets", boom)
        out = tmp_path / "out.pdf"
        result = optimize_document(vector_pdf, out, Web(declare_srgb=True), ai_assets=ASSETS)
        assert result.ai_assets_declared == 0
        assert result.ai_assets_skipped == "no room"
        assert len(_declaration(out)["intents"]) == 1


class TestDeclareOnly:
    def test_declares_and_leaves_images_alone(self, highdpi_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        result = declare_srgb(highdpi_pdf, out, ai_assets=ASSETS)
        assert result.ai_assets_declared == 2 and result.srgb_tagged
        assert _images(out) == _images(highdpi_pdf)
        assert _declared(out) == EXPECTED

    def test_repeated_runs_keep_one_declaration(self, vector_pdf: Path, tmp_path: Path) -> None:
        """Nothing prunes here, so the second run must replace the first."""
        once, twice = tmp_path / "1.pdf", tmp_path / "2.pdf"
        declare_srgb(vector_pdf, once, ai_assets=[ONE])
        declare_srgb(once, twice, ai_assets=ASSETS)
        assert _declared(twice) == EXPECTED


class TestCli:
    def test_flag_is_repeatable(self, vector_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        assert main([str(vector_pdf), str(out), "--srgb", *FLAGS]) == 0
        assert _declared(out) == EXPECTED

    def test_flag_is_allowed_with_srgb_only(self, highdpi_pdf: Path, tmp_path: Path) -> None:
        out = tmp_path / "out.pdf"
        assert main([str(highdpi_pdf), str(out), "--srgb-only", *FLAGS]) == 0
        assert _images(out) == _images(highdpi_pdf)
        assert _declared(out) == EXPECTED

    @pytest.mark.parametrize("mode", [["--srgb"], ["--srgb-only"]])
    def test_a_bad_record_exits_2_before_any_work(
        self, vector_pdf: Path, tmp_path: Path, capsys: pytest.CaptureFixture, mode: list[str]
    ) -> None:
        out = tmp_path / "out.pdf"
        assert main([str(vector_pdf), str(out), *mode, "--ai-asset", "a,0,x"]) == 2
        assert not out.exists()
        assert "--ai-asset" in capsys.readouterr().err

    def test_a_skipped_declaration_is_reported_on_stderr(
        self,
        vector_pdf: Path,
        tmp_path: Path,
        capsys: pytest.CaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def boom(pdf, assets):
            raise RuntimeError("no room")

        monkeypatch.setattr("pdfdiet.optimizer.declare_ai_assets", boom)
        out = tmp_path / "out.pdf"
        assert main([str(vector_pdf), str(out), "--srgb-only", *FLAGS[:2]]) == 0
        assert "pdf-diet: AI assets not declared: no room" in capsys.readouterr().err
