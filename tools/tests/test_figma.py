import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("figma", ROOT / "optional" / "extras" / ".github" / "skills" / "figma-export" / "figma.py")
figma = importlib.util.module_from_spec(spec)
spec.loader.exec_module(figma)

BLUE = {"type": "SOLID", "color": {"r": 0, "g": 0.4, "b": 1, "a": 1}}
FRAME = {
    "id": "12:3", "name": "Login", "type": "FRAME", "absoluteBoundingBox": {"width": 390, "height": 844},
    "layoutMode": "VERTICAL", "itemSpacing": 16, "paddingTop": 24, "paddingRight": 20, "paddingBottom": 24,
    "paddingLeft": 20, "fills": [{"type": "SOLID", "color": {"r": 1, "g": 1, "b": 1, "a": 1}}],
    "children": [
        {"type": "TEXT", "characters": "Masuk", "fills": [BLUE],
         "style": {"fontFamily": "Inter", "fontWeight": 700, "fontSize": 24}},
        {"type": "TEXT", "characters": "hidden", "visible": False, "style": {}},
        {"type": "RECTANGLE", "fills": [dict(BLUE, opacity=0.5)]},
    ],
}


class FigmaTest(unittest.TestCase):
    def test_url_gives_file_key_and_node_id(self):
        self.assertEqual(figma.parse_url("https://www.figma.com/design/AbC123/App?node-id=12-3&t=x"), ("AbC123", "12:3"))
        self.assertEqual(figma.parse_url("https://www.figma.com/file/AbC123/App"), ("AbC123", ""))

    def test_summary_keeps_texts_colors_fonts_and_layout(self):
        s = figma.summarise(FRAME)
        self.assertEqual(s["size"], [390, 844])
        self.assertEqual(s["texts"], [{"text": "Masuk", "font": "Inter 700/24", "color": "#0066FF"}])
        self.assertEqual(s["colors"], {"#FFFFFF": 1, "#0066FF": 1, "#0066FF@0.50": 1})
        self.assertEqual(s["layouts"][0]["gap"], 16)
        self.assertEqual(s["layouts"][0]["padding"], [24, 20, 24, 20])



def box(x, y, w, h):
    return {"absoluteBoundingBox": {"x": 1000 + x, "y": 500 + y, "width": w, "height": h}}


def solid(r, g, b, a=1):
    return {"type": "SOLID", "color": {"r": r / 255, "g": g / 255, "b": b / 255, "a": a}}


def text(chars, x, y, w, h, **style):
    base = {"fontFamily": "Inter", "fontWeight": 500, "fontSize": 14, "lineHeightPx": 20, "textAutoResize": "HEIGHT"}
    return dict(box(x, y, w, h), type="TEXT", name=chars, characters=chars, fills=[solid(24, 24, 27)],
                style=dict(base, **style), layoutSizingHorizontal="FILL", layoutSizingVertical="HUG")


def row(name, label, icon, y):
    return dict(box(24, y, 342, 36), id="5:%d" % y, name=name, type="FRAME", layoutMode="HORIZONTAL", itemSpacing=8,
                paddingTop=4, paddingBottom=4, paddingLeft=12, paddingRight=12, counterAxisAlignItems="CENTER",
                layoutSizingHorizontal="FILL", layoutSizingVertical="FIXED", children=[
                    dict(box(36, y + 10, 16, 16), name=icon, type="INSTANCE",
                         children=[dict(box(36, y + 10, 16, 16), name="Vector", type="VECTOR", strokes=[BLUE])]),
                    text(label, 60, y + 8, 294, 20, textTruncation="ENDING", maxLines=1)])


SCREEN = dict(box(0, 0, 390, 844), id="5:1", name="Screen", type="FRAME", layoutMode="VERTICAL", itemSpacing=16,
              paddingTop=24, paddingBottom=24, paddingLeft=24, paddingRight=24, fills=[solid(255, 255, 255)], children=[
                  row("Row A", "Alpha", "icon/plus", 24),
                  row("Row B", "Beta", "icon/minus", 76),
                  dict(text("hidden", 24, 120, 10, 10), visible=False),
                  dict(box(24, 128, 342, 120), name="Card", type="FRAME", layoutMode="VERTICAL", paddingTop=16,
                       paddingBottom=16, paddingLeft=16, paddingRight=16, cornerRadius=12, fills=[solid(255, 255, 255)],
                       strokes=[solid(228, 228, 231)], strokeWeight=1, strokeAlign="INSIDE",
                       individualStrokeWeights={"top": 0, "right": 1, "bottom": 0, "left": 0},
                       effects=[{"type": "DROP_SHADOW", "color": {"r": 24 / 255, "g": 24 / 255, "b": 27 / 255, "a": 0.06},
                                 "offset": {"x": 0, "y": 1}, "radius": 2, "spread": 0}],
                       layoutGrow=0, layoutAlign="STRETCH", primaryAxisSizingMode="AUTO", children=[
                           dict(box(310, 136, 48, 20), name="Badge", type="FRAME", layoutPositioning="ABSOLUTE",
                                constraints={"horizontal": "RIGHT", "vertical": "TOP"}, cornerRadius=999,
                                fills=[solid(236, 253, 245)]),
                           text("Body", 40, 144, 310, 40)]),
                  dict(box(24, 264, 342, 80), name="Free", type="GROUP", children=[
                      dict(box(44, 274, 56, 56), name="Photo", type="RECTANGLE", cornerRadius=8,
                           fills=[{"type": "IMAGE", "scaleMode": "FILL", "imageRef": "abc"}])])])


class SpecTest(unittest.TestCase):
    def setUp(self):
        self.md = figma.spec(SCREEN, "Demo file")

    def test_the_frame_and_the_legend_come_first(self):
        self.assertTrue(self.md.startswith('# Screen - 390 x 844 px - Figma frame 5:1 in "Demo file"'))
        self.assertIn("fill(n) stretches to the parent", self.md)
        self.assertIn("[TBD]", self.md)

    def test_auto_layout_sizes_and_spacing(self):
        self.assertIn("- Screen: 390 x 844 - col - gap 16 - pad 24 - fill #FFFFFF", self.md)
        self.assertIn("- Row A: fill(342) x 36 - row - gap 8 - pad 4 12 - align start/center", self.md)

    def test_text_style_and_truncation(self):
        self.assertIn('- "Alpha" - Inter 500 14/20 - #18181B - fill(294) x hug(20) - 1 line ...', self.md)
        self.assertIn('- "Body" - Inter 500 14/20 - #18181B - fill(310) x hug(40) - wraps', self.md)

    def test_an_icon_is_one_line_with_its_colour(self):
        self.assertIn("- icon/plus: icon 16 x 16 #0066FF", self.md)
        self.assertNotIn("Vector", self.md)

    def test_a_repeated_row_is_written_once_with_what_differs(self):
        self.assertIn('- Row B: same layers as Row A with icon/minus, "Beta"', self.md)
        self.assertEqual(self.md.count("gap 8 - pad 4 12"), 1)

    def test_hidden_layers_are_left_out(self):
        self.assertNotIn("hidden", self.md)

    def test_stroke_side_shadow_radius_and_fallback_sizing(self):
        self.assertIn("- Card: fill(342) x hug(120) - col - pad 16 - fill #FFFFFF - stroke right 1 #E4E4E7 - radius 12"
                      " - shadow 0 1 2 0 #18181B 6%", self.md)

    def test_absolute_and_free_layers_get_their_place(self):
        self.assertIn("- Badge: 48 x 20 - fill #ECFDF5 - radius full - absolute top 8 right 8", self.md)
        self.assertIn("- Photo: picture 56 x 56 - radius 8 - at top 10 left 20", self.md)

    def test_styles_list_colours_and_type(self):
        self.assertIn("- Text: Inter 500 14/20 x3", self.md)
        self.assertIn("#18181B x3", self.md)

    def test_the_cli_writes_the_md_from_a_saved_response(self):
        import json
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "nodes.json"
            src.write_text(json.dumps({"name": "Demo file", "nodes": {"5:1": {"document": SCREEN}}}), encoding="utf-8")
            out = pathlib.Path(tmp) / "screen.md"
            script = ROOT / "optional" / "extras" / ".github" / "skills" / "figma-export" / "figma.py"
            subprocess.run([sys.executable, str(script), "spec", str(src), "--out", str(out)], check=True)
            self.assertEqual(out.read_text(encoding="utf-8"), self.md)


class SavedResponseTest(unittest.TestCase):
    def save(self, data):
        import json
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = pathlib.Path(tmp.name) / "saved.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return str(path)

    def quiet_load(self, data):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return figma.load(self.save(data)), err.getvalue()

    def test_a_whole_file_response_gives_the_top_layers_of_each_page(self):
        page = {"type": "CANVAS", "name": "Page 1", "children": [SCREEN, dict(SCREEN, id="5:9", name="Old", visible=False)]}
        doc = {"name": "Demo file", "document": {"type": "DOCUMENT", "children": [page]}}
        self.assertEqual(figma.load(self.save(doc)), ("Demo file", [SCREEN]))

    def test_a_node_the_response_lacks_is_named_and_skipped(self):
        (name, docs), err = self.quiet_load({"name": "Demo file", "nodes": {"9:9": None, "5:1": {"document": SCREEN}}})
        self.assertEqual((name, docs), ("Demo file", [SCREEN]))
        self.assertIn("9:9: not in the response", err)

    def test_a_bare_node_has_no_file_name(self):
        self.assertEqual(figma.load(self.save(SCREEN)), (None, [SCREEN]))

    def test_other_json_stops_and_says_what_was_expected(self):
        for data in ({"component": {"name": "Button"}}, {"nodes": {"1:2": None}}, [1, 2], "not json {"):
            with self.subTest(data=data), self.assertRaises(SystemExit) as e:
                self.quiet_load(data)
            self.assertIn("saved.json", str(e.exception))

    def test_sizes_the_response_leaves_out_are_question_marks_not_zeros(self):
        card = {"id": "1:1", "name": "Card", "type": "FRAME", "layoutMode": "VERTICAL", "children": [
            {"type": "TEXT", "characters": "Hi", "style": {"fontFamily": "Inter", "fontWeight": 500, "fontSize": 14},
             "layoutSizingHorizontal": "FILL"},
            {"type": "FRAME", "name": "Badge", "layoutPositioning": "ABSOLUTE"}]}
        md = figma.spec(card)
        self.assertIn("# Card - ? x ? px - Figma frame 1:1", md)
        self.assertIn('- "Hi" - Inter 500 14/? - ? - fill(?) x ?', md)
        self.assertIn("- Badge: ? x ? - absolute ?", md)
        self.assertNotIn("0 x 0", md)
        self.assertIsNone(figma.summarise(card)["size"])


class ApiErrorTest(unittest.TestCase):
    def setUp(self):
        import os
        self.old = os.environ.get("FIGMA_TOKEN")
        os.environ["FIGMA_TOKEN"] = "test-token"

    def tearDown(self):
        import os
        if self.old is None:
            os.environ.pop("FIGMA_TOKEN", None)
        else:
            os.environ["FIGMA_TOKEN"] = self.old

    def failing(self, *codes, retry_after="1"):
        import email.message
        import io
        import urllib.error
        answers = list(codes)

        def opener(request, timeout):
            code = answers.pop(0)
            if code == 200:
                return io.BytesIO(b'{"ok": true}')
            headers = email.message.Message()
            headers["Retry-After"] = retry_after
            raise urllib.error.HTTPError(request.full_url, code, "x", headers, io.BytesIO(b""))
        return opener

    def test_a_refused_token_says_what_to_check(self):
        with self.assertRaises(SystemExit) as e:
            figma.get("/files/AbC", opener=self.failing(403), sleep=lambda s: None)
        self.assertIn("403", str(e.exception))
        self.assertIn("file_content:read", str(e.exception))

    def test_a_rate_limit_waits_as_asked_then_succeeds(self):
        waits = []
        self.assertEqual(figma.get("/files/AbC", opener=self.failing(429, 429, 200, retry_after="7"),
                                   sleep=waits.append), {"ok": True})
        self.assertEqual(waits, [7, 7])

    def test_a_rate_limit_that_does_not_end_stops_with_advice(self):
        with self.assertRaises(SystemExit) as e:
            figma.get("/files/AbC", opener=self.failing(429, 429, 429, 429), sleep=lambda s: None)
        self.assertIn("still rate limited", str(e.exception))

    def test_the_token_never_appears_in_an_error(self):
        with self.assertRaises(SystemExit) as e:
            figma.get("/files/AbC", opener=self.failing(404), sleep=lambda s: None)
        self.assertNotIn("test-token", str(e.exception))

if __name__ == "__main__":
    unittest.main()
