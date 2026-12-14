"""Command-line entry point for the local anonymizer.

Nothing in this program is uploaded. Run it from a normal terminal, and keep
the original files and mapping.json out of any chat window.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from anonymizer import Anonymizer, default_output_dir, load_terms_file, run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Anonymize spreadsheets and documents on this computer. "
            "Names, companies, addresses, and common IDs are detected locally. "
            "Originals are not modified. Files are not uploaded."
        )
    )
    parser.add_argument("paths", nargs="+", type=Path, help="Files or folders to anonymize")
    parser.add_argument(
        "--client",
        action="append",
        default=[],
        help="A client name or alias. Repeat for other spellings of the same client.",
    )
    parser.add_argument(
        "--firm",
        action="append",
        default=[],
        help="Your firm name or alias. Repeat for other spellings of the same firm.",
    )
    parser.add_argument(
        "--term",
        action="append",
        default=[],
        help="Another name to remove, such as a person, project, or address. Repeat as needed.",
    )
    parser.add_argument(
        "--terms-file",
        type=Path,
        help="A text file with [clients], [firms], and [terms] sections.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Folder for the anonymized copies. Defaults to Documents\\anonymized-output.",
    )
    parser.add_argument(
        "--pdf-password",
        default=None,
        help="Password for an encrypted PDF. Used only in memory and not saved.",
    )
    parser.add_argument(
        "--no-auto",
        action="store_true",
        help=(
            "Do not detect personal names and company names automatically. "
            "Addresses, emails, phone numbers, and other IDs are still removed."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    client_groups = [args.client] if args.client else []
    firm_groups = [args.firm] if args.firm else []
    terms = list(args.term)
    if args.terms_file:
        file_clients, file_firms, file_terms = load_terms_file(args.terms_file)
        client_groups.extend(file_clients)
        firm_groups.extend(file_firms)
        terms.extend(file_terms)
    try:
        anonymizer = Anonymizer(
            client_groups, firm_groups, terms, detect_names=not args.no_auto
        )
        report = run(
            args.paths,
            args.output or default_output_dir(),
            anonymizer,
            pdf_password=args.pdf_password,
        )
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1

    print(f"Anonymized copies are in:\n{report.output_dir}")
    print("Upload those copies only. Do not upload the originals.")
    failed = False
    for result in report.results:
        print()
        if result.errors:
            failed = True
            print(f"{result.source.name}: {result.errors[0]}")
            continue
        print(f"{result.source.name} -> {result.output.name if result.output else 'not written'}")
        print(f"  {result.replacements} replacement(s).")
        if result.text_leftovers:
            failed = True
            print("  Text check failed. Do not upload this output.")
        elif result.hidden_leftovers:
            failed = True
            print("  Text was cleaned, but a listed name is still outside the text. Do not upload this output.")
        else:
            print(
                "  Listed names, emails, phone numbers, and SSNs were checked. "
                "Read the copy before you upload it."
            )
        for warning in result.warnings:
            print(f"  Note: {warning}")
    print()
    if report.mapping_path:
        print(f"The private key is here:\n{report.mapping_path}")
        print("It lists the real names. Do not upload it or paste it into chat.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
