"""Anonymize spreadsheets and documents on this computer.

This module never opens a network connection. It only reads the files you
point it at and writes new files beside them.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

EMAIL_RE = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])"
)
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\w)"
)
SSN_RE = re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")
EIN_RE = re.compile(r"(?<!\d)\d{2}-\d{7}(?!\d)")
CARD_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_STREET_SUFFIX = (
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|"
    r"Place|Pl|Way|Terrace|Ter|Circle|Cir|Highway|Hwy|Parkway|Pkwy|Trail|Trl)"
)
_STATE = (
    r"(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|"
    r"MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|"
    r"WV|WI|WY|DC)"
)
_CITY_STATE_ZIP = rf"(?:,?\s+[A-Za-z][A-Za-z .'-]{{1,40}},\s*{_STATE}\s+\d{{5}}(?:-\d{{4}})?)"
ADDRESS_RE = re.compile(
    rf"(?<!\w)\d{{1,6}}\s+(?:[A-Za-z0-9.'#-]+\s+){{0,5}}{_STREET_SUFFIX}\b\.?"
    rf"(?:\s*,?\s*(?:Apt|Apartment|Suite|Ste|Unit|#)\s*[A-Za-z0-9-]+)?"
    rf"(?:{_CITY_STATE_ZIP})?",
    re.IGNORECASE,
)
POBOX_RE = re.compile(
    rf"(?<!\w)P\.?\s*O\.?\s*Box\s+\d+(?:{_CITY_STATE_ZIP})?",
    re.IGNORECASE,
)
CITY_LINE_RE = re.compile(
    rf"(?<!\w)[A-Za-z][A-Za-z .'-]{{1,40}},\s*{_STATE}\s+\d{{5}}(?:-\d{{4}})?(?!\d)"
)
_DATE = (
    r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+\d{1,2},?\s+\d{4})"
)
_DATE_RE = re.compile(_DATE, re.IGNORECASE)
LABELED_ID_RE = re.compile(
    rf"(?i)\b(?P<label>date of birth|birth date|born on|d\.?o\.?b\.?|"
    rf"account|acct|routing|aba|policy|member|claim|customer|passport|"
    rf"driver'?s license|dl)\b"
    rf"(?:\s+(?:number|no\.?|num))?"
    rf"\s*[:#-]?\s*"
    rf"(?P<value>{_DATE}|[A-Za-z0-9][A-Za-z0-9./-]{{2,40}})"
)
_TOKEN_RE = re.compile(r"\[[A-Z]+(?:_\d+)?\]")
_MODEL_HELP = (
    "Automatic name detection needs its local language model. "
    "From the doc-anonymizer folder, run: "
    ".venv\\Scripts\\python.exe -m pip install -r requirements.txt "
    "That download happens once. Your documents are not sent anywhere."
)

SUPPORTED_SUFFIXES = {".txt", ".md", ".csv", ".xlsx", ".docx", ".pdf"}
MIN_TERM_LENGTH = 3

HUMAN_ATTRIBUTES = {
    "name",
    "title",
    "descr",
    "description",
    "alt",
    "string",
    "val",
    "displayname",
    "author",
    "subject",
    "company",
    "manager",
    "creator",
    "lastmodifiedby",
}

MAPPING_WARNING = (
    "This file lists the real names and identifiers that were removed. "
    "Keep it on this computer. Do not upload it to an AI tool, and do not "
    "send it with the anonymized documents."
)

_NODE_RE = re.compile(r"(<([A-Za-z0-9:]+)(?:\s[^>]*)?>)([^<]*)(</\2>)")
_ATTR_RE = re.compile(
    r"(\s(?:[A-Za-z0-9_]+:)?([A-Za-z0-9_]+)\s*=\s*\")([^\"]*)(\")"
)
_SHEET_RE = re.compile(r"(<sheet\b[^>]*?\sname=\")([^\"]*)(\")")
_NUMERIC_RE = re.compile(r"\d+(?:\.\d+)?")
_NAME_MODEL = None


@dataclass
class FileResult:
    source: Path
    output: Path | None = None
    replacements: int = 0
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    text_leftovers: list[str] = field(default_factory=list)
    hidden_leftovers: list[str] = field(default_factory=list)

    @property
    def passed_text_check(self) -> bool:
        return not self.errors and not self.text_leftovers


@dataclass
class RunReport:
    results: list[FileResult]
    output_dir: Path
    mapping_path: Path | None = None


class Anonymizer:
    """Replace known names and structured identifiers with stable stand-ins."""

    def __init__(
        self,
        client_groups: list[list[str]],
        firm_groups: list[list[str]],
        terms: list[str],
        detect_names: bool = True,
    ) -> None:
        self.detect_names = detect_names
        self.token_sources: dict[str, list[str]] = {}
        self._explicit: list[tuple[re.Pattern[str], str, str]] = []
        self._pii_tokens: dict[str, dict[str, str]] = {
            "EMAIL": {},
            "PHONE": {},
            "SSN": {},
            "EIN": {},
            "CARD": {},
            "PERSON": {},
            "ORG": {},
            "ADDRESS": {},
            "DOB": {},
            "ACCOUNT": {},
            "ROUTING": {},
            "PASSPORT": {},
            "LICENSE": {},
        }
        self.replacements = 0
        self._add_groups(client_groups, "CLIENT")
        self._add_groups(firm_groups, "FIRM")
        self._add_terms(terms)
        self._explicit.sort(key=lambda item: len(item[2]), reverse=True)

    def _remember(self, token: str, original: str) -> None:
        bucket = self.token_sources.setdefault(token, [])
        if original not in bucket:
            bucket.append(original)

    def _add_term(self, term: str, token: str) -> None:
        cleaned = term.strip()
        if not cleaned:
            return
        if len(cleaned) < MIN_TERM_LENGTH:
            raise ValueError(
                f'"{cleaned}" is too short to remove safely. '
                f"Each name needs at least {MIN_TERM_LENGTH} characters."
            )
        self._remember(token, cleaned)
        self._explicit.append(
            (re.compile(re.escape(cleaned), re.IGNORECASE), token, cleaned)
        )

    def _add_groups(self, groups: list[list[str]], kind: str) -> None:
        cleaned = [[part.strip() for part in group if part.strip()] for group in groups]
        cleaned = [group for group in cleaned if group]
        for index, group in enumerate(cleaned, start=1):
            token = f"[{kind}]" if len(cleaned) == 1 else f"[{kind}_{index}]"
            for term in group:
                self._add_term(term, token)

    def _add_terms(self, terms: list[str]) -> None:
        seen: set[str] = set()
        unique: list[str] = []
        for term in terms:
            cleaned = term.strip()
            key = cleaned.casefold()
            if not cleaned or key in seen:
                continue
            seen.add(key)
            unique.append(cleaned)
        for index, term in enumerate(unique, start=1):
            self._add_term(term, f"[TERM_{index}]")

    @property
    def explicit_terms(self) -> list[str]:
        # Longest first, so leftover checks report the specific name.
        return [term for _, _, term in self._explicit]

    @property
    def numeric_terms(self) -> list[str]:
        return [term for term in self.explicit_terms if term.isdigit()]

    def anonymize_text(self, text: str) -> str:
        if not text:
            return text
        text = self._replace_pii(text, EMAIL_RE, "EMAIL", str.casefold)
        text = self._replace_pii(text, PHONE_RE, "PHONE", _phone_key)
        text = self._replace_pii(text, SSN_RE, "SSN", lambda raw: raw)
        text = self._replace_pii(text, EIN_RE, "EIN", lambda raw: raw)
        text = self._replace_pii(text, CARD_RE, "CARD", lambda raw: re.sub(r"\D", "", raw), accept=_luhn_ok)
        text = self._replace_addresses(text)
        text = self._replace_labeled_ids(text)
        for pattern, token, _term in self._explicit:
            text = pattern.sub(lambda match, token=token: self._swap(match, token), text)
        if self.detect_names:
            text = self._replace_detected_names(text)
        return text

    def _swap(self, match: re.Match[str], token: str) -> str:
        self.replacements += 1
        self._remember(token, match.group(0))
        return token

    def _replace_pii(self, text: str, pattern: re.Pattern[str], kind: str, key_of, accept=None) -> str:
        store = self._pii_tokens[kind]

        def repl(match: re.Match[str]) -> str:
            raw = match.group(0)
            if accept is not None and not accept(raw):
                return raw
            key = key_of(raw)
            token = store.get(key)
            if token is None:
                token = f"[{kind}_{len(store) + 1}]"
                store[key] = token
            self.replacements += 1
            self._remember(token, raw)
            return token

        return pattern.sub(repl, text)

    def _replace_addresses(self, text: str) -> str:
        text = self._replace_pii(text, ADDRESS_RE, "ADDRESS", _whitespace_key)
        text = self._replace_pii(text, POBOX_RE, "ADDRESS", _whitespace_key)
        return self._replace_pii(text, CITY_LINE_RE, "ADDRESS", _whitespace_key)

    def _replace_labeled_ids(self, text: str) -> str:
        def repl(match: re.Match[str]) -> str:
            label = match.group("label")
            value = match.group("value")
            kind = _label_kind(label)
            if kind == "DOB" and not _DATE_RE.fullmatch(value):
                return match.group(0)
            if kind != "DOB" and not re.search(r"\d", value):
                return match.group(0)
            token = self._token_for(kind, re.sub(r"\s+", "", value).casefold(), value)
            prefix = match.group(0)[: match.start("value") - match.start()]
            return prefix + token

        return LABELED_ID_RE.sub(repl, text)

    def prepare(self) -> None:
        if self.detect_names:
            _load_name_model()

    def _replace_detected_names(self, text: str) -> str:
        if sum(character.isalpha() for character in text) < 3:
            return text
        protected = [match.span() for match in _TOKEN_RE.finditer(text)]
        masked = list(text)
        for start, end in protected:
            for index in range(start, end):
                masked[index] = "X"
        document = _load_name_model()("".join(masked))
        spans = []
        for entity in document.ents:
            kind = {"PERSON": "PERSON", "ORG": "ORG"}.get(entity.label_)
            surface = text[entity.start_char : entity.end_char]
            if kind is None or not _usable_name(surface):
                continue
            if any(entity.start_char < end and entity.end_char > start for start, end in protected):
                continue
            spans.append((entity.start_char, entity.end_char, kind, surface))
        updated = text
        for start, end, kind, surface in sorted(spans, key=lambda item: item[0], reverse=True):
            token = self._token_for(kind, surface.casefold(), surface)
            updated = updated[:start] + token + updated[end:]
        return updated

    def _token_for(self, kind: str, key: str, surface: str) -> str:
        store = self._pii_tokens[kind]
        token = store.get(key)
        if token is None:
            token = f"[{kind}_{len(store) + 1}]"
            store[key] = token
        self.replacements += 1
        self._remember(token, surface)
        return token

    def mapping_payload(self) -> dict[str, object]:
        return {"warning": MAPPING_WARNING, "tokens": self.token_sources}


def default_output_dir() -> Path:
    return Path.home() / "Documents" / "anonymized-output"


def parse_blocks(text: str) -> list[list[str]]:
    """Split a box of lines into groups separated by blank lines."""
    groups: list[list[str]] = []
    current: list[str] = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            if current and not line.strip():
                groups.append(current)
                current = []
            continue
        current.append(line.strip())
    if current:
        groups.append(current)
    return groups


def flatten_blocks(text: str) -> list[str]:
    terms: list[str] = []
    for group in parse_blocks(text):
        terms.extend(group)
    return terms


def load_terms_file(path: Path) -> tuple[list[list[str]], list[list[str]], list[str]]:
    clients: list[list[str]] = []
    firms: list[list[str]] = []
    terms: list[str] = []
    section: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        body = "\n".join(buffer)
        if section == "clients":
            clients.extend(parse_blocks(body))
        elif section == "firms":
            firms.extend(parse_blocks(body))
        elif section == "terms":
            terms.extend(flatten_blocks(body))
        buffer = []

    for line in path.read_text(encoding="utf-8-sig").splitlines():
        header = line.strip().lower()
        if header in {"[clients]", "[firms]", "[terms]"}:
            flush()
            section = header[1:-1]
            continue
        buffer.append(line)
    flush()
    if section is None:
        raise ValueError(
            "The terms file needs a [clients], [firms], or [terms] heading."
        )
    return clients, firms, terms


def collect_files(paths: list[Path], output_dir: Path) -> list[Path]:
    output_root = output_dir.resolve()
    files: list[Path] = []
    missing: list[Path] = []
    for path in paths:
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if not child.is_file():
                    continue
                if output_root in child.resolve().parents or child.resolve() == output_root:
                    continue
                if child.suffix.lower() in SUPPORTED_SUFFIXES and ".anon." not in child.name.lower():
                    files.append(child)
        elif path.is_file():
            files.append(path)
        else:
            missing.append(path)
    if missing:
        names = ", ".join(str(path) for path in missing)
        raise FileNotFoundError(f"Could not find: {names}")
    return files


def run(
    paths: list[Path],
    output_dir: Path,
    anonymizer: Anonymizer,
    pdf_password: str | None = None,
) -> RunReport:
    if not anonymizer.explicit_terms and not anonymizer.detect_names:
        raise ValueError(
            "Add at least one client name, firm name, or other term, "
            "or leave automatic name detection on."
        )
    anonymizer.prepare()
    output_dir.mkdir(parents=True, exist_ok=True)
    files = collect_files(paths, output_dir)
    if not files:
        raise ValueError("No supported files were selected.")

    results: list[FileResult] = []
    taken: set[str] = set()
    for path in files:
        results.append(_anonymize_file(path, output_dir, anonymizer, taken, pdf_password))

    mapping_path = None
    if anonymizer.token_sources:
        mapping_path = output_dir / "mapping.json"
        mapping_path.write_text(
            json.dumps(anonymizer.mapping_payload(), indent=2),
            encoding="utf-8",
        )
    if anonymizer.numeric_terms:
        warning = (
            "Numeric IDs listed as terms were removed from text. "
            "Spreadsheet cells stored as numbers were left unchanged so totals stay intact."
        )
        for result in results:
            if result.output is not None and result.source.suffix.lower() == ".xlsx":
                result.warnings.append(warning)
    return RunReport(results=results, output_dir=output_dir, mapping_path=mapping_path)


def _anonymize_file(
    source: Path,
    output_dir: Path,
    anonymizer: Anonymizer,
    taken: set[str],
    pdf_password: str | None,
) -> FileResult:
    result = FileResult(source=source)
    before = anonymizer.replacements
    suffix = source.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        result.errors.append(
            f"{suffix or 'This file type'} is not supported. Use .xlsx, .csv, .docx, .txt, .md, or a text-based .pdf."
        )
        return result
    try:
        destination = _destination_for(source, output_dir, anonymizer, taken)
        if destination.resolve() == source.resolve():
            raise RuntimeError("Refusing to overwrite the original file.")
        if suffix == ".pdf":
            warnings, leftovers = _anonymize_pdf(source, destination, anonymizer, pdf_password)
        elif suffix in {".xlsx", ".docx"}:
            warnings, leftovers, hidden = _anonymize_office(source, destination, anonymizer)
            result.hidden_leftovers = hidden
        elif suffix == ".csv":
            warnings, leftovers = _anonymize_csv(source, destination, anonymizer)
        else:
            warnings, leftovers = _anonymize_plain(source, destination, anonymizer)
        result.output = destination
        result.warnings.extend(warnings)
        result.text_leftovers = leftovers
        result.replacements = anonymizer.replacements - before
        if leftovers:
            result.warnings.append(
                "Names or contact details are still in the text. Do not upload this output."
            )
        elif result.replacements == 0 and not result.warnings:
            result.warnings.append(
                "No listed names were found in the text. Pictures and scans are not read."
            )
        if anonymizer.detect_names and not result.errors:
            result.warnings.append(
                "Automatic detection can miss an unusual name, and it can also remove a word that is not a name. Read the copy before you upload it."
            )
    except Exception as exc:  # noqa: BLE001 - report per file and keep going
        result.errors.append(str(exc))
        result.output = None
        result.replacements = anonymizer.replacements - before
    return result


def _destination_for(
    source: Path,
    output_dir: Path,
    anonymizer: Anonymizer,
    taken: set[str],
) -> Path:
    stem = _safe_file_stem(anonymizer.anonymize_text(source.stem))
    suffix = ".txt" if source.suffix.lower() == ".pdf" else source.suffix.lower()
    candidate = output_dir / f"{stem}.anon{suffix}"
    number = 2
    while candidate.name.lower() in taken:
        candidate = output_dir / f"{stem}.anon_{number}{suffix}"
        number += 1
    taken.add(candidate.name.lower())
    return candidate


def _safe_file_stem(stem: str) -> str:
    cleaned = "".join(char for char in stem if char not in '<>:"/\\|?*').strip().rstrip(".")
    return cleaned or "document"


def _anonymize_plain(source: Path, destination: Path, anonymizer: Anonymizer) -> tuple[list[str], list[str]]:
    text = source.read_text(encoding="utf-8-sig")
    rewritten = anonymizer.anonymize_text(text)
    destination.write_text(rewritten, encoding="utf-8")
    return [], _leftover_terms(rewritten, anonymizer)


def _anonymize_csv(source: Path, destination: Path, anonymizer: Anonymizer) -> tuple[list[str], list[str]]:
    text = source.read_text(encoding="utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff(text[:4096] or ",")
    except csv.Error:
        dialect = csv.excel
    rows = [
        [anonymizer.anonymize_text(cell) for cell in row]
        for row in csv.reader(io.StringIO(text), dialect)
    ]
    with destination.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle, dialect).writerows(rows)
    written = destination.read_text(encoding="utf-8")
    return [], _leftover_terms(written, anonymizer)


def _anonymize_pdf(
    source: Path,
    destination: Path,
    anonymizer: Anonymizer,
    password: str | None,
) -> tuple[list[str], list[str]]:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise RuntimeError(
            "PDF support is not installed. From this folder run: "
            ".venv\\Scripts\\python.exe -m pip install -r requirements.txt"
        ) from exc

    try:
        reader = PdfReader(str(source))
    except PdfReadError as exc:
        raise RuntimeError(f"Could not read this PDF: {exc}") from exc
    if reader.is_encrypted:
        if not password:
            raise RuntimeError(
                "This PDF is password-protected. Enter the password in the app, "
                "or pass --pdf-password. The password is used only in memory and is not saved."
            )
        if reader.decrypt(password) == 0:
            raise RuntimeError("That PDF password did not open the file.")

    warnings: list[str] = []
    pages: list[str] = []
    empty_pages = 0
    for index, page in enumerate(reader.pages, start=1):
        extracted = page.extract_text() or ""
        if not extracted.strip():
            empty_pages += 1
        pages.append(f"--- page {index} ---\n{anonymizer.anonymize_text(extracted)}")
    if empty_pages:
        warnings.append(
            f"{empty_pages} page(s) had no extractable text. Scanned pages are pictures, "
            "and this tool does not read text out of pictures."
        )
    rewritten = "\n\n".join(pages) + "\n"
    destination.write_text(rewritten, encoding="utf-8")
    warnings.append("Upload this .txt file. Do not upload the original PDF.")
    return warnings, _leftover_terms(rewritten, anonymizer)


def _anonymize_office(
    source: Path,
    destination: Path,
    anonymizer: Anonymizer,
) -> tuple[list[str], list[str], list[str]]:
    try:
        with zipfile.ZipFile(source) as archive:
            items = {info.filename: archive.read(info.filename) for info in archive.infolist()}
    except zipfile.BadZipFile as exc:
        raise RuntimeError("This file does not look like a valid Word or Excel document.") from exc

    warnings: list[str] = []
    hidden: list[str] = []
    media_count = 0
    rewritten: dict[str, bytes] = {}
    for name, data in items.items():
        lower = name.replace("\\", "/").lower()
        if "/media/" in lower or "/embeddings/" in lower:
            media_count += 1
            hidden.extend(_terms_in_bytes(data, anonymizer))
            rewritten[name] = data
            continue
        if lower.endswith(".xml") and not lower.endswith(".rels") and not lower.endswith("[content_types].xml"):
            rewritten[name] = _transform_xml(lower, _decode_xml(data), anonymizer).encode("utf-8")
            continue
        hidden.extend(_terms_in_bytes(data, anonymizer))
        rewritten[name] = data

    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in rewritten.items():
            archive.writestr(name, data)

    if media_count:
        warnings.append(
            f"{media_count} embedded image(s) or object(s) were copied unchanged. "
            "A logo or screenshot can still show a name. Review those before uploading."
        )
    leftovers = _leftovers_in_office(rewritten, anonymizer)
    hidden = sorted(set(hidden))
    if hidden:
        warnings.append(
            "Some listed names were found outside the document text, often in an image. "
            "Do not upload this output until you have checked those images."
        )
    return warnings, leftovers, hidden


def _decode_xml(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _transform_xml(lower_name: str, xml: str, anonymizer: Anonymizer) -> str:
    xml, masked = _mask_elements(xml, "rPh")
    xml = _rewrite_blocks(
        xml,
        "w:p",
        re.compile(
            r"(<(w:t|w:delText|w:instrText)(?:\s[^>]*)?>)(.*?)(</\2>)",
            re.DOTALL,
        ),
        anonymizer,
    )
    xml = _rewrite_blocks(
        xml,
        "a:p",
        re.compile(r"(<(a:t)(?:\s[^>]*)?>)(.*?)(</\2>)", re.DOTALL),
        anonymizer,
    )
    xml = _rewrite_blocks(
        xml,
        "si",
        re.compile(r"(<(t)(?:\s[^>]*)?>)(.*?)(</\2>)", re.DOTALL),
        anonymizer,
    )
    xml = _rewrite_blocks(
        xml,
        "is",
        re.compile(r"(<(t)(?:\s[^>]*)?>)(.*?)(</\2>)", re.DOTALL),
        anonymizer,
    )
    xml = _unmask_elements(xml, "rPh", masked)
    skip_numeric = lower_name.startswith("xl/worksheets/")
    xml = _replace_text_nodes(xml, anonymizer, skip_numeric=skip_numeric)
    xml = _replace_human_attributes(xml, anonymizer)
    if lower_name.endswith("workbook.xml"):
        xml = _sanitize_sheet_names(xml)
    return xml


def _mask_elements(xml: str, tag: str) -> tuple[str, list[str]]:
    pattern = re.compile(rf"<{tag}\b[^>]*>.*?</{tag}>", re.DOTALL)
    blocks: list[str] = []

    def repl(match: re.Match[str]) -> str:
        blocks.append(match.group(0))
        return f"__MASK_{tag}_{len(blocks) - 1}__"

    return pattern.sub(repl, xml), blocks


def _unmask_elements(xml: str, tag: str, blocks: list[str]) -> str:
    for index, block in enumerate(blocks):
        xml = xml.replace(f"__MASK_{tag}_{index}__", block)
    return xml


def _rewrite_blocks(
    xml: str,
    parent: str,
    inner_re: re.Pattern[str],
    anonymizer: Anonymizer,
) -> str:
    block_re = re.compile(
        rf"<{re.escape(parent)}(?:\s[^>]*)?>.*?</{re.escape(parent)}>",
        re.DOTALL,
    )

    def repl_block(match: re.Match[str]) -> str:
        block = match.group(0)
        parts = list(inner_re.finditer(block))
        if not parts:
            return block
        chunks: list[str] = []
        for index, part in enumerate(parts):
            if index:
                gap = block[parts[index - 1].end() : part.start()]
                if "w:tab" in gap or "a:tab" in gap:
                    chunks.append("\t")
                elif "w:br" in gap or "w:cr" in gap:
                    chunks.append("\n")
            chunks.append(html.unescape(part.group(3)))
        joined = "".join(chunks)
        rewritten = anonymizer.anonymize_text(joined)
        if rewritten == joined:
            return block
        first = True

        def repl_inner(inner: re.Match[str]) -> str:
            nonlocal first
            if first:
                first = False
                return inner.group(1) + html.escape(rewritten, quote=False) + inner.group(4)
            return inner.group(1) + inner.group(4)

        return inner_re.sub(repl_inner, block)

    return block_re.sub(repl_block, xml)


def _replace_text_nodes(xml: str, anonymizer: Anonymizer, *, skip_numeric: bool) -> str:
    def repl(match: re.Match[str]) -> str:
        raw = html.unescape(match.group(3))
        if raw == "":
            return match.group(0)
        if skip_numeric and _NUMERIC_RE.fullmatch(raw.strip()):
            return match.group(0)
        rewritten = anonymizer.anonymize_text(raw)
        if rewritten == raw:
            return match.group(0)
        return match.group(1) + html.escape(rewritten, quote=False) + match.group(4)

    return _NODE_RE.sub(repl, xml)


def _replace_human_attributes(xml: str, anonymizer: Anonymizer) -> str:
    def repl(match: re.Match[str]) -> str:
        if match.group(2).lower() not in HUMAN_ATTRIBUTES:
            return match.group(0)
        raw = html.unescape(match.group(3))
        rewritten = anonymizer.anonymize_text(raw)
        if rewritten == raw:
            return match.group(0)
        return match.group(1) + html.escape(rewritten, quote=True) + match.group(4)

    return _ATTR_RE.sub(repl, xml)


def _sanitize_sheet_names(xml: str) -> str:
    used: set[str] = set()

    def repl(match: re.Match[str]) -> str:
        safe = _excel_sheet_name(html.unescape(match.group(2)), used)
        return match.group(1) + html.escape(safe, quote=True) + match.group(3)

    return _SHEET_RE.sub(repl, xml)


def _excel_sheet_name(name: str, used: set[str]) -> str:
    cleaned = "".join(char for char in name if char not in "\\/*?:[]")
    cleaned = cleaned.strip().strip("'")[:31] or "Sheet"
    base = cleaned
    number = 2
    while cleaned.lower() in used:
        suffix = f"_{number}"
        cleaned = base[: 31 - len(suffix)] + suffix
        number += 1
    used.add(cleaned.lower())
    return cleaned


def _leftover_terms(text: str, anonymizer: Anonymizer) -> list[str]:
    found: list[str] = []
    for term in anonymizer.explicit_terms:
        if re.search(re.escape(term), text, re.IGNORECASE):
            found.append(term)
    if EMAIL_RE.search(text):
        found.append("an email address")
    if PHONE_RE.search(text):
        found.append("a phone number")
    if SSN_RE.search(text):
        found.append("an SSN")
    if EIN_RE.search(text):
        found.append("an EIN")
    if any(_luhn_ok(match.group(0)) for match in CARD_RE.finditer(text)):
        found.append("a card number")
    if ADDRESS_RE.search(text) or POBOX_RE.search(text) or CITY_LINE_RE.search(text):
        found.append("an address")
    if any(_DATE_RE.fullmatch(match.group("value")) for match in LABELED_ID_RE.finditer(text) if _label_kind(match.group("label")) == "DOB"):
        found.append("a date of birth")
    return found


def _leftovers_in_office(files: dict[str, bytes], anonymizer: Anonymizer) -> list[str]:
    found: list[str] = []
    for name, data in files.items():
        lower = name.lower()
        if not lower.endswith(".xml") or lower.endswith(".rels"):
            continue
        text = _decode_xml(data)
        visible = html.unescape(re.sub(r"<[^>]+>", "", text))
        for label in _leftover_terms(visible, anonymizer) + _leftover_terms(text, anonymizer):
            if label not in found:
                found.append(label)
    return found


def _terms_in_bytes(data: bytes, anonymizer: Anonymizer) -> list[str]:
    found: list[str] = []
    lowered = data.lower()
    for term in anonymizer.explicit_terms:
        needles = {
            term.encode("utf-8", "ignore").lower(),
            term.casefold().encode("utf-8", "ignore"),
            term.encode("utf-16-le", "ignore").lower(),
        }
        if any(needle and needle in lowered for needle in needles):
            found.append(term)
    return found


def _load_name_model():
    global _NAME_MODEL
    if _NAME_MODEL is not None:
        return _NAME_MODEL
    try:
        import spacy
    except ImportError as exc:
        raise RuntimeError(_MODEL_HELP) from exc
    try:
        _NAME_MODEL = spacy.load("en_core_web_sm", exclude=["parser", "lemmatizer", "textcat"])
    except OSError as exc:
        raise RuntimeError(_MODEL_HELP) from exc
    return _NAME_MODEL


def _usable_name(surface: str) -> bool:
    cleaned = surface.strip()
    letters = [character for character in cleaned if character.isalpha()]
    if len(letters) < 3:
        return False
    if cleaned.casefold() in {"client", "firm", "email", "phone", "person", "org"}:
        return False
    return True


def _luhn_ok(raw: str) -> bool:
    digits = re.sub(r"\D", "", raw)
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for index, character in enumerate(reversed(digits)):
        value = int(character)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _whitespace_key(raw: str) -> str:
    return re.sub(r"\s+", " ", raw).casefold()


def _label_kind(label: str) -> str:
    folded = re.sub(r"[^a-z]", "", label.casefold())
    if folded in {"dateofbirth", "birthdate", "bornon", "dob"}:
        return "DOB"
    if folded in {"routing", "aba"}:
        return "ROUTING"
    if folded == "passport":
        return "PASSPORT"
    if folded in {"driverslicense", "dl"}:
        return "LICENSE"
    return "ACCOUNT"


def _phone_key(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        return digits[1:]
    return digits
