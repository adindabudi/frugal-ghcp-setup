#!/usr/bin/env python3
"""to_md - turn a PDF, Word, PowerPoint or Excel file into Markdown with MarkItDown, on this machine. Python 3.8+.

    python3 to_md.py FILE [FILE ...]       writes <name>.md next to each file, then prints a short report
    python3 to_md.py FILE --out DIR        writes into DIR instead
    python3 to_md.py FILE.pdf --pages 12   also renders PDF page 12 to <name>-p12.png, for a figure the text lacks
    python3 to_md.py FILE.pdf --images 12  also saves the pictures drawn on page 12 (mockups, screenshots) at their
                                           own size to <name>-p12-img1.png and so on, with their main colours
    python3 to_md.py --check               says which MarkItDown it uses and fetches it once; no file needed

The report gives the Markdown's path, size and a rough token count (characters / 4), the outline and the figure
captions with their line numbers (and the PDF page when it can tell), the pages that hold pictures, and a warning for
a scan with no text layer, for a file over the 20 KB that the view tool reads at once, and for a source that git
ignores while its Markdown or the pictures saved from it are not ignored. A Markdown newer than its source is reused;
--force converts again.

MarkItDown keeps only a PDF's text layer: a picture, and every text that appears only in it, is not in the Markdown.
--images takes each picture out as the PDF holds it, which for a phone mockup is about three times the pixels of the
same picture in a --pages render, and lists its main colours as hex read from the pixels, so no one has to guess
them by eye.

MarkItDown (Microsoft, MIT) comes from the first of these that works: the markitdown package in this Python; uvx,
under which this script runs itself again, on a Python from 3.11 to 3.13 unless UV_PYTHON names another; the
markitdown command; pipx. Page numbers and --pages need one of the first two. With none of them the script exits 2
and says how to install uv. Only the package download leaves the machine; the document does not.
"""
import argparse
import hashlib
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

SPEC = "markitdown[pdf,docx,pptx,xlsx]>=0.1.9,<0.2"
# the Pythons SPEC resolves to wheels for on Windows, macOS and Linux, x86-64 and ARM (uv, 8 Dec 2026). uv otherwise
# takes the first Python it finds: 3.15 has no onnxruntime wheel (markitdown needs it through magika), 3.14 none for
# Intel Macs or macOS before 14, and 3.10 no pandas wheel for Windows on ARM
UV_PYTHON = ">=3.11,<3.14"
CHILD = "FRUGAL_TO_MD_CHILD"
VIEW_LIMIT = 20480
SCALE = 1.5
MAX_LIST = 60
MIN_SIDE = 16  # px: a smaller picture is a rule, a bullet or a dot
PALETTE, NEAR, FLOOR = 8, 6, 0.003  # colours listed; channel difference one colour spans (JPEG noise); smallest share
COLOUR_PIXELS = 2000000  # a bigger picture is reduced before its colours are counted
TYPES = (".pdf", ".docx", ".pptx", ".xlsx", ".html", ".htm", ".csv", ".json", ".xml", ".epub")
OLD = {".doc": ".docx", ".ppt": ".pptx", ".xls": ".xlsx"}
BULLETS = "\uf0b7\uf0a7\uf076\uf0d8\uf0fc\uf0a8\uf06c\uf06e\u25cf\u2022\u25aa\u25e6\u27a2"
HEADING = re.compile(r"^(?:#{1,6} \S.*|(?:\d+\.)+\d*\s+[A-Z][^|]{0,80})$")
TOC_TAIL = re.compile(r"[\s.]\d{1,3}$")
FIGURE = re.compile(r"^(?:Figure|Fig\.|Diagram)\s*\d+(?:[.\-]\d+)*\b|!\[", re.I)
# no pipe-to-shell line here: an agent may run what this prints, and the shell guard denies `curl ... | sh`
INSTALL = ("MarkItDown is not available here. Install uv once (https://docs.astral.sh/uv/getting-started/installation/), "
           "then run this again:\n"
           "  macOS: brew install uv\n"
           "  Linux, WSL: pipx install uv (or the standalone installer on that page)\n"
           "  Windows: winget install --id=astral-sh.uv -e\n"
           "or install the package into this Python: pip install \"%s\"" % SPEC)


def find_program(name):
    """The full path of a program on PATH, or None. Windows also runs a program from the current folder before PATH,
    and the current folder can be an untrusted project, so there only absolute PATH folders count."""
    if os.name != "nt" or os.path.dirname(name):
        return shutil.which(name)
    exts = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
    names = [name] if os.path.splitext(name)[1].upper() in {e.upper() for e in exts} else [name + e for e in exts]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if folder and os.path.isabs(folder):
            for candidate in names:
                if os.path.isfile(os.path.join(folder, candidate)):
                    return os.path.join(folder, candidate)
    return None


def safe_target(path):
    """The path to write, refused when it, or a folder on the way to it inside the current folder, is a symlink: in a
    cloned project one can point anywhere."""
    path = pathlib.Path(path)
    here = pathlib.Path.cwd()
    full = path if path.is_absolute() else here / path
    try:
        current, parts = here, full.relative_to(here).parts
    except ValueError:  # a place outside the current folder that the user named: only its last part is checked
        current, parts = full.parent, (full.name,)
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise SystemExit("%s is a symlink; remove it or write somewhere else" % current)
    return path


def runner():
    """('module', None), ('uvx', path to uvx), ('cli', argv prefix) or (None, None)."""
    try:
        import markitdown  # noqa: F401
        return "module", None
    except ImportError:
        pass
    uvx, markitdown, pipx = find_program("uvx"), find_program("markitdown"), find_program("pipx")
    if not os.environ.get(CHILD) and uvx:
        return "uvx", uvx
    if markitdown:
        return "cli", [markitdown]
    if pipx:
        return "cli", [pipx, "run", "--spec", SPEC, "markitdown"]
    return None, None


def rerun(uvx, argv):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env[CHILD] = "1"
    env.setdefault("UV_PYTHON", UV_PYTHON)  # an environment variable, not --python, so the user's UV_PYTHON wins
    return subprocess.call([uvx, "--quiet", "--from", SPEC, "python", os.path.abspath(__file__)] + list(argv), env=env)


def convert_module(src):
    from markitdown import MarkItDown
    md = MarkItDown()
    result = getattr(md, "convert_local", md.convert)(str(src))
    return getattr(result, "markdown", None) or getattr(result, "text_content", "") or ""


def convert_cli(prefix, src):
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "out.md"
        p = subprocess.run(prefix + [str(src), "-o", str(out)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if p.returncode or not out.exists():
            raise RuntimeError((p.stderr or p.stdout or "markitdown failed").strip())
        return out.read_text(encoding="utf-8", errors="replace")


def tidy(text):
    """Word's private-use bullets become '- '; trailing spaces and runs of blank lines go."""
    lines = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n").split("\n"):
        line = line.replace("\u00a0", " ").rstrip()
        body = line.lstrip()
        if body[:1] and body[0] in BULLETS:
            line = line[:len(line) - len(body)] + "- " + body[1:].lstrip()
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip() + "\n"


def squash(text):
    return re.sub(r"\s+", " ", text).strip().lower()


def page_lines(src):
    """The squashed lines of each PDF page, or None without pypdfium2 (it comes with markitdown[pdf])."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    pdf = pdfium.PdfDocument(str(src))
    try:
        pages = []
        for i in range(len(pdf)):
            page = pdf[i]
            textpage = page.get_textpage()
            pages.append([squash(row) for row in textpage.get_text_range().splitlines() if row.strip()])
            textpage.close()
            page.close()
        return pages
    finally:
        pdf.close()


def page_of(line, pages):
    """The first page with a line that starts with this text and is not a table-of-contents entry."""
    key = squash(line)
    if not pages or len(key) < 6:
        return None
    for number, rows in enumerate(pages, 1):
        for row in rows:
            if row.startswith(key) and not re.fullmatch(r"[.\s]*\d{1,3}", row[len(key):].strip()):
                return number
    return None


def page_pictures(page, raw):
    """The pictures drawn on a pypdfium2 page, from the top: [(width in points, image object)]."""
    found = []
    for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=4):
        left, bottom, right, top = (getattr(obj, "get_bounds", None) or obj.get_pos)()  # get_pos before pypdfium2 5
        found.append((-top, left, right - left, obj))
    return [(width, obj) for _, _, width, obj in sorted(found, key=lambda f: f[:2])]


def picture_pages(src):
    """{page: number of pictures} of a PDF, or None without pypdfium2 or when it cannot read the file."""
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as raw
        pdf = pdfium.PdfDocument(str(src))
    except Exception:  # no pypdfium2, or a PDF it cannot open
        return None
    try:
        out = {}
        for i in range(len(pdf)):
            page = pdf[i]
            count = 0
            for _, obj in page_pictures(page, raw):
                meta = obj.get_metadata()
                count += min(meta.width, meta.height) >= MIN_SIDE
            if count:
                out[i + 1] = count
            page.close()
        return out
    finally:
        pdf.close()


def colours(counts, size):
    """The main colours of a picture as [(hex, share)], from Pillow's (count, (r, g, b)) pairs. Each colour takes in
    the rarer ones within NEAR of it on every channel (JPEG noise); a share under FLOOR is left out."""
    groups = []
    for count, rgb in sorted(counts, key=lambda c: -c[0])[:4000]:
        for group in groups:
            if all(abs(a - b) <= NEAR for a, b in zip(rgb, group[1])):
                group[0] += count
                break
        else:
            if len(groups) < 64:
                groups.append([count, rgb])
    groups.sort(key=lambda g: -g[0])
    return [("#%02X%02X%02X" % tuple(rgb[:3]), count / float(size)) for count, rgb in groups[:PALETTE]
            if size and count >= FLOOR * size]


def image_colours(image):
    rgb = image.convert("RGB")
    if rgb.width * rgb.height > COLOUR_PIXELS:
        rgb = rgb.reduce(int(math.ceil(math.sqrt(rgb.width * rgb.height / float(COLOUR_PIXELS)))))
    return colours(rgb.getcolors(rgb.width * rgb.height), rgb.width * rgb.height)


def captions(textpage):
    rows = [row.strip() for row in textpage.get_text_range().splitlines()]
    return [row for row in rows if FIGURE.search(row[:200]) and not TOC_TAIL.search(row)]


def pictures(src, numbers, dest_dir):
    """Save the pictures drawn on these PDF pages as the PDF holds them, as <name>-p<N>-img<K>.png:
    [(page, captions, [(path, (width, height), times the --pages render, colours, path of the same picture or None)],
    the next or previous page with a picture and no caption when this page has a caption and no picture)]."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    pdf = pdfium.PdfDocument(str(src))
    seen, out = {}, []
    try:
        for n in numbers:
            if not 1 <= n <= len(pdf):
                raise ValueError("%s has pages 1 to %d, not %d" % (src, len(pdf), n))
            page = pdf[n - 1]
            textpage = page.get_textpage()
            caps = captions(textpage)
            textpage.close()
            items = []
            for width, obj in page_pictures(page, raw):
                try:
                    image = obj.get_bitmap(render=False).to_pil().convert("RGB")
                except Exception:  # a picture format pdfium cannot hand out
                    continue
                if min(image.size) < MIN_SIDE:
                    continue
                times = image.width / (width * SCALE) if width > 0 else None
                key = hashlib.sha1(image.tobytes()).hexdigest()
                if key in seen:
                    items.append((seen[key], image.size, times, [], seen[key]))
                    continue
                path = dest_dir / ("%s-p%d-img%d.png" % (src.stem, n, len(items) + 1))
                image.save(str(safe_target(path)))
                seen[key] = path
                items.append((path, image.size, times, image_colours(image), None))
            page.close()
            near = None
            if caps and not items:  # a caption can flow onto the page after its picture
                for other in (n - 1, n + 1):
                    if 1 <= other <= len(pdf) and not near:
                        neighbour = pdf[other - 1]
                        textpage = neighbour.get_textpage()
                        if page_pictures(neighbour, raw) and not captions(textpage):
                            near = other
                        textpage.close()
                        neighbour.close()
            out.append((n, caps, items, near))
        return out
    finally:
        pdf.close()


def share(value):
    return "%d%%" % round(value * 100) if value >= 0.01 else "%.1f%%" % (value * 100)


def picture_report(src, found):
    out, saved = [], []
    for n, caps, items, near in found:
        out.append("p%d: %s" % (n, "; ".join(caps) if caps else "no caption on this page"))
        if not items:
            out.append("  no picture on this page; %s" % (
                "p%d has a picture with no caption, likely this one: --images %d" % (near, near) if near
                else "for a chart or a table drawn as lines use --pages %d" % n))
        for path, (width, height), times, cols, same in items:
            if same is not None:
                out.append("  %dx%d px, the same picture as %s" % (width, height, shown(same)))
                continue
            saved.append(path)
            out.append("  %s  %dx%d px%s" % (shown(path), width, height,
                                            ", %.1f times its width in a --pages render" % times if times and times >= 1.2 else ""))
            if cols:
                out.append("    colours (from the pixels): " + ", ".join("%s %s" % (c, share(s)) for c, s in cols))
    if saved and git_ignored(src) and git_ignored(saved[0]) is False:
        out.append("git ignores %s but not %s, which shows what it holds: add the pictures to .gitignore before you commit."
                   % (shown(src), shown(saved[0])))
    return "\n".join(out)


def outline(text):
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1)
            if HEADING.match(line.strip()) and not TOC_TAIL.search(line.strip())]


def figures(text):
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1)
            if FIGURE.search(line.strip()[:200]) and not TOC_TAIL.search(line.strip())]


def git_ignored(path):
    """True or False, or None outside a git work tree."""
    git = find_program("git")
    if not git:
        return None
    try:
        p = subprocess.run([git, "check-ignore", "-q", path.name], cwd=str(path.parent), capture_output=True)
    except OSError:
        return None
    return {0: True, 1: False}.get(p.returncode)


def human(size):
    return "%.1f MB" % (size / 1e6) if size >= 1e6 else "%.1f KB" % (size / 1024)


def shown(path):
    """A path relative to the current folder when it is inside it, so the hint can be pasted as it is."""
    try:
        rel = os.path.relpath(str(path))
    except ValueError:  # another drive on Windows
        return pathlib.Path(path).as_posix()
    return pathlib.Path(path if rel.startswith("..") else rel).as_posix()


def listing(title, rows, pages, pics=None):
    """Numbered lines with their PDF page. With pics ({page: pictures}), a caption on a page with no picture names the
    page next to it that has a picture and no caption: a caption can flow onto the page after its picture."""
    if not rows:
        return []
    found = [(n, line, page_of(line, pages)) for n, line in rows]
    captioned = {page for _, _, page in found if page}
    out = [title]
    for n, line, page in found[:MAX_LIST]:
        tag = "  [p%d]" % page if page else ""
        if page and pics is not None and page not in pics:
            near = next((p for p in (page - 1, page + 1) if p in pics and p not in captioned), None)
            if near:
                tag = "  [p%d; its picture is on p%d]" % (page, near)
        out.append("  %5d: %s%s" % (n, line[:100], tag))
    if len(rows) > MAX_LIST:
        out.append("  ... %d more" % (len(rows) - MAX_LIST))
    return out


def report(src, dest, text, pages, reused, pics=None):
    size = len(text.encode("utf-8"))
    out = ["%s  %s, %d lines, about %d tokens (from a %s %s%s)%s" % (
        shown(dest), human(size), text.count("\n"), len(text) // 4, human(src.stat().st_size),
        src.suffix[1:].upper(), " of %d pages" % len(pages) if pages else "",
        "; up to date, not converted again" if reused else "")]
    if size > VIEW_LIMIT:
        out.append("Over 20 KB: the view tool refuses it whole. Search it with rg -n and view a range.")
    if not text.strip() or (pages and len(text.strip()) < 80 * len(pages)):
        out.append("Little or no text: this looks like a scan. Ask for the source file (.docx) or a PDF with a text "
                   "layer instead of guessing.")
    out += listing("Outline (line: heading):", outline(text), pages)
    figs = figures(text)
    out += listing("Figures, not converted (line: caption). Take one out only when a requirement needs it:", figs, pages,
                   pics)
    if pics:
        listed = ["p%d" % p if c == 1 else "p%d (%d)" % (p, c) for p, c in sorted(pics.items())]
        out.append("Pages with pictures, none of them in the Markdown: %s%s" % (
            ", ".join(listed[:MAX_LIST]), ", ... %d more" % (len(listed) - MAX_LIST) if len(listed) > MAX_LIST else ""))
    if (figs or pics) and src.suffix.lower() == ".pdf":
        out.append("  python3 %s %s --images <N>   the pictures of page N at full size, with their colours"
                   % (shown(__file__), shown(src)))
        out.append("  python3 %s %s --pages <N>    page N as PNG, for a chart or table drawn as lines"
                   % (shown(__file__), shown(src)))
    if git_ignored(src) and git_ignored(dest) is False:
        out.append("git ignores %s but not %s, which holds the same content: add it to .gitignore before you commit."
                   % (shown(src), shown(dest)))
    return "\n".join(out)


def render(src, numbers, dest_dir):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(src))
    try:
        paths = []
        for n in numbers:
            if not 1 <= n <= len(pdf):
                raise ValueError("%s has pages 1 to %d, not %d" % (src, len(pdf), n))
            path = dest_dir / ("%s-p%d.png" % (src.stem, n))
            pdf[n - 1].render(scale=SCALE).to_pil().save(str(safe_target(path)))
            paths.append(path)
        return paths
    finally:
        pdf.close()


def parse_pages(value, flag="--pages"):
    if not value:
        return []
    numbers = set()
    for part in value.replace(" ", "").split(","):
        if not part:
            continue
        if not part.isdigit() or int(part) < 1:
            raise ValueError("%s takes page numbers such as 12 or 12,14" % flag)
        numbers.add(int(part))
    return sorted(numbers)


def one(src, args, kind, how, numbers, images=()):
    if "://" in str(src) or not src.is_file():
        print("%s: no such local file" % src, file=sys.stderr)
        return 1
    ext = src.suffix.lower()
    if ext in OLD:
        print("%s: save it as %s or PDF first; MarkItDown does not read %s" % (src, OLD[ext], ext), file=sys.stderr)
        return 1
    if ext not in TYPES:
        print("%s: not a type this converts (%s)" % (src, " ".join(TYPES)), file=sys.stderr)
        return 1
    if (numbers or images) and ext != ".pdf":
        print("%s: --pages and --images work on a PDF only" % src, file=sys.stderr)
        return 1
    dest_dir = safe_target(pathlib.Path(args.out) if args.out else src.parent)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = safe_target(dest_dir / (src.stem + ".md"))
    reused = dest.is_file() and dest.stat().st_mtime >= src.stat().st_mtime and not args.force
    if reused:
        text = dest.read_text(encoding="utf-8")
    else:
        try:
            raw = convert_module(src) if kind == "module" else convert_cli(how, src)
        except Exception as exc:  # each format has its own exceptions
            print("%s: MarkItDown failed: %s" % (src, str(exc).strip()[-600:]), file=sys.stderr)
            return 1
        text = tidy(raw)
        with open(dest, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    pages = page_lines(src) if kind == "module" and ext == ".pdf" else None
    pics = picture_pages(src) if kind == "module" and ext == ".pdf" else None
    print(report(src, dest, text, pages, reused, pics))
    try:
        for path in (render(src, numbers, dest_dir) if numbers else []):
            print("rendered %s" % shown(path))
        if images:
            print(picture_report(src, pictures(src, images, dest_dir)))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="PDF, .docx, .pptx, .xlsx (also .html, .csv, .json, .xml, .epub)")
    ap.add_argument("--out", help="folder for the Markdown and the page images and pictures (default: next to each file)")
    ap.add_argument("--pages", help="PDF page numbers to render as PNG, for example 12 or 12,14")
    ap.add_argument("--images", help="PDF page numbers whose pictures to save at their own size, for example 12,14")
    ap.add_argument("--force", action="store_true", help="convert again even when the Markdown is newer")
    ap.add_argument("--check", action="store_true", help="say which MarkItDown is used and fetch it once")
    args = ap.parse_args(argv)
    if not args.files and not args.check:
        ap.error("name a file, or use --check")
    try:
        numbers = parse_pages(args.pages)
        images = parse_pages(args.images, "--images")
    except ValueError as exc:
        ap.error(str(exc))
    kind, how = runner()
    if kind == "uvx":
        return rerun(how, argv)
    if kind is None:
        print(INSTALL, file=sys.stderr)
        return 2
    if (numbers or images) and kind != "module":
        print("%s needs uvx or the markitdown package in this Python; here MarkItDown comes from %s"
              % ("--pages" if numbers else "--images", os.path.basename(how[0])), file=sys.stderr)
        return 2
    if args.check:
        if kind == "module":
            import markitdown
            print("MarkItDown %s in %s: page numbers, --pages and --images work" % (
                getattr(markitdown, "__version__", "?"), sys.executable))
        else:
            p = subprocess.run(how + ["--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
            print("MarkItDown from %s: %s (no page numbers, no --pages or --images)" % (
                os.path.basename(how[0]), (p.stdout or p.stderr).strip()))
        if not args.files:
            return 0
    status = 0
    for name in args.files:
        status |= one(pathlib.Path(name), args, kind, how, numbers, images)
    return status


if __name__ == "__main__":
    sys.exit(main())
