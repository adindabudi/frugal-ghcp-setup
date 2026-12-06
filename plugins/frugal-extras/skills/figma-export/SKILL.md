---
name: figma-export
description: Export Figma frames as a PNG and a short JSON (texts, colors, fonts, spacing) via the Figma REST API. Use when a task or PRD links a Figma design.
---

# Figma export

A Figma MCP server returns large node trees. This script fetches only the frames the task names and saves them, so later turns read a small file.

1. Get the frame ids: `python3 <folder of the figma-export skill>/figma.py frames "<figma url>"`. On Windows, use `py -3` (or `python`) where a command here says `python3`.
2. Export only the frames the current requirement needs: `python3 <folder of the figma-export skill>/figma.py export "<figma url>" --ids 12:3,12:40 --out docs/design`. A URL with `?node-id=` exports that node. Add `--md` when the screen must hold at other widths or with longer real texts: it also writes `<frame>.md`, every layer in px with its size rule (fixed, fill, hug), gap, padding, truncation and wrapping.
3. Read the `.md` first if there is one, else the `.json` (texts, colors, fonts, auto-layout gap and padding). Do not build from the `.png` alone: it shows what is there but not its size. Open the `.png` when layout or visuals are unclear; images cost more tokens than text.
4. Link each UI requirement to its frame in the PRD, for example `FR-7 ... (Figma: docs/design/login-12-3.png)`.

Verify against the design, not by eye alone:
- Tests check what the JSON states exactly: visible texts, required states (empty, error, loading), and the design tokens the project defines.
- Take a screenshot of the running screen at the frame's size and put it next to the Figma PNG in the PR. Browser and Figma rendering never match pixel for pixel, so do not require a zero image diff against Figma; use a zero-diff visual baseline only between two versions of your own UI. With no browser to take it, say in your reply that the page was not compared with the design.

`FIGMA_TOKEN` (scope `file_content:read`) comes from the environment. Never write it into a file in the repository.
