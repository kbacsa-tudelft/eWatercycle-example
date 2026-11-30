"""Oosterscheldekering geometry and operation from public documents, with source quotes.

Downloads the source documents into data/raw/structures/docs/, checks that every quote below
occurs in the document text (pdftotext; whitespace normalised, '…' splits fragments), and writes
structures.yaml. Values are only those stated in the sources; nothing is derived here.

Usage: python -m zeeland.ingest.structures
"""

import logging
import re
import subprocess
from pathlib import Path

import yaml

from zeeland.ingest.common import download_file, source_dir, write_source_md

log = logging.getLogger(__name__)

SOURCE = "structures"

DOCS = {
    "RWS84": "https://www.vliz.be/imisdocs/publications/ocrd/97/408897.pdf",
    "DEL12": "https://open.rijkswaterstaat.nl/publish/pages/118872/rol_van_stormvloedkering_voor_"
    "lange_termijn_veiligheid_en_functiebehoud_van_oosterschelde.pdf",
    "WL07": "https://repository.tudelft.nl/file/File_105b808f-f7dd-4baf-830b-d57387690fec",
    "RWS16": "https://open.rijkswaterstaat.nl/publish/pages/33567/de_stormvloedkering_in_de_"
    "oosterschelde.pdf",
    "WPNL": "https://nl.wikipedia.org/w/index.php?title=Oosterscheldekering&action=raw",
}

# (key, value, unit, source, quote). Quotes copied from the source documents.
VALUES = [
    ("gates_hammen", 15, "count", "RWS84", "15 in de Hammen"),
    ("gates_schaar", 16, "count", "RWS84", "16 in de Schaar van Roggenplaat"),
    ("gates_roompot", 31, "count", "RWS84", "31 in de Roompot"),
    ("gates_total", 62, "count", "RWS16", "waartussen de 62 stalen schuiven"),
    ("piers_total", 65, "count", "RWS16", "totaal 65 geprefabriceerde betonnen pijlers"),
    ("pier_spacing", 45.0, "m", "DEL12", "De pijlers staan h.o.h. 45 m"),
    ("pier_thickness", 5.50, "m", "RWS84", "de dikte van een pijler … 5,50 m bedraagt"),
    ("opening_width", 39.5, "m", "DEL12", "netto openingsbreedte ca 39,5 m"),
    ("sill_level_min", -10.5, "m NAP", "DEL12", "NAP -4,50 m tot NAP -10,50 m"),
    ("sill_level_max", -4.5, "m NAP", "DEL12", "NAP -4,50 m tot NAP -10,50 m"),
    ("sill_level_roompot_22", -9.5, "m NAP", "WL07", "dorpelbalkligging NAP -9,5 m"),
    ("upper_beam_bottom_roompot_schaar", 1.0, "m NAP", "DEL12", "tussen NAP +1 m en NAP + 5,80 m"),
    ("upper_beam_bottom_hammen", 0.8, "m NAP", "DEL12", "tussen NAP +0,80 m en NAP +5,60 m"),
    ("gate_bottom_when_open", 1.20, "m NAP", "RWS84", "N.A.P. + 1,20 m"),
    (
        "gross_flow_area_below_nap",
        17550,
        "m2",
        "DEL12",
        "De bruto doorsnede in het hart van de kering bedraagt 17.550 m2 onder NAP",
    ),
    (
        "gross_flow_area_below_nap_alt",
        17900,
        "m2",
        "WL07",
        "bruto doorstroomopening van ca. 17.900 m2 beneden de NAP-lijn",
    ),
    ("discharge_coefficient_all_open", 0.92, "-", "WL07", "ingeschat op 0,92"),
    ("closure_level_roompot_buiten", 3.00, "m NAP", "DEL12", "Roompot Buiten NAP + 3,00 m"),
    ("closure_2018_01_03", 3.10, "m NAP at Roompot Buiten", "WPNL", "3 januari 2018}} |3,10"),
    ("closure_2020_02_10", 3.05, "m NAP at Roompot Buiten", "WPNL", "10 februari 2020}} |3,05"),
    ("closure_2022_01_31", 3.24, "m NAP at Roompot Buiten", "WPNL", "31 januari 2022}} |3,24"),
    ("closure_2022_02_21", 3.11, "m NAP at Roompot Buiten", "WPNL", "21 februari 2022}} |3,11"),
]

NOTES = [
    "Per-opening sill levels are not published in these sources; only the range and Roompot 22.",
    "Gross flow area differs between DEL12 (17,550 m2) and WL07 (17,900 m2); WL07's discharge "
    "coefficient 0.92 refers to its 17,900 m2.",
    "Storm closures 2018-2023 from Wikipedia NL plus RWS news (Storm Pia, 21 Dec 2023, not in "
    "WPNL table at retrieval); the authoritative list is in the RWS stormvloedrapporten.",
    "Philipsdam, Oesterdam, Volkerakdam: no tidal exchange with the Oosterschelde; Grevelingen "
    "tide-free since 1971 (Brouwersdam). Not represented as model structures.",
]


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


def doc_text(path: Path) -> str:
    if path.suffix == ".pdf":
        out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, check=True)
        return _normalise(out.stdout.decode("utf-8", errors="replace"))
    return _normalise(path.read_text(errors="replace"))


def quote_found(quote: str, text: str) -> bool:
    return all(_normalise(part).strip() in text for part in quote.split("…") if part.strip())


def ingest() -> None:
    out = source_dir(SOURCE)
    docs_dir = out / "docs"
    docs_dir.mkdir(exist_ok=True)
    texts = {}
    for key, url in DOCS.items():
        suffix = ".txt" if key == "WPNL" else ".pdf"
        path = download_file(
            url, docs_dir / f"{key}{suffix}", headers={"User-Agent": "zeeland-tides"}
        )
        texts[key] = doc_text(path)

    records, unverified = {}, []
    for key, value, unit, src, quote in VALUES:
        ok = quote_found(quote, texts[src])
        if not ok:
            unverified.append(key)
            log.warning("quote not found for %s in %s: %r", key, src, quote)
        records[key] = {
            "value": value,
            "unit": unit,
            "source": src,
            "quote": quote,
            "quote_verified": ok,
        }
    data = {"oosterscheldekering": records, "sources": DOCS, "notes": NOTES}
    (out / "structures.yaml").write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    log.info("%d values, %d quotes not verified: %s", len(records), len(unverified), unverified)

    write_source_md(
        out,
        title="Oosterscheldekering geometry and operation",
        origin="Public RWS / Deltares / WL documents and Wikipedia NL (see `structures.yaml` "
        "`sources` and `docs/`)",
        licence="Public documents; values cited, documents stored for provenance only",
        citation="See per-value `source` keys in `structures.yaml`",
        units="m, m2, m NAP, counts (per value)",
        datum="NAP",
        time_zone="n/a",
        notes="Every value carries a quote and `quote_verified` (quote found in the downloaded "
        "document text). Coordinates of the three channel sections are not in these sources: "
        "digitise from geodata in Phase 4.",
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest()


if __name__ == "__main__":
    main()
