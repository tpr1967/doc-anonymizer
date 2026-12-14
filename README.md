# Local anonymizer

Removes client names, firm names, other names you list, email addresses, phone numbers, and Social Security numbers from spreadsheets and documents. It writes new files on this computer. It does not modify the originals, and it does not upload anything.

## Open the app

Double-click `Open Anonymizer.bat`.

1. Enter the client name and every spelling or short form you want removed. Leave a blank line before a second client.
2. Do the same for your firm.
3. Add people, project names, matter names, and addresses under other names. One per line.
4. Click **Add files**. Excel (`.xlsx`), CSV, Word (`.docx`), text, and PDF files are supported.
5. Click **Anonymize**.

Copies go to `Documents\anonymized-output` unless you pick another folder. Upload those copies to an AI tool. Do not upload:

- the original files
- `mapping.json` in the output folder (it lists the real names, so you can read the AI report afterward)

## Command line

From this folder:

```bat
.venv\Scripts\python.exe anonymize.py --client "Contoso" --client "Contoso Ltd" --firm "Fabrikam Legal" --term "Jordan Lee" "C:\path\to\file.xlsx"
```

`--client` and `--firm` may be repeated for different spellings of the same name. A second client belongs in a terms file:

```text
[clients]
Contoso
Contoso Ltd

Northwind Traders

[firms]
Fabrikam Legal

[terms]
Jordan Lee
100 Main Street
```

```bat
.venv\Scripts\python.exe anonymize.py --terms-file terms.txt --output "C:\path\to\output" "C:\path\to\folder"
```

For a password-protected PDF, add `--pdf-password "the password"`. The password is not written to disk.

## What the replacements look like

| In the file | In the copy |
| --- | --- |
| Every spelling of the client | `[CLIENT]` |
| A second client | `[CLIENT_2]` |
| Your firm | `[FIRM]` |
| Other listed names, in order | `[TERM_1]`, `[TERM_2]` |
| An email address | `[EMAIL_1]` |
| A phone number | `[PHONE_1]` |
| An SSN | `[SSN_1]` |

The same value always gets the same stand-in during one run, including across files. Excel sheet names cannot contain brackets, so a sheet called `Contoso Revenue` becomes `CLIENT Revenue`.

PDF output is a `.txt` file of the extracted words, not a blacked-out copy of the PDF. Upload the `.txt` file.

## Keep the confidential files out of this chat

Run the app by double-clicking the `.bat` file. Do not paste confidential documents into Cursor chat, and do not ask Cursor to open the originals or `mapping.json`. The program itself has no network code. Installing Python and the PDF library is a one-time download of software, done before any document is processed.

## What it does not remove

- A name you did not list, including a spelling you forgot.
- Text inside a logo, photo, chart image, or scanned PDF page.
- Numbers stored as numeric spreadsheet cells, so totals are not destroyed. Account numbers saved as text are removed when you list them.
- The old `.xls` and `.doc` formats. Save those as `.xlsx` or `.docx` first.

If the window says the text check failed, or that a name was found in an image, do not upload that output.
