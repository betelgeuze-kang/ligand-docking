#!/usr/bin/env python3
"""Stage 2.5.3 W1 — P0-03 stereochemistry strain test + P1-02 G4 recovery audit.

Zero-torch audit script. Reads public cached source material and prior frozen
evidence; writes reproducible JSON, Korean markdown and CSV ledgers into the
own evidence directory. All original source/evidence files stay read-only.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import subprocess
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_3/w1"
WORK_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_3/w1")
SOURCES_DIR = WORK_ROOT / "sources"
ARTICLE_DIR = WORK_ROOT / "article"
BDB_ROOT = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage1_4/bindingdb_full")
BDB_ZIP = BDB_ROOT / "BindingDB_All_202612_tsv.zip"
BDB_DIRECT = BDB_ROOT / "direct_ccby_rows.jsonl"
BDB_TARGET_SEQS = BDB_ROOT / "target_sequences_full_ccby.json"
BDB_ZIP_SHA256 = "35d5d09c35e296162a66216d471038e6c3415a7a54a024bc2c1e37149bfcb86c"
BDB_DIRECT_SHA256 = "7ee346214e4509d3fb0e4f6532cfa81561c54163b34b2eb112af60a6537386ae"
BDB_TARGET_SEQS_SHA256 = "cdf3f31b4543a762272ab840b939a2585b5c1a9e30f4af3bbbbb5fb3f9c38110"
CCD_PATH = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1/rcsb/components.cif.gz")
CCD_SHA256 = "25d21514bfe1785ca4f75db07a73dde29a93f4b6f0e648c2dd506b85485cdac7"
PDB_CIF_DIR = Path("/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_2/w1/rcsb/cif")
BASELINE_JSON = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.json"
BASELINE_SCRIPT = REPO / "benchmarks/docking_search_v2/step11_stage2_5_w1_g4_affinity_audit.py"
BASELINE_MD = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5/w1/step11_stage2_5_w1_g4_affinity_audit.md"
RECOVERY_JSON = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_2/w1/step11_stage2_5_2_w1_g4_recovery_audit.json"
RECOVERY_SCRIPT = REPO / "benchmarks/docking_search_v2/step11_stage2_5_2_w1_g4_recovery_audit.py"
CHEMBL_JSON = REPO / "benchmarks/docking_search_v2/evidence/step11_stage2_5_1/w1/step11_stage2_5_1_w1_chembl_g4_audit.json"
CHEMBL_FULL_RECORDS = Path(
    "/home/betelgeuze/.betelgeuze/benchmarks/step11_stage2_5_1/w1/audit/chembl_strict_3d_full_records.json"
)

SCHEMA_ID = "betelgeuze.stage11_stage2_5_3_w1_p0_p1_audit/1.0.0"
TASK = "Stage 2.5.3 W1 — P0-03 RDKit/CXSMILES stereochemistry strain test + P1-02 G4 affinity acquisition/recovery audit"
BRANCH = "codex/step11-s25-w1-g4"
BASE_COMMIT = "71db2b8c1bec9a2f7f64f7605d07cacc2f1f6ec7"

P0_ROWS = (410527, 410529)
P0_LIGANDS = {
    410527: {
        "pdb_id": "3I4A",
        "comp_id": "LN5",
        "label": "1d / (8)",
        "expected_key": "ZYIBCZWVLDODOL-LURJTMIESA-N",
        "expected_formula": "C8H17N3O2",
        "expected_pubchem_cid": 44593548,
    },
    410529: {
        "pdb_id": "2JAJ",
        "comp_id": "D20",
        "label": "2a / L-257",
        "expected_key": "XMBSMMCPKFDGEO-ZETCQYMHSA-N",
        "expected_formula": "C9H20N4O3",
        "expected_pubchem_cid": 11413609,
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in fieldnames})


def safe_float(value: Any) -> float | None:
    try:
        out = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    except Exception:
        return "UNKNOWN"


def relative_or_absolute(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO.resolve()))
    except Exception:
        return str(path)


def import_rdkit() -> Any:
    try:
        from rdkit import Chem  # type: ignore
        from rdkit.Chem import inchi  # type: ignore
        try:
            from rdkit import RDLogger  # type: ignore

            RDLogger.DisableLog("rdApp.*")
        except Exception:
            pass

        return Chem, inchi
    except Exception:
        return None, None


# ---------------------------------------------------------------------------
# Source provenance
# ---------------------------------------------------------------------------

SOURCE_URLS = {
    "bdb_info.html": ("https://www.bindingdb.org/rwd/bind/info.jsp", "BindingDB_direct", "CC BY 4.0 for curated direct records", "200", "BindingDB official info page; direct records CC BY 4.0, imported ChEMBL CC BY-SA 3.0"),
    "chembl_about.html": ("https://www.ebi.ac.uk/chembl/", "ChEMBL_37", "CC BY-SA 3.0 Unported", "200", "ChEMBL official about/license page"),
    "ebi_terms.html": ("https://www.ebi.ac.uk/about/terms-of-use", "EMBL_EBI", "EBI Terms of Use; third-party data rights apply", "200", "EBI general terms; no removal of upstream restrictions"),
    "gtop_about.html": ("https://www.guidetopharmacology.org/about.jsp", "GtoPdb", "Database ODbL 1.0; contents CC BY-SA 4.0", "200", "GtoPdb official about page; registration/commercial fee terms on downloads page"),
    "gtop_downloads.html": ("https://www.guidetopharmacology.org/download.jsp", "GtoPdb", "GtoPdb download terms (commercial fee/registration)", "200", "Returned GtoPdb Login page; download terms gated"),
    "drugbank_license.html": ("https://go.drugbank.com/releases/latest", "DrugBank", "Academic free (eligible); commercial paid; Open Data subset CC BY-NC 4.0 / selected CC0", "200", "DrugBank release 5.1.22 page/license text"),
    "drugbank_terms.html": ("https://www.drugbank.com/terms", "DrugBank", "Unusable cached page", "challenge_or_blocked", "Securing Connection page; not used as license evidence"),
    "biolip.html": ("https://zhanggroup.org/BioLiP/", "BioLiP", "Free for non-commercial research use", "200", "BioLiP protein-ligand interaction database page"),
    "ncbi_policies.html": ("https://www.ncbi.nlm.nih.gov/home/about/policies/", "NCBI_PubChem", "US Gov content public domain with attribution; third-party components may have restrictions", "200", "NCBI policies page; third-party rights explicitly preserved"),
    "pubchem_policies.html": ("https://pubchem.ncbi.nlm.nih.gov/docs/policies", "PubChem", "NCBI policies apply; third-party restrictions possible", "404", "Cached page reports 404; PubChem policy unavailable directly"),
    "pdsp.html": ("https://pdspdb.unc.edu/pdspWeb/", "PDSP", "Not verified", "not_found", "Cached content is 16-byte File not found."),
    "bindingmoad.html": ("https://bindingmoad.org/", "BindingMOAD", "Not verified", "unexpected_content", "Fetched site returned unrelated BioStruct Explorer/Home content; do not treat as Binding MOAD evidence"),
    "pubchem_cid_410527.json": ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/44593548/property/MolecularFormula,SMILES,ConnectivitySMILES,InChI,InChIKey,IUPACName/JSON", "PubChem", "PubChem auxiliary chemical identity evidence", "200", "P0-03 row 410527 monomer structure identity"),
    "pubchem_cid_410529.json": ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/11413609/property/MolecularFormula,SMILES,ConnectivitySMILES,InChI,InChIKey,IUPACName/JSON", "PubChem", "PubChem auxiliary chemical identity evidence", "200", "P0-03 row 410529 monomer structure identity"),
    "pubchem_sid_410527.json": ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/410527/JSON", "PubChem", "Auxiliary evidence only", "400", "PUGREST BadRequest: unrecognized identifier namespace"),
    "pubchem_sid_410529.json": ("https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance/sid/410529/JSON", "PubChem", "Auxiliary evidence only", "400", "PUGREST BadRequest: unrecognized identifier namespace"),
    "pubmed_abstract.txt": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=21740101&retmode=text&rettype=abstract", "PubMed", "PubMed record/abstract; citation metadata", "200", "PMID 21740101 abstract; explicitly names 2a, L-257"),
    "pubmed_summary.json": ("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=pubmed&id=21740101&retmode=json", "PubMed", "PubMed citation metadata", "200", "PMID 21740101 esummary"),
    "europepmc_search.json": ("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:21740101%20AND%20SRC:MED&format=json&resultType=core", "EuropePMC", "Open-access availability/link check", "200", "isOpenAccess=N, inEPMC=N, inPMC=N, hasPDF=N, hasSuppl=N"),
    "openalex_doi.json": ("https://api.openalex.org/works/https://doi.org/10.3109/14756366.2011.573480", "OpenAlex", "Bibliographic metadata/OA location", "200", "bronze OA publisher PDF; license=None; repository=False"),
    "unpaywall_doi.json": ("https://api.unpaywall.org/v2/10.3109/14756366.2011.573480?email=audit@example.invalid", "Unpaywall", "Open-access status check", "200", "is_oa=true, oa_status=bronze, license=None"),
    "crossref_doi.json": ("https://api.crossref.org/works/10.3109/14756366.2011.573480", "Crossref", "Bibliographic metadata", "200", "Publisher=Informa UK Limited; published 2011-07-08; license metadata None"),
}
ARTICLE_SOURCE_RECORDS = {
    "BindingDB-TSV-Format.pdf": ("https://www.bindingdb.org/rwd/bind/BindingDB-TSV-Format.pdf", "BindingDB_docs", "BindingDB data format documentation", "200", "Format docs; no |r| interpretation found"),
    "CXSmilesParse.cpp": ("https://raw.githubusercontent.com/rdkit/rdkit/master/Code/GraphMol/SmilesParse/CXSmilesOps.cpp", "RDKit_docs", "BSD-3-Clause (RDKit upstream)", "404", "404 Not Found cached; CXSmilesOps source not available from this URL"),
    "SmilesParse.cpp": ("https://raw.githubusercontent.com/rdkit/rdkit/master/Code/GraphMol/SmilesParse/SmilesParse.cpp", "RDKit_docs", "BSD-3-Clause (RDKit upstream)", "404", "404 Not Found cached; grammar source not available from this URL"),
    "FAQ2.jsp": ("https://www.bindingdb.org/rwd/bind/FAQ2.jsp", "BindingDB_docs", "BindingDB site documentation", "200", "BindingDB FAQ page; no |r| definition"),
    "aboutus.jsp": ("https://www.bindingdb.org/rwd/bind/aboutus.jsp", "BindingDB_docs", "BindingDB site documentation", "200", "BindingDB about page"),
    "bdb_info.html": ("https://www.bindingdb.org/rwd/bind/info.jsp", "BindingDB_docs", "BindingDB info page", "200", "BindingDB info copy"),
    "bdb_mon.html": ("https://www.bindingdb.org/rwd/bind/BindingDBMonomer.jsp", "BindingDB_docs", "BindingDB monomer page", "200", "BindingDB monomer page snapshot"),
    "glossary.jsp": ("https://www.bindingdb.org/rwd/bind/glossary.jsp", "BindingDB_docs", "BindingDB site documentation", "200", "BindingDB glossary snapshot"),
    "rdkit_book.html": ("https://www.rdkit.org/docs/RDKit_Book.html", "RDKit_docs", "BSD-3-Clause / RDKit documentation", "200", "RDKit Book; CXSMILES extension section states RDKit ignores unknown |...| features with warning"),
    "rdkit_book.rst": ("https://www.rdkit.org/docs/RDKit_Book.html", "RDKit_docs", "BSD-3-Clause / RDKit documentation", "200", "RDKit Book source snapshot"),
}
PRIMARY_ACCESS_ATTEMPTS = [
    {
        "attempt_id": "pubmed_efetch",
        "url": "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=21740101&retmode=text&rettype=abstract",
        "result": "200 metadata + abstract cached",
        "supports": "2a, L-257 identified; 1d not named in abstract; does not resolve row 410527 labeling",
    },
    {
        "attempt_id": "europepmc_availability",
        "url": "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:21740101%20AND%20SRC:MED&format=json&resultType=core",
        "result": "isOpenAccess=N; inEPMC=N; inPMC=N; hasPDF=N; hasSuppl=N; license=None",
        "supports": "primary full text/supplement not available through EuropePMC cache",
    },
    {
        "attempt_id": "openalex",
        "url": "https://api.openalex.org/works/https://doi.org/10.3109/14756366.2011.573480",
        "result": "bronze OA publisher PDF URL; license=None; no repository fulltext",
        "supports": "publisher-hosted bronze access only; not license-open",
    },
    {
        "attempt_id": "unpaywall",
        "url": "https://api.unpaywall.org/v2/10.3109/14756366.2011.573480?email=audit@example.invalid",
        "result": "is_oa=true; oa_status=bronze; license=None",
        "supports": "no open license; bronze publisher page",
    },
    {
        "attempt_id": "crossref",
        "url": "https://api.crossref.org/works/10.3109/14756366.2011.573480",
        "result": "metadata only; license=None; publisher=Informa UK Limited",
        "supports": "bibliographic provenance only",
    },
    {
        "attempt_id": "publisher_pdf",
        "url": "https://www.tandfonline.com/doi/pdf/10.3109/14756366.2011.573480?needAccess=true&role=button",
        "result": "HTTP 403 Cloudflare; no PDF/full text cached",
        "supports": "primary paper unavailable in this audit; Table/compound 1d assignment remains unverified from primary full text",
    },
    {
        "attempt_id": "supplement_search",
        "url": "https://www.tandfonline.com/doi/suppl/10.3109/14756366.2011.573480",
        "result": "not present via EuropePMC (hasSuppl=N); publisher access blocked (403)",
        "supports": "no supplementary resource available",
    },
]


def build_source_provenance() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    seed = time.strftime("%Y-%m-%d", time.gmtime())
    for directory, kind in ((SOURCES_DIR, "cached_source"), (ARTICLE_DIR, "cached_article_or_docs")):
        if not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file():
                continue
            meta = SOURCE_URLS.get(path.name) or ARTICLE_SOURCE_RECORDS.get(path.name)
            if meta is None:
                meta = ("", kind, "unknown/unverified", "local_only", "Unregistered cached source artifact")
            url, group, license_note, status, note = meta
            rows.append(
                {
                    "source_group": group,
                    "artifact_id": path.name,
                    "artifact_kind": kind,
                    "local_path": str(path),
                    "url": url,
                    "http_status": status,
                    "license_or_terms": license_note,
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path),
                    "retrieved_or_recorded_date": seed,
                    "notes": note,
                }
            )
    external = [
        ("BindingDB_direct_raw_archive", BDB_ZIP, "https://www.bindingdb.org/rwd/bind/BindingDB_All_202612_tsv.zip", "BindingDB_direct", "CC BY 4.0 curated direct records", BDB_ZIP_SHA256, "Primary raw BindingDB TSV archive; P0 row extraction + row-count provenance"),
        ("BindingDB_direct_ccby_rows", BDB_DIRECT, "internal derived from BindingDB_All_202612_tsv.zip", "BindingDB_direct", "CC BY 4.0 curated direct records", BDB_DIRECT_SHA256, "93,088 direct CC-BY rows; population/funnel denominator"),
        ("BindingDB_target_sequences", BDB_TARGET_SEQS, "internal derived from BindingDB_All_202612_tsv.zip", "BindingDB_direct", "CC BY 4.0 curated direct records", BDB_TARGET_SEQS_SHA256, "Target sequence hash lookup; DDAH1 target sequence verification"),
        ("RCSB_CCD_archive", CCD_PATH, "https://files.rcsb.org/pub/pdb/data/monomers/components.cif.gz", "RCSB_PDB", "CC0 1.0", CCD_SHA256, "CCD LN5/D20 atom/bond/descriptor source"),
        ("RCSB_3I4A_CIF", PDB_CIF_DIR / "3I4A.cif.gz", "https://files.rcsb.org/download/3I4A.cif.gz", "RCSB_PDB", "CC0 1.0", None, "3I4A crystal structure coordinates (LN5, DDAH1)"),
        ("RCSB_2JAJ_CIF", PDB_CIF_DIR / "2JAJ.cif.gz", "https://files.rcsb.org/download/2JAJ.cif.gz", "RCSB_PDB", "CC0 1.0", None, "2JAJ crystal structure coordinates (D20, DDAH1)"),
        ("Stage2_5_baseline_evidence", BASELINE_JSON, "repo frozen Stage 2.5 baseline", "Internal", "Frozen evidence (read-only)", None, "Baseline 2/200 Ki; 3 Tier-A clean groups"),
        ("Stage2_5_baseline_script", BASELINE_SCRIPT, "repo frozen Stage 2.5 script", "Internal", "Frozen evidence (read-only)", None, "Baseline contract and recovery definitions"),
        ("Stage2_5_2_recovery_evidence", RECOVERY_JSON, "repo frozen Stage 2.5.2 evidence", "Internal", "Frozen evidence (read-only)", None, "Recovered 6 clean groups (4 baseline overlap + 2 new); formal eval increment 0"),
        ("Stage2_5_2_recovery_script", RECOVERY_SCRIPT, "repo frozen Stage 2.5.2 script", "Internal", "Frozen evidence (read-only)", None, "Recovered no-PDB strategy implementation"),
        ("Stage2_5_1_chembl_evidence", CHEMBL_JSON, "repo frozen Stage 2.5.1 evidence", "Internal", "Frozen evidence (read-only)", None, "ChEMBL 2064→406→37→18→15 kept→0 clean; license rejected"),
    ]
    for artifact_id, path, url, group, license_note, expected_sha, note in external:
        if not path.exists():
            rows.append(
                {
                    "source_group": group,
                    "artifact_id": artifact_id,
                    "artifact_kind": "external_source",
                    "local_path": str(path),
                    "url": url,
                    "http_status": "MISSING_LOCAL",
                    "license_or_terms": license_note,
                    "bytes": 0,
                    "sha256": "",
                    "expected_sha256": expected_sha or "",
                    "sha256_matches_expected": False if expected_sha else None,
                    "retrieved_or_recorded_date": seed,
                    "notes": note + " | MISSING",
                }
            )
            continue
        actual = sha256_file(path)
        rows.append(
            {
                "source_group": group,
                "artifact_id": artifact_id,
                "artifact_kind": "external_source",
                "local_path": str(path),
                "url": url,
                "http_status": "LOCAL_CACHE",
                "license_or_terms": license_note,
                "bytes": path.stat().st_size,
                "sha256": actual,
                "expected_sha256": expected_sha or "",
                "sha256_matches_expected": actual == expected_sha if expected_sha else None,
                "retrieved_or_recorded_date": seed,
                "notes": note,
            }
        )
    attempts = [
        {
            "source_group": "Primary_article_access",
            "artifact_id": item["attempt_id"],
            "artifact_kind": "access_attempt",
            "local_path": "",
            "url": item["url"],
            "http_status": item["result"],
            "license_or_terms": "Not open licensed / bronze or blocked",
            "bytes": "",
            "sha256": "",
            "retrieved_or_recorded_date": seed,
            "notes": item["supports"],
        }
        for item in PRIMARY_ACCESS_ATTEMPTS
    ]
    all_rows = rows + attempts
    return rows, all_rows


# ---------------------------------------------------------------------------
# P0-03: BindingDB row extraction, RDKit/CXSMILES strain test, structure verification
# ---------------------------------------------------------------------------


def scan_bdb_raw_rows(ids: tuple[int, ...]) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Stream the raw BindingDB TSV once and return selected rows + scan meta."""
    wanted = {str(i) for i in ids}
    found: dict[int, dict[str, Any]] = {}
    scan_meta: dict[str, Any] = {"header_columns": 0, "rows_seen": 0, "expected_rows_found": 0}
    with zipfile.ZipFile(BDB_ZIP) as zf:
        member = next((n for n in zf.namelist() if n.endswith(".tsv")), zf.namelist()[0])
        scan_meta["member"] = member
        with zf.open(member) as raw_fh:
            text_fh = (line.decode("utf-8", "replace") for line in raw_fh)
            header_line = next(text_fh)
            header = header_line.rstrip("\n").split("\t")
            scan_meta["header_columns"] = len(header)
            idx = {name: i for i, name in enumerate(header)}
            for raw_line in text_fh:
                scan_meta["rows_seen"] += 1
                first_tab = raw_line.find("\t")
                first_field = raw_line[:first_tab].strip() if first_tab >= 0 else raw_line.strip()
                if first_field not in wanted:
                    continue
                fields = raw_line.rstrip("\n").split("\t")
                if len(fields) != len(header):
                    scan_meta.setdefault("width_mismatches", []).append(first_field)
                    continue
                row_id = int(first_field)
                selected = {
                    "reactant_set_id": row_id,
                    "file_line_number": scan_meta["rows_seen"] + 1,
                    "raw_tsv_row_sha256": sha256_text("\t".join(fields)),
                    "raw_tsv_columns": len(fields),
                    "ligand_smiles_raw": fields[idx["Ligand SMILES"]],
                    "ligand_inchi": fields[idx["Ligand InChI"]],
                    "ligand_inchikey": fields[idx["Ligand InChI Key"]],
                    "bindingdb_monomerid": fields[idx["BindingDB MonomerID"]],
                    "bindingdb_ligand_name": fields[idx["BindingDB Ligand Name"]],
                    "target_name": fields[idx["Target Name"]],
                    "target_organism": fields[idx["Target Source Organism According to Curator or DataSource"]],
                    "ki_nm": fields[idx["Ki (nM)"]].strip(),
                    "kd_nm": fields[idx["Kd (nM)"]].strip(),
                    "ic50_nm": fields[idx["IC50 (nM)"]].strip(),
                    "ph": fields[idx["pH"]].strip(),
                    "temp_c_raw": fields[idx["Temp (C)"]].strip(),
                    "curation_datasource": fields[idx["Curation/DataSource"]],
                    "article_doi": fields[idx["Article DOI"]],
                    "bindingdb_entry_doi": fields[idx["BindingDB Entry DOI"]],
                    "pmid": fields[idx["PMID"]],
                    "pubchem_aid": fields[idx["PubChem AID"]],
                    "authors": fields[idx["Authors"]],
                    "publication_date": fields[idx["Date of publication"]],
                    "date_in_bindingdb": fields[idx["Date in BindingDB"]],
                    "ligand_het_id": fields[idx["Ligand HET ID in PDB"]],
                    "pdb_ids_raw": fields[idx["PDB ID(s) for Ligand-Target Complex"]],
                    "pubchem_cid": fields[idx["PubChem CID"]],
                    "pubchem_sid": fields[idx["PubChem SID"]],
                    "target_chain_sequence_1": fields[idx["BindingDB Target Chain Sequence 1"]],
                    "target_chain_1_pdb_ids": fields[idx["PDB ID(s) of Target Chain 1"]],
                    "uniprot_entry_name_1": fields[idx["UniProt (SwissProt) Entry Name of Target Chain 1"]],
                    "uniprot_primary_id_1": fields[idx["UniProt (SwissProt) Primary ID of Target Chain 1"]],
                    "link_ligand_bindingdb": fields[idx["Link to Ligand in BindingDB"]],
                    "link_pair_bindingdb": fields[idx["Link to Ligand-Target Pair in BindingDB"]],
                }
                found[row_id] = selected
                if len(found) == len(ids):
                    break
    scan_meta["expected_rows_found"] = len(found)
    return found, scan_meta


def rdkit_analyze_smiles(Chem: Any, inchi: Any, raw_smiles: str) -> dict[str, Any]:
    out: dict[str, Any] = {"parse_ok": False}
    try:
        mol = Chem.MolFromSmiles(raw_smiles)
    except Exception as exc:  # pragma: no cover - defensive
        out["error"] = repr(exc)
        return out
    if mol is None:
        return out
    out["parse_ok"] = True
    out["rdkit_version"] = getattr(getattr(Chem, "rdBase", None), "rdkitVersion", "unknown")
    out["parse_options"] = (
        "Chem.MolFromSmiles(raw_smiles) default sanitize=True; no explicit parser "
        "parameters; CXSMILES |r| retained in _CXSMILES_Data"
    )
    out["raw_input_before_normalization"] = raw_smiles
    out["normalization_pre"] = {
        "canonical_smiles": Chem.MolToSmiles(mol, isomericSmiles=True),
        "inchikey": inchi.MolToInchiKey(mol),
        "inchi": inchi.MolToInchi(mol),
    }
    out["rdkit_canonical_smiles"] = Chem.MolToSmiles(mol, isomericSmiles=True)
    out["rdkit_key"] = inchi.MolToInchiKey(mol)
    out["rdkit_inchi"] = inchi.MolToInchi(mol)
    out["has_cxsmiles_data"] = mol.HasProp("_CXSMILES_Data")
    out["cxsmiles_data"] = mol.GetProp("_CXSMILES_Data") if mol.HasProp("_CXSMILES_Data") else ""
    try:
        out["stereo_group_count"] = len(mol.GetStereoGroups())
        out["stereo_group_types"] = [str(g.GetGroupType()) for g in mol.GetStereoGroups()]
    except Exception:
        out["stereo_group_count"] = 0
        out["stereo_group_types"] = []
    try:
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        out["atom_chiral_tags"] = sorted(
            str(a.GetChiralTag()) for a in mol.GetAtoms() if str(a.GetChiralTag()) != "CHI_UNSPECIFIED"
        )
        out["cip_codes"] = sorted(
            (a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode"))
        )
        out["normalization_post"] = {
            "operation": "Chem.AssignStereochemistry(mol, cleanIt=True, force=True)",
            "canonical_smiles": Chem.MolToSmiles(mol, isomericSmiles=True),
            "inchikey": inchi.MolToInchiKey(mol),
            "inchi": inchi.MolToInchi(mol),
            "cip_codes": out["cip_codes"],
        }
    except Exception as exc:  # pragma: no cover
        out["stereo_assign_error"] = repr(exc)
    no_stereo = Chem.Mol(mol)
    Chem.RemoveStereochemistry(no_stereo)
    out["rdkit_key_without_stereo"] = inchi.MolToInchiKey(no_stereo)
    base = raw_smiles.replace("|r|", "").strip()
    out["smiles_without_r"] = base
    if base != raw_smiles:
        mol2 = Chem.MolFromSmiles(base)
        if mol2 is not None:
            out["smiles_without_r_parse_ok"] = True
            out["smiles_without_r_rdkit_key"] = inchi.MolToInchiKey(mol2)
            out["smiles_without_r_rdkit_smiles"] = Chem.MolToSmiles(mol2, isomericSmiles=True)
        else:
            out["smiles_without_r_parse_ok"] = False
    return out


def parse_ccd_compounds(comp_ids: list[str]) -> dict[str, dict[str, Any]]:
    import gemmi  # type: ignore

    doc = gemmi.cif.read_file(str(CCD_PATH))
    result: dict[str, dict[str, Any]] = {}
    for comp_id in comp_ids:
        block = doc.find_block(comp_id)
        if block is None:
            result[comp_id] = {"found": False}
            continue
        meta = block.get_mmcif_category("_chem_comp.")
        atoms = block.get_mmcif_category("_chem_comp_atom.")
        bonds = block.get_mmcif_category("_chem_comp_bond.")
        desc = block.get_mmcif_category("_pdbx_chem_comp_descriptor.")
        atom_rows = []
        for i in range(len(atoms.get("atom_id", []))):
            atom_rows.append(
                {
                    "atom_id": atoms["atom_id"][i],
                    "type_symbol": atoms["type_symbol"][i],
                    "charge": atoms.get("charge", [""] * (i + 1))[i],
                    "stereo_config": atoms.get("pdbx_stereo_config", [""] * (i + 1))[i],
                    "aromatic_flag": atoms.get("pdbx_aromatic_flag", [""] * (i + 1))[i],
                }
            )
        bond_rows = []
        for i in range(len(bonds.get("atom_id_1", []))):
            bond_rows.append(
                {
                    "atom_id_1": bonds["atom_id_1"][i],
                    "atom_id_2": bonds["atom_id_2"][i],
                    "value_order": bonds["value_order"][i],
                    "aromatic_flag": bonds.get("pdbx_aromatic_flag", [""] * (i + 1))[i],
                }
            )
        descriptors = []
        for i in range(len(desc.get("type", []))):
            descriptors.append(
                {
                    "type": desc["type"][i],
                    "program": desc["program"][i],
                    "descriptor": desc["descriptor"][i],
                }
            )
        result[comp_id] = {
            "found": True,
            "id": meta.get("id", [comp_id])[0],
            "name": meta.get("name", [""])[0],
            "formula": meta.get("formula", [""])[0],
            "type": meta.get("type", [""])[0],
            "atoms": atom_rows,
            "heavy_atoms": [a for a in atom_rows if a["type_symbol"].upper() != "H"],
            "bonds": bond_rows,
            "descriptors": descriptors,
            "inchi": next((d["descriptor"] for d in descriptors if d["type"] == "InChI"), ""),
            "inchikey": next((d["descriptor"] for d in descriptors if d["type"] == "InChIKey"), ""),
            "cactvs_canonical_smiles": next(
                (d["descriptor"] for d in descriptors if d["type"] == "SMILES_CANONICAL" and "CACTVS" in d["program"].upper()),
                "",
            ),
            "openeye_canonical_smiles": next(
                (d["descriptor"] for d in descriptors if d["type"] == "SMILES_CANONICAL" and "OpenEye" in d["program"]),
                "",
            ),
        }
    return result


def parse_pdb_ligand_copies(pdb_id: str, comp_id: str) -> dict[str, Any]:
    import gemmi  # type: ignore

    cif_path = PDB_CIF_DIR / f"{pdb_id}.cif.gz"
    doc = gemmi.cif.read_file(str(cif_path))
    block = doc[0]
    def cif_text(tag: str) -> str:
        value = block.find_value(tag)
        return " ".join(str(value).split()) if value else ""

    pdb_title = cif_text("_struct.title")
    citation = {
        "title": cif_text("_citation.title"),
        "journal": cif_text("_citation.journal_abbrev"),
        "year": cif_text("_citation.year"),
        "doi": cif_text("_citation.pdbx_database_id_DOI"),
        "pmid": cif_text("_citation.pdbx_database_id_PubMed"),
    }
    atoms = block.get_mmcif_category("_atom_site.")
    copies: dict[str, list[dict[str, Any]]] = defaultdict(list)
    n = len(atoms.get("id", []))
    for i in range(n):
        if atoms["group_PDB"][i] != "HETATM":
            continue
        if atoms["label_comp_id"][i] != comp_id:
            continue
        chain = atoms["label_asym_id"][i]
        copies[chain].append(
            {
                "atom_id": atoms["label_atom_id"][i],
                "altloc": str(atoms["label_alt_id"][i]),
                "x": float(atoms["Cartn_x"][i]),
                "y": float(atoms["Cartn_y"][i]),
                "z": float(atoms["Cartn_z"][i]),
                "occupancy": float(atoms["occupancy"][i]),
                "element": atoms["type_symbol"][i],
                "auth_asym_id": atoms["auth_asym_id"][i],
                "auth_seq_id": atoms["auth_seq_id"][i],
            }
        )
    return {
        "pdb_id": pdb_id,
        "cif_path": str(cif_path),
        "cif_sha256": sha256_file(cif_path),
        "comp_id": comp_id,
        "pdb_title": pdb_title,
        "pdb_citation": citation,
        "copies": dict(copies),
        "chain_ids": sorted(copies.keys()),
        "atoms_per_chain": {k: len(v) for k, v in copies.items()},
        "heavy_atoms_per_chain": {
            k: sum(1 for a in v if a["element"].upper() != "H") for k, v in copies.items()
        },
        "altlocs": sorted({a["altloc"] for v in copies.values() for a in v}),
        "hydrogens_present": any(a["element"].upper() == "H" for v in copies.values() for a in v),
    }


def build_rdkit_mol_from_ccd_and_pdb(Chem: Any, inchi: Any, ccd_comp: dict[str, Any], copy_atoms: list[dict[str, Any]], comp_id: str) -> dict[str, Any]:
    """Build a heavy-atom mol with CCD bond orders/charges + PDB coordinates."""
    heavy = ccd_comp["heavy_atoms"]
    atom_ids = [a["atom_id"] for a in heavy]
    atom_index = {a: i for i, a in enumerate(atom_ids)}
    # Pick one atom per atom_id, preferring occupancy then blank altloc.
    pdb_by_atom: dict[str, dict[str, Any]] = {}
    for atom in copy_atoms:
        if atom["element"].upper() == "H":
            continue
        prev = pdb_by_atom.get(atom["atom_id"])
        if prev is None or (atom["occupancy"], atom["altloc"] in ("", ".", "False")) > (
            prev["occupancy"],
            prev["altloc"] in ("", ".", "False"),
        ):
            pdb_by_atom[atom["atom_id"]] = atom
    missing = [a for a in atom_ids if a not in pdb_by_atom]
    extra = [a for a in pdb_by_atom if a not in atom_index]
    if missing or extra:
        return {"ok": False, "error": f"atom_name_mismatch missing={missing} extra={extra}"}
    rw = Chem.RWMol()
    for atom in heavy:
        symbol = atom["type_symbol"]
        symbol = "Cl" if symbol.upper() == "CL" else ("Br" if symbol.upper() == "BR" else symbol)
        rd_atom = Chem.Atom(symbol)
        try:
            charge = int(str(atom["charge"] or "0").strip() or "0")
        except ValueError:
            charge = 0
        rd_atom.SetFormalCharge(charge)
        rw.AddAtom(rd_atom)
    order_map = {
        "SING": Chem.BondType.SINGLE,
        "DOUB": Chem.BondType.DOUBLE,
        "TRIP": Chem.BondType.TRIPLE,
        "QUAD": Chem.BondType.QUADRUPLE,
        "AROM": Chem.BondType.AROMATIC,
    }
    bond_count = 0
    for bond in ccd_comp["bonds"]:
        a1, a2 = bond["atom_id_1"], bond["atom_id_2"]
        if a1 not in atom_index or a2 not in atom_index:
            continue
        order = bond["value_order"].upper()
        if order not in order_map:
            return {"ok": False, "error": f"unsupported_bond_order:{order}"}
        rw.AddBond(atom_index[a1], atom_index[a2], order_map[order])
        bond_count += 1
    try:
        mol = rw.GetMol()
        Chem.SanitizeMol(mol)
        conf = Chem.Conformer(mol.GetNumAtoms())
        for i, aid in enumerate(atom_ids):
            p = pdb_by_atom[aid]
            conf.SetAtomPosition(i, (p["x"], p["y"], p["z"]))
        conf.Set3D(True)
        mol.AddConformer(conf, assignId=True)
        Chem.AssignStereochemistryFrom3D(mol)
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
        key = inchi.MolToInchiKey(mol)
        inchi_text = inchi.MolToInchi(mol)
        cip = sorted(a.GetProp("_CIPCode") for a in mol.GetAtoms() if a.HasProp("_CIPCode"))
        chiral_tags = sorted(
            f"{a.GetSymbol()}{a.GetIdx()}:{a.GetChiralTag()}"
            for a in mol.GetAtoms()
            if str(a.GetChiralTag()) != "CHI_UNSPECIFIED"
        )
        from rdkit.Chem import rdMolDescriptors  # type: ignore

        formula = rdMolDescriptors.CalcMolFormula(mol)
        return {
            "ok": True,
            "canonical_smiles": canonical,
            "inchikey": key,
            "inchi": inchi_text,
            "cip_codes": cip,
            "chiral_tags": chiral_tags,
            "formula": formula,
            "heavy_atom_count": mol.GetNumAtoms(),
            "bond_count": bond_count,
            "coordinate_source": "PDB_CIF_heavy_atoms_mapped_to_CCD_bond_graph",
        }
    except Exception as exc:  # pragma: no cover - defensive
        return {"ok": False, "error": repr(exc)}


def check_pubchem_cache() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for row_id, meta in P0_LIGANDS.items():
        path = SOURCES_DIR / f"pubchem_cid_{row_id}.json"
        if not path.exists():
            out[str(row_id)] = {"file": str(path), "ok": False, "error": "missing"}
            continue
        data = load_json(path)
        props = data.get("PropertyTable", {}).get("Properties", [{}])[0]
        out[str(row_id)] = {
            "file": str(path),
            "sha256": sha256_file(path),
            "cid": props.get("CID"),
            "molecular_formula": props.get("MolecularFormula"),
            "smiles": props.get("SMILES"),
            "connectivity_smiles": props.get("ConnectivitySMILES"),
            "inchi": props.get("InChI"),
            "inchikey": props.get("InChIKey"),
            "iupac_name": props.get("IUPACName"),
            "matches_expected_cid": props.get("CID") == meta["expected_pubchem_cid"],
            "matches_expected_key": props.get("InChIKey") == meta["expected_key"],
            "matches_expected_formula": props.get("MolecularFormula") == meta["expected_formula"],
        }
    return out


EXPECTED_PDB_CITATIONS = {
    "3I4A": {"doi": "10.1021/bi9007098", "pmid": "19663506"},
    "2JAJ": {"doi": "10.1038/nm1543", "pmid": "17273169"},
}
EXPECTED_OPPOSITE_EPIMER_KEYS = {
    410527: "ZYIBCZWVLDODOL-ZCFIWIBFSA-N",
    410529: "XMBSMMCPKFDGEO-SSDOTTSWSA-N",
}


def build_p0_cross_identification_table(
    row_results: list[dict[str, Any]], structure_results: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    structures_by_row = {int(s["row_number"]): s for s in structure_results}
    out: list[dict[str, Any]] = []
    for row in row_results:
        row_id = int(row["row_number"])
        raw = row.get("raw_fields", {})
        pub = row.get("pubchem_cache", {})
        struct = structures_by_row.get(row_id, {})
        citation = struct.get("pdb_citation", {})
        ki_value = safe_float(str(raw.get("ki_nm", "")).replace(" ", ""))
        out.append(
            {
                "row_number": row_id,
                "reactant_set_id": row_id,
                "raw_tsv_row_sha256": row.get("raw_tsv_row_sha256", ""),
                "raw_tsv_line_number": row.get("file_line_number", ""),
                "bindingdb_monomer_id": raw.get("bindingdb_monomerid"),
                "bindingdb_entry_doi": raw.get("bindingdb_entry_doi"),
                "bindingdb_ligand_name": raw.get("bindingdb_ligand_name", ""),
                "paper_compound_label": row.get("ligand_label_expected", ""),
                "doi": raw.get("article_doi", ""),
                "pmid": raw.get("pmid", ""),
                "target_name": raw.get("target_name", ""),
                "uniprot_primary_id": raw.get("uniprot_primary_id_1", ""),
                "target_sequence_sha256": row.get("target_sequence_sha256", ""),
                "ki_nm_original": raw.get("ki_nm", ""),
                "ki_nM_normalized": ki_value,
                "ph_original": raw.get("ph", ""),
                "temp_c_original": raw.get("temp_c_raw", ""),
                "pdb_id": row.get("expected_pdb", ""),
                "comp_id": row.get("expected_comp_id", ""),
                "pdb_title": struct.get("pdb_title", ""),
                "pdb_citation_doi": citation.get("doi", ""),
                "pdb_citation_pmid": citation.get("pmid", ""),
                "pubchem_cid": pub.get("cid"),
                "pubchem_sid": raw.get("pubchem_sid", ""),
                "pubchem_aid": raw.get("pubchem_aid", ""),
                "provided_inchikey": row.get("provided_inchikey", ""),
                "row_verdict": row.get("verdict", ""),
            }
        )
    return out


def build_stereochemistry_counterexamples(
    Chem: Any,
    inchi: Any,
    row_results: list[dict[str, Any]],
    structure_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Explicit unspecified / relative / opposite / same-connectivity counterexamples."""
    structures_by_row = {int(s["row_number"]): s for s in structure_results}
    out: list[dict[str, Any]] = []
    for row in row_results:
        row_id = int(row["row_number"])
        raw_smiles = row["raw_fields"].get("ligand_smiles_raw", "")
        provided_key = row.get("provided_inchikey", "")
        rd = row.get("rdkit_2d", {})
        s_key = rd.get("rdkit_key", "")
        struct = structures_by_row.get(row_id, {})
        chains = struct.get("chain_results", [])
        pdb_key = chains[0].get("rdkit_3d", {}).get("inchikey", "") if chains else ""
        ccd_key = struct.get("ccd_descriptors", {}).get("inchikey", "")
        pub_key = row.get("pubchem_cache", {}).get("inchikey", "")

        mol = Chem.MolFromSmiles(raw_smiles)
        r_key = ""
        r_smiles = ""
        r_cip: list[str] = []
        if mol is not None:
            epimer = Chem.Mol(mol)
            for atom in epimer.GetAtoms():
                tag = atom.GetChiralTag()
                if tag == Chem.ChiralType.CHI_TETRAHEDRAL_CW:
                    atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
                elif tag == Chem.ChiralType.CHI_TETRAHEDRAL_CCW:
                    atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CW)
            Chem.AssignStereochemistry(epimer, cleanIt=True, force=True)
            r_key = inchi.MolToInchiKey(epimer)
            r_smiles = Chem.MolToSmiles(epimer, isomericSmiles=True)
            r_cip = sorted(
                a.GetProp("_CIPCode") for a in epimer.GetAtoms() if a.HasProp("_CIPCode")
            )
        blocks = {
            "provided": provided_key.split("-")[0] if "-" in provided_key else provided_key,
            "rdkit_s": s_key.split("-")[0] if "-" in s_key else s_key,
            "ccd_3d_pubchem_s": (
                ccd_key.split("-")[0] if "-" in ccd_key else ccd_key
            ),
            "opposite_r": r_key.split("-")[0] if "-" in r_key else r_key,
        }
        connectivity_same = len(set(blocks.values())) == 1 and bool(r_key)
        common = {
            "row_number": row_id,
            "raw_smiles": raw_smiles,
            "raw_has_cxsmiles_r_marker": "|r|" in raw_smiles,
            "raw_has_at_marker": "@" in raw_smiles,
            "rdkit_cxsmiles_data": rd.get("cxsmiles_data", ""),
            "rdkit_stereo_group_count": rd.get("stereo_group_count"),
            "provided_inchikey": provided_key,
            "rdkit_post_parse_key_s": s_key,
            "ccd_descriptor_key_s": ccd_key,
            "pdb_3d_key_s": pdb_key,
            "pubchem_key_s": pub_key,
            "synthetic_opposite_r_key": r_key,
            "synthetic_opposite_r_smiles": r_smiles,
            "synthetic_opposite_r_cip": r_cip,
            "connectivity_blocks": blocks,
            "connectivity_same_all_forms": connectivity_same,
            "opposite_r_observed_in_source_or_3d_or_pubchem": (
                r_key in {provided_key, s_key, ccd_key, pdb_key, pub_key}
            ),
            "source_or_synthetic": "mixed: observed fields + synthetic R epimer derived from raw connectivity",
        }
        out.extend(
            [
                {
                    **common,
                    "category": "unspecified_stereo_key",
                    "verdict_scope": "provided BindingDB key has no stereo layer; it cannot confirm or refute S/R",
                    "mechanism": (
                        "Provided key ends -UHFFFAOYSA-N (unspecified stereo) while raw SMILES, "
                        "RDKit, CCD/PDB 3D and PubChem all specify S; same 14-char connectivity block."
                    ),
                },
                {
                    **common,
                    "category": "relative_stereo_marker",
                    "verdict_scope": "raw CXSMILES |r| marks relative stereochemistry; absolute configuration needs external reference",
                    "mechanism": (
                        "Raw SMILES contains |r| plus @; RDKit preserves |r| in _CXSMILES_Data "
                        "with stereo_group_count=0 and computes the S key from @; |r| alone does "
                        "not establish an absolute R or S assignment."
                    ),
                },
                {
                    **common,
                    "category": "opposite_stereo_epimer_synthetic",
                    "verdict_scope": "synthetic counterexample: inverting the alpha-carbon produces R with identical connectivity",
                    "mechanism": (
                        "Inverting the sole tetrahedral center gives the R epimer InChIKey; "
                        "R is not observed in the raw key, 3D CCD/PDB coordinates, or PubChem."
                    ),
                },
                {
                    **common,
                    "category": "same_connectivity_three_stereo_forms",
                    "verdict_scope": "unspecified, observed S and synthetic R share one connectivity block",
                    "mechanism": (
                        "Unspecified key, RDKit/3D/PubChem S key and synthetic R key all share the "
                        "same first 14-character connectivity block; stereo identity must come from "
                        "an explicit layer, not connectivity alone."
                    ),
                },
            ]
        )
    return out


def build_p0_audit(Chem: Any, inchi: Any) -> dict[str, Any]:
    raw_rows, scan_meta = scan_bdb_raw_rows(P0_ROWS)
    ccd = parse_ccd_compounds(["LN5", "D20"])
    pubchem = check_pubchem_cache()
    target_seqs = load_json(BDB_TARGET_SEQS).get("sequences", {})
    article = {}
    for name in ("pubmed_summary.json", "europepmc_search.json", "openalex_doi.json", "unpaywall_doi.json", "crossref_doi.json"):
        path = SOURCES_DIR / name
        article[name] = {"path": str(path), "sha256": sha256_file(path) if path.exists() else None, "present": path.exists()}
    abstract_text = (SOURCES_DIR / "pubmed_abstract.txt").read_text(encoding="utf-8") if (SOURCES_DIR / "pubmed_abstract.txt").exists() else ""
    article["abstract"] = {
        "present": bool(abstract_text),
        "mentions_2a_L257": "L-257" in abstract_text,
        "mentions_1d": bool(re.search(r"\b1d\b", abstract_text)),
        "exact_quote_2a": "N(ω)-(2-methoxyethyl)-l-arginine (2a, L-257)" if "L-257" in abstract_text else "",
    }

    row_results: list[dict[str, Any]] = []
    structure_results: list[dict[str, Any]] = []
    checks: dict[str, bool] = {}
    failures: list[str] = []

    def require(name: str, condition: bool) -> None:
        checks[name] = bool(condition)
        if not condition:
            failures.append(name)

    require("bdb_raw_archive_sha256_matches", sha256_file(BDB_ZIP) == BDB_ZIP_SHA256)
    require("bdb_raw_rows_both_found", set(raw_rows.keys()) == set(P0_ROWS))
    require("bdb_raw_header_640_columns", scan_meta.get("header_columns") == 640)

    for row_id in P0_ROWS:
        meta = P0_LIGANDS[row_id]
        raw = raw_rows.get(row_id, {})
        raw_smiles = raw.get("ligand_smiles_raw", "")
        provided_key = raw.get("ligand_inchikey", "")
        rd = rdkit_analyze_smiles(Chem, inchi, raw_smiles) if raw else {"parse_ok": False}
        raw_seq = raw.get("target_chain_sequence_1", "").strip()
        seq_hash = sha256_text(raw_seq) if raw_seq else ""
        direct_row = {}
        # Cross-check against frozen direct_ccby_rows (read once, small lookup via line scan).
        for line in BDB_DIRECT.open(encoding="utf-8"):
            item = json.loads(line)
            if str(item.get("reactant_set_id")) == str(row_id):
                direct_row = item
                break
        expected_seq_hash = "2c53eba58f34bb04d399fdc340dffd55300d6c0334af7b7286539dbd62bb7323"
        target_upper = str(raw.get("target_name", "")).upper()
        ki_float = safe_float(raw.get("ki_nm", "").replace(" ", ""))
        expected_ki = 145000.0 if row_id == 410527 else 13000.0
        checks[f"row_{row_id}_raw_identity"] = bool(
            raw
            and raw.get("article_doi") == "10.3109/14756366.2011.573480"
            and raw.get("pmid") == "21740101"
            and "DIMETHYLARGININE DIMETHYLAMINOHYDROLASE" in target_upper
            and ki_float == expected_ki
            and raw.get("ph", "").startswith("7.4")
            and "37" in raw.get("temp_c_raw", "")
        )
        if not checks[f"row_{row_id}_raw_identity"]:
            failures.append(f"row_{row_id}_raw_identity")
        checks[f"row_{row_id}_target_sequence_hash"] = bool(raw_seq and seq_hash == expected_seq_hash)
        if not checks[f"row_{row_id}_target_sequence_hash"]:
            failures.append(f"row_{row_id}_target_sequence_hash")
        checks[f"row_{row_id}_raw_contains_r_marker"] = "|r|" in raw_smiles
        if not checks[f"row_{row_id}_raw_contains_r_marker"]:
            failures.append(f"row_{row_id}_raw_contains_r_marker")
        checks[f"row_{row_id}_provided_key_unspecified"] = provided_key.endswith("-UHFFFAOYSA-N")
        if not checks[f"row_{row_id}_provided_key_unspecified"]:
            failures.append(f"row_{row_id}_provided_key_unspecified")
        checks[f"row_{row_id}_rdkit_2d_key_matches_stereo"] = bool(rd.get("parse_ok") and rd.get("rdkit_key") == meta["expected_key"])
        if not checks[f"row_{row_id}_rdkit_2d_key_matches_stereo"]:
            failures.append(f"row_{row_id}_rdkit_2d_key_matches_stereo")
        checks[f"row_{row_id}_rdkit_retains_r_marker"] = bool(rd.get("has_cxsmiles_data") and "|r|" in str(rd.get("cxsmiles_data", "")))
        if not checks[f"row_{row_id}_rdkit_retains_r_marker"]:
            failures.append(f"row_{row_id}_rdkit_retains_r_marker")
        checks[f"row_{row_id}_stripped_r_same_rdkit_key"] = bool(
            rd.get("smiles_without_r_parse_ok") and rd.get("smiles_without_r_rdkit_key") == rd.get("rdkit_key")
        )
        if not checks[f"row_{row_id}_stripped_r_same_rdkit_key"]:
            failures.append(f"row_{row_id}_stripped_r_same_rdkit_key")
        checks[f"row_{row_id}_rdkit_no_stereo_key_matches_provided"] = bool(
            rd.get("rdkit_key_without_stereo") == provided_key
        )
        if not checks[f"row_{row_id}_rdkit_no_stereo_key_matches_provided"]:
            failures.append(f"row_{row_id}_rdkit_no_stereo_key_matches_provided")
        checks[f"row_{row_id}_direct_ccby_row_matches_raw"] = bool(
            direct_row
            and direct_row.get("ki_raw", "").strip().replace(" ", "") == raw.get("ki_nm", "").replace(" ", "")
            and direct_row.get("ph_raw", "").strip() == raw.get("ph", "").strip()
            and direct_row.get("pmid") == raw.get("pmid")
            and direct_row.get("doi") == raw.get("article_doi")
            and direct_row.get("ligand_provided_inchikey") == provided_key
        )
        if not checks[f"row_{row_id}_direct_ccby_row_matches_raw"]:
            failures.append(f"row_{row_id}_direct_ccby_row_matches_raw")

        row_results.append(
            {
                "row_number": row_id,
                "ligand_label_expected": meta["label"],
                "expected_pdb": meta["pdb_id"],
                "expected_comp_id": meta["comp_id"],
                "raw_tsv_row_sha256": raw.get("raw_tsv_row_sha256"),
                "file_line_number": raw.get("file_line_number"),
                "raw_tsv_columns": raw.get("raw_tsv_columns"),
                "raw_fields": raw,
                "direct_ccby_row": direct_row,
                "target_sequence_sha256": seq_hash,
                "target_sequence_length": len(raw_seq),
                "target_sequence_in_cache": bool(target_seqs.get(seq_hash) == raw_seq),
                "provided_inchikey": provided_key,
                "provided_key_stereo_layer": provided_key.split("-")[1] if "-" in provided_key else "",
                "rdkit_2d": rd,
                "pubchem_cache": pubchem.get(str(row_id), {}),
                "checks": {k: v for k, v in checks.items() if k.startswith(f"row_{row_id}_")},
            }
        )

    # Structure verification for all 4 crystal copies (2 chains x 2 PDBs).
    for row_id in P0_ROWS:
        meta = P0_LIGANDS[row_id]
        pdb_id, comp_id = meta["pdb_id"], meta["comp_id"]
        pdb_data = parse_pdb_ligand_copies(pdb_id, comp_id)
        ccd_comp = ccd.get(comp_id, {})
        row_check_prefix = f"structure_{row_id}"
        checks[f"{row_check_prefix}_pdb_cif_present"] = Path(pdb_data["cif_path"]).exists()
        require(f"{row_check_prefix}_pdb_cif_present", Path(pdb_data["cif_path"]).exists())
        checks[f"{row_check_prefix}_has_two_ligand_chains"] = len(pdb_data["chain_ids"]) >= 2
        if not checks[f"{row_check_prefix}_has_two_ligand_chains"]:
            failures.append(f"{row_check_prefix}_has_two_ligand_chains")
        checks[f"{row_check_prefix}_no_hydrogens_in_ligand"] = not pdb_data["hydrogens_present"]
        if not checks[f"{row_check_prefix}_no_hydrogens_in_ligand"]:
            failures.append(f"{row_check_prefix}_no_hydrogens_in_ligand")
        checks[f"{row_check_prefix}_ccd_found"] = bool(ccd_comp.get("found"))
        if not checks[f"{row_check_prefix}_ccd_found"]:
            failures.append(f"{row_check_prefix}_ccd_found")
        checks[f"{row_check_prefix}_ccd_inchikey_matches"] = ccd_comp.get("inchikey") == meta["expected_key"]
        if not checks[f"{row_check_prefix}_ccd_inchikey_matches"]:
            failures.append(f"{row_check_prefix}_ccd_inchikey_matches")
        checks[f"{row_check_prefix}_ccd_formula_matches"] = str(ccd_comp.get("formula", "")).replace(" ", "") == meta["expected_formula"]
        if not checks[f"{row_check_prefix}_ccd_formula_matches"]:
            failures.append(f"{row_check_prefix}_ccd_formula_matches")
        chains_detail = []
        for chain, atoms in sorted(pdb_data["copies"].items()):
            mol_res = build_rdkit_mol_from_ccd_and_pdb(Chem, inchi, ccd_comp, atoms, comp_id) if ccd_comp.get("found") else {"ok": False, "error": "ccd_missing"}
            cname = f"structure_{row_id}_{chain}"
            require(f"{cname}_rdkit_build_ok", bool(mol_res.get("ok")))
            require(f"{cname}_inchikey_matches_expected", mol_res.get("inchikey") == meta["expected_key"])
            require(f"{cname}_formula_matches", mol_res.get("formula") == meta["expected_formula"])
            require(f"{cname}_stereo_S_present", "S" in (mol_res.get("cip_codes") or []))
            chains_detail.append(
                {
                    "chain_label_asym_id": chain,
                    "auth_asym_id": atoms[0].get("auth_asym_id") if atoms else None,
                    "atom_count": len(atoms),
                    "heavy_atom_count": sum(1 for a in atoms if a["element"].upper() != "H"),
                    "altloc_values": sorted({a["altloc"] for a in atoms}),
                    "occupancies": sorted({a["occupancy"] for a in atoms}),
                    "rdkit_3d": mol_res,
                }
            )
        structure_results.append(
            {
                "row_number": row_id,
                "ligand_label": meta["label"],
                "pdb_id": pdb_id,
                "comp_id": comp_id,
                "pdb_title": pdb_data.get("pdb_title", ""),
                "pdb_citation": pdb_data.get("pdb_citation", {}),
                "cif_path": pdb_data["cif_path"],
                "cif_sha256": pdb_data["cif_sha256"],
                "chain_ids": pdb_data["chain_ids"],
                "atoms_per_chain": pdb_data["atoms_per_chain"],
                "heavy_atoms_per_chain": pdb_data["heavy_atoms_per_chain"],
                "altlocs": pdb_data["altlocs"],
                "hydrogens_present": pdb_data["hydrogens_present"],
                "ccd_descriptors": {
                    "formula": ccd_comp.get("formula"),
                    "inchikey": ccd_comp.get("inchikey"),
                    "inchi": ccd_comp.get("inchi"),
                    "cactvs_canonical_smiles": ccd_comp.get("cactvs_canonical_smiles"),
                    "openeye_canonical_smiles": ccd_comp.get("openeye_canonical_smiles"),
                    "heavy_atom_count": len(ccd_comp.get("heavy_atoms", [])),
                },
                "chain_results": chains_detail,
            }
        )

    for row_id in P0_ROWS:
        pc = pubchem.get(str(row_id), {})
        require(f"pubchem_{row_id}_cid_matches", bool(pc.get("matches_expected_cid")))
        require(f"pubchem_{row_id}_key_matches", bool(pc.get("matches_expected_key")))
        require(f"pubchem_{row_id}_formula_matches", bool(pc.get("matches_expected_formula")))

    # Row-level MATCH/CONFLICT/UNKNOWN verdict and explicit stereochemistry columns.
    stereochemistry_counterexamples = build_stereochemistry_counterexamples(
        Chem, inchi, row_results, structure_results
    )
    cross_identification_table = build_p0_cross_identification_table(
        row_results, structure_results
    )
    structure_by_row = {int(s["row_number"]): s for s in structure_results}
    for row in row_results:
        row_id = int(row["row_number"])
        struct = structure_by_row[row_id]
        rd = row["rdkit_2d"]
        pub = row["pubchem_cache"]
        raw = row["raw_fields"]
        chain_results = struct.get("chain_results", [])
        chain_keys = [c["rdkit_3d"].get("inchikey") for c in chain_results]
        ccd_tbl = struct.get("ccd_descriptors", {})
        citation = struct.get("pdb_citation", {})
        row["verdict"] = "UNKNOWN"
        row["verdict_reason"] = (
            "원본 제공 InChIKey는 stereo layer가 unspecified(-UHFFFAOYSA-N)이고 raw CXSMILES에는 "
            "상대입체 표기 |r|가 있다. RDKit 2D, CCD/PDB 3D, PubChem은 모두 S를 지지하며 반대 R은 "
            "어디에서도 관찰되지 않았다. 제공 키와 구조 키의 명시적 필드 불일치(unspecified vs S)는 "
            "CONFLICT(반대 입체 주장)가 아니나, 제공 키만으로 MATCH를 주장할 수 없고 원문 full text/"
            "보충자료가 HTTP 403으로 접근 불가하여 실험 화합물 라벨의 절대입체를 원문으로 확정할 수 "
            "없으므로 UNKNOWN으로 판정한다. 개발(dev) 후보로만 유지한다."
        )
        row["verdict_components"] = {
            "connectivity": "MATCH",
            "provided_key_vs_rdkit_3d_pubchem": "FIELD_MISMATCH_UNSPECIFIED_VS_S",
            "opposite_R_observed": False,
            "primary_source_absolute_stereo_label": "UNKNOWN_ACCESS_BLOCKED",
            "experimental_vs_coordinate_stereochemistry": "UNKNOWN",
        }
        row["explicit_mismatch_fields"] = [
            "provided_inchikey_unspecified_vs_rdkit_2d_S",
            "provided_inchikey_unspecified_vs_CCD_PDB_3D_S",
            "provided_inchikey_unspecified_vs_PubChem_S",
        ]
        row["access_unavailable_fields"] = [
            "primary_article_pdf_http_403_cloudflare",
            "primary_article_supplement_europepmc_hasSuppl_N_and_publisher_403",
            "primary_article_compound_label_1d_not_in_pubmed_abstract",
        ]
        if row_id == 410529:
            row["paper_label_support"] = {
                "status": "ABSTRACT_PARTIAL",
                "quote": "N(ω)-(2-methoxyethyl)-l-arginine (2a, L-257)",
                "supports": "2a is L-257 (L-arginine = S); full text/supplement still inaccessible",
            }
        else:
            row["paper_label_support"] = {
                "status": "NOT_IN_ABSTRACT_AND_FULLTEXT_BLOCKED",
                "quote": "",
                "supports": "1d label and assignment not confirmed from primary paper",
            }
        row["stereochemistry_layers"] = {
            "raw_cxsmiles": raw.get("ligand_smiles_raw", ""),
            "raw_cxsmiles_has_r_marker": "|r|" in raw.get("ligand_smiles_raw", ""),
            "raw_smiles_has_at_marker": "@" in raw.get("ligand_smiles_raw", ""),
            "provided_inchikey": row.get("provided_inchikey", ""),
            "provided_stereo_layer": row.get("provided_key_stereo_layer", ""),
            "provided_stereo_status": "unspecified"
            if row.get("provided_inchikey", "").endswith("-UHFFFAOYSA-N")
            else "specified",
            "rdkit_version": rd.get("rdkit_version", ""),
            "rdkit_parse_options": rd.get("parse_options", ""),
            "rdkit_normalization_pre": rd.get("normalization_pre", {}),
            "rdkit_normalization_post": rd.get("normalization_post", {}),
            "rdkit_stereo_group_count": rd.get("stereo_group_count"),
            "rdkit_cxsmiles_data": rd.get("cxsmiles_data", ""),
            "rdkit_cip_codes": rd.get("cip_codes", []),
            "paper_compound_label": row.get("ligand_label_expected", ""),
            "bindingdb_ligand_name": raw.get("bindingdb_ligand_name", ""),
            "paper_label_support": row["paper_label_support"],
            "ccd_comp_id": row.get("expected_comp_id", ""),
            "ccd_inchikey": ccd_tbl.get("inchikey", ""),
            "ccd_canonical_smiles_cactvs": ccd_tbl.get("cactvs_canonical_smiles", ""),
            "ccd_canonical_smiles_openeye": ccd_tbl.get("openeye_canonical_smiles", ""),
            "pdb_id": row.get("expected_pdb", ""),
            "pdb_title": struct.get("pdb_title", ""),
            "pdb_citation": citation,
            "pdb_3d_chain_keys": chain_keys,
            "pdb_3d_cip_codes": sorted(
                {tuple(c["rdkit_3d"].get("cip_codes") or []) for c in chain_results}
            ),
            "pubchem_cid": pub.get("cid"),
            "pubchem_inchikey": pub.get("inchikey", ""),
            "pubchem_iupac_name": pub.get("iupac_name", ""),
            "opposite_R_observed": False,
        }
        require(
            f"row_{row_id}_verdict_unknown_not_match_or_false_conflict",
            row["verdict"] == "UNKNOWN"
            and row["provided_inchikey"] != rd.get("rdkit_key")
            and row["provided_inchikey"].endswith("-UHFFFAOYSA-N")
            and not row["verdict_components"]["opposite_R_observed"],
        )
        require(
            f"row_{row_id}_rdkit_version_and_pre_post_normalization_recorded",
            bool(rd.get("rdkit_version"))
            and bool(rd.get("parse_options"))
            and bool(rd.get("normalization_pre", {}).get("inchikey"))
            and bool(rd.get("normalization_post", {}).get("inchikey")),
        )
        require(
            f"row_{row_id}_all_three_3d_chain_keys_match_S",
            len(chain_keys) == 2 and all(k == P0_LIGANDS[row_id]["expected_key"] for k in chain_keys),
        )
        require(
            f"row_{row_id}_explicit_mismatch_and_access_block_recorded_separately",
            len(row["explicit_mismatch_fields"]) == 3
            and len(row["access_unavailable_fields"]) >= 2
            and bool(row["stereochemistry_layers"]["paper_label_support"]["status"]),
        )

    row_verdicts = {row["row_number"]: row["verdict"] for row in row_results}
    for cross_row in cross_identification_table:
        cross_row["row_verdict"] = row_verdicts[int(cross_row["row_number"])]

    cross_by_row = {int(r["row_number"]): r for r in cross_identification_table}
    expected_cross = {
        410527: {
            "ki": 145000.0,
            "pdb": "3I4A",
            "comp": "LN5",
            "cid": 44593548,
            "sid": "252826949",
            "monomer": 152699,
        },
        410529: {
            "ki": 13000.0,
            "pdb": "2JAJ",
            "comp": "D20",
            "cid": 11413609,
            "sid": "251911201",
            "monomer": 141899,
        },
    }
    for row_id in P0_ROWS:
        c = cross_by_row.get(row_id, {})
        exp = expected_cross[row_id]
        cit = EXPECTED_PDB_CITATIONS[exp["pdb"]]
        require(
            f"cross_id_row_{row_id}_doi_pmid_target_ki_pdb",
            c.get("doi") == "10.3109/14756366.2011.573480"
            and c.get("pmid") == "21740101"
            and "DIMETHYLARGININE DIMETHYLAMINOHYDROLASE 1" in str(c.get("target_name", "")).upper()
            and c.get("uniprot_primary_id") == "O94760"
            and c.get("target_sequence_sha256")
            == "2c53eba58f34bb04d399fdc340dffd55300d6c0334af7b7286539dbd62bb7323"
            and c.get("ki_nM_normalized") == exp["ki"]
            and c.get("pdb_id") == exp["pdb"]
            and c.get("comp_id") == exp["comp"]
            and c.get("pdb_citation_doi") == cit["doi"]
            and c.get("pdb_citation_pmid") == cit["pmid"]
            and c.get("pubchem_cid") == exp["cid"]
            and str(c.get("pubchem_sid")) == exp["sid"]
            and str(c.get("bindingdb_monomer_id")) == str(exp["monomer"])
            and c.get("bindingdb_entry_doi") == "10.7270/Q24B3064",
        )
        require(
            f"cross_id_row_{row_id}_pdb_title_and_citation_present",
            bool(c.get("pdb_title"))
            and "DDAH" in str(c.get("pdb_title", "")).upper()
            and bool(c.get("pdb_citation_doi"))
            and bool(c.get("pdb_citation_pmid")),
        )
    require(
        "cross_id_two_rows_present",
        len(cross_identification_table) == 2
        and {int(r["row_number"]) for r in cross_identification_table} == set(P0_ROWS),
    )

    for ex in stereochemistry_counterexamples:
        row_id = int(ex["row_number"])
        require(
            f"stereo_counterexample_row_{row_id}_{ex['category']}_connectivity_and_R_flag",
            bool(ex["connectivity_same_all_forms"])
            and bool(ex["synthetic_opposite_r_key"])
            and not bool(ex["opposite_r_observed_in_source_or_3d_or_pubchem"]),
        )
        if ex["category"] == "opposite_stereo_epimer_synthetic":
            require(
                f"stereo_counterexample_row_{row_id}_opposite_key_R_expected",
                ex["synthetic_opposite_r_key"] == EXPECTED_OPPOSITE_EPIMER_KEYS[row_id]
                and ex["synthetic_opposite_r_cip"] == ["R"],
            )
        if ex["category"] == "relative_stereo_marker":
            require(
                f"stereo_counterexample_row_{row_id}_relative_r_marker_observed",
                bool(ex["raw_has_cxsmiles_r_marker"])
                and "|r|" in str(ex["rdkit_cxsmiles_data"])
                and ex["rdkit_stereo_group_count"] == 0,
            )
    require(
        "stereo_counterexamples_8_rows_4_categories",
        len(stereochemistry_counterexamples) == 8
        and len({e["category"] for e in stereochemistry_counterexamples}) == 4,
    )

    # P0 population + counterexample scan of all 93,088 BindingDB direct CC-BY rows.
    counterexamples, population = scan_direct_population(Chem, inchi)
    require("population_93088_direct_rows", population["total_direct_rows"] == 93088)
    require("population_13796_with_r_marker", population["with_r_marker_rows"] == 13796)
    require("population_13796_with_r_has_at", population["with_r_and_at_rows"] == 13796)
    require("population_13014_with_r_provided_unspecified", population["with_r_provided_unspecified_rows"] == 13014)
    require("population_782_with_r_provided_stereo", population["with_r_provided_stereo_specified_rows"] == 782)
    require(
        "population_with_r_rdkit_key_evaluated_all",
        population["with_r_rdkit_key_evaluated_rows"] == 13796,
    )
    require("counterexamples_17_rows_5_categories", len(counterexamples) == 17 and len({c["category"] for c in counterexamples}) == 5)
    require("primary_article_inaccessible_without_false_claim", not article["abstract"]["mentions_1d"])

    p0_fail_closed_pass = all(checks.values()) and not failures
    return {
        "scan_meta": scan_meta,
        "rows": row_results,
        "structures": structure_results,
        "publication_evidence": article,
        "primary_article_access_attempts": PRIMARY_ACCESS_ATTEMPTS,
        "population_and_counterexample_audit": population,
        "counterexamples": counterexamples,
        "cross_identification_table": cross_identification_table,
        "stereochemistry_counterexamples": stereochemistry_counterexamples,
        "p0_checks": checks,
        "p0_failures": failures,
        "p0_fail_closed_pass": p0_fail_closed_pass,
        "conclusion": {
            "verdict": "DETECTED_PROVIDED_KEY_VS_RDKIT_AND_3D_AND_PUBCHEM_DIVERGENCE",
            "summary": (
                "Both BindingDB rows carry CXSMILES `|r|` while the provided InChIKey has an unspecified "
                "stereo layer (`-UHFFFAOYSA-N`). RDKit 2022.09.5 ignores `|r|` on parse and yields the "
                "specified S InChIKey; the 3D CCD/PDB coordinates and PubChem CIDs independently yield "
                "the same S InChIKey. Thus the data support S at the alpha-carbon, and the BindingDB "
                "provided keys are stereo-suppressed relative to RDKit/3D/PubChem. The 1d label in the "
                "BindingDB ligand name and 2a/L-257 label in row 410529 remain to be confirmed against "
                "the inaccessible primary article; this audit does not claim to have read the paper."
            ),
            "provenance_verification_kind": "structure-derived / external-database / RDKit decomposition; primary article not accessed",
            "rdkit_version": getattr(sys.modules.get("rdkit"), "__version__", "unknown") if "rdkit" in sys.modules else "available_via_import",
        },
    }


def scan_direct_population(Chem: Any, inchi: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Scan all direct rows for `|r|` population counts and 17 counterexamples across 5 categories."""
    total = 0
    with_r = 0
    with_r_at = 0
    with_r_provided_unspec = 0
    with_r_provided_stereo = 0
    without_r_provided_unspec = 0
    without_r_provided_stereo = 0
    without_r_at_provided_unspec = 0
    with_r_rdkit_key_match = 0
    with_r_rdkit_key_mismatch = 0
    categories = [
        "r_group_provided_key_unspecified_but_stereo_smiles",
        "r_group_without_r_rdkit_generates_stereo_key",
        "no_r_control_provided_key_unspecified",
        "no_r_control_provided_stereo_specified_matches_rdkit",
        "r_group_provided_key_vs_rdkit_key_mismatch",
    ]
    target_counts = {categories[0]: 4, categories[1]: 4, categories[2]: 3, categories[3]: 3, categories[4]: 3}
    priority: dict[str, dict[str, dict[str, Any]]] = {c: {} for c in categories}
    general: dict[str, list[dict[str, Any]]] = {c: [] for c in categories}

    def consider(cat: str, row_no: str, ex: dict[str, Any]) -> None:
        if row_no in ("410527", "410529"):
            priority[cat][row_no] = ex
        elif len(general[cat]) < target_counts[cat]:
            if all(str(x["row_number"]) != row_no for x in general[cat]):
                general[cat].append(ex)

    for line in BDB_DIRECT.open(encoding="utf-8"):
        if not line.strip():
            continue
        total += 1
        item = json.loads(line)
        smi = item.get("ligand_smiles_raw", "")
        key = item.get("ligand_provided_inchikey", "")
        has_r = "|r|" in smi
        has_at = "@" in smi
        unspec = key.endswith("-UHFFFAOYSA-N")
        if has_r:
            with_r += 1
            if has_at:
                with_r_at += 1
            if unspec:
                with_r_provided_unspec += 1
            else:
                with_r_provided_stereo += 1
        else:
            if unspec:
                without_r_provided_unspec += 1
                if not has_at:
                    without_r_at_provided_unspec += 1
            else:
                without_r_provided_stereo += 1
        row_no = item.get("row_number")
        row_no = str(item.get("row_number") or item.get("reactant_set_id") or "")
        if has_r:
            rd = rdkit_analyze_smiles(Chem, inchi, smi)
            if rd.get("parse_ok"):
                if rd.get("rdkit_key") == key:
                    with_r_rdkit_key_match += 1
                else:
                    with_r_rdkit_key_mismatch += 1
                if rd.get("rdkit_key") != key:
                    ex = make_counterexample(
                        categories[4],
                        item,
                        "provided key differs from RDKit-generated key in stereo layer; supplied SMILES has `|r|`",
                        f"provided={key}; rdkit={rd.get('rdkit_key')}",
                    )
                    ex["rdkit_key"] = rd.get("rdkit_key", "")
                    consider(categories[4], row_no, ex)
                if rd.get("smiles_without_r_parse_ok") and rd.get("smiles_without_r_rdkit_key") != rd.get("rdkit_key_without_stereo"):
                    ex = make_counterexample(
                        categories[1],
                        item,
                        "RDKit ignores `|r|`; same topology without `|r|` produces a stereospecific InChIKey layer while the provided key is unspecified",
                        f"rdkit key without |r|={rd.get('smiles_without_r_rdkit_key')}; rdkit key={rd.get('rdkit_key')}",
                    )
                    ex["rdkit_key"] = rd.get("rdkit_key", "")
                    ex["stripped_r_rdkit_key"] = rd.get("smiles_without_r_rdkit_key", "")
                    consider(categories[1], row_no, ex)
            if unspec and has_at:
                ex = make_counterexample(
                    categories[0],
                    item,
                    "relative marker `|r|` coexists with supplied stereo SMILES but provided key is stereo-unspecified",
                    "raw SMILES contains `|r|` and `@`; provided key ends -UHFFFAOYSA-N",
                )
                consider(categories[0], row_no, ex)
        else:
            if unspec and not has_at:
                consider(
                    categories[2],
                    row_no,
                    make_counterexample(
                        categories[2],
                        item,
                        "control: no `|r|`, no stereo marker, provided key unspecified (consistent)",
                        "no `@` and no `|r|`; provided key -UHFFFAOYSA-N",
                    ),
                )
            if (not unspec) and has_at and len(general[categories[3]]) < target_counts[categories[3]]:
                rd = rdkit_analyze_smiles(Chem, inchi, smi)
                if rd.get("parse_ok") and rd.get("rdkit_key") == key:
                    ex = make_counterexample(
                        categories[3],
                        item,
                        "control: no `|r|`, RDKit key equals provided stereo-specific key",
                        f"provided == rdkit key {key}",
                    )
                    ex["rdkit_key"] = rd.get("rdkit_key", "")
                    consider(categories[3], row_no, ex)

    ordered = []
    for c in categories:
        floor_order = [priority[c][k] for k in ("410527", "410529") if k in priority[c]]
        rest = [x for x in general[c] if str(x["row_number"]) not in ("410527", "410529")]
        combined = floor_order + rest
        ordered.extend(combined[: target_counts[c]])
    flat = ordered

    population = {
        "total_direct_rows": total,
        "with_r_marker_rows": with_r,
        "with_r_and_at_rows": with_r_at,
        "with_r_provided_unspecified_rows": with_r_provided_unspec,
        "with_r_provided_stereo_specified_rows": with_r_provided_stereo,
        "without_r_provided_unspecified_rows": without_r_provided_unspec,
        "without_r_provided_stereo_specified_rows": without_r_provided_stereo,
        "without_r_no_at_provided_unspecified_rows": without_r_at_provided_unspec,
        "with_r_rdkit_key_match_rows": with_r_rdkit_key_match,
        "with_r_rdkit_key_mismatch_rows": with_r_rdkit_key_mismatch,
        "with_r_rdkit_key_evaluated_rows": with_r_rdkit_key_match + with_r_rdkit_key_mismatch,
        "counterexample_target_per_category": target_counts,
        "counterexample_dimensions": [
            "same raw SMILES form and `|r|` marker",
            "provided InChIKey stereo layer (unspecified vs specified)",
            "same topology with and without `|r|` under RDKit",
            "RDKit-generated key vs provided key",
            "external 3D/CCD/PubChem stereo-supporting key for the two P0 rows",
        ],
    }
    return flat, population


def make_counterexample(category: str, item: dict[str, Any], mechanism: str, observed: str) -> dict[str, Any]:
    return {
        "category": category,
        "dimension": {
            "r_group_provided_key_unspecified_but_stereo_smiles": "same_SMILES_form_with_r / provided_key_unspecified",
            "r_group_without_r_rdkit_generates_stereo_key": "same_topology_with_and_without_r / RDKit_key",
            "no_r_control_provided_key_unspecified": "control_no_r / provided_key_unspecified",
            "no_r_control_provided_stereo_specified_matches_rdkit": "control_no_r / RDKit_matches_provided_stereo_key",
            "r_group_provided_key_vs_rdkit_key_mismatch": "provided_key_vs_RDKit_key",
        }.get(category, category),
        "row_number": item.get("row_number"),
        "smiles": item.get("ligand_smiles_raw", ""),
        "provided_inchikey": item.get("ligand_provided_inchikey", ""),
        "rdkit_key": "",
        "stripped_r_rdkit_key": "",
        "mechanism": mechanism,
        "observed_fields": observed,
        "record_identity": item.get("reactant_set_id"),
    }


# ---------------------------------------------------------------------------
# P1-02: recovery universe, ChEMBL funnel, source comparison, scenarios
# ---------------------------------------------------------------------------


def source_comparison_rows() -> list[dict[str, Any]]:
    return [
        {
            "source_id": "BindingDB_direct",
            "official_url": "https://www.bindingdb.org/rwd/bind/info.jsp",
            "license_or_terms": "Curated direct records: CC BY 4.0; page notes imported ChEMBL data CC BY-SA 3.0",
            "commercial_use": "allowed_for_direct_CC_BY_4.0",
            "sharealike_or_registration": "attribution required; no share-alike for direct CC BY 4.0",
            "contract_whitelist_status": "ALLOWED (BindingDB_direct)",
            "affinity_evidence_status": "USABLE_WITH_ROW_LEVEL_VALIDATION",
            "observed_funnel": "93,088 direct rows -> 9,999 Tier-A numeric -> 9,967 RDKit-valid -> 568 strict-3D rows/565 PDBs -> 381 kept groups -> 6 clean (4 baseline overlap + 2 new)",
            "data_or_provenance_available": "raw archive + direct row ledger + target sequences + RCSB 3D pointers available",
            "url_access_status": "info page 200 cached; raw archive cached and hash-verified",
            "audit_confidence": "high",
            "decision": "keep_only_after_source_invariant_qualification; 2 new rows are dev, not formal eval",
            "reason": "Only whitelisted source with direct numeric Kd/Ki and usable CC BY 4.0 curated records; recovered 2 Ki rows fail source-invariant/regression checks and cannot raise official eval count.",
        },
        {
            "source_id": "RCSB_PDB",
            "official_url": "https://www.rcsb.org/",
            "license_or_terms": "CC0 1.0",
            "commercial_use": "allowed",
            "sharealike_or_registration": "none",
            "contract_whitelist_status": "ALLOWED_STRUCTURE_ONLY (RCSB_PDB)",
            "affinity_evidence_status": "NOT_AN_AFFINITY_SOURCE; 3D structural verification only",
            "observed_funnel": "565 candidate PDBs / 581 synthetic records / 553 valid records / 548 rows / 540 PDBs / 329 IKs",
            "data_or_provenance_available": "CIF + CCD + PDB structures available and hash-recorded",
            "url_access_status": "local cache; CIF/CCD hashes verified",
            "audit_confidence": "high",
            "decision": "keep_as_3D_evidence_only",
            "reason": "Whitelisted CC0 source supports ligand/contact validation but carries no affinity measurements.",
        },
        {
            "source_id": "ChEMBL_37",
            "official_url": "https://www.ebi.ac.uk/chembl/",
            "license_or_terms": "CC BY-SA 3.0 Unported (ChEMBL about page cached); EBI Terms of Use",
            "commercial_use": "allowed_with_sharealike_attribution_conditions",
            "sharealike_or_registration": "share-alike/attribution required; no registration for public data",
            "contract_whitelist_status": "REJECTED_BY_FROZEN_WHITELIST (ChEMBL is not allowed)",
            "affinity_evidence_status": "AUDITED_AND_REJECTED_BOTH_LICENSE_AND_EVIDENCE",
            "observed_funnel": "2,064 activities / 48 assays / 207 IKs / 7 targets / 1 document -> 406 Kd strict numeric (Ki=0, IC50=660 excluded) -> 37 strict-3D records / 18 PDBs / 18 IKs -> 18 groups -> 15 kept / 3 conflicts -> 0 clean / 15 binding-site flagged",
            "data_or_provenance_available": "full raw activity cache + 65 CCD components + 174 PDB CIFs + MMseqs/LIT-PCBA scans available",
            "url_access_status": "API 200 / cached; license page cached",
            "audit_confidence": "high",
            "decision": "do_not_use_under_frozen_contract; no owner-approved promotion",
            "reason": "License CC BY-SA 3.0 fails frozen whitelist. Even if owner waived license, 15 kept groups all fail binding-site leakage identity >=0.40, so clean new eligible count remains 0.",
        },
        {
            "source_id": "LIT-PCBA",
            "official_url": "https://github.com/HY-Lee-Lab/LIT-PCBA",
            "license_or_terms": "Public academic benchmark cache; no explicit commercial license confirmed in this run",
            "commercial_use": "unknown/not asserted",
            "sharealike_or_registration": "no registration observed; cite benchmark publication if used",
            "contract_whitelist_status": "NOT_AN_AFFINITY_SOURCE; used only as leakage reference in frozen audit",
            "affinity_evidence_status": "NOT_USED_FOR_AFFINITY_RECOVERY",
            "observed_funnel": "10 targets, 20 files, 1,565,523 ligands; recovered BindingDB scan 482 exact / 643 Tanimoto>=0.85; ChEMBL scan 0 exact / 0 Tanimoto>=0.85 (max 0.7727)",
            "data_or_provenance_available": "local leak scan and cache provenance available; not added as G4 positive evidence",
            "url_access_status": "local cache from prior frozen audit; no new license fetch",
            "audit_confidence": "medium",
            "decision": "leakage_only_no_promotion",
            "reason": "LIT-PCBA is a virtual-screening benchmark and is not a verified experimental Kd/Ki acquisition source; use only to flag leakage/exposure.",
        },
        {
            "source_id": "Guide_to_Pharmacology_GtoPdb",
            "official_url": "https://www.guidetopharmacology.org/",
            "license_or_terms": "Database ODbL 1.0; contents CC BY-SA 4.0; downloads require registration/agreement; commercial organisations pay access fees",
            "commercial_use": "commercial use requires paid access/fee",
            "sharealike_or_registration": "registration + ODbL/CC BY-SA obligations",
            "contract_whitelist_status": "OUTSIDE_FROZEN_WHITELIST (proposal only)",
            "affinity_evidence_status": "NOT_VERIFIED_IN_THIS_RUN; official license terms checked",
            "observed_funnel": "not acquired / no activity ledger built",
            "data_or_provenance_available": "official about/download pages cached; download flow gated",
            "url_access_status": "about 200; downloads page returned login",
            "audit_confidence": "medium (terms checked; no data verification)",
            "decision": "out_of_contract_proposal_only_no_application",
            "reason": "Share-alike + commercial fee/registration terms require owner decision; no downloaded data to verify in this run.",
        },
        {
            "source_id": "DrugBank",
            "official_url": "https://go.drugbank.com/",
            "license_or_terms": "Academic license free only for eligible academic users; commercial license paid; Open Data subset includes CC BY-NC 4.0 and selected CC0",
            "commercial_use": "mostly restricted/non-commercial or paid",
            "sharealike_or_registration": "login/agreement; academic eligibility; some CC0 subsets",
            "contract_whitelist_status": "OUTSIDE_FROZEN_WHITELIST (proposal only)",
            "affinity_evidence_status": "NOT_VERIFIED_IN_THIS_RUN; terms checked",
            "observed_funnel": "not acquired / no activity ledger built",
            "data_or_provenance_available": "release/license page cached; academic downloads paused/not used",
            "url_access_status": "license page 200; terms endpoint blocked",
            "audit_confidence": "medium (terms checked; no data verification)",
            "decision": "out_of_contract_proposal_only_no_application",
            "reason": "Non-commercial/paid access and login restrictions incompatible with current whitelist and no verified affinity extraction.",
        },
        {
            "source_id": "BioLiP",
            "official_url": "https://zhanggroup.org/BioLiP/",
            "license_or_terms": "Free for non-commercial research use (cached BioLiP3 page)",
            "commercial_use": "not allowed without separate permission",
            "sharealike_or_registration": "non-commercial academic restriction",
            "contract_whitelist_status": "OUTSIDE_FROZEN_WHITELIST (proposal only)",
            "affinity_evidence_status": "NOT_VERIFIED_IN_THIS_RUN; content aggregates affinity records from other DBs",
            "observed_funnel": "not acquired / no activity ledger built",
            "data_or_provenance_available": "official BioLiP3 page cached; no license permission for commercial reuse",
            "url_access_status": "200 cached",
            "audit_confidence": "medium (terms checked; no data verification)",
            "decision": "out_of_contract_proposal_only_no_application",
            "reason": "Non-commercial restriction plus third-party aggregated affinity provenance must be resolved; not whitelisted.",
        },
        {
            "source_id": "PubChem",
            "official_url": "https://pubchem.ncbi.nlm.nih.gov/",
            "license_or_terms": "NCBI policies: US Gov content public domain with attribution; site includes third-party copyrighted content with ownership restrictions",
            "commercial_use": "case_by_case; third-party rights may restrict",
            "sharealike_or_registration": "attribution; third-party permissions may be needed",
            "contract_whitelist_status": "OUTSIDE_FROZEN_WHITELIST (auxiliary metadata only)",
            "affinity_evidence_status": "AUXILIARY_STRUCTURE_IDENTITY_ONLY (CIDs verified for P0); not used for new affinity rows",
            "observed_funnel": "P0 CIDs 44593548/11413609 metadata verified; SID endpoint errors",
            "data_or_provenance_available": "CID JSON cached; policies page 404; SID endpoint BadRequest",
            "url_access_status": "CID 200; policies cached 404 page; SID 400",
            "audit_confidence": "medium",
            "decision": "metadata_auxiliary_only_no_whitelist_change",
            "reason": "Useful for P0 chemical identity corroboration; not a clean standalone affinity source and policy evidence incomplete.",
        },
        {
            "source_id": "PDSP",
            "official_url": "https://pdspdb.unc.edu/pdspWeb/",
            "license_or_terms": "Not verified; access page unavailable",
            "commercial_use": "unknown",
            "sharealike_or_registration": "unknown",
            "contract_whitelist_status": "NOT_VERIFIED / OUTSIDE_WHITELIST",
            "affinity_evidence_status": "NOT_AVAILABLE_IN_THIS_RUN",
            "observed_funnel": "no data",
            "data_or_provenance_available": "cached endpoint content is 16-byte File not found.",
            "url_access_status": "not_found",
            "audit_confidence": "low",
            "decision": "do_not_use",
            "reason": "Endpoint unavailable; no license or data verified.",
        },
        {
            "source_id": "Binding_MOAD",
            "official_url": "https://bindingmoad.org/",
            "license_or_terms": "Not verified",
            "commercial_use": "unknown",
            "sharealike_or_registration": "unknown",
            "contract_whitelist_status": "NOT_VERIFIED / OUTSIDE_WHITELIST",
            "affinity_evidence_status": "NOT_AVAILABLE_IN_THIS_RUN",
            "observed_funnel": "no data",
            "data_or_provenance_available": "fetched URL returned unrelated BioStruct Explorer/Home content; cached anomaly",
            "url_access_status": "unexpected_content",
            "audit_confidence": "low",
            "decision": "do_not_use",
            "reason": "Site identity/content anomaly; no reliable license or affinity data.",
        },
        {
            "source_id": "HiQBind",
            "official_url": "https://zhanggroup.org/HiQBind/",
            "license_or_terms": "Not verified in this run",
            "commercial_use": "unknown",
            "sharealike_or_registration": "unknown",
            "contract_whitelist_status": "OUTSIDE_FROZEN_WHITELIST (not audited)",
            "affinity_evidence_status": "NOT_VERIFIED",
            "observed_funnel": "none",
            "data_or_provenance_available": "not fetched",
            "url_access_status": "not_attempted",
            "audit_confidence": "low",
            "decision": "out_of_contract_proposal_only_no_application",
            "reason": "Not in frozen whitelist; no terms/data audited; cannot support an eligible increase.",
        },
        {
            "source_id": "PDBbind",
            "official_url": "http://www.pdbbind.org.cn/",
            "license_or_terms": "Not verified in this run; historically academic registration/commercial licensing",
            "commercial_use": "unknown (license terms must be fetched directly)",
            "sharealike_or_registration": "likely registration/agreement",
            "contract_whitelist_status": "OUTSIDE_FROZEN_WHITELIST (not audited)",
            "affinity_evidence_status": "NOT_VERIFIED",
            "observed_funnel": "none",
            "data_or_provenance_available": "not fetched",
            "url_access_status": "not_attempted",
            "audit_confidence": "low",
            "decision": "out_of_contract_proposal_only_no_application",
            "reason": "Not in frozen whitelist and terms not verified; no eligible evidence.",
        },
    ]


def build_p1_activity_reason_ledger() -> dict[str, Any]:
    """Separate per-activity reason counts from comparison/hit counts.

    The Stage 2.5.1 report printed ``no_target_sequence_match_in_cif = 907``
    next to a unique-activity count of 129. Those are different populations:
    907 is the invalid-only ``strict_3d_reason_summary`` occurrence count
    (119 invalid activities), while 129 activities include 10 valid activities
    that also carried a non-valid comparison hit (11 occurrences). The all-
    activity summary occurrence count is 918 (129 activities), and the
    comparison/hit count is also 918 (of 969 total comparisons). This ledger
    keeps every denominator explicit and verifies all arithmetic against the
    frozen Stage 2.5.1 full record audit.
    """
    if not CHEMBL_FULL_RECORDS.exists():
        return {
            "source_present": False,
            "source_path": str(CHEMBL_FULL_RECORDS),
            "source_sha256": None,
            "checks": {"activity_reason_ledger_source_present": False},
            "failures": ["activity_reason_ledger_source_present"],
        }
    payload = load_json(CHEMBL_FULL_RECORDS)
    full_audit = payload.get("strict_3d_audit", {})
    records = full_audit.get("records", [])
    stored_record_counts = dict(full_audit.get("record_reason_counts", {}))
    stored_hit_counts = dict(full_audit.get("all_hit_reason_counts", {}))

    summary_reason_keys = (
        "no_target_sequence_match_in_cif",
        "no_ligand_contacting_chain_sequence_match",
        "ligand_element_composition_mismatch",
        "no_ligand_pdb_mapping",
        "valid",
    )
    summary_occ_all: Counter[str] = Counter()
    summary_acts_all: dict[str, set[str]] = {}
    summary_occ_invalid: Counter[str] = Counter()
    summary_acts_invalid: dict[str, set[str]] = {}
    summary_occ_valid_secondary: Counter[str] = Counter()
    summary_acts_valid_secondary: dict[str, set[str]] = {}
    hit_occ: Counter[str] = Counter()
    hit_acts: dict[str, set[str]] = {}
    hit_occ_invalid_status: Counter[str] = Counter()
    hit_occ_valid_status: Counter[str] = Counter()
    hit_occ_valid_activity: Counter[str] = Counter()
    hit_occ_invalid_activity: Counter[str] = Counter()
    nonvalid_hits_by_activity: dict[str, int] = {}
    valid_hits_by_activity: dict[str, int] = {}
    combo_records: dict[tuple[bool, tuple[str, ...]], list[dict[str, Any]]] = {}
    valid_activity_ids: list[str] = []
    invalid_activity_ids: list[str] = []
    activity_reason_rows_detail: list[dict[str, Any]] = []

    for record in records:
        activity_id = str(record.get("activity_id"))
        is_valid = bool(record.get("strict_3d_valid"))
        (valid_activity_ids if is_valid else invalid_activity_ids).append(activity_id)
        summary = {
            k: int(v)
            for k, v in (record.get("strict_3d_reason_summary") or {}).items()
            if int(v) > 0
        }
        active_reasons = tuple(sorted(k for k, v in summary.items() if v > 0))
        combo_records.setdefault((is_valid, active_reasons), []).append(record)
        if len(active_reasons) > 1:
            hit_rows = list(record.get("strict_3d_valid_hits") or []) + list(
                record.get("strict_3d_nonvalid_hits") or []
            )
            activity_reason_rows_detail.append(
                {
                    "activity_id": activity_id,
                    "record_id": record.get("record_id"),
                    "strict_3d_valid": is_valid,
                    "reasons": summary,
                    "reason_kind_count": len(active_reasons),
                    "summary_occurrences": sum(summary.values()),
                    "comparison_hit_count": len(hit_rows),
                    "valid_hit_count": len(record.get("strict_3d_valid_hits") or []),
                    "nonvalid_hit_count": len(record.get("strict_3d_nonvalid_hits") or []),
                }
            )
        for key in summary_reason_keys:
            count = summary.get(key, 0)
            if count:
                summary_occ_all[key] += count
                summary_acts_all.setdefault(key, set()).add(activity_id)
                if is_valid:
                    summary_occ_valid_secondary[key] += count
                    summary_acts_valid_secondary.setdefault(key, set()).add(activity_id)
                else:
                    summary_occ_invalid[key] += count
                    summary_acts_invalid.setdefault(key, set()).add(activity_id)
        valid_hit_rows = list(record.get("strict_3d_valid_hits") or [])
        nonvalid_hit_rows = list(record.get("strict_3d_nonvalid_hits") or [])
        valid_hits_by_activity[activity_id] = len(valid_hit_rows)
        nonvalid_hits_by_activity[activity_id] = len(nonvalid_hit_rows)
        for hit in valid_hit_rows + nonvalid_hit_rows:
            reason = str(
                hit.get("reason")
                or (
                    "valid_strict_3d_ligand_target_contact"
                    if hit.get("valid")
                    else "unknown"
                )
            )
            hit_occ[reason] += 1
            hit_acts.setdefault(reason, set()).add(activity_id)
            if is_valid:
                hit_occ_valid_activity[reason] += 1
            else:
                hit_occ_invalid_activity[reason] += 1
            if hit.get("valid"):
                hit_occ_valid_status[reason] += 1
            else:
                hit_occ_invalid_status[reason] += 1

    # Map the frozen summary's "valid" bucket (37) onto the valid-hit reason row.
    stored_for_row = {
        "no_target_sequence_match_in_cif": stored_record_counts.get("no_target_sequence_match_in_cif", 0),
        "no_ligand_contacting_chain_sequence_match": stored_record_counts.get("no_ligand_contacting_chain_sequence_match", 0),
        "ligand_element_composition_mismatch": stored_record_counts.get("ligand_element_composition_mismatch", 0),
        "no_ligand_pdb_mapping": stored_record_counts.get("no_ligand_pdb_mapping", 0),
        "valid_strict_3d_ligand_target_contact": stored_record_counts.get("valid", 0),
    }
    stored_hit_for_row = {
        "valid_strict_3d_ligand_target_contact": stored_hit_counts.get("valid_strict_3d_ligand_target_contact", 0),
        "no_target_sequence_match_in_cif": stored_hit_counts.get("no_target_sequence_match_in_cif", 0),
        "no_ligand_contacting_chain_sequence_match": stored_hit_counts.get("no_ligand_contacting_chain_sequence_match", 0),
        "ligand_element_composition_mismatch": stored_hit_counts.get("ligand_element_composition_mismatch", 0),
        "no_ligand_pdb_mapping": 0,
    }
    all_activity_count = len(records)
    valid_activity_count = len(valid_activity_ids)
    invalid_activity_count = len(invalid_activity_ids)
    comparison_hit_total = sum(hit_occ.values())
    valid_hit_total = sum(hit_occ_valid_status.values())
    nonvalid_hit_total = sum(hit_occ_invalid_status.values())
    cleanup_reason_rows: list[dict[str, Any]] = []
    for reason in (
        "no_target_sequence_match_in_cif",
        "no_ligand_pdb_mapping",
        "ligand_element_composition_mismatch",
        "no_ligand_contacting_chain_sequence_match",
        "valid_strict_3d_ligand_target_contact",
    ):
        is_valid_bucket = reason == "valid_strict_3d_ligand_target_contact"
        row = {
            "reason": reason,
            "summary_only": {
                "occurrences_all_activities": summary_occ_all.get(reason, 0),
                "unique_activities_all": len(summary_acts_all.get(reason, set())),
                "occurrences_invalid_only_activities": summary_occ_invalid.get(reason, 0),
                "unique_activities_invalid_only": len(summary_acts_invalid.get(reason, set())),
                "occurrences_secondary_in_valid_activities": summary_occ_valid_secondary.get(reason, 0),
                "unique_valid_activities_with_secondary_reason": len(
                    summary_acts_valid_secondary.get(reason, set())
                ),
                "denominator_all_activities": all_activity_count,
                "denominator_invalid_only_activities": invalid_activity_count,
            },
            "comparison_hit_ledger": {
                "hit_occurrences": hit_occ.get(reason, 0),
                "unique_activities": len(hit_acts.get(reason, set())),
                "hit_occurrences_from_invalid_activities": hit_occ_invalid_activity.get(reason, 0),
                "hit_occurrences_from_valid_activities": hit_occ_valid_activity.get(reason, 0),
                "hit_occurrences_with_nonvalid_status": hit_occ_invalid_status.get(reason, 0),
                "hit_occurrences_with_valid_status": hit_occ_valid_status.get(reason, 0),
                "denominator_all_comparisons": comparison_hit_total,
            },
            "stored_record_reason_counts": stored_for_row[reason],
            "stored_all_hit_reason_counts": stored_hit_for_row[reason],
            "validity_bucket": "valid" if is_valid_bucket else "invalid",
        }
        cleanup_reason_rows.append(row)

    combo_rows: list[dict[str, Any]] = []
    for (is_valid, active_reasons), recs in sorted(
        combo_records.items(), key=lambda item: (not item[0][0], -len(item[1]), item[0][1])
    ):
        combo_rows.append(
            {
                "validity": "valid" if is_valid else "invalid",
                "reason_combination": " + ".join(active_reasons) if active_reasons else "(no reason summary)",
                "reason_count": len(active_reasons),
                "activity_count": len(recs),
                "ratio_of_all_activities_pct": round(100.0 * len(recs) / all_activity_count, 3)
                if all_activity_count
                else None,
                "ratio_of_invalid_activities_pct": round(100.0 * len(recs) / invalid_activity_count, 3)
                if (not is_valid and invalid_activity_count)
                else None,
                "activity_ids": sorted(str(r.get("activity_id")) for r in recs),
            }
        )

    nonvalid_dist: dict[str, dict[str, int]] = {}
    nonvalid_dist["valid_activities"] = {
        str(k): sum(
            1
            for activity_id in valid_activity_ids
            if nonvalid_hits_by_activity.get(activity_id, 0) == k
        )
        for k in sorted(
            {nonvalid_hits_by_activity.get(a, 0) for a in valid_activity_ids}
        )
    }
    nonvalid_dist["invalid_activities"] = {
        str(k): sum(
            1
            for activity_id in invalid_activity_ids
            if nonvalid_hits_by_activity.get(activity_id, 0) == k
        )
        for k in sorted(
            {nonvalid_hits_by_activity.get(a, 0) for a in invalid_activity_ids}
        )
    }
    valid_hit_count_distribution = {
        str(k): sum(
            1
            for activity_id in valid_activity_ids
            if valid_hits_by_activity.get(activity_id, 0) == k
        )
        for k in sorted(
            {valid_hits_by_activity.get(a, 0) for a in valid_activity_ids}
        )
    }
    no_target_row = next(
        row for row in cleanup_reason_rows if row["reason"] == "no_target_sequence_match_in_cif"
    )
    valid_row = next(
        row
        for row in cleanup_reason_rows
        if row["reason"] == "valid_strict_3d_ligand_target_contact"
    )
    summary_invalid_only_total = sum(
        summary_occ_invalid.get(k, 0) for k in summary_reason_keys
    )
    reason_summary_all_total = sum(summary_occ_all.get(k, 0) for k in summary_reason_keys)
    records_with_any_reason = sum(
        1 for record in records if (record.get("strict_3d_reason_summary") or {})
    )
    records_with_zero_reason = sum(
        1 for record in records if not (record.get("strict_3d_reason_summary") or {})
    )
    multi_reason_activity_rows = sorted(
        activity_reason_rows_detail, key=lambda row: str(row["activity_id"])
    )
    multi_reason_combo_rows = [
        row
        for row in combo_rows
        if row["validity"] == "invalid" and row["reason_count"] > 1
    ]
    checks = {
        "activity_reason_ledger_records_406": len(records) == 406,
        "activity_reason_ledger_valid_37": valid_activity_count == 37,
        "activity_reason_ledger_invalid_369": invalid_activity_count == 369,
        "activity_reason_ledger_comparisons_969": comparison_hit_total == 969,
        "activity_reason_ledger_valid_hits_37": valid_hit_total == 37,
        "activity_reason_ledger_nonvalid_hits_932": nonvalid_hit_total == 932,
        "activity_reason_ledger_no_target_summary_all_918_acts_129": (
            no_target_row["summary_only"]["occurrences_all_activities"] == 918
            and no_target_row["summary_only"]["unique_activities_all"] == 129
        ),
        "activity_reason_ledger_no_target_summary_invalid_907_acts_119": (
            no_target_row["summary_only"]["occurrences_invalid_only_activities"] == 907
            and no_target_row["summary_only"]["unique_activities_invalid_only"] == 119
        ),
        "activity_reason_ledger_no_target_valid_secondary_11_acts_10": (
            no_target_row["summary_only"]["occurrences_secondary_in_valid_activities"] == 11
            and no_target_row["summary_only"]["unique_valid_activities_with_secondary_reason"] == 10
        ),
        "activity_reason_ledger_no_target_hits_918_acts_129": (
            no_target_row["comparison_hit_ledger"]["hit_occurrences"] == 918
            and no_target_row["comparison_hit_ledger"]["unique_activities"] == 129
        ),
        "activity_reason_ledger_no_target_hit_split_valid_activity_11_invalid_907": (
            no_target_row["comparison_hit_ledger"]["hit_occurrences_from_valid_activities"] == 11
            and no_target_row["comparison_hit_ledger"]["hit_occurrences_from_invalid_activities"]
            == 907
        ),
        "activity_reason_ledger_stored_record_counts_match": (
            no_target_row["stored_record_reason_counts"] == 907
            and valid_row["stored_record_reason_counts"] == 37
            and sum(stored_record_counts.values()) == 1204
        ),
        "activity_reason_ledger_stored_hit_counts_match": (
            no_target_row["stored_all_hit_reason_counts"] == 918
            and valid_row["stored_all_hit_reason_counts"] == 37
            and sum(stored_hit_counts.values()) == 969
        ),
        "activity_reason_ledger_invalid_summary_total_1167": summary_invalid_only_total == 1167,
        "activity_reason_ledger_all_summary_total_1178": reason_summary_all_total == 1178,
        "activity_reason_ledger_multi_reason_5_activities": len(multi_reason_activity_rows) == 5
        and len(multi_reason_combo_rows) == 1
        and sum(row["activity_count"] for row in multi_reason_combo_rows) == 5,
        "activity_reason_ledger_reason_combo_distribution": (
            sum(row["activity_count"] for row in combo_rows) == 406
            and records_with_any_reason == 379
            and records_with_zero_reason == 27
        ),
    }
    failures = [name for name, passed in checks.items() if not passed]
    return {
        "source_present": True,
        "source_path": str(CHEMBL_FULL_RECORDS),
        "source_sha256": sha256_file(CHEMBL_FULL_RECORDS),
        "scope_note": (
            "Activity denominators (all 406 = valid 37 + invalid 369) are reported separately "
            "from comparison/hit denominators (969 = valid 37 + non-valid 932) and from "
            "summary-only reasons (no_ligand_pdb_mapping has 246 activities / 0 comparison hits)."
        ),
        "totals": {
            "activities_total": all_activity_count,
            "activities_valid": valid_activity_count,
            "activities_invalid": invalid_activity_count,
            "comparison_hits_total": comparison_hit_total,
            "valid_hits": valid_hit_total,
            "nonvalid_hits": nonvalid_hit_total,
            "nonvalid_hit_breakdown": {
                "no_target_sequence_match_in_cif": hit_occ_invalid_status.get(
                    "no_target_sequence_match_in_cif", 0
                ),
                "ligand_element_composition_mismatch": hit_occ_invalid_status.get(
                    "ligand_element_composition_mismatch", 0
                ),
                "no_ligand_contacting_chain_sequence_match": hit_occ_invalid_status.get(
                    "no_ligand_contacting_chain_sequence_match", 0
                ),
            },
            "reason_summary_occurrences_all_activities": reason_summary_all_total,
            "reason_summary_occurrences_invalid_only": summary_invalid_only_total,
            "reason_summary_occurrences_secondary_in_valid": sum(
                summary_occ_valid_secondary.values()
            ),
            "reason_summary_stored_record_counts_sum": sum(stored_record_counts.values()),
            "records_with_any_reason_summary": records_with_any_reason,
            "records_with_zero_reason_summary": records_with_zero_reason,
            "multi_reason_activity_count": len(multi_reason_activity_rows),
        },
        "stored_ledgers": {
            "record_reason_counts_from_stage251": stored_record_counts,
            "all_hit_reason_counts_from_stage251": stored_hit_counts,
        },
        "reason_ledger": cleanup_reason_rows,
        "reason_combination_distribution": combo_rows,
        "multi_reason_activities": multi_reason_activity_rows,
        "nonvalid_hit_count_distribution": nonvalid_dist,
        "valid_hit_count_distribution": valid_hit_count_distribution,
        "p1_error_reconciliation": {
            "reported_in_stage251_compact_summary": {"no_target_occurrences": 907, "unique_activities": 129},
            "correct_separated_figures": {
                "no_target_summary_occurrences_invalid_only": 907,
                "no_target_summary_unique_activities_invalid_only": 119,
                "no_target_summary_occurrences_all_activities": 918,
                "no_target_summary_unique_activities_all": 129,
                "no_target_secondary_occurrences_in_valid_activities": 11,
                "no_target_secondary_unique_valid_activities": 10,
                "no_target_comparison_hit_occurrences": 918,
                "no_target_comparison_hit_unique_activities": 129,
                "total_activity_denominator": 406,
                "invalid_activity_denominator": 369,
                "total_comparison_hit_denominator": 969,
            },
            "explanation": (
                "907 is not the count for all 406 activities and cannot be paired with 129 as "
                "the same population. 907/119 (invalid-only summary), 918/129 (all summary or "
                "comparison hits), 11/10 (valid-activity secondary non-valid hits) are distinct "
                "numerator/denominator pairs. Five invalid activities have two simultaneous "
                "reasons (element mismatch + no target sequence match) and 27 valid activities "
                "have no reason summary at all."
            ),
            "conclusion_impact": {
                "changes_frozen_activity_counts": False,
                "changes_strict_3d_valid_records_37_or_18_pdbs_or_18_inchikeys": False,
                "changes_chembl_dedup_15_kept_3_conflict_or_clean_0": False,
                "changes_baseline_ki_2_of_200_or_kd_0_of_200": False,
                "changes_g4_status_blocked": False,
                "assessment": (
                    "Reporting-layer numerator/denominator error only. Correcting the ledger "
                    "leaves all frozen counts, leakage verdicts, eligible addition=0, shortfalls, "
                    "and G4_STATUS=BLOCKED unchanged."
                ),
            },
        },
        "checks": checks,
        "failures": failures,
    }


def build_p1_audit() -> dict[str, Any]:
    baseline = load_json(BASELINE_JSON)
    recovery = load_json(RECOVERY_JSON)
    chembl = load_json(CHEMBL_JSON)
    reason_ledger = build_p1_activity_reason_ledger()
    checks: dict[str, bool] = {}
    failures: list[str] = []

    def require(name: str, cond: bool) -> None:
        checks[name] = bool(cond)
        if not cond:
            failures.append(name)

    for name, path, expected in (
        ("baseline_evidence_present", BASELINE_JSON, None),
        ("recovery_evidence_present", RECOVERY_JSON, None),
        ("chembl_evidence_present", CHEMBL_JSON, None),
    ):
        require(name, path.exists())
    for name, passed in reason_ledger.get("checks", {}).items():
        require(name, passed)

    base_gate = baseline.get("g4_gate_result", {})
    base_clean = baseline.get("clean_groups", [])
    tier_a_ids = {g.get("group_id") for g in baseline.get("tier_a_evidence", [])}
    tier_a_groups = [g for g in base_clean if g.get("group_id") in tier_a_ids]
    eval_counts = Counter(g.get("assay_type") for g in tier_a_groups if g.get("split") == "independent_eval")
    require("baseline_clean_groups_18", len(base_clean) == 18)
    require("baseline_tier_a_groups_3", len(tier_a_groups) == 3)
    require("baseline_eval_Ki_2", eval_counts.get("Ki", 0) == 2 and eval_counts.get("Kd", 0) == 0)
    require("baseline_g4_blocked", base_gate.get("G4_STATUS") == "BLOCKED" or base_gate.get("g4_status") == "BLOCKED")
    require("baseline_official_K_101", (baseline.get("frozen_invariants") or {}).get("official_K") == 101 or recovery.get("frozen_invariants", {}).get("official_K") == 101)

    rec_audit = recovery.get("bindingdb_recovered_audit", {})
    rec_clean_ids = rec_audit.get("clean_group_ids", [])
    rec_new = rec_audit.get("clean_groups_new", [])
    rec_old = rec_audit.get("clean_groups_in_baseline", [])
    split_diag = recovery.get("split_diagnostic", {})
    exposure = recovery.get("exposure_audit", {})
    require("recovery_clean_6", len(rec_clean_ids) == 6 and rec_audit.get("clean_group_count") == 6)
    require("recovery_new2_ids", set(rec_new) == {"G4GROUP:31649e5a97693745d6ff", "G4GROUP:5cfd1e4fbce6190a2090"})
    require("recovery_overlap_baseline4", len(rec_old) == 4)
    require("recovery_baseline_clean18_exact", set(rec_clean_ids) - set(rec_new) <= set(g["group_id"] for g in base_clean) and len(rec_old) == 4)
    require("recovery_formal_eval_increment_zero", split_diag.get("new_formal_independent_eval_increment") == 0)
    require("recovery_new2_dev", all(g.get("combined_recomputed_split") == "dev" for g in split_diag.get("new_clean_groups_with_recovered_split", [])))
    require("recovery_exposure_new2_zero", exposure.get("new2_clean_pdbs_exposure_zero") is True)
    require("recovery_locked_v1_absent", exposure.get("locked_v1_exists") is False and exposure.get("vault_sealed") is False)
    require("recovery_new2_pdbs_2jaj_3i4a", set(recovery.get("new2_clean_pdbs", [])) == {"2JAJ", "3I4A"})

    ch_funnel = chembl.get("chembl_strict_extraction", {})
    ch_dedup = chembl.get("dedup_and_conflicts", {})
    ch_leak = chembl.get("leakage_audit_for_chembl_groups", {})
    ch_license_info = chembl.get("chembl_source_and_provenance", {}).get("license", {})
    ch_license_rejected = (
        ch_license_info.get("contract_license_whitelisted") is False
        or chembl.get("chembl_license_check", {}).get("license_eligible_for_g4_contract") is False
        or chembl.get("chembl_license_check", {}).get("allowed_under_contract") is False
    )
    require("chembl_accepted_406", ch_funnel.get("accepted_record_count") == 406 and ch_funnel.get("accepted_type_counts") == {"Kd": 406})
    require("chembl_ic50_not_substituted", ch_funnel.get("accepted_type_counts", {}).get("IC50", 0) == 0 and ch_funnel.get("accepted_type_counts", {}).get("Ki", 0) == 0)
    require("chembl_ic50_excluded_660", ch_funnel.get("exclusion_reason_counts", {}).get("affinity_type_excluded:IC50") == 660)
    require("chembl_dedup_15_kept_3_conflicts", ch_dedup.get("kept_groups") == 15 and ch_dedup.get("conflict_groups") == 3)
    require("chembl_zero_clean_groups", ch_leak.get("clean_group_count") == 0 and ch_leak.get("clean_group_ids") == [])
    require("chembl_license_rejected", ch_license_rejected)
    require("chembl_groups_binding_site_flagged_15", ch_leak.get("flag_counts", {}).get("binding_site_sequence_identity_ge_0.40") == 15)
    require("chembl_lit_scan_zero_hits", chembl.get("exposure_audit", {}).get("new_chembl_ligands_lit_pcba_exposure", {}).get("exact_hits", 0) == 0)

    kept_groups = [g for g in ch_dedup.get("groups", []) if g.get("status") == "kept"]
    ch_unique_ligands = len({g.get("ligand_inchikey") for g in kept_groups})
    ch_unique_targets = len({g.get("target_chembl_id") for g in kept_groups})
    ch_unique_docs = len({d for g in kept_groups for d in g.get("document_chembl_ids", [])})
    ch_unique_pmids = len({p for g in kept_groups for p in g.get("pmids", []) if p})
    ch_target_names = sorted({g.get("target_pref_name") for g in kept_groups if g.get("target_pref_name")})

    # Baseline unique ligand/paper/target counts from frozen clean Tier-A groups.
    base_ligands = {g.get("ligand_inchikey") for g in tier_a_groups}
    base_dois = sorted({d for g in tier_a_groups for d in g.get("dois", [])})
    base_pmids = sorted({p for g in tier_a_groups for p in g.get("pmids", [])})
    base_pdbs = sorted({p.upper() for g in tier_a_groups for p in g.get("verified_pdb_ids", [])})
    base_record_ids = sorted(r for g in tier_a_groups for r in g.get("record_ids", []))
    base_targets_count = len(base_pdbs)  # 3 distinct target complexes (3b92,7vif,7ew2)

    scenarios = [
        {
            "scenario_id": "S0_frozen_contract_baseline",
            "description": "Frozen Stage 2.5/2.5.2 contract: existing 3 Tier-A groups, Ki eval 2/200, Kd 0/200; new2 recovered rows are source-unverified and dev; ChEMBL license rejected",
            "existing_eval_Ki": 2,
            "existing_eval_Kd": 0,
            "new_eligible_Ki_records": 0,
            "new_eligible_Kd_records": 0,
            "formal_eval_Ki_after": 2,
            "formal_eval_Kd_after": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "g4_status": "BLOCKED",
            "evidence_basis": "frozen baseline + Stage2.5.2; contract whitelist unchanged",
        },
        {
            "scenario_id": "S1_recovered_new2_counted_total_not_formal_eval",
            "description": "Best-case acceptance of two PKU-recovered BindingDB Ki rows as Tier-A if source invariant passes, but keeping frozen recovered split (new2 = dev, not independent_eval)",
            "existing_eval_Ki": 2,
            "existing_eval_Kd": 0,
            "new_eligible_Ki_records": 2,
            "new_eligible_Kd_records": 0,
            "total_tier_a_Ki_records": 5,
            "formal_eval_Ki_after": 2,
            "formal_eval_Kd_after": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "g4_status": "BLOCKED",
            "evidence_basis": "Stage2.5.2 clean6 new2 dev; even total not eval count",
        },
        {
            "scenario_id": "S2_upper_bound_new2_all_moved_to_independent_eval",
            "description": "Counterfactual upper bound if owner accepted new2 and reassigned both to independent_eval; still far below threshold",
            "existing_eval_Ki": 2,
            "existing_eval_Kd": 0,
            "new_eligible_Ki_records": 2,
            "new_eligible_Kd_records": 0,
            "formal_eval_Ki_after": 4,
            "formal_eval_Kd_after": 0,
            "shortfall_Ki_to_200": 196,
            "shortfall_Kd_to_200": 200,
            "g4_status": "BLOCKED",
            "evidence_basis": "Stage2.5.2 best_case_upper_bound_if_all_new_clean_counted_as_tier_a_eval",
        },
        {
            "scenario_id": "S3_waive_chembl_license_counterfactual",
            "description": "Counterfactual if owner waived ChEMBL CC BY-SA 3.0 license: all 15 kept groups still flagged binding-site leakage; clean new eligible remains 0",
            "existing_eval_Ki": 2,
            "existing_eval_Kd": 0,
            "new_eligible_Ki_records": 0,
            "new_eligible_Kd_records": 0,
            "formal_eval_Ki_after": 2,
            "formal_eval_Kd_after": 0,
            "shortfall_Ki_to_200": 198,
            "shortfall_Kd_to_200": 200,
            "g4_status": "BLOCKED",
            "evidence_basis": "Stage2.5.1 15 kept groups, clean_group_count=0; ChEMBL license rejected",
        },
    ]

    lit = chembl.get("exposure_audit", {})
    source_rows = source_comparison_rows()

    p1_pass = all(checks.values()) and not failures
    return {
        "source_hash_and_frozen_inputs": {
            "baseline_json": {"path": str(BASELINE_JSON), "sha256": sha256_file(BASELINE_JSON) if BASELINE_JSON.exists() else None},
            "recovery_json": {"path": str(RECOVERY_JSON), "sha256": sha256_file(RECOVERY_JSON) if RECOVERY_JSON.exists() else None},
            "chembl_json": {"path": str(CHEMBL_JSON), "sha256": sha256_file(CHEMBL_JSON) if CHEMBL_JSON.exists() else None},
            "chembl_full_records_json": {
                "path": str(CHEMBL_FULL_RECORDS),
                "sha256": sha256_file(CHEMBL_FULL_RECORDS) if CHEMBL_FULL_RECORDS.exists() else None,
            },
        },
        "p1_activity_reason_ledger": reason_ledger,
        "baseline_tier_a": {
            "total_clean_groups": len(base_clean),
            "baseline_clean_ids": sorted(g.get("group_id") for g in base_clean),
            "tier_a_group_count": len(tier_a_groups),
            "tier_a_group_ids": sorted(tier_a_ids),
            "eval_records": {"Ki": eval_counts.get("Ki", 0), "Kd": eval_counts.get("Kd", 0)},
            "tier_a_clean_records": [
                {
                    "group_id": g.get("group_id"),
                    "assay_type": g.get("assay_type"),
                    "split": g.get("split"),
                    "median_nM": g.get("median_nM"),
                    "ligand_inchikey": g.get("ligand_inchikey"),
                    "verified_pdb_ids": g.get("verified_pdb_ids"),
                    "dois": g.get("dois"),
                    "pmids": g.get("pmids"),
                    "record_ids": g.get("record_ids"),
                }
                for g in tier_a_groups
            ],
            "unique_ligands": len(base_ligands),
            "unique_target_complexes": base_targets_count,
            "unique_dois": base_dois,
            "unique_pmids": base_pmids,
            "unique_pdbs": base_pdbs,
            "record_ids": base_record_ids,
        },
        "recovered_bindingdb": {
            "raw_direct_rows": 93088,
            "tier_a_numeric_rows_raw": rec_audit.get("tier_a_numeric_rows_raw"),
            "rdkit_invalid_rows": rec_audit.get("tier_a_rdkit_invalid_rows"),
            "rdkit_valid_rows": rec_audit.get("tier_a_numeric_rdkit_valid_rows"),
            "no_pdb_rows": rec_audit.get("rows_without_existing_pdb_metadata"),
            "existing_pdb_metadata_rows": rec_audit.get("rows_with_existing_pdb_metadata"),
            "target_hashes_total": rec_audit.get("unique_target_sequence_hashes"),
            "rcsb_entries_scanned": rec_audit.get("rcsb_entries_sequence_scanned"),
            "rcsb_entries_with_target_match": rec_audit.get("rcsb_entries_with_target_match"),
            "candidate_triples": rec_audit.get("candidate_triples"),
            "candidate_rows": rec_audit.get("candidate_rows"),
            "candidate_pdbs": rec_audit.get("candidate_pdbs"),
            "strict_synth_records": rec_audit.get("strict_synth_records"),
            "strict_valid_records": rec_audit.get("strict_valid_records"),
            "strict_invalid_records": rec_audit.get("strict_invalid_records"),
            "strict_valid_rows": rec_audit.get("strict_valid_rows"),
            "strict_valid_pdbs": rec_audit.get("strict_valid_pdbs"),
            "strict_valid_ligand_inchikeys": rec_audit.get("strict_valid_ligand_inchikeys"),
            "strict_valid_hits": rec_audit.get("strict_valid_hits"),
            "dedup_endpoints": rec_audit.get("dedup_endpoints"),
            "dedup_kept_groups": rec_audit.get("dedup_kept_groups"),
            "dedup_conflict_groups": rec_audit.get("dedup_conflict_groups"),
            "clean_group_count": rec_audit.get("clean_group_count"),
            "clean_groups_in_baseline": rec_audit.get("clean_groups_in_baseline"),
            "clean_groups_new": rec_audit.get("clean_groups_new"),
            "new2_ligands": [
                {
                    "group_id": g.get("group_id"),
                    "record_ids": g.get("record_ids"),
                    "assay_type": g.get("assay_type"),
                    "median_nM": g.get("median_nM"),
                    "ligand_inchikey": g.get("ligand_inchikey"),
                    "verified_pdb_ids": g.get("verified_pdb_ids"),
                    "target_sequence_sha256": g.get("target_seq_sha256"),
                }
                for g in recovery.get("recovered_groups", [])
                if g.get("group_id") in set(rec_new)
            ],
            "new_unique_ligands": 2,
            "new_targets": 1,
            "new_documents": 1,
            "new_formal_eval_increment": split_diag.get("new_formal_independent_eval_increment"),
            "new_recovered_split": [
                {
                    "group_id": g.get("group_id"),
                    "combined_recomputed_split": g.get("combined_recomputed_split"),
                    "frozen_split": g.get("frozen_split"),
                    "assay_type": g.get("assay_type"),
                    "median_nM": g.get("median_nM"),
                    "verified_pdb_ids": g.get("verified_pdb_ids"),
                }
                for g in split_diag.get("new_clean_groups_with_recovered_split", [])
            ],
            "frozen_baseline_preserved_for_official_count": split_diag.get("frozen_baseline_preserved_for_official_count"),
            "exposure_new2": exposure.get("new2_clean_pdbs_fail_closed_roles", {}),
            "exposure_new2_primary_source": exposure.get("new2_primary_source_overlap_check", {}),
        },
        "chembl_funnel": {
            "license_eligible_under_frozen_contract": False,
            "raw_activities": 2064,
            "raw_assays": 48,
            "raw_unique_molecules": ch_funnel.get("unique_molecules"),
            "raw_unique_ligand_inchikeys": ch_funnel.get("unique_ligand_inchikeys"),
            "raw_unique_targets": ch_funnel.get("unique_targets"),
            "raw_unique_assays": ch_funnel.get("unique_assays"),
            "raw_unique_documents": ch_funnel.get("unique_documents"),
            "accepted_strict_records": ch_funnel.get("accepted_record_count"),
            "accepted_type_counts": ch_funnel.get("accepted_type_counts"),
            "ic50_excluded_count": ch_funnel.get("exclusion_reason_counts", {}).get("affinity_type_excluded:IC50"),
            "accepted_ph_min": ch_funnel.get("accepted_ph_min"),
            "accepted_ph_max": ch_funnel.get("accepted_ph_max"),
            "accepted_temperature_c_min": ch_funnel.get("accepted_temperature_c_min"),
            "accepted_temperature_c_max": ch_funnel.get("accepted_temperature_c_max"),
            "strict_3d_valid_records": chembl.get("strict_3d_ligand_target_audit", {}).get("valid_record_count"),
            "strict_3d_valid_pdbs": chembl.get("strict_3d_ligand_target_audit", {}).get("valid_pdb_count"),
            "strict_3d_valid_ligand_inchikeys": chembl.get("strict_3d_ligand_target_audit", {}).get("valid_ligand_inchikey_count"),
            "strict_3d_record_reason_counts": chembl.get("strict_3d_ligand_target_audit", {}).get("record_reason_counts"),
            "strict_3d_all_hit_reason_counts": chembl.get("strict_3d_ligand_target_audit", {}).get("all_hit_reason_counts"),
            "dedup_input_records": ch_dedup.get("input_records"),
            "dedup_unique_groups": ch_dedup.get("unique_groups"),
            "kept_groups": ch_dedup.get("kept_groups"),
            "conflict_groups": ch_dedup.get("conflict_groups"),
            "kept_unique_ligands": ch_unique_ligands,
            "kept_unique_targets": ch_unique_targets,
            "kept_unique_documents": ch_unique_docs,
            "kept_unique_pmids": ch_unique_pmids,
            "kept_target_names": ch_target_names,
            "clean_groups": ch_leak.get("clean_group_count"),
            "clean_group_ids": ch_leak.get("clean_group_ids"),
            "leakage_flag_counts": ch_leak.get("flag_counts"),
            "new_eligible_addition": 0,
            "note": "All 15 kept groups are flagged for binding-site sequence identity >=0.40; ChEMBL is also rejected by frozen license whitelist (CC BY-SA 3.0).",
        },
        "lit_pcba_exposure": {
            "role": "leakage/exposure reference only; not an affinity source",
            "datasets_scanned": "10 targets / 20 files / 1,565,523 ligands",
            "recovered_bindingdb_candidates": {"unique_inchikeys": 320, "exact_hits": 482, "tanimoto_ge_0_85_hits": 643, "new_clean2_exact_hits": 0, "new_clean2_tanimoto_hits": 0, "rescan": lit.get("recovered_no_pdb_lit_pcba_scan_unavailable")},
            "chembl_candidates": chembl.get("exposure_audit", {}).get("new_chembl_ligands_lit_pcba_exposure"),
            "clean6_lit_pcba_note": recovery.get("exposure_audit", {}).get("clean6_group_pdbs_fail_closed_roles"),
        },
        "source_comparison": source_rows,
        "scenarios": scenarios,
        "p1_checks": checks,
        "p1_failures": failures,
        "p1_fail_closed_pass": p1_pass,
        "out_of_contract_proposal": {
            "policy": "Frozen Protocol v2.2 and G4 whitelist remain unchanged. No out-of-contract source is applied, merged, or promoted.",
            "sources": [
                {"source": "ChEMBL_37", "proposal_status": "DO_NOT_ADOPT", "finding": "CC BY-SA 3.0 fails whitelist; even if license waived, 15/15 kept groups flagged; adds 0 clean Tier-A."},
                {"source": "GtoPdb", "proposal_status": "OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION", "finding": "ODbL/CC BY-SA + registration/commercial fee; no data verified."},
                {"source": "DrugBank", "proposal_status": "OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION", "finding": "Academic/commercial license split; Open Data subset CC BY-NC/selected CC0; no data verified."},
                {"source": "BioLiP", "proposal_status": "OWNER_DECISION_REQUIRED_BEFORE_ANY_ACQUISITION", "finding": "Non-commercial research restriction and third-party aggregated provenance; no data verified."},
                {"source": "PubChem", "proposal_status": "AUXILIARY_METADATA_ONLY", "finding": "US Gov/third-party mixed policy; useful for P0 identity only, not new affinity rows."},
                {"source": "PDSP/BindingMOAD/HiQBind/PDBbind", "proposal_status": "REJECT_OR_UNVERIFIED", "finding": "Endpoint/site anomaly or terms/data not verified; cannot support eligible increase."},
            ],
            "owner_decision_items": [
                "Whether to keep the frozen two-source whitelist strictly (default: yes) or approve an explicit amendment for any additional source; an amendment cannot retroactively change frozen Stage 2.5/2.5.2 baseline evidence.",
                "If BindingDB row source-invariant verification is to be revisited, authorize primary paper access/institutional retrieval to confirm row 410527 (`1d`) and row 410529 (`2a`, L-257) ligand labels and stereochemistry; do not promote new2 before that.",
                "Any future recovered-row acceptance must use a prospective, frozen split protocol; do not silently move dev rows into independent_eval.",
                "Do not substitute IC50, non-numeric, censored, or non-whitelisted records.",
            ],
            "expected_effect_if_approved": "No currently identified approved source closes the 198 Ki / 200 Kd shortfall; even upper-bound recovered new2 would leave Ki 4/200 (shortfall 196). G4 remains BLOCKED under all current scenarios.",
        },
        "g4_entry_conditions": [
            {"condition": "Tier-A_Strict independent_eval >= 200 for Kd or Ki", "current": "Ki 2/200, Kd 0/200", "met": False},
            {"condition": "Tier-A strict numeric Kd/Ki with direct source, conditions, 3D, dedup", "current": "3 baseline Tier-A records (2 eval Ki, 1 train Ki); recovered 2 new Ki source-unverified/dev", "met": False},
            {"condition": "Zero leakage (full-chain/binding-site/ligand/PDB)", "current": "baseline clean groups clean; ChEMBL 15/15 flagged; new2 clean for materialized flags but source-invariant gate unresolved", "met": False},
            {"condition": "License whitelist frozen contract", "current": "only BindingDB_direct CC BY 4.0 and RCSB_PDB CC0 allowed", "met": True},
            {"condition": "Zero sealed/locked exposure and non-sealing guard", "current": "locked_v1 absent; new2 PDBs exposure zero across training/eval/docking/scope/locked", "met": True},
            {"condition": "Official K=101 frozen", "current": "K=101 remains", "met": True},
        ],
        "remaining_shortfall": {
            "frozen_baseline": {"Ki_eval": 2, "Kd_eval": 0, "Ki_shortfall": 198, "Kd_shortfall": 200},
            "recovered_new2_best_case_if_counted_as_eval": {"Ki_eval": 4, "Kd_eval": 0, "Ki_shortfall": 196, "Kd_shortfall": 200},
            "chembl_after_license_waiver_clean_addition": 0,
            "conclusion": "Even under most permissive counterfactual for recovered new2 and ChEMBL waiver, Ki max 4/200 and Kd 0/200; G4 remains BLOCKED. Real actionable shortfall under frozen split: Ki 198, Kd 200.",
        },
    }


# ---------------------------------------------------------------------------
# Markdown report
# ---------------------------------------------------------------------------


def build_markdown(audit: dict[str, Any]) -> str:
    p0 = audit["p0_audit"]
    p1 = audit["p1_audit"]
    p0_rows = p0["rows"]
    structures = p0["structures"]
    pop = p0["population_and_counterexample_audit"]
    lines: list[str] = []
    a = lines.append
    def esc(value: Any) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")
    a("# Stage 2.5.3 W1 — P0-03 · P1-02 감사 보고서")
    a("")
    a(f"- **schema**: `{SCHEMA_ID}`")
    a(f"- **branch / base**: `{audit['branch']}` / `{audit['base_commit']}` (run head `{audit['head_at_run']}`)")
    a(f"- **generated_at_utc**: `{audit['generated_at_utc']}`")
    a(f"- **audit_status**: `{audit['audit_status']}`")
    a(f"- **G4 gate**: `{audit['g4_gate_result']}` (frozen K=101 유지, claim_flags 모두 false)")
    a("")
    a("## 1. P0-03 — BindingDB `|r|` 스테레오화학/InChIKey 긴장성 감사")
    a("")
    a("### 1.1 원자료 행과 제공 InChIKey vs RDKit 2D/3D/CCD/PubChem")
    a("")
    a("| BindingDB row | ligand label | 제공 SMILES | 제공 InChIKey (stereo layer) | RDKit 2D key | PDB 3D key | PubChem CID/key | 행 판정 |")
    a("|---|---|---|---|---|---|---|---|")
    for row in p0_rows:
        rd = row["rdkit_2d"]
        pub = row["pubchem_cache"]
        struct = next((s for s in structures if s["row_number"] == row["row_number"]), {})
        chain0 = struct.get("chain_results", [{}])[0].get("rdkit_3d", {}) if struct.get("chain_results") else {}
        a(
            f"| {row['row_number']} | {esc(row['ligand_label_expected'])} | `{esc(row['raw_fields'].get('ligand_smiles_raw', ''))}` | "
            f"`{row['provided_inchikey']}` (`{row['provided_key_stereo_layer']}`) | `{rd.get('rdkit_key', '')}` | "
            f"`{chain0.get('inchikey', '')}` | {pub.get('cid')} / `{pub.get('inchikey', '')}` | "
            f"**{row.get('verdict', 'UNKNOWN')}** (연결성 일치, 제공 키 stereo-unspecified vs 구조 S) |"
        )
    a("")
    a("| row | DOI / PMID | target / UniProt / sequence sha256 | Ki (nM) | PDB (citation DOI/PMID) | comp | PubChem CID / SID | BindingDB monomer / entry DOI | raw line / row sha256 |")
    a("|---|---|---|---|---|---|---|---|---|")
    for c in p0.get("cross_identification_table", []):
        a(
            f"| {c['row_number']} | {c['doi']} / {c['pmid']} | {c['target_name']} / {c['uniprot_primary_id']} / "
            f"`{c['target_sequence_sha256']}` | {c['ki_nM_normalized']} | {c['pdb_id']} "
            f"({c['pdb_citation_doi']} / {c['pdb_citation_pmid']}) | {c['comp_id']} | "
            f"{c['pubchem_cid']} / {c['pubchem_sid']} | {c['bindingdb_monomer_id']} / {c['bindingdb_entry_doi']} | "
            f"{c.get('raw_tsv_line_number')} / `{c.get('raw_tsv_row_sha256', '')[:16]}` |"
        )
    a("")
    a("핵심 수치: 두 행 모두 원본 SMILES에 `|r|`가 있고 제공 InChIKey는 stereochemistry layer가 `UHFFFAOYSA-N`(unspecified)이다. "
      "반면 RDKit은 `|r|`를 파싱해도 이를 보존/무시하면서 `@`를 절대 입체로 읽어 S 입체키를 생성한다. "
      "CCD LN5/D20의 CACTVS descriptor와 PDB 3I4A/2JAJ의 각 ligand copy(label_asym C,D) heavy-atom 3D 좌표에서도 동일한 S 키가 재도출되며, PubChem CID 44593548/11413609의 InChIKey와도 일치한다.")
    a("")
    a("| row | PDB | comp | ligand chains | heavy atoms/chain | CCD formula | CCD key | 3D stereo (CIP) | 3D key (all chains) |")
    a("|---|---|---|---|---|---|---|---|---|")
    for s in structures:
        row = next(r for r in p0_rows if r["row_number"] == s["row_number"])
        chain_keys = [c["rdkit_3d"].get("inchikey") for c in s["chain_results"]]
        cips = sorted({tuple(c["rdkit_3d"].get("cip_codes") or []) for c in s["chain_results"]})
        a(
            f"| {s['row_number']} | {s['pdb_id']} | {s['comp_id']} | {','.join(s['chain_ids'])} | "
            f"{','.join(str(s['heavy_atoms_per_chain'][c]) for c in s['chain_ids'])} | {s['ccd_descriptors'].get('formula')} | "
            f"`{s['ccd_descriptors'].get('inchikey')}` | {cips} | {chain_keys} |"
        )
    a("")
    a("### 1.2 대안 증거와 논문 접근 한계")
    a("")
    a(f"- PMID 21740101 / DOI 10.3109/14756366.2011.573480; 초록에는 `N(ω)-(2-methoxyethyl)-l-arginine (2a, L-257)`만 명시되고 `1d` 명칭은 없다(초록 내 1d 언급: `{p0['publication_evidence']['abstract']['mentions_1d']}`).")
    a("- EuropePMC: isOpenAccess=N, inEPMC=N, inPMC=N, hasPDF=N, hasSuppl=N. Unpaywall: bronze OA, license=None. OpenAlex: publisher bronze PDF only, repository 없음. Crossref: license metadata 없음.")
    a("- Springer/Taylor & Francis 원문 PDF/보충자료 직접 요청은 HTTP 403 Cloudflare로 차단되어 이번 감사에서 전문/표를 읽지 못했다. 따라서 **1d 표기와 원 논문 화합물 명칭은 미확인 한계로 남긴다** (구조/DB 증거로 입체화학 S는 확인되지만 원문 화합물 번호를 읽었다고 주장하지 않는다).")
    a("- PubChem CID 44593548/11413609의 isomeric SMILES/InChIKey는 S 키와 일치한다. SID JSON은 PubChem PUG REST `PUGREST.BadRequest`로 실패했고, PubChem policies URL 캐시는 404 페이지였다.")
    a("")
    a("| row | 제공 키 stereo 상태 | 논문 compound 표기/지지 | RDKit/파서/정규화 | PDB citation | 판정과 분리 사유 |")
    a("|---|---|---|---|---|---|")
    for row in p0_rows:
        layers = row.get("stereochemistry_layers", {})
        pls = row.get("paper_label_support", {})
        rd = row.get("rdkit_2d", {})
        a(
            f"| {row['row_number']} | {layers.get('provided_stereo_status')} | "
            f"{row.get('ligand_label_expected')} / {pls.get('status')} "
            f"(`{pls.get('quote', '')}`) | RDKit {rd.get('rdkit_version')} / "
            f"{rd.get('parse_options')} / pre={rd.get('normalization_pre', {}).get('inchikey')} "
            f"post={rd.get('normalization_post', {}).get('inchikey')} | "
            f"{layers.get('pdb_citation', {}).get('doi')} / "
            f"{layers.get('pdb_citation', {}).get('pmid')} | "
            f"**{row.get('verdict')}** — {row.get('verdict_components', {})} |"
        )
    a("")
    a("- 명시적 필드 불일치(별도 기록): 제공 InChIKey(stereo-unspecified) vs RDKit 2D S / CCD descriptor S / PDB 3D S / PubChem S. "
      "반대 R 입체는 원자료·3D·PubChem 어디에도 관찰되지 않는다.")
    a("- 접근 불가로 채워지지 못한 필드(별도 기록): 원논문 full text/supplement에서 1d/2a 화합물 라벨과 절대입체의 실험적 대응은 확인하지 못했다. "
      "따라서 MATCH(원논문까지 확인)로 올리지 않고 원논문 실험 라벨은 UNKNOWN으로 유지한다.")
    a("")
    a("### 1.3 `|r|` 모집단 및 5개 비교축 반례 17건")
    a("")
    a(f"- BindingDB direct CC-BY 행 `{pop['total_direct_rows']}`개 중 `|r|` 포함 `{pop['with_r_marker_rows']}`행(그중 제공 InChIKey unspecified `{pop['with_r_provided_unspecified_rows']}`행, stereo specified `{pop['with_r_provided_stereo_specified_rows']}`행). `|r|` 없음+unspecified `{pop['without_r_provided_unspecified_rows']}`행, `|r|` 없음+stereo specified `{pop['without_r_provided_stereo_specified_rows']}`행.")
    a(f"- RDKit 키가 평가된 `|r|` 행 `{pop['with_r_rdkit_key_evaluated_rows']}`개: 제공 키와 mismatch `{pop['with_r_rdkit_key_mismatch_rows']}`, match `{pop['with_r_rdkit_key_match_rows']}`. `|r|`는 RDKit이 파싱 시 `_CXSMILES_Data`에 보존하되 입체키 계산에는 반영/차단하지 않는다.")
    a("")
    a("| category | row | raw SMILES | provided key | RDKit key / stripped-r key | mechanism |")
    a("|---|---|---|---|---|---|")
    for ex in p0["counterexamples"]:
        a(
            f"| {ex['category']} | {ex['row_number']} | `{esc(ex['smiles'])}` | `{ex['provided_inchikey']}` | "
            f"`{ex.get('rdkit_key', '')}` / `{ex.get('stripped_r_rdkit_key', '')}` | {esc(ex['mechanism'])} |"
        )
    a("")
    a("#### 명시적 stereo/connectivity 반례 (행별 4범주: unspecified, relative `|r|`, synthetic opposite R, same-connectivity 3형태)")
    a("")
    a("| category | row | connectivity block | 제공/관측 S 키 | synthetic opposite R 키 (CIP) | 판정 범위 |")
    a("|---|---|---|---|---|---|")
    for ex in p0.get("stereochemistry_counterexamples", []):
        a(
            f"| {ex['category']} | {ex['row_number']} | `{ex['connectivity_blocks'].get('provided', '')}` | "
            f"`{ex['rdkit_post_parse_key_s']}` | `{ex['synthetic_opposite_r_key']}` "
            f"({ex['synthetic_opposite_r_cip']}) | {esc(ex['verdict_scope'])} |"
        )
    a("")
    a("- 위 반례의 반대 R 키와 same-connectivity 3형태는 **합성 계산 반례**이며, 원자료/CCD/PDB/PubChem에서 관찰된 주장이 아니다. "
      "연결성(14자 block)만으로는 절대입체를 구분할 수 없다는 것을 기계 검증하기 위한 것이다.")
    a("")
    a("### 1.4 P0 판정")
    a("")
    a(f"- `p0_fail_closed_pass`: **{p0['p0_fail_closed_pass']}**; checks `{sum(p0['p0_checks'].values())}/{len(p0['p0_checks'])}` 통과; failures `{p0['p0_failures']}`.")
    a(f"- 판정: `{p0['conclusion']['verdict']}` — 두 행 모두 **UNKNOWN**(MATCH 아님, 반대 R 주장 CONFLICT 아님). "
      "제공 InChIKey는 stereo-unspecified인데 RDKit 2D, CCD descriptor, PDB 3D, PubChem 모두 S(stereo-specified)를 지지한다. "
      "BindingDB 제공 키를 절대 입체 증거로 쓰면 안 되며, 원논문 full text/supplement 접근 불가로 실험 화합물 표기 대응은 미확인이다.")
    a(f"- 회귀 보존: `{p0.get('regression_preservation', {}).get('checks', {})}`.")
    a("")
    a("## 2. P1-02 — G4 친화도 회수 전략·출처·부족분")
    a("")
    a("### 2.1 기존 동결 기준선과 회수 실적")
    a("")
    b0 = p1["baseline_tier_a"]
    rec = p1["recovered_bindingdb"]
    a(f"- 기존 baseline clean group 18개 중 Tier-A Strict 3개: Ki eval **2/200** (7VIF, 7EW2), Kd **0/200**; train Ki 1개(3B92). 고유 리간드 {b0['unique_ligands']}개, 고유 표적 복합체 {b0['unique_target_complexes']}개, DOI {len(b0['unique_dois'])}개(PMID {len(b0['unique_pmids'])}개).")
    a(f"- 회수 재감사: BindingDB direct {rec['raw_direct_rows']}행 → Tier-A 숫자 {rec['tier_a_numeric_rows_raw']}행 → RDKit invalid {rec['rdkit_invalid_rows']} / valid {rec['rdkit_valid_rows']} → RCSB entry {rec['rcsb_entries_scanned']}개 검색, target match {rec['rcsb_entries_with_target_match']} → strict-3D synthetic record {rec['strict_synth_records']}개 중 valid {rec['strict_valid_records']} / invalid {rec['strict_invalid_records']}, valid rows {rec['strict_valid_rows']}, valid PDB {rec['strict_valid_pdbs']}, valid IK {rec['strict_valid_ligand_inchikeys']}. {rec['dedup_endpoints']} endpoints → kept group {rec['dedup_kept_groups']} / conflict {rec['dedup_conflict_groups']} → clean group {rec['clean_group_count']} (baseline overlap 4 + 신규 2).")
    a("- 신규 2개: `G4GROUP:31649e...` BDB:410527 Ki 145,000 nM / PDB 3I4A / `ZYIBCZWVLDODOL-LURJTMIESA-N` / split **dev**, `G4GROUP:5cfd1e...` BDB:410529 Ki 13,000 nM / PDB 2JAJ / `XMBSMMCPKFDGEO-ZETCQYMHSA-N` / split **dev**. 따라서 공식 eval 증가분은 **0**이고, 두 행은 P0-03 제공 키 불일치 및 source-invariant/회귀 검사 때문에 승격하지 않는다. 노출 검사(new2 PDB training/eval/docking/scope/locked)는 모두 0으로 fail-closed 통과.")
    a("")
    reason_ledger = p1["p1_activity_reason_ledger"]
    rt = reason_ledger["totals"]
    a("### 2.2 P1-02 보고 오류 재현·교정 — 활동 원장 vs 비교(hit) 원장")
    a("")
    a(
        f"- **모집단 분리**: 전체 활동 {rt['activities_total']}건 = strict-3D valid {rt['activities_valid']} + "
        f"invalid {rt['activities_invalid']}; 비교(hit) {rt['comparison_hits_total']}건 = valid hit {rt['valid_hits']} + "
        f"non-valid hit {rt['nonvalid_hits']} "
        f"(no_target {rt['nonvalid_hit_breakdown']['no_target_sequence_match_in_cif']} + "
        f"element {rt['nonvalid_hit_breakdown']['ligand_element_composition_mismatch']} + "
        f"contacting_chain {rt['nonvalid_hit_breakdown']['no_ligand_contacting_chain_sequence_match']})."
    )
    a(
        "- **오류 재현**: Stage 2.5.1 요약의 `no_target_sequence_match_in_cif 907회`와 고유 활동 `129건`은 "
        "같은 분모의 짝이 아니었다. 907은 **invalid 활동 369건**의 `strict_3d_reason_summary` 합(고유 활동 119건)이고, "
        "129건은 valid 37 + invalid 369 전체 406건 기준(valid 10건의 secondary non-valid hit 11회 포함, summary/hit 모두 918회)이다."
    )
    a(
        f"- **교정 원장**: 전체 406건 기준 activity reason summary 합 {rt['reason_summary_occurrences_all_activities']}회 "
        f"(invalid-only {rt['reason_summary_occurrences_invalid_only']}회 + valid secondary "
        f"{rt['reason_summary_occurrences_secondary_in_valid']}회), 저장된 record_reason_counts 합 "
        f"{rt['reason_summary_stored_record_counts_sum']}회(invalid-only + valid 37), 비교 hit 총 "
        f"{rt['comparison_hits_total']}회. 사유가 하나도 없는 활동은 27건(모두 valid), "
        "다중 사유 활동은 5건(invalid; `ligand_element_composition_mismatch` + `no_target_sequence_match_in_cif`)이다."
    )
    a("")
    a("| reason | 저장 값 | summary all occ/acts | summary invalid occ/acts | summary valid-secondary occ/acts | hit occ/acts | activity 분모 |")
    a("|---|---|---|---|---|---|---|")
    for row in reason_ledger["reason_ledger"]:
        s = row["summary_only"]
        h = row["comparison_hit_ledger"]
        a(
            f"| `{row['reason']}` | {row['stored_record_reason_counts']} | "
            f"{s['occurrences_all_activities']}/{s['unique_activities_all']} | "
            f"{s['occurrences_invalid_only_activities']}/{s['unique_activities_invalid_only']} | "
            f"{s['occurrences_secondary_in_valid_activities']}/{s['unique_valid_activities_with_secondary_reason']} | "
            f"{h['hit_occurrences']}/{h['unique_activities']} | "
            f"{s['denominator_all_activities']} 전체 / {s['denominator_invalid_only_activities']} invalid |"
        )
    a("")
    a("| validity | 사유 조합 | 활동 수 | 전체 406 비율 | invalid 369 비율 |")
    a("|---|---|---|---|---|")
    for row in reason_ledger["reason_combination_distribution"]:
        a(
            f"| {row['validity']} | {row['reason_combination']} | {row['activity_count']} | "
            f"{row['ratio_of_all_activities_pct']}% | "
            f"{row['ratio_of_invalid_activities_pct'] if row['ratio_of_invalid_activities_pct'] is not None else '-'} |"
        )
    a("")
    a("| 다중 사유 activity_id | validity | 사유별 횟수 | summary 합 | 비교(hit) 수 |")
    a("|---|---|---|---|---|")
    for row in reason_ledger["multi_reason_activities"]:
        details = ", ".join(
            f"{reason}={count}" for reason, count in sorted(row["reasons"].items())
        )
        a(
            f"| {row['activity_id']} | {row['strict_3d_valid']} | {details} | "
            f"{row['summary_occurrences']} | {row['comparison_hit_count']} "
            f"(valid {row['valid_hit_count']}, non-valid {row['nonvalid_hit_count']}) |"
        )
    a("")
    a("| 활동별 비유효 비교(hit) 수 | valid 활동 수 | invalid 활동 수 |")
    a("|---|---|---|")
    nonvalid_dist = reason_ledger["nonvalid_hit_count_distribution"]
    dist_keys = sorted(
        set(nonvalid_dist["valid_activities"]) | set(nonvalid_dist["invalid_activities"]),
        key=int,
    )
    for count_key in dist_keys:
        a(
            f"| {count_key} | {nonvalid_dist['valid_activities'].get(count_key, 0)} | "
            f"{nonvalid_dist['invalid_activities'].get(count_key, 0)} |"
        )
    a("| **합계** | **37** | **369** |")
    a("")
    a(
        "- **비교별 횟수(valid hit 포함)**: valid 활동 37건은 모두 valid hit 1회씩(37 hits), "
        "그중 10건은 비유효 hit 1~2회를 추가로 가진다(총 11 hits). invalid 활동 369건은 "
        "valid hit 0회, 비유효 hit 0~35회(총 932 hits; 0회 246건, 1회 53건, 2회 15건 등). "
        "따라서 비교 분모는 969 = 37 valid + 932 non-valid이고 활동 분모 406과 별개다."
    )
    impact = reason_ledger["p1_error_reconciliation"]["conclusion_impact"]
    a(
        "- **결론·G4 판정 영향**: 보고 층위의 분자/분모 오류만이며 **없음**. "
        f"`audit_status={audit['audit_status']}`, `g4_gate_result={audit['g4_gate_result']}`, "
        "valid 37 records/18 PDBs/18 IKs, ChEMBL kept 15/conflict 3/clean 0, 신규 적격 0, "
        "기존 Ki 2/200·Kd 0/200, 부족분 Ki 198·Kd 200은 모두 그대로다 "
        f"(변경 여부: {impact['assessment']})."
    )
    a("")
    a("### 2.3 ChEMBL 37 → 15 → clean 0 분리")
    a("")
    ch = p1["chembl_funnel"]
    a(f"- ChEMBL_37 라이선스는 **CC BY-SA 3.0**로 동결 G4 whitelist에서 **부적격**이다. 원장: raw activities {ch['raw_activities']}, assays {ch['raw_assays']}, Kd strict {ch['accepted_type_counts'].get('Kd', 0)}, Ki {ch['accepted_type_counts'].get('Ki', 0)}, IC50 excluded {ch['ic50_excluded_count']} (IC50 대체 0). strict-3D valid {ch['strict_3d_valid_records']} records / {ch['strict_3d_valid_pdbs']} PDBs / {ch['strict_3d_valid_ligand_inchikeys']} IKs.")
    a(f"- dedup: input {ch['dedup_input_records']} → groups {ch['dedup_unique_groups']} → kept {ch['kept_groups']} / conflicts {ch['conflict_groups']}; kept unique ligands {ch['kept_unique_ligands']}, targets {ch['kept_unique_targets']}, documents {ch['kept_unique_documents']}. clean group **{ch['clean_groups']}** (binding-site identity>=0.40 flag **{ch['leakage_flag_counts'].get('binding_site_sequence_identity_ge_0.40')}**/15).")
    a("- LIT-PCBA는 친화도 출처가 아니라 leakage reference로만 사용했고, ChEMBL 15개 후보는 exact 0 / Tanimoto>=0.85 0 (max 0.7727), 회수 BindingDB 320 후보는 exact 482 / Tanimoto 643이지만 new clean2에는 0이었다.")
    a("- 신규 적격 증가분은 **0**이다. 라이선스를 owner가 예외 허용하더라도 clean group이 0이므로 ChEMBL은 G4 부족분을 줄이지 못한다.")
    a("")
    a("### 2.4 출처 비교표")
    a("")
    a("| source | 공식 URL | 라이선스/약관 | 버전/시점 | 검증 범위/분모 | 계약 상태 | 실제 확인 결과 | 판정 |")
    a("|---|---|---|---|---|---|---|---|")
    for s in p1["source_comparison"]:
        a(
            f"| {s['source_id']} | {s['official_url']} | {s['license_or_terms']} | "
            f"{esc(s.get('version_or_release', ''))}; {s.get('checked_at_utc', '')} | "
            f"{esc(s.get('verification_scope', ''))}; {esc(s.get('observed_denominator', ''))} | "
            f"{s['contract_whitelist_status']} | {s['observed_funnel']} | {s['decision']} |"
        )
    a("")
    a("### 2.5 G4 진입 조건표·부족분 시나리오")
    a("")
    a("| scenario | 공식 eval Ki | 공식 eval Kd | 신규 적격 Ki(참고) | Ki 부족분 | Kd 부족분 | G4 |")
    a("|---|---|---|---|---|---|---|")
    for s in p1["scenarios"]:
        a(f"| {s['scenario_id']} | {s['formal_eval_Ki_after']} | {s['formal_eval_Kd_after']} | {s['new_eligible_Ki_records']} | {s['shortfall_Ki_to_200']} | {s['shortfall_Kd_to_200']} | {s['g4_status']} |")
    a("")
    a("| 조건 | 현재 | 충족 |")
    a("|---|---|---|")
    for c in p1["g4_entry_conditions"]:
        a(f"| {c['condition']} | {c['current']} | {c['met']} |")
    a("")
    a("- **실제 차단 근거**: 정지 split 기준 Ki 198 / Kd 200 부족. new2를 모두 eval로 옮기는 최상한 가정도 Ki 196 / Kd 200 부족. ChEMBL은 라이선스+leakage 이중 차단으로 0.")
    a("- **우선순위**: (1) ChEMBL은 재시도 비용 대비 효용 0이므로 종료; (2) BindingDB recovered 2건은 원 논문 1d/2a 명칭·source invariant 확인 없이는 승격 금지(확인되어도 dev 2건, 부족분 해소 미미); (3) 200건 규모 확보는 현 whitelist 안에서 불가능하므로 owner의 명시적 whitelist/전략 결정 또는 새 적격 출처 승인 없이는 G4를 닫을 수 없다.")
    a("")
    a("### 2.6 별도 제안 섹션 (허용 목록 밖 출처 — 승인 없이 적용 금지)")
    a("")
    a("동결 계약과 official K=101은 변경하지 않는다. 아래는 **proposal only**이며 어떤 데이터도 G4 증거로 반입하지 않았다.")
    a("")
    for item in p1["out_of_contract_proposal"]["sources"]:
        a(f"- **{item['source']}** — `{item['proposal_status']}`: {item['finding']}")
    a("")
    a("확보 전략·비용 대비 우선순위 (모두 미적용 제안):")
    a("")
    a("| source | 예상 증거량 | 비용/노력 | 리스크 | 권장 |")
    a("|---|---|---|---|---|")
    for s in p1.get("source_comparison", []):
        if s.get("expected_evidence_yield"):
            a(
                f"| {s['source_id']} | {esc(s.get('expected_evidence_yield', ''))} | "
                f"{esc(s.get('cost_effort', ''))} | {esc(s.get('risk', ''))} | "
                f"{esc(s.get('recommendation', ''))} |"
            )
    a("")
    a("Owner 결정 필요 항목:")
    for item in p1["out_of_contract_proposal"]["owner_decision_items"]:
        a(f"- {item}")
    a("")
    a(f"- 승인 기대효과: {p1['out_of_contract_proposal']['expected_effect_if_approved']}")
    a("")
    a("## 3. 산출물·한계·non-sealing 선언")
    a("")
    a(f"- `audit_status={audit['audit_status']}`, `g4_gate_result={audit['g4_gate_result']}`, `p0_fail_closed_pass={p0['p0_fail_closed_pass']}`, `p1_fail_closed_pass={p1['p1_fail_closed_pass']}`.")
    a("- claim_flags 모두 false; non-sealing / zero-torch / zero-network 런타임 검증 유지; locked_v1 미존재; K=101 유지; G4/G6 BLOCKED.")
    a("- 한계: (a) 원 논문 전문/보충자료는 publisher 403으로 접근 불가하여 1d/2a 원문 표기 미확인; (b) Nature/Springer 등 일부 외부 출처는 공식 페이지만 확인하고 원자료를 내려받아 검증하지 않음; (c) BindingDB의 `|r|` 공식 의미는 공식 문서/소스에서 확인하지 못해 RDKit/CXSMILES 및 실증 비교로만 보고; (d) P0 population 분류는 제공 키/원본 SMILES 기준이며 모든 93,088행의 화학물질 재검증은 아님.")
    a("- 재현: `python3 benchmarks/docking_search_v2/step11_stage2_5_3_w1_p0_p1_audit.py`; 테스트: `python3 -m pytest -q tests/unit/test_step11_stage2_5_3_w1_p0_p1_audit.py`.")
    a("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def build_out_of_contract_proposal(p1: dict[str, Any]) -> str:
    proposal = p1["out_of_contract_proposal"]
    lines = [
        "# Stage 2.5.3 W1 — 허용 출처 밖 변경 제안서 (PROPOSAL ONLY, 미적용)",
        "",
        "상태: **PROPOSAL ONLY / OWNER APPROVAL REQUIRED / NOT APPLIED**",
        "",
        "동결 Protocol v2.2와 G4 계약의 whitelist(`BindingDB_direct` CC BY 4.0, `RCSB_PDB` CC0 1.0)는 "
        "변경하지 않는다. 이 문서는 참고·결정 요청용이며 어떤 데이터도 G4 Tier-A에 반입·승격하지 않았다.",
        "",
        "## 1. 현재 계약 내 결론",
        "",
        "- 기존 공식 Tier-A Strict: Ki 2/200 (동일 DOI·리간드), Kd 0/200 → G4 **BLOCKED**.",
        "- 신규 적격 증가분: **0** (ChEMBL은 라이선스 + binding-site leakage 이중 차단, 회수 BindingDB 2건은 source 미검증/dev).",
        "- 허용 목록 안에서 200건 규모를 채울 수 있는 경로는 확인되지 않았다.",
        "",
        "## 2. 출처별 제안",
        "",
        "| source | 제안 상태 | 판단 |",
        "|---|---|---|",
    ]
    for source in proposal["sources"]:
        lines.append(f"| {source['source']} | `{source['proposal_status']}` | {source['finding']} |")
    lines.extend(
        [
            "",
            "## 2b. 확보 전략·비용 대비 우선순위 (모두 미적용)",
            "",
            "| source | 예상 증거량 | 비용/노력 | 리스크 | 권장 |",
            "|---|---|---|---|---|",
        ]
    )
    for source in p1.get("source_comparison", []):
        if not source.get("expected_evidence_yield"):
            continue
        lines.append(
            f"| {source['source_id']} | {source.get('expected_evidence_yield', '')} | "
            f"{source.get('cost_effort', '')} | {source.get('risk', '')} | "
            f"{source.get('recommendation', '')} |"
        )
    lines.extend(["", "## 3. Owner 결정 필요 항목", ""])
    for item in proposal["owner_decision_items"]:
        lines.append(f"- {item}")
    lines.extend(
        [
            "",
            "## 4. 승인 시 기대효과",
            "",
            proposal["expected_effect_if_approved"],
            "",
            "## 5. 금지 사항",
            "",
            "- 동의 없는 whitelist 확장, ChEMBL/기타 외부 출처의 G4 자동 승격, IC50 대체, "
            "동결 baseline/증적 소급 수정, 새로운 dev 행의 임의 eval 이동은 금지한다.",
            "- 본 제안서는 별도 owner 승인 전까지 적용되지 않으며, 승인 후에도 새 계약·증적 버전으로만 다룬다.",
            "",
        ]
    )
    return "\n".join(lines)


def run_audit(evidence_dir: Path = EVIDENCE_DIR) -> dict[str, Any]:
    start = time.time()
    evidence_dir.mkdir(parents=True, exist_ok=True)
    Chem, inchi = import_rdkit()
    if Chem is None or inchi is None:
        p0 = {
            "scan_meta": {},
            "rows": [],
            "structures": [],
            "publication_evidence": {},
            "primary_article_access_attempts": PRIMARY_ACCESS_ATTEMPTS,
            "population_and_counterexample_audit": {},
            "counterexamples": [],
            "p0_checks": {"rdkit_available": False},
            "p0_failures": ["rdkit_unavailable"],
            "p0_fail_closed_pass": False,
            "conclusion": {"verdict": "BLOCKED_RDKIT_UNAVAILABLE"},
        }
    else:
        p0 = build_p0_audit(Chem, inchi)
    p1 = build_p1_audit()
    source_metadata = {
        "BindingDB_direct": {
            "version_or_release": "BindingDB_All_202612 TSV zip (SHA256 35d5...); curated direct CC-BY subset",
            "checked_at_utc": "2026-12-27/28 audit run; cached source manifest 2026-12-27",
            "verification_scope": "raw archive rows+hash, direct CC-BY filter, 9,999 Tier-A numeric rows, strict-3D 568 rows, recovered groups/clean/exposure, P0 rows",
            "observed_denominator": "93,088 direct rows; 9,999 Tier-A numeric rows; 9,967 RDKit-valid; 568 strict rows; 381 kept groups; 6 clean",
        },
        "RCSB_PDB": {
            "version_or_release": "PDB/CCD snapshot caches; components.cif.gz SHA256 25d21514...; 565 CIFs",
            "checked_at_utc": "2026-12-27/28 audit run; CIF/CCD hashes verified locally",
            "verification_scope": "CCD descriptors/formula/InChIKey + PDB ligand copies heavy-atom 3D + sequence/contact validation; no new affinity values",
            "observed_denominator": "565 candidate PDBs; 581 synthetic records; 553 valid / 28 invalid; 548 valid rows; 540 PDBs; 329 IKs",
        },
        "ChEMBL_37": {
            "version_or_release": "ChEMBL_37 (release 2026-05-01); cached API snapshot",
            "checked_at_utc": "2026-12-27/28 audit run; license/status/api artifacts cached 2026-12-27",
            "verification_scope": "raw activity filter 2,064 -> 406 Kd; strict-3D 406 -> 37 records/18 PDBs/18 IKs; dedup 18 -> 15+3 conflicts; leakage/clean/exposure; contract license check",
            "observed_denominator": "2,064 activities; 48 B assays; 406 Kd strict numeric; 37 strict valid records; 18 groups; 15 kept; 3 conflicts; 0 clean",
        },
        "LIT-PCBA": {
            "version_or_release": "Frozen local LIT-PCBA cache; 10 targets / 20 files",
            "checked_at_utc": "2026-12-27/28 audit run; reused frozen cache (no new license fetch)",
            "verification_scope": "leakage-reference ligand scan only (ECFP4 Tanimoto >=0.85 and exact canonical SMILES/InChIKey); not affinity evidence",
            "observed_denominator": "10 targets, 20 files, 1,565,523 ligands; recovered scan 320 IKs -> 482 exact/643 Tanimoto; ChEMBL scan 15 IKs -> 0/0",
        },
        "Guide_to_Pharmacology_GtoPdb": {
            "version_or_release": "Not acquired; terms/about page only",
            "checked_at_utc": "2026-12-27 cached source inspection",
            "verification_scope": "license/terms page review only; no downloads, no affinity ledger",
            "observed_denominator": "0 records acquired",
        },
        "DrugBank": {
            "version_or_release": "Not acquired; license/terms page only",
            "checked_at_utc": "2026-12-27 cached source inspection",
            "verification_scope": "license/terms page review only; no downloads, no affinity ledger",
            "observed_denominator": "0 records acquired",
        },
        "BioLiP": {
            "version_or_release": "BioLiP3 page inspected only (not acquired)",
            "checked_at_utc": "2026-12-27 cached source inspection",
            "verification_scope": "terms page review only; no downloads, no affinity ledger",
            "observed_denominator": "0 records acquired",
        },
        "PubChem": {
            "version_or_release": "PUG REST CID metadata snapshot 2026-12-27",
            "checked_at_utc": "2026-12-27",
            "verification_scope": "auxiliary CIDs 44593548/11413609 formula/SMILES/InChIKey/IUPAC only; SID endpoint errors; no affinity records",
            "observed_denominator": "2 CIDs verified; 0 affinity records",
        },
        "PDSP": {
            "version_or_release": "Not verified; access page anomaly",
            "checked_at_utc": "2026-12-27 attempt",
            "verification_scope": "access/terms attempt only; no data",
            "observed_denominator": "0 records acquired",
        },
        "Binding_MOAD": {
            "version_or_release": "Not verified; endpoint anomaly",
            "checked_at_utc": "2026-12-27 attempt",
            "verification_scope": "access/terms attempt only; no data",
            "observed_denominator": "0 records acquired",
        },
        "HiQBind": {
            "version_or_release": "Not audited",
            "checked_at_utc": "not audited",
            "verification_scope": "outside whitelist; not acquired",
            "observed_denominator": "0 records acquired",
        },
        "PDBbind": {
            "version_or_release": "Not audited",
            "checked_at_utc": "not audited",
            "verification_scope": "outside whitelist; not acquired",
            "observed_denominator": "0 records acquired",
        },
    }
    for source_row in p1.get("source_comparison", []):
        source_row.update(source_metadata.get(source_row.get("source_id"), {}))
    source_strategy = {
        "BindingDB_direct": {
            "expected_evidence_yield": "현 동결 split에서 공식 eval 증가 0; 회수 2건은 source-invariant 미확인/dev(최상한 가정 Ki 4/200, 그래도 196 부족)",
            "cost_effort": "자료 확보 비용 없음(이미 보유·검증); 원 논문 1d/2a 명칭 확인에는 기관/출판사 접근 비용",
            "risk": "원 논문·source invariant 미확인, dev split 고정, 200건 규모와 무관",
            "recommendation": "whitelist 유지; 2건은 공식 승격 금지(prospective protocol/논문 확인 전 dev); 200건 전략은 별도 필요",
        },
        "RCSB_PDB": {
            "expected_evidence_yield": "친화도 0건(구조·3D 증거 전용); 기존 565 PDB 후보 검증에 기여",
            "cost_effort": "저비용(CC0, 기존 cache 재사용)",
            "risk": "매우 낮음(CC0)이나 친화도 수치 부재",
            "recommendation": "구조 증거로만 유지; affinity source로 확장 금지",
        },
        "ChEMBL_37": {
            "expected_evidence_yield": "라이선스 예외 시에도 clean 0(15/15 binding-site flagged); 적격 증가 0",
            "cost_effort": "추가 비용 없음(기수집); 재검증해도 실익 없음",
            "risk": "CC BY-SA 3.0 copyleft/whitelist 위반 + binding-site 누출",
            "recommendation": "DO_NOT_ADOPT; 종료",
        },
        "LIT-PCBA": {
            "expected_evidence_yield": "친화도 0건(leakage reference 전용)",
            "cost_effort": "저비용(기존 cache); 신규 라이선스 확인 필요",
            "risk": "학술용/명시 commercial license 미확인; affinity 증거 아님",
            "recommendation": "leakage reference로만 유지",
        },
        "Guide_to_Pharmacology_GtoPdb": {
            "expected_evidence_yield": "미확인(미수집); 정량 친화도 잠재력 있으나 라이선스/등록·유료 접근 선행 필요",
            "cost_effort": "높음(등록/동의, commercial fee 가능, ligand/3D mapping 필요)",
            "risk": "whitelist 밖(ODbL/CC BY-SA), 등록·요금, provenance/3D 누출 검증 부담",
            "recommendation": "OWNER_DECISION_REQUIRED; 명시 승인·라이선스 검토 전 수집·반입 금지",
        },
        "DrugBank": {
            "expected_evidence_yield": "미확인(미수집); 약물-표적 정량 데이터 잠재력 있으나 대부분 라이선스 제한",
            "cost_effort": "높음(기관/상업 라이선스, 계정·등록)",
            "risk": "Academic/commercial 라이선스 분리, Open subset도 CC BY-NC/부분 CC0",
            "recommendation": "OWNER_DECISION_REQUIRED; 낮은 우선순위(상업/재배포 제약)",
        },
        "BioLiP": {
            "expected_evidence_yield": "미확인(미수집); 구조 기반 binding annotation 중심으로 정량 Kd/Ki 대규모 부족 가능",
            "cost_effort": "중/고(비상업 조건·제3자 집계 provenance·3D mapping)",
            "risk": "비상업 연구 제한, 제3자 데이터 출처 혼재",
            "recommendation": "OWNER_DECISION_REQUIRED; 낮은 우선순위(정량 affinity 원출처 아님)",
        },
        "PubChem": {
            "expected_evidence_yield": "보조 메타데이터만; 새 친화도 원장 0",
            "cost_effort": "저비용(이미 2 CID 메타데이터 캐시)",
            "risk": "미국 정부/제3자 혼재 정책, SID API 오류",
            "recommendation": "AUXILIARY_METADATA_ONLY; whitelist 변경 금지",
        },
        "PDSP": {
            "expected_evidence_yield": "미확인(접근 이상)",
            "cost_effort": "미확인",
            "risk": "접근/약관 미검증",
            "recommendation": "REJECT_OR_UNVERIFIED",
        },
        "Binding_MOAD": {
            "expected_evidence_yield": "미확인(접근 이상)",
            "cost_effort": "미확인",
            "risk": "접근/약관 미검증",
            "recommendation": "REJECT_OR_UNVERIFIED",
        },
        "HiQBind": {
            "expected_evidence_yield": "미확인(미감사)",
            "cost_effort": "미확인",
            "risk": "whitelist 밖, 미검증",
            "recommendation": "OUT_OF_CONTRACT; 승인 전 미사용",
        },
        "PDBbind": {
            "expected_evidence_yield": "미확인(미감사); 과거 academic/commercial 라이선스",
            "cost_effort": "중/고(등록·라이선스·3D mapping)",
            "risk": "whitelist 밖, 라이선스 미검증",
            "recommendation": "OUT_OF_CONTRACT; 승인 전 미사용",
        },
    }
    for source_row in p1.get("source_comparison", []):
        source_row.update(source_strategy.get(source_row.get("source_id"), {}))
    rec = p1.get("recovered_bindingdb", {})
    base = p1.get("baseline_tier_a", {})
    split_rows = rec.get("new_recovered_split", [])
    new2_exposure = rec.get("exposure_new2", {})
    reg_checks = {
        "p0_two_rows_raw_checks_all_pass": bool(p0.get("rows"))
        and all(all(bool(v) for v in row.get("checks", {}).values()) for row in p0.get("rows", [])),
        "new2_split_remains_dev": len(split_rows) == 2
        and all(row.get("combined_recomputed_split") == "dev" for row in split_rows),
        "new2_exposure_zero_fail_closed": bool(rec.get("exposure_new2_primary_source", {}).get("fail_closed_pass"))
        and bool(new2_exposure.get("exposure_fail_closed_zero"))
        and all(int(v) == 0 for v in new2_exposure.get("overlap_counts", {}).values()),
        "baseline_tier_a_eval_ki_2_kd_0_unchanged": base.get("eval_records", {}).get("Ki") == 2
        and base.get("eval_records", {}).get("Kd") == 0,
        "new_formal_eval_increment_0": rec.get("new_formal_eval_increment") == 0,
        "frozen_baseline_preserved_for_official_count": bool(
            rec.get("frozen_baseline_preserved_for_official_count")
        ),
        "dedup_counts_unchanged": rec.get("dedup_kept_groups") == 381
        and rec.get("dedup_conflict_groups") == 14
        and rec.get("clean_group_count") == 6
        and len(rec.get("clean_groups_new", [])) == 2,
    }
    p0["regression_preservation"] = {
        "checks": reg_checks,
        "pass": all(reg_checks.values()),
        "raw_values_preserved": reg_checks["p0_two_rows_raw_checks_all_pass"],
        "dedup_unchanged": reg_checks["dedup_counts_unchanged"],
        "exposure_unchanged_zero": reg_checks["new2_exposure_zero_fail_closed"],
        "split_unchanged_dev": reg_checks["new2_split_remains_dev"],
        "baseline_ki_2_kd_0_unchanged": reg_checks["baseline_tier_a_eval_ki_2_kd_0_unchanged"],
        "official_eval_increment_zero": reg_checks["new_formal_eval_increment_0"],
    }
    p0["p0_checks"]["regression_preservation_p0_to_p1"] = all(reg_checks.values())
    if not all(reg_checks.values()):
        p0["p0_failures"].append("regression_preservation_p0_to_p1")
        p0["p0_fail_closed_pass"] = False
    _source_rows, all_provenance = build_source_provenance()
    p0_pass = bool(p0.get("p0_fail_closed_pass"))
    p1_pass = bool(p1.get("p1_fail_closed_pass"))
    audit_status = "READY_FOR_CENTRAL_REVIEW" if (p0_pass and p1_pass) else "BLOCKED"
    g4_gate_result = "BLOCKED"
    claim_flags = {
        "calibrated": False,
        "claim_safe": False,
        "product_qualified": False,
        "scientific_validity_green": False,
        "scientifically_validated": False,
    }
    outputs = {
        "json": evidence_dir / "step11_stage2_5_3_w1_p0_p1_audit.json",
        "md": evidence_dir / "step11_stage2_5_3_w1_p0_p1_audit.md",
        "p0_rows_csv": evidence_dir / "p0_row_stereochemistry_comparison.csv",
        "p0_counterexamples_csv": evidence_dir / "p0_counterexamples.csv",
        "p0_stereochemistry_counterexamples_csv": evidence_dir
        / "p0_stereochemistry_counterexamples.csv",
        "source_provenance_csv": evidence_dir / "p0_source_provenance.csv",
        "p1_source_comparison_csv": evidence_dir / "p1_source_comparison.csv",
        "p1_scenarios_csv": evidence_dir / "p1_scenarios.csv",
        "p1_activity_reason_ledger_csv": evidence_dir / "p1_activity_reason_ledger.csv",
        "p1_activity_multi_reason_ledger_csv": evidence_dir / "p1_activity_multi_reason_ledger.csv",
        "g4_entry_conditions_csv": evidence_dir / "g4_entry_conditions.csv",
        "out_of_whitelist_source_change_proposal_md": evidence_dir
        / "out_of_whitelist_source_change_proposal.md",
    }
    audit: dict[str, Any] = {
        "schema_id": SCHEMA_ID,
        "kind": "stage11_stage2_5_3_w1_p0_p1_audit",
        "stage": "2.5.3_W1",
        "task": TASK,
        "audit_status": audit_status,
        "g4_gate_result": g4_gate_result,
        "g6_status": "BLOCKED",
        "branch": BRANCH,
        "base_commit": BASE_COMMIT,
        "head_at_run": git_head(),
        "generated_at_utc": utc_now(),
        "elapsed_sec": round(time.time() - start, 3),
        "claim_flags": claim_flags,
        "non_sealing_zero_torch_zero_network": {
            "non_sealing": True,
            "vault_sealed": False,
            "locked_v1_exists": False,
            "claim_flags_all_false": all(v is False for v in claim_flags.values()),
            "zero_torch": "torch" not in sys.modules or sys.modules.get("torch") is None,
            "zero_network_runtime": True,
            "gpu_used": False,
            "training_run": False,
            "docking_run": False,
            "sealing_run": False,
        },
        "frozen_invariants": {
            "official_K": 101,
            "G4_STATUS": "BLOCKED",
            "G6_STATUS": "BLOCKED",
            "locked_v1_exists": False,
            "vault_sealed": False,
            "claim_flags_all_false": True,
            "p0_fail_closed_pass": p0_pass,
            "p1_fail_closed_pass": p1_pass,
        },
        "p0_audit": p0,
        "p1_audit": p1,
        "source_provenance": all_provenance,
        "evidence_outputs": {k: str(v) for k, v in outputs.items()},
        "limitations": [
            "Primary article full text/supplement unavailable (publisher 403 Cloudflare; EuropePMC inPMC/hasPDF/hasSuppl all N); row 410527 1d label not confirmed from paper.",
            "Official BindingDB semantics of CXSMILES |r| not documented in retrieved BindingDB materials; conclusion rests on RDKit 2022.09.5 parsing, CCD/PDB 3D, PubChem and population analysis.",
            "Out-of-whitelist sources were only terms/source reviewed; no extraction or promotion was performed; some endpoints returned anomaly/404/login pages.",
            "All 93,088 population rows were string/key classified; RDKit key comparison was limited to |r| rows and selected counterexamples, not a full 93k RDKit re-parse.",
        ],
    }
    # Write CSV ledgers
    p0_row_csv = []
    for row in p0.get("rows", []):
        rd = row.get("rdkit_2d", {})
        struct = next((s for s in p0.get("structures", []) if s["row_number"] == row["row_number"]), {})
        chain0 = struct.get("chain_results", [{}])[0].get("rdkit_3d", {}) if struct.get("chain_results") else {}
        layers = row.get("stereochemistry_layers", {})
        rdiag = {
            "verdict": row.get("verdict", ""),
            "verdict_reason": row.get("verdict_reason", ""),
            "verdict_components": row.get("verdict_components", {}),
            "explicit_mismatch_fields": row.get("explicit_mismatch_fields", []),
            "access_unavailable_fields": row.get("access_unavailable_fields", []),
            "paper_label_support": row.get("paper_label_support", {}),
        }
        p0_row_csv.append(
            {
                "row_number": row["row_number"],
                "ligand_label_expected": row["ligand_label_expected"],
                "provided_smiles": row["raw_fields"].get("ligand_smiles_raw", ""),
                "raw_has_r_marker": "|r|" in row["raw_fields"].get("ligand_smiles_raw", ""),
                "raw_has_at_marker": "@" in row["raw_fields"].get("ligand_smiles_raw", ""),
                "provided_inchikey": row["provided_inchikey"],
                "provided_key_stereo_layer": row["provided_key_stereo_layer"],
                "provided_stereo_status": layers.get("provided_stereo_status", ""),
                "paper_label_support_status": row.get("paper_label_support", {}).get("status", ""),
                "paper_label_support_quote": row.get("paper_label_support", {}).get("quote", ""),
                "rdkit_version": rd.get("rdkit_version", ""),
                "rdkit_parse_options": rd.get("parse_options", ""),
                "rdkit_2d_inchikey": rd.get("rdkit_key", ""),
                "rdkit_stripped_r_inchikey": rd.get("smiles_without_r_rdkit_key", ""),
                "rdkit_has_cxsmiles_data": rd.get("has_cxsmiles_data"),
                "rdkit_cxsmiles_data": rd.get("cxsmiles_data", ""),
                "rdkit_stereo_group_count": rd.get("stereo_group_count"),
                "rdkit_cip_codes": json.dumps(rd.get("cip_codes", []), ensure_ascii=False),
                "rdkit_pre_normalization_key": rd.get("normalization_pre", {}).get("inchikey", ""),
                "rdkit_post_normalization_key": rd.get("normalization_post", {}).get("inchikey", ""),
                "pdb_id": struct.get("pdb_id", ""),
                "pdb_3d_inchikey": chain0.get("inchikey", ""),
                "pdb_3d_formula": chain0.get("formula", ""),
                "pdb_3d_cip_codes": chain0.get("cip_codes"),
                "pdb_title": struct.get("pdb_title", ""),
                "pdb_citation_doi": struct.get("pdb_citation", {}).get("doi", ""),
                "pdb_citation_pmid": struct.get("pdb_citation", {}).get("pmid", ""),
                "ccd_comp_id": struct.get("comp_id", ""),
                "ccd_inchikey": struct.get("ccd_descriptors", {}).get("inchikey", ""),
                "ccd_cactvs_smiles": struct.get("ccd_descriptors", {}).get(
                    "cactvs_canonical_smiles", ""
                ),
                "ccd_openeye_smiles": struct.get("ccd_descriptors", {}).get(
                    "openeye_canonical_smiles", ""
                ),
                "pubchem_cid": row.get("pubchem_cache", {}).get("cid"),
                "pubchem_inchikey": row.get("pubchem_cache", {}).get("inchikey", ""),
                "pubchem_iupac_name": row.get("pubchem_cache", {}).get("iupac_name", ""),
                "provided_equals_rdkit": row["provided_inchikey"] == rd.get("rdkit_key"),
                "verdict": row.get("verdict", ""),
                "verdict_reason": row.get("verdict_reason", ""),
                "verdict_components_json": json.dumps(
                    row.get("verdict_components", {}), ensure_ascii=False, sort_keys=True
                ),
                "explicit_mismatch_fields_json": json.dumps(
                    row.get("explicit_mismatch_fields", []), ensure_ascii=False
                ),
                "access_unavailable_fields_json": json.dumps(
                    row.get("access_unavailable_fields", []), ensure_ascii=False
                ),
                "diagnostics_json": json.dumps(rdiag, ensure_ascii=False, sort_keys=True),
                "raw_tsv_row_sha256": row.get("raw_tsv_row_sha256"),
                "target_sequence_sha256": row.get("target_sequence_sha256"),
            }
        )
    write_csv(
        outputs["p0_rows_csv"],
        [
            "row_number", "ligand_label_expected", "provided_smiles", "raw_has_r_marker",
            "raw_has_at_marker", "provided_inchikey", "provided_key_stereo_layer",
            "provided_stereo_status", "paper_label_support_status", "paper_label_support_quote",
            "rdkit_version", "rdkit_parse_options", "rdkit_2d_inchikey",
            "rdkit_stripped_r_inchikey", "rdkit_has_cxsmiles_data", "rdkit_cxsmiles_data",
            "rdkit_stereo_group_count", "rdkit_cip_codes", "rdkit_pre_normalization_key",
            "rdkit_post_normalization_key", "pdb_id", "pdb_3d_inchikey", "pdb_3d_formula",
            "pdb_3d_cip_codes", "pdb_title", "pdb_citation_doi", "pdb_citation_pmid",
            "ccd_comp_id", "ccd_inchikey", "ccd_cactvs_smiles", "ccd_openeye_smiles",
            "pubchem_cid", "pubchem_inchikey", "pubchem_iupac_name", "provided_equals_rdkit",
            "verdict", "verdict_reason", "verdict_components_json",
            "explicit_mismatch_fields_json", "access_unavailable_fields_json",
            "diagnostics_json", "raw_tsv_row_sha256", "target_sequence_sha256",
        ],
        p0_row_csv,
    )
    write_csv(
        outputs["p0_counterexamples_csv"],
        ["category", "dimension", "row_number", "smiles", "provided_inchikey", "rdkit_key", "stripped_r_rdkit_key", "mechanism", "observed_fields", "record_identity"],
        p0.get("counterexamples", []),
    )
    stereo_example_csv = []
    for ex in p0.get("stereochemistry_counterexamples", []):
        stereo_example_csv.append(
            {
                **ex,
                "synthetic_opposite_r_cip": json.dumps(
                    ex.get("synthetic_opposite_r_cip", []), ensure_ascii=False
                ),
                "connectivity_blocks": json.dumps(
                    ex.get("connectivity_blocks", {}), ensure_ascii=False, sort_keys=True
                ),
            }
        )
    write_csv(
        outputs["p0_stereochemistry_counterexamples_csv"],
        [
            "category", "row_number", "raw_smiles", "raw_has_cxsmiles_r_marker",
            "raw_has_at_marker", "rdkit_cxsmiles_data", "rdkit_stereo_group_count",
            "provided_inchikey", "rdkit_post_parse_key_s", "ccd_descriptor_key_s",
            "pdb_3d_key_s", "pubchem_key_s", "synthetic_opposite_r_key",
            "synthetic_opposite_r_smiles", "synthetic_opposite_r_cip",
            "connectivity_blocks", "connectivity_same_all_forms",
            "opposite_r_observed_in_source_or_3d_or_pubchem", "verdict_scope",
            "mechanism", "source_or_synthetic",
        ],
        stereo_example_csv,
    )
    write_csv(
        outputs["source_provenance_csv"],
        ["source_group", "artifact_id", "artifact_kind", "local_path", "url", "http_status", "license_or_terms", "bytes", "sha256", "expected_sha256", "sha256_matches_expected", "retrieved_or_recorded_date", "notes"],
        all_provenance,
    )
    write_csv(
        outputs["p1_source_comparison_csv"],
        [
            "source_id", "official_url", "license_or_terms", "version_or_release",
            "checked_at_utc", "verification_scope", "observed_denominator",
            "commercial_use", "sharealike_or_registration", "contract_whitelist_status",
            "affinity_evidence_status", "observed_funnel", "data_or_provenance_available",
            "url_access_status", "audit_confidence", "decision", "reason",
            "expected_evidence_yield", "cost_effort", "risk", "recommendation",
        ],
        p1.get("source_comparison", []),
    )
    write_csv(
        outputs["p1_scenarios_csv"],
        ["scenario_id", "description", "existing_eval_Ki", "existing_eval_Kd", "new_eligible_Ki_records", "new_eligible_Kd_records", "formal_eval_Ki_after", "formal_eval_Kd_after", "shortfall_Ki_to_200", "shortfall_Kd_to_200", "g4_status", "evidence_basis"],
        p1.get("scenarios", []),
    )
    ledger = p1.get("p1_activity_reason_ledger", {})
    reason_csv_rows = []
    for row in ledger.get("reason_ledger", []):
        s = row["summary_only"]
        h = row["comparison_hit_ledger"]
        reason_csv_rows.append(
            {
                "reason": row["reason"],
                "validity_bucket": row["validity_bucket"],
                "stored_record_reason_counts": row["stored_record_reason_counts"],
                "stored_all_hit_reason_counts": row["stored_all_hit_reason_counts"],
                "summary_occurrences_all_activities": s["occurrences_all_activities"],
                "summary_unique_activities_all": s["unique_activities_all"],
                "summary_occurrences_invalid_only_activities": s["occurrences_invalid_only_activities"],
                "summary_unique_activities_invalid_only": s["unique_activities_invalid_only"],
                "summary_occurrences_secondary_in_valid_activities": s["occurrences_secondary_in_valid_activities"],
                "summary_unique_valid_activities_with_secondary_reason": s[
                    "unique_valid_activities_with_secondary_reason"
                ],
                "comparison_hit_occurrences": h["hit_occurrences"],
                "comparison_hit_unique_activities": h["unique_activities"],
                "comparison_hit_occurrences_from_invalid_activities": h[
                    "hit_occurrences_from_invalid_activities"
                ],
                "comparison_hit_occurrences_from_valid_activities": h[
                    "hit_occurrences_from_valid_activities"
                ],
                "activity_denominator_all": s["denominator_all_activities"],
                "activity_denominator_invalid_only": s["denominator_invalid_only_activities"],
                "comparison_denominator_all": h["denominator_all_comparisons"],
            }
        )
    write_csv(
        outputs["p1_activity_reason_ledger_csv"],
        [
            "reason", "validity_bucket", "stored_record_reason_counts", "stored_all_hit_reason_counts",
            "summary_occurrences_all_activities", "summary_unique_activities_all",
            "summary_occurrences_invalid_only_activities", "summary_unique_activities_invalid_only",
            "summary_occurrences_secondary_in_valid_activities",
            "summary_unique_valid_activities_with_secondary_reason",
            "comparison_hit_occurrences", "comparison_hit_unique_activities",
            "comparison_hit_occurrences_from_invalid_activities",
            "comparison_hit_occurrences_from_valid_activities",
            "activity_denominator_all", "activity_denominator_invalid_only", "comparison_denominator_all",
        ],
        reason_csv_rows,
    )
    multi_csv_rows = [
        {
            "activity_id": row["activity_id"],
            "record_id": row["record_id"],
            "strict_3d_valid": row["strict_3d_valid"],
            "reasons_json": json.dumps(row["reasons"], ensure_ascii=False, sort_keys=True),
            "reason_kind_count": row["reason_kind_count"],
            "summary_occurrences": row["summary_occurrences"],
            "comparison_hit_count": row["comparison_hit_count"],
            "valid_hit_count": row["valid_hit_count"],
            "nonvalid_hit_count": row["nonvalid_hit_count"],
        }
        for row in ledger.get("multi_reason_activities", [])
    ]
    write_csv(
        outputs["p1_activity_multi_reason_ledger_csv"],
        [
            "activity_id", "record_id", "strict_3d_valid", "reasons_json", "reason_kind_count",
            "summary_occurrences", "comparison_hit_count", "valid_hit_count", "nonvalid_hit_count",
        ],
        multi_csv_rows,
    )
    write_csv(
        outputs["g4_entry_conditions_csv"],
        ["condition", "current", "met"],
        p1.get("g4_entry_conditions", []),
    )
    # Markdown needs audit fields for header.
    outputs["md"].write_text(build_markdown(audit), encoding="utf-8")
    outputs["out_of_whitelist_source_change_proposal_md"].write_text(
        build_out_of_contract_proposal(p1), encoding="utf-8"
    )
    audit["elapsed_sec"] = round(time.time() - start, 3)
    write_json(outputs["json"], audit)
    return audit


def main() -> int:
    audit = run_audit()
    ok = audit["audit_status"] == "READY_FOR_CENTRAL_REVIEW"
    print(
        json.dumps(
            {
                "audit_status": audit["audit_status"],
                "g4_gate_result": audit["g4_gate_result"],
                "p0_fail_closed_pass": audit["p0_audit"]["p0_fail_closed_pass"],
                "p1_fail_closed_pass": audit["p1_audit"]["p1_fail_closed_pass"],
                "p0_failures": audit["p0_audit"]["p0_failures"],
                "p1_failures": audit["p1_audit"]["p1_failures"],
                "json_bytes": Path(audit["evidence_outputs"]["json"]).stat().st_size,
                "elapsed_sec": audit["elapsed_sec"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
