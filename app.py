"""Desktop window for the local anonymizer.

Files are chosen from this computer and written to a folder you pick.
This window does not upload them.
"""

from __future__ import annotations

import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from anonymizer import Anonymizer, default_output_dir, flatten_blocks, parse_blocks, run


class AnonymizerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Local anonymizer")
        root.geometry("760x760")
        root.minsize(640, 620)

        self.files: list[Path] = []
        self.output_dir = tk.StringVar(value=str(default_output_dir()))
        self.password = tk.StringVar()

        frame = ttk.Frame(root, padding=12)
        frame.pack(fill=tk.BOTH, expand=True)
        frame.columnconfigure(0, weight=1)

        ttk.Label(
            frame,
            text=(
                "Finds personal names, company names, street addresses, emails, phone numbers, "
                "SSNs, and similar IDs on this computer. Nothing is uploaded. Type a client or "
                "firm name when that name must be removed even if detection misses it."
            ),
            wraplength=720,
        ).grid(row=0, column=0, sticky="ew", pady=(0, 8))

        self.clients = self._box(
            frame,
            1,
            "Client names",
            "One spelling per line. Leave a blank line between different clients.",
        )
        self.firms = self._box(
            frame,
            2,
            "Firm names",
            "One spelling per line. Leave a blank line between different firms.",
        )
        self.terms = self._box(
            frame,
            3,
            "Other names to remove",
            "Matter names, project names, or any spelling the detector should not miss. One per line.",
        )

        self.detect_names = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            frame,
            text="Automatically detect personal names and company names",
            variable=self.detect_names,
        ).grid(row=4, column=0, sticky="w", pady=(4, 0))

        buttons = ttk.Frame(frame)
        buttons.grid(row=5, column=0, sticky="ew", pady=(8, 4))
        ttk.Button(buttons, text="Add files", command=self.add_files).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Clear files", command=self.clear_files).pack(side=tk.LEFT, padx=6)
        ttk.Button(buttons, text="Choose output folder", command=self.choose_output).pack(side=tk.LEFT)

        self.file_list = tk.Listbox(frame, height=5)
        self.file_list.grid(row=6, column=0, sticky="nsew", pady=4)
        frame.rowconfigure(6, weight=1)

        output = ttk.Frame(frame)
        output.grid(row=7, column=0, sticky="ew", pady=4)
        output.columnconfigure(1, weight=1)
        ttk.Label(output, text="Output folder").grid(row=0, column=0, sticky="w")
        ttk.Entry(output, textvariable=self.output_dir).grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Label(output, text="PDF password").grid(row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Entry(output, textvariable=self.password, show="*").grid(
            row=1, column=1, sticky="ew", padx=6, pady=(4, 0)
        )

        ttk.Button(frame, text="Anonymize", command=self.anonymize).grid(row=8, column=0, sticky="e", pady=8)
        self.status = tk.Text(frame, height=8, wrap=tk.WORD)
        self.status.grid(row=9, column=0, sticky="nsew")
        self.status.configure(state=tk.DISABLED)
        frame.rowconfigure(9, weight=1)

    def _box(self, parent: ttk.Frame, row: int, title: str, hint: str) -> tk.Text:
        wrapper = ttk.LabelFrame(parent, text=title, padding=6)
        wrapper.grid(row=row, column=0, sticky="ew", pady=4)
        wrapper.columnconfigure(0, weight=1)
        ttk.Label(wrapper, text=hint).grid(row=0, column=0, sticky="w")
        text = tk.Text(wrapper, height=3, wrap=tk.WORD)
        text.grid(row=1, column=0, sticky="ew")
        return text

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(
            title="Choose spreadsheets or documents",
            filetypes=[
                ("Supported files", "*.xlsx *.csv *.docx *.pdf *.txt *.md"),
                ("All files", "*.*"),
            ],
        )
        for item in selected:
            path = Path(item)
            if path not in self.files:
                self.files.append(path)
                self.file_list.insert(tk.END, str(path))

    def clear_files(self) -> None:
        self.files.clear()
        self.file_list.delete(0, tk.END)

    def choose_output(self) -> None:
        selected = filedialog.askdirectory(title="Choose a folder for the anonymized copies")
        if selected:
            self.output_dir.set(selected)

    def anonymize(self) -> None:
        if not self.files:
            messagebox.showinfo("Local anonymizer", "Add at least one file first.")
            return
        password = self.password.get() or None
        self._set_status("Working on this computer. Files are not being uploaded.\n")
        self.root.update()
        try:
            anonymizer = Anonymizer(
                parse_blocks(self.clients.get("1.0", tk.END)),
                parse_blocks(self.firms.get("1.0", tk.END)),
                flatten_blocks(self.terms.get("1.0", tk.END)),
                detect_names=self.detect_names.get(),
            )
            report = run(self.files, Path(self.output_dir.get()), anonymizer, pdf_password=password)
        except Exception as exc:  # noqa: BLE001 - show the reason in the window
            messagebox.showerror("Local anonymizer", str(exc))
            self._set_status(str(exc) + "\n")
            return

        lines = [f"Anonymized copies:\n{report.output_dir}\n"]
        blocked = False
        for result in report.results:
            if result.errors:
                blocked = True
                lines.append(f"{result.source.name}: {result.errors[0]}")
                continue
            lines.append(
                f"{result.source.name} -> {result.output.name if result.output else 'not written'}"
            )
            lines.append(f"  {result.replacements} replacement(s).")
            if result.text_leftovers:
                blocked = True
                lines.append("  Text check failed. Do not upload this output.")
            elif result.hidden_leftovers:
                blocked = True
                lines.append("  Text was cleaned, but a listed name is still outside the text. Do not upload this output.")
            else:
                lines.append("  Text check passed.")
            for warning in result.warnings:
                lines.append(f"  Note: {warning}")
        if report.mapping_path:
            lines.append(
                f"\nPrivate key (do not upload):\n{report.mapping_path}"
            )
        if blocked:
            lines.append("\nAt least one file is not safe to upload.")
        else:
            lines.append(
                "\nRead each copy before you upload it. Do not upload the originals or the private key."
            )
        self._set_status("\n".join(lines) + "\n")

    def _set_status(self, text: str) -> None:
        self.status.configure(state=tk.NORMAL)
        self.status.delete("1.0", tk.END)
        self.status.insert(tk.END, text)
        self.status.configure(state=tk.DISABLED)


def main() -> None:
    try:
        root = tk.Tk()
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        AnonymizerApp(root)
        root.mainloop()
    except Exception:
        Path(__file__).with_name("anonymizer-error.log").write_text(
            traceback.format_exc(),
            encoding="utf-8",
        )
        raise


if __name__ == "__main__":
    main()
