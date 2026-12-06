---
name: doc-to-md
description: Convert a PDF, Word, PowerPoint or Excel file (a PRD, FSD, spec or brief) to Markdown with MarkItDown, locally and with no model call, before reading it; prints its outline and figures with their PDF pages and renders a page on request. Use whenever a task needs what such a file says.
---

# Document to Markdown

A PDF or an Office file is binary. Searching or viewing it returns compressed bytes, and every try is a paid request: in one VS Code session (seen once, not measured) an agent spent 10 requests on a 21-page FSD in PDF, with `rg` on the binary, `pdfinfo`, `pip` and `npm`, and had read none of its text when it was stopped. MarkItDown (Microsoft, MIT) converts it locally.

1. Convert: `python3 <folder of the doc-to-md skill>/to_md.py <file>` (several files at once are fine). It writes `<name>.md` next to the file and prints its size, about how many tokens it holds, the outline and the figure captions with their line numbers and PDF pages. A Markdown newer than its source is reused. On Windows, use `py -3` (or `python`) where a command here says `python3`.
2. Read the Markdown, not the binary. Over 20 KB, search it with `rg -n` and view a range: `view` refuses a bigger file.
3. MarkItDown keeps only the text layer: a mockup, screenshot or diagram is not in the Markdown, nor is a text that appears only in it (a placeholder, a subtitle). The report lists the pages with pictures. When a requirement depends on one, `to_md.py <file>.pdf --images 12` saves the pictures of page 12 as the PDF holds them (about three times the width they get in a page render) with their main colours in hex, read from the pixels; open the PNG. A caption can sit on the page after its picture; the report says so. `--pages 12` renders the whole page, for a chart or table drawn as lines. Pictures cost more tokens than text: take out only the pages you need. For screens the build must match, follow `mockups.md` in this folder.
4. Little or no text means a scan: ask for the source file (`.docx`) or a PDF with a text layer instead of guessing. Save a `.doc`, `.ppt` or `.xls` as `.docx`, `.pptx` or `.xlsx` first.
5. Exit code 2 means MarkItDown is not available: show the user the install command it printed and wait. Do not try other converters or installs; each try is a paid request. `to_md.py --check` fetches it once ahead of time.

The Markdown holds what the source holds. When git ignores the source (a confidential FSD), keep the `.md` out of git too; the script warns when it is not ignored.
