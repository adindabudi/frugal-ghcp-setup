import contextlib
import importlib.util
import io
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("to_md", ROOT / "optional" / "extras" / ".github" / "skills" / "doc-to-md" / "to_md.py")
to_md = importlib.util.module_from_spec(spec)
spec.loader.exec_module(to_md)

PAGES = [
    ["daftar isi", "2.1. modul login 10", "figure 2-2 mockup halaman login 12"],
    ["2.1. modul login", "deskripsi"],
    ["2.1.3. rancangan tampilan", "figure 2-2 mockup halaman login"],
]


class Args:
    def __init__(self, out=None, force=False):
        self.out, self.force = out, force


class TidyTest(unittest.TestCase):
    def test_private_use_bullets_become_dashes_and_blank_runs_go(self):
        raw = "Batasan\r\n\uf0b7 Login dan logout.   \n  \u25cf  Grup.\n\n\n\nAkhir\u00a0kata \f"
        self.assertEqual(to_md.tidy(raw), "Batasan\n- Login dan logout.\n  - Grup.\n\nAkhir kata\n")

    def test_a_bullet_inside_a_line_stays(self):
        self.assertEqual(to_md.tidy("1.0.0 Penulis \u25cf Terbitan pertama"), "1.0.0 Penulis \u25cf Terbitan pertama\n")


class ListingTest(unittest.TestCase):
    TEXT = ("Daftar Isi\n1. Pendahuluan 8\n2.1. Modul Login 10\nFigure 2-2 Mockup halaman login 12\n"
            "1. Pendahuluan\n# Ringkasan\n2.1. Modul Login\nFigure 2-2 Mockup halaman login\n![logo](image1.png)\n"
            "1 NIK / Email TSL APN (100) M Diisi\n")

    def test_outline_keeps_headings_and_drops_table_of_contents_lines(self):
        self.assertEqual(to_md.outline(self.TEXT), [(5, "1. Pendahuluan"), (6, "# Ringkasan"), (7, "2.1. Modul Login")])

    def test_figures_are_captions_and_markdown_images_not_toc_lines(self):
        self.assertEqual(to_md.figures(self.TEXT), [(8, "Figure 2-2 Mockup halaman login"), (9, "![logo](image1.png)")])

    def test_page_of_finds_the_body_page_not_the_contents_page(self):
        self.assertEqual(to_md.page_of("2.1. Modul Login", PAGES), 2)
        self.assertEqual(to_md.page_of("Figure 2-2 Mockup halaman login", PAGES), 3)
        self.assertIsNone(to_md.page_of("Figure 9-9 Tidak ada", PAGES))
        self.assertIsNone(to_md.page_of("2.1. Modul Login", None))

    def test_pages_are_parsed_sorted_and_checked(self):
        self.assertEqual(to_md.parse_pages("14, 12,12"), [12, 14])
        self.assertEqual(to_md.parse_pages(None), [])
        for bad in ("0", "a", "1-3"):
            with self.assertRaises(ValueError):
                to_md.parse_pages(bad)
        with self.assertRaisesRegex(ValueError, "--images takes"):
            to_md.parse_pages("x", "--images")

    def test_a_caption_on_a_page_with_no_picture_names_the_picture_page_next_to_it(self):
        pages = [["2.4. modul grup"], ["(mockup only)"], ["figure 2-5 mockup halaman buat grup"], ["figure 2-6 kontak"]]
        rows = [(7, "Figure 2-5 Mockup halaman buat grup"), (9, "Figure 2-6 Kontak")]
        out = to_md.listing("Figures:", rows, pages, {2: 1, 4: 1})
        self.assertIn("Figure 2-5 Mockup halaman buat grup  [p3; its picture is on p2]", out[1])
        self.assertTrue(out[2].endswith("Figure 2-6 Kontak  [p4]"))
        self.assertTrue(to_md.listing("Figures:", rows, pages)[1].endswith("  [p3]"))


class ColoursTest(unittest.TestCase):
    def test_main_colours_take_in_their_jpeg_noise_and_drop_tiny_shares(self):
        counts = [(600, (255, 255, 255)), (40, (39, 101, 233)), (300, (37, 99, 235)), (50, (31, 31, 31)),
                  (5, (255, 107, 0)), (20, (37, 99, 242)), (2, (128, 128, 128))]
        got = to_md.colours(counts, 1000)
        self.assertEqual([c for c, _ in got], ["#FFFFFF", "#2563EB", "#1F1F1F", "#2563F2", "#FF6B00"])
        self.assertAlmostEqual(dict(got)["#2563EB"], 0.34)
        self.assertEqual(to_md.colours([], 0), [])

    def test_shares_are_whole_percents_from_one_percent(self):
        self.assertEqual((to_md.share(0.584), to_md.share(0.01), to_md.share(0.004)), ("58%", "1%", "0.4%"))


class RunnerTest(unittest.TestCase):
    def which(self, *found):
        return lambda name: "/bin/" + name if name in found else None

    def run_without_module(self, *found, child=False):
        real_import = __import__

        def no_markitdown(name, *a, **k):
            if name == "markitdown":
                raise ImportError(name)
            return real_import(name, *a, **k)

        env = {to_md.CHILD: "1"} if child else {}
        with mock.patch("builtins.__import__", no_markitdown), mock.patch.object(to_md, "find_program", self.which(*found)), \
                mock.patch.dict(os.environ, env, clear=False):
            if not child:
                os.environ.pop(to_md.CHILD, None)
            return to_md.runner()

    def test_order_is_module_uvx_markitdown_pipx(self):
        self.assertEqual(self.run_without_module("uvx", "markitdown", "pipx"), ("uvx", "/bin/uvx"))
        self.assertEqual(self.run_without_module("markitdown", "pipx"), ("cli", ["/bin/markitdown"]))
        self.assertEqual(self.run_without_module("pipx"), ("cli", ["/bin/pipx", "run", "--spec", to_md.SPEC, "markitdown"]))
        self.assertEqual(self.run_without_module(), (None, None))

    def test_the_child_run_under_uvx_does_not_call_uvx_again(self):
        self.assertEqual(self.run_without_module("uvx", child=True), (None, None))

    def test_uvx_asks_for_a_python_markitdown_has_wheels_for_unless_the_user_named_one(self):
        # uv otherwise takes the first Python it finds: on 3.15 no onnxruntime wheel exists (markitdown needs it through
        # magika), and the run failed 5 times for 4 workshop participants (8 Dec 2026)
        with mock.patch.object(to_md.subprocess, "call", return_value=0) as call, mock.patch.dict(os.environ):
            os.environ.pop("UV_PYTHON", None)
            self.assertEqual(to_md.rerun("/bin/uvx", ["spec.pdf"]), 0)
            self.assertEqual(call.call_args[1]["env"]["UV_PYTHON"], ">=3.11,<3.14")
            self.assertNotIn("--python", call.call_args[0][0])   # the flag would win over the user's UV_PYTHON
            os.environ["UV_PYTHON"] = "3.12"
            to_md.rerun("/bin/uvx", ["spec.pdf"])
            self.assertEqual(call.call_args[1]["env"]["UV_PYTHON"], "3.12")

    def test_no_markitdown_exits_2_with_the_install_command(self):
        err = io.StringIO()
        with mock.patch.object(to_md, "runner", return_value=(None, None)), contextlib.redirect_stderr(err):
            self.assertEqual(to_md.main(["spec.pdf"]), 2)
        self.assertIn("docs.astral.sh/uv/getting-started/installation", err.getvalue())
        self.assertIn("winget install --id=astral-sh.uv -e", err.getvalue())
        self.assertNotIn("| sh", err.getvalue())

    def test_pages_without_the_module_exits_2(self):
        err = io.StringIO()
        with mock.patch.object(to_md, "runner", return_value=("cli", ["/bin/markitdown"])), contextlib.redirect_stderr(err):
            self.assertEqual(to_md.main(["spec.pdf", "--pages", "3"]), 2)
            self.assertEqual(to_md.main(["spec.pdf", "--images", "3"]), 2)
        self.assertIn("--pages needs", err.getvalue())
        self.assertIn("--images needs", err.getvalue())


class ConvertTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))

    def run_one(self, src, convert=None, **kw):
        out = io.StringIO()
        convert = convert or mock.Mock(return_value="1. Pendahuluan\n\uf0b7 Satu\n")
        with mock.patch.object(to_md, "convert_module", convert), mock.patch.object(to_md, "page_lines", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = to_md.one(src, Args(**kw), "module", None, [])
        return code, out.getvalue(), convert

    def test_writes_the_markdown_next_to_the_source_then_reuses_it(self):
        src = self.tmp / "FSD.docx"
        src.write_bytes(b"PK")
        code, out, convert = self.run_one(src)
        self.assertEqual(code, 0)
        self.assertEqual((self.tmp / "FSD.md").read_text(encoding="utf-8"), "1. Pendahuluan\n- Satu\n")
        self.assertIn("about", out)
        self.assertIn("1. Pendahuluan", out)
        os.utime(str(src), (1, 1))
        code, out, convert = self.run_one(src)
        self.assertEqual(code, 0)
        convert.assert_not_called()
        self.assertIn("up to date", out)
        code, out, convert = self.run_one(src, force=True)
        convert.assert_called_once()

    def test_out_folder(self):
        src = self.tmp / "brief.pptx"
        src.write_bytes(b"PK")
        code, _, _ = self.run_one(src, out=str(self.tmp / "md"))
        self.assertEqual(code, 0)
        self.assertTrue((self.tmp / "md" / "brief.md").is_file())

    def test_old_office_formats_unknown_types_and_urls_are_refused(self):
        for name, says in (("old.doc", "save it as .docx"), ("notes.odt", "not a type"), ("https://x/a.pdf", "no such")):
            path = self.tmp / name if "://" not in name else pathlib.Path(name)
            if "://" not in name:
                path.write_bytes(b"x")
            code, out, convert = self.run_one(path)
            self.assertEqual(code, 1, name)
            self.assertIn(says, out)
            convert.assert_not_called()

    def test_a_failing_conversion_is_reported_not_raised(self):
        src = self.tmp / "broken.pdf"
        src.write_bytes(b"%PDF")
        code, out, _ = self.run_one(src, convert=mock.Mock(side_effect=RuntimeError("bad xref")))
        self.assertEqual(code, 1)
        self.assertIn("MarkItDown failed: bad xref", out)
        self.assertFalse((self.tmp / "broken.md").exists())

    def test_pictures_are_taken_from_a_pdf_only(self):
        src = self.tmp / "brief.docx"
        src.write_bytes(b"PK")
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            self.assertEqual(to_md.one(src, Args(), "module", None, [], [3]), 1)
        self.assertIn("--pages and --images work on a PDF only", out.getvalue())


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))
        self.src = self.tmp / "spec.pdf"
        self.src.write_bytes(b"%PDF-1.7")
        self.dest = self.tmp / "spec.md"

    def test_big_files_and_scans_get_a_warning(self):
        big = "x" * (to_md.VIEW_LIMIT + 1)
        self.assertIn("Over 20 KB", to_md.report(self.src, self.dest, big, None, False))
        scan = to_md.report(self.src, self.dest, "Halaman 1\n", [["halaman 1"]] * 5, False)
        self.assertIn("looks like a scan", scan)
        self.assertNotIn("looks like a scan", to_md.report(self.src, self.dest, "y" * 2000, [["y"]] * 5, False))

    def test_a_pdf_with_figures_gets_the_render_hint_with_pages(self):
        text = "2.1.3. Rancangan Tampilan\nFigure 2-2 Mockup halaman login\n"
        out = to_md.report(self.src, self.dest, text, PAGES, False)
        self.assertIn("Figure 2-2 Mockup halaman login  [p3]", out)
        self.assertIn("--pages <N>", out)
        self.assertIn("--images <N>", out)

    def test_pages_with_pictures_are_listed_because_the_markdown_has_none_of_them(self):
        out = to_md.report(self.src, self.dest, "y" * 2000, None, False, {12: 1, 3: 13})
        self.assertIn("Pages with pictures, none of them in the Markdown: p3 (13), p12", out)
        self.assertIn("--images <N>", out)
        self.assertNotIn("Pages with pictures", to_md.report(self.src, self.dest, "y" * 2000, None, False, {}))

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_warns_when_git_ignores_the_source_but_not_the_markdown(self):
        subprocess.run(["git", "init", "-q", str(self.tmp)], check=True)
        (self.tmp / ".gitignore").write_text("*.pdf\n", encoding="utf-8")
        self.dest.write_text("x\n", encoding="utf-8")
        self.assertIn("add it to .gitignore", to_md.report(self.src, self.dest, "x\n", None, False))
        (self.tmp / ".gitignore").write_text("*.pdf\nspec.md\n", encoding="utf-8")
        self.assertNotIn(".gitignore", to_md.report(self.src, self.dest, "x\n", None, False))


def has(*modules):
    return all(importlib.util.find_spec(m) for m in modules)


@unittest.skipUnless(has("pypdfium2", "PIL"), "needs pypdfium2 and Pillow (markitdown[pdf] brings both; run under uvx)")
class PictureTest(unittest.TestCase):
    """A PDF made here with a 300x600 px picture drawn 100x200 pt on page 2, the same picture again on page 3, and
    nothing on page 1."""

    def setUp(self):
        import pypdfium2 as pdfium
        from PIL import Image, ImageDraw
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))
        picture = Image.new("RGB", (300, 600), (255, 255, 255))
        ImageDraw.Draw(picture).rectangle([0, 0, 299, 199], fill=(37, 99, 235))
        pdf = pdfium.PdfDocument.new()
        for number in (1, 2, 3):
            page = pdf.new_page(612, 792)
            if number > 1:
                image = pdfium.PdfImage.new(pdf)
                image.set_bitmap(pdfium.PdfBitmap.from_pil(picture))
                image.set_matrix(pdfium.PdfMatrix().scale(100, 200).translate(50, 500))
                page.insert_obj(image)
                page.gen_content()
        self.src = self.tmp / "fsd.pdf"
        pdf.save(str(self.src))
        pdf.close()

    def test_pictures_are_saved_at_their_own_size_with_their_colours_and_said_once(self):
        self.assertEqual(to_md.picture_pages(self.src), {2: 1, 3: 1})
        found = to_md.pictures(self.src, [1, 2, 3], self.tmp)
        self.assertEqual([(n, len(items)) for n, _, items, _ in found], [(1, 0), (2, 1), (3, 1)])
        path, size, times, cols, same = found[1][2][0]
        self.assertEqual((path.name, size, same), ("fsd-p2-img1.png", (300, 600), None))
        self.assertAlmostEqual(times, 2.0)
        self.assertEqual(cols, [("#FFFFFF", 2 / 3.0), ("#2563EB", 1 / 3.0)])
        self.assertEqual(found[2][2][0][4], path)
        out = to_md.picture_report(self.src, found)
        self.assertIn("fsd-p2-img1.png  300x600 px, 2.0 times its width in a --pages render", out)
        self.assertIn("colours (from the pixels): #FFFFFF 67%, #2563EB 33%", out)
        self.assertIn("300x600 px, the same picture as", out)
        self.assertFalse((self.tmp / "fsd-p3-img1.png").exists())
        with self.assertRaisesRegex(ValueError, "pages 1 to 3, not 4"):
            to_md.pictures(self.src, [4], self.tmp)


class MockupsGuideTest(unittest.TestCase):
    """mockups.md tells the agent how to name screens in docs/design/FRAMES.md; trace.py must read them as frames."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp))
        path = ROOT / "optional" / "sdd" / ".github" / "skills" / "prd-to-release" / "trace.py"
        spec = importlib.util.spec_from_file_location("trace_for_mockups", path)
        self.trace = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.trace)
        guide = (ROOT / "optional" / "extras" / ".github" / "skills" / "doc-to-md" / "mockups.md").read_text(encoding="utf-8")
        self.letter = re.search(r"`### ([A-Z])\d\d ", guide).group(1)

    def project(self, letter):
        prd = self.tmp / letter / "docs" / "PRD.md"
        prd.parent.mkdir(parents=True)
        prd.write_text("# PRD\n\nScreens are in `docs/design/FRAMES.md`.\n\n" + "".join(
            '- **FR-%d** Screen (%s0%d) shows "Welcome back to the app".\n' % (n, letter, n) for n in (1, 2, 3)),
            encoding="utf-8")
        frames = prd.parent / "design" / "FRAMES.md"
        frames.parent.mkdir()
        frames.write_text("# Frames\n" + "".join("\n### %s0%d Screen %d (Figure 2-%d, p1%d)\n\n- title: \"Welcome back to the app\"\n"
                                                 % (letter, n, n, n, n) for n in range(1, 8)), encoding="utf-8")
        return prd.parent.parent, prd

    def test_the_screen_ids_the_guide_names_are_read_as_frames_by_trace_py(self):
        self.assertIn(self.letter, self.trace.NOT_IDS)
        root, prd = self.project(self.letter)
        self.assertEqual([p.name for p in self.trace.find_refs(root, [prd], None)], ["FRAMES.md"])

    def test_another_letter_turns_seven_screens_into_requirements(self):
        root, prd = self.project("M")
        self.assertEqual(self.trace.find_refs(root, [prd], None), [])


if __name__ == "__main__":
    unittest.main()
