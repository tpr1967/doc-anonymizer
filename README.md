# Local anonymizer

Removes personal names, company names, street and mailing addresses, email addresses, phone numbers, Social Security numbers, employer identification numbers, card numbers, dates of birth, and labeled account numbers from spreadsheets and documents. Detection runs on this computer. It writes new files here. It does not modify the originals, and it does not upload anything.

## Open the app

Double-click `Open Anonymizer.bat`.

1. Leave **Automatically detect personal names and company names** checked. You can leave the name boxes empty.
2. Still type the client name, your firm, and any unusual spelling you cannot risk leaving in the file. Detection misses some of those. Leave a blank line between different clients or firms.
3. Under other names, add matter names, project names, and any unusual address the automatic patterns miss. One per line.
4. Click **Add files**. Excel (`.xlsx`), CSV, Word (`.docx`), text, and PDF files are supported.
5. Click **Anonymize**, then read the copy before you upload it.

Copies go to `Documents\anonymized-output` unless you pick another folder. Upload those copies to an AI tool. Do not upload:

- the original files
- `mapping.json` in the output folder (it lists the real names, so you can read the AI report afterward)

## Command line

From this folder:

```bat
.venv\Scripts\python.exe anonymize.py "C:\path\to\file.xlsx"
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
| An employer identification number | `[EIN_1]` |
| A card number | `[CARD_1]` |
| A detected person | `[PERSON_1]` |
| A detected company | `[ORG_1]` |
| A street or mailing address | `[ADDRESS_1]` |
| A labeled date of birth | `[DOB_1]` |
| A labeled account, policy, member, or claim number | `[ACCOUNT_1]` |
| A labeled routing number | `[ROUTING_1]` |
| A labeled passport or driver's license | `[PASSPORT_1]` or `[LICENSE_1]` |

The same value always gets the same stand-in during one run, including across files. Excel sheet names cannot contain brackets, so a sheet called `Contoso Revenue` becomes `CLIENT Revenue`.

PDF output is a `.txt` file of the extracted words, not a blacked-out copy of the PDF. Upload the `.txt` file.

## Keep the confidential files out of this chat

Run the app by double-clicking the `.bat` file. Do not paste confidential documents into Cursor chat, and do not ask Cursor to open the originals or `mapping.json`. The program does not send documents anywhere. Installing Python, the PDF library, and the name-detection model is a one-time download of software, done before any document is processed.

## What it does not remove

- An unusual person or company name that automatic detection does not recognize. Type those in the boxes.
- A word that is not a name, but looks like one. Read the copy and restore it from the original if the report needs it.
- A date that is not labeled as a date of birth. Invoice dates and other dates stay, so the report can still use them.
- An account number that is only a plain number, with no label such as "account" or "policy" next to it.
- A foreign address or a rural route that does not look like a U.S. street, city, state, and ZIP.
- Text inside a logo, photo, chart image, or scanned PDF page.
- Numbers stored as numeric spreadsheet cells, so totals are not destroyed.
- The old `.xls` and `.doc` formats. Save those as `.xlsx` or `.docx` first.

If the window says the text check failed, or that a name was found in an image, do not upload that output.
