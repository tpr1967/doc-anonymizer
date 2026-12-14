import io
import re
import textwrap
import unittest
import zipfile
from pathlib import Path

from anonymizer import Anonymizer, run

ROOT = Path(__file__).resolve().parents[1]


def _simple_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = f"BT /F1 24 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        b"4 0 obj\n<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    header = b"%PDF-1.4\n"
    body = b""
    offsets = []
    position = len(header)
    for obj in objects:
        offsets.append(position)
        body += obj
        position += len(obj)
    xref = [b"xref\n0 6\n", b"0000000000 65535 f \n"]
    xref.extend(f"{offset:010d} 00000 n \n".encode("ascii") for offset in offsets)
    trailer = (
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"
        + str(len(header) + len(body)).encode("ascii")
        + b"\n%%EOF\n"
    )
    return header + body + b"".join(xref) + trailer


def docx_with(document_xml: str, extra: dict[str, bytes] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f"{document_xml}</document>"
            ),
        )
        archive.writestr(
            "docProps/core.xml",
            "<core><dc:creator>Contoso Analyst</dc:creator><dc:title>Contoso matter</dc:title></core>",
        )
        for name, payload in (extra or {}).items():
            archive.writestr(name, payload)
    return buffer.getvalue()


def xlsx_with() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            "<sst><si><r><t>Con</t></r><r><t>toso</t></r></si><si><t>Keep 42</t></si></sst>",
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            textwrap.dedent(
                """\
                <worksheet>
                  <sheetData>
                    <row>
                      <c t="s"><v>0</v></c>
                      <c><v>42</v></c>
                      <c t="inlineStr"><is><t>Email jordan@contoso.com today</t></is></c>
                    </row>
                  </sheetData>
                  <headerFooter><oddHeader>Contoso confidential</oddHeader></headerFooter>
                </worksheet>
                """
            ),
        )
        archive.writestr(
            "xl/workbook.xml",
            '<workbook><sheets><sheet name="Contoso Revenue" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr("docProps/app.xml", "<Properties><Company>Fabrikam Legal</Company></Properties>")
    return buffer.getvalue()


class AnonymizerTests(unittest.TestCase):
    def test_split_word_runs_emails_and_properties(self) -> None:
        with self._workspace() as root:
            source = root / "Contoso brief.docx"
            source.write_bytes(
                docx_with(
                    "<w:p><w:r><w:t>Call Con</w:t></w:r><w:r><w:t>toso at </w:t></w:r>"
                    "<w:r><w:t>555-010-0199</w:t></w:r><w:r><w:t> about Jordan Lee.</w:t></w:r></w:p>"
                    "<w:p><w:del><w:r><w:delText>Contoso</w:delText></w:r></w:del></w:p>",
                    {"word/media/logo.png": b"\x89PNG Contoso logo"},
                )
            )
            original = source.read_bytes()
            report = run(
                [source],
                root / "out",
                Anonymizer([["Contoso", "Contoso Ltd"]], [["Fabrikam Legal"]], ["Jordan Lee"], detect_names=False),
            )
            self.assertEqual(source.read_bytes(), original)
            result = report.results[0]
            self.assertTrue(result.passed_text_check, result.text_leftovers)
            self.assertTrue(result.hidden_leftovers)
            with zipfile.ZipFile(result.output) as archive:
                written = archive.read("word/document.xml").decode("utf-8")
                props = archive.read("docProps/core.xml").decode("utf-8")
            self.assertNotIn("Contoso", written)
            self.assertNotIn("555-010-0199", written)
            self.assertIn("[CLIENT]", written)
            self.assertIn("[PHONE_1]", written)
            self.assertIn("[TERM_1]", written)
            self.assertNotIn("Contoso", props)
            self.assertIn("[CLIENT]", result.output.name)

    def test_spreadsheet_keeps_numeric_cells_and_renames_sheet(self) -> None:
        with self._workspace() as root:
            source = root / "book.xlsx"
            source.write_bytes(xlsx_with())
            report = run(
                [source],
                root / "out",
                Anonymizer([["Contoso"]], [["Fabrikam Legal"]], [], detect_names=False),
            )
            result = report.results[0]
            self.assertTrue(result.passed_text_check, result.text_leftovers)
            with zipfile.ZipFile(result.output) as archive:
                shared = archive.read("xl/sharedStrings.xml").decode("utf-8")
                sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
                workbook = archive.read("xl/workbook.xml").decode("utf-8")
                props = archive.read("docProps/app.xml").decode("utf-8")
            self.assertIn("[CLIENT]", shared)
            self.assertNotIn("Contoso", shared)
            self.assertIn("<v>42</v>", sheet)
            self.assertIn("[EMAIL_1]", sheet)
            self.assertNotIn("contoso.com", sheet.lower())
            self.assertIn('name="CLIENT Revenue"', workbook)
            self.assertIn("[FIRM]", props)

    def test_same_email_reuses_one_token_across_files(self) -> None:
        with self._workspace() as root:
            first = root / "a.csv"
            second = root / "b.txt"
            first.write_text("firm,email\nContoso,jordan@contoso.com\n", encoding="utf-8")
            second.write_text("Reach jordan@contoso.com or (555) 010-0199.\n", encoding="utf-8")
            report = run([first, second], root / "out", Anonymizer([["Contoso"]], [], [], detect_names=False))
            csv_text = report.results[0].output.read_text(encoding="utf-8")
            txt_text = report.results[1].output.read_text(encoding="utf-8")
            self.assertIn("[EMAIL_1]", csv_text)
            self.assertIn("[EMAIL_1]", txt_text)
            self.assertNotIn("jordan@contoso.com", csv_text + txt_text)
            mapping = report.mapping_path.read_text(encoding="utf-8")
            self.assertIn("jordan@contoso.com", mapping)
            self.assertNotIn("jordan@contoso.com", csv_text)

    def test_pdf_becomes_text_without_the_client_name(self) -> None:
        with self._workspace() as root:
            source = root / "Contoso notes.pdf"
            source.write_bytes(_simple_pdf("Contoso paid Fabrikam Legal. SSN 123-45-6789."))
            report = run(
                [source],
                root / "out",
                Anonymizer([["Contoso"]], [["Fabrikam Legal"]], [], detect_names=False),
            )
            result = report.results[0]
            self.assertTrue(result.passed_text_check, result.text_leftovers)
            self.assertEqual(result.output.suffix, ".txt")
            text = result.output.read_text(encoding="utf-8")
            self.assertIn("[CLIENT]", text)
            self.assertIn("[FIRM]", text)
            self.assertIn("[SSN_1]", text)
            self.assertNotIn("Contoso", text)
            self.assertNotIn("123-45-6789", text)

    def test_detects_people_and_companies_without_a_typed_list(self) -> None:
        anonymizer = Anonymizer([], [], [], detect_names=True)
        text = anonymizer.anonymize_text(
            "John Smith met Mary Johnson at Microsoft headquarters. SSN 123-45-6789."
        )
        self.assertNotIn("John Smith", text)
        self.assertNotIn("Mary Johnson", text)
        self.assertNotIn("Microsoft", text)
        self.assertNotIn("123-45-6789", text)
        self.assertIn("[PERSON_1]", text)
        self.assertIn("[PERSON_2]", text)
        self.assertIn("[ORG_1]", text)
        self.assertIn("[SSN_1]", text)
        again = anonymizer.anonymize_text("John Smith called Microsoft.")
        person = re.search(r"\[PERSON_\d+\]", again)
        self.assertIsNotNone(person)
        self.assertIn(person.group(0), text)
        self.assertIn("[ORG_1]", again)

    def test_detects_addresses_and_labeled_ids_without_a_typed_list(self) -> None:
        anonymizer = Anonymizer([], [], [], detect_names=False)
        text = anonymizer.anonymize_text(
            "Mail it to 742 Evergreen Terrace, Springfield, IL 62704. "
            "P.O. Box 18 is closed. "
            "DOB: 03/15/1980. Invoice date 03/15/2024 stays. "
            "Account number 99887766. Routing number 021000021. "
            "EIN 12-3456789. Card 4111111111111111."
        )
        self.assertNotIn("742 Evergreen Terrace", text)
        self.assertNotIn("62704", text)
        self.assertNotIn("P.O. Box 18", text)
        self.assertNotIn("03/15/1980", text)
        self.assertIn("03/15/2024", text)
        self.assertNotIn("99887766", text)
        self.assertNotIn("021000021", text)
        self.assertNotIn("12-3456789", text)
        self.assertNotIn("4111111111111111", text)
        self.assertIn("[ADDRESS_", text)
        self.assertIn("[DOB_1]", text)
        self.assertIn("[ACCOUNT_1]", text)
        self.assertIn("[ROUTING_1]", text)
        self.assertIn("[EIN_1]", text)
        self.assertIn("[CARD_1]", text)

    def test_short_term_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Anonymizer([["AB"]], [], [])

    def test_sources_do_not_use_the_network(self) -> None:
        banned = ("requests", "urllib", "http.client", "httpx", "socket", "smtplib", "ftplib")
        for name in ("anonymizer.py", "anonymize.py", "app.py"):
            source = (ROOT / name).read_text(encoding="utf-8")
            for module in banned:
                self.assertNotIn(f"import {module}", source)
                self.assertNotIn(f"from {module}", source)

    def _workspace(self):
        return _TempDir()


class _TempDir:
    def __enter__(self) -> Path:
        import tempfile

        self._tmpdir = tempfile.TemporaryDirectory()
        return Path(self._tmpdir.name)

    def __exit__(self, exc_type, exc, tb) -> None:
        self._tmpdir.cleanup()


if __name__ == "__main__":
    unittest.main()
