#!/usr/bin/env python3
"""Figma frames as small local files: a PNG to compare screenshots against, and a short JSON summary of texts, colors,
fonts, sizes and spacing. Uses the Figma REST API with a personal access token, and the agent reads only the frames it
needs.

    figma.py frames <figma-url>                       pages and top-level frames with their node ids
    figma.py export <figma-url> [--ids 1:2,1:3] [--out docs/design] [--scale 2]
                                                      <out>/<frame>.png and <out>/<frame>.json per frame
    figma.py summary <file.json>                      summarise a saved response (offline)
    figma.py spec <file.json> [--out frame.md]        the frame as a px dimensional drawing in markdown (offline)

summary and spec read a saved /v1/files/:key/nodes response (each node), a /v1/files/:key response (the top layers
of each page) or one node. A size the response leaves out is written as ?.

export --md also writes <out>/<frame>.md: every layer with its size rule (fixed, fill, hug), auto layout gap and
padding, alignment, paint, radius, shadow and type, repeated rows written once. --raw keeps the nodes response.

The URL's node-id (?node-id=1-2) is used when --ids is not given. Needs FIGMA_TOKEN (scope file_content:read).
Never write the token into a repository file.
"""
import argparse
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.figma.com/v1"
MAX_TEXTS = 200


def parse_url(url):
    m = re.search(r"figma\.com/(?:design|file|proto)/([A-Za-z0-9]+)", url)
    if not m:
        raise SystemExit("not a Figma file URL: %s" % url)
    node = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("node-id", [""])[0]
    return m.group(1), node.replace("-", ":")


RETRIES = 3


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


def get(path, params=None, opener=urllib.request.urlopen, sleep=time.sleep):
    """GET from the Figma REST API. A refusal says what to check; a rate limit waits as Figma asks, up to 3 times."""
    token = os.environ.get("FIGMA_TOKEN")
    if not token:
        raise SystemExit("set FIGMA_TOKEN (Figma > Settings > Security > Personal access tokens, scope file_content:read)")
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    request = urllib.request.Request(url)
    request.add_unredirected_header("X-Figma-Token", token)  # not sent on to wherever a redirect points
    for attempt in range(RETRIES + 1):
        try:
            with opener(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < RETRIES:
                wait = min(int(e.headers.get("Retry-After") or 2 ** (attempt + 2)), 120)
                print("Figma rate limit (429), waiting %ds" % wait, file=sys.stderr)
                sleep(wait)
                continue
            hint = {400: "the request is malformed: check the node ids (1:2 or 1-2)",
                    403: "the token is refused or cannot open this file: check FIGMA_TOKEN, its scope "
                         "file_content:read, and that your account can view the file",
                    404: "no such file or node: check the URL and --ids",
                    429: "still rate limited after %d tries: wait a few minutes or export fewer frames" % RETRIES
                    }.get(e.code, "unexpected answer")
            raise SystemExit("Figma API %s for %s: %s" % (e.code, path, hint))
        except urllib.error.URLError as e:
            raise SystemExit("cannot reach api.figma.com: %s (network or proxy)" % e.reason)


def hex_color(paint):
    if paint.get("type") != "SOLID" or paint.get("visible") is False:
        return None
    c = paint.get("color", {})
    opacity = paint.get("opacity", 1) * c.get("a", 1)
    value = "#%02X%02X%02X" % tuple(round(c.get(k, 0) * 255) for k in "rgb")
    return value if opacity >= 0.999 else "%s@%.2f" % (value, opacity)


def summarise(node):
    """Short facts a developer needs from one frame; the PNG carries the rest."""
    box = node.get("absoluteBoundingBox")
    out = {"name": node.get("name"), "id": node.get("id"),
           "size": [round(box.get("width", 0)), round(box.get("height", 0))] if box else None,
           "texts": [], "colors": {}, "fonts": {}, "layouts": []}

    def walk(n, depth):
        if n.get("visible") is False:
            return
        for paint in n.get("fills", []) + n.get("strokes", []):
            color = hex_color(paint)
            if color:
                out["colors"][color] = out["colors"].get(color, 0) + 1
        if n.get("type") == "TEXT":
            style = n.get("style", {})
            font = "%s %s/%s" % (style.get("fontFamily"), style.get("fontWeight"), style.get("fontSize"))
            out["fonts"][font] = out["fonts"].get(font, 0) + 1
            if len(out["texts"]) < MAX_TEXTS:
                fill = next((hex_color(p) for p in n.get("fills", []) if hex_color(p)), None)
                out["texts"].append({"text": n.get("characters", "")[:200], "font": font, "color": fill})
        if n.get("layoutMode") in ("HORIZONTAL", "VERTICAL") and depth <= 4:
            out["layouts"].append({"name": n.get("name"), "direction": n["layoutMode"].lower(),
                                   "gap": n.get("itemSpacing", 0),
                                   "padding": [n.get("paddingTop", 0), n.get("paddingRight", 0),
                                               n.get("paddingBottom", 0), n.get("paddingLeft", 0)],
                                   "radius": n.get("cornerRadius", 0)})
        for child in n.get("children", []):
            walk(child, depth + 1)

    walk(node, 0)
    out["colors"] = dict(sorted(out["colors"].items(), key=lambda kv: -kv[1]))
    out["fonts"] = dict(sorted(out["fonts"].items(), key=lambda kv: -kv[1]))
    return out


LEGEND = ("Units are px. Size is W x H: a number is fixed, fill(n) stretches to the parent, hug(n) fits the content "
          "(n = size in this frame). These rules also decide the layout at other screen widths: keep them there, do not "
          "add breakpoints or sizes the design does not have. row/col = auto layout: gap, pad top right bottom left, "
          "align main/cross. Strokes sit inside the box unless marked. Text: family weight size/line-height color; "
          "wraps = fixed or fill width, grows down; '1 line ...' = cut with an ellipsis. States the frame does not show "
          "(hover, focus, disabled, errors) are [TBD]: do not invent values, say in your reply what you chose.")
VECTORISH = {"VECTOR", "BOOLEAN_OPERATION", "STAR", "POLYGON", "LINE", "REGULAR_POLYGON"}
WORDS = {"MIN": "start", "CENTER": "center", "MAX": "end", "BASELINE": "baseline", "SPACE_BETWEEN": "space-between"}


def _visible_kids(node):
    return [k for k in node.get("children", []) if k.get("visible") is not False]


def _all(node):
    for kid in _visible_kids(node):
        yield kid
        yield from _all(kid)


def _box(node):
    b = node.get("absoluteBoundingBox") or {}
    return b.get("x", 0), b.get("y", 0), b.get("width", 0), b.get("height", 0)


def _paints(paints):
    out = []
    for paint in paints or []:
        if paint.get("visible") is False:
            continue
        kind = paint.get("type", "")
        if kind == "SOLID":
            out.append(hex_color(paint) or hex_color(dict(paint, visible=True)))
        elif kind.startswith("GRADIENT"):
            stops = " > ".join(hex_color({"type": "SOLID", "color": s.get("color", {})}) for s in paint.get("gradientStops", []))
            out.append("%s gradient %s" % (kind.split("_", 1)[1].lower(), stops))
        elif kind == "IMAGE":
            out.append("picture")
    return [p for p in out if p]


def _pad(values):
    t, r, b, l = (round(v) for v in values)
    if t == r == b == l:
        return "%d" % t
    if t == b and r == l:
        return "%d %d" % (t, r)
    return "%d %d %d %d" % (t, r, b, l)


def _font(s):
    """family weight size/line-height, with ? where the response leaves a value out."""
    size, lh = s.get("fontSize"), s.get("lineHeightPx")
    return "%s %s %s/%s" % (s.get("fontFamily"), s.get("fontWeight"), "%g" % size if size else "?",
                            "%g" % round(lh) if lh else "?")


def _size(node, parent, axis):
    b = node.get("absoluteBoundingBox")
    value = "%d" % round(b.get("width" if axis == "H" else "height", 0)) if b else "?"
    mode = node.get("layoutSizingHorizontal" if axis == "H" else "layoutSizingVertical")
    if node.get("type") == "TEXT" and not mode:
        resize = node.get("style", {}).get("textAutoResize", "NONE")
        mode = "HUG" if resize == "WIDTH_AND_HEIGHT" or (resize == "HEIGHT" and axis == "V") else "FIXED"
    if not mode and parent is not None and parent.get("layoutMode") in ("HORIZONTAL", "VERTICAL"):
        main = (parent["layoutMode"] == "HORIZONTAL") == (axis == "H")
        if main and node.get("layoutGrow"):
            mode = "FILL"
        elif not main and node.get("layoutAlign") == "STRETCH":
            mode = "FILL"
    if not mode and node.get("layoutMode") in ("HORIZONTAL", "VERTICAL"):
        main = (node["layoutMode"] == "HORIZONTAL") == (axis == "H")
        auto = node.get("primaryAxisSizingMode" if main else "counterAxisSizingMode") == "AUTO"
        mode = "HUG" if auto else "FIXED"
    if mode == "FILL":
        return "fill(%s)" % value
    if mode == "HUG":
        return "hug(%s)" % value
    return value


def _layout(node):
    mode = node.get("layoutMode")
    if mode not in ("HORIZONTAL", "VERTICAL"):
        return []
    out = ["row" if mode == "HORIZONTAL" else "col"]
    primary, cross = node.get("primaryAxisAlignItems", "MIN"), node.get("counterAxisAlignItems", "MIN")
    if node.get("layoutWrap") == "WRAP":
        out.append("wrap, line gap %g" % node.get("counterAxisSpacing", 0))
    if primary == "SPACE_BETWEEN":
        out.append("space-between")
    elif node.get("itemSpacing"):
        out.append("gap %g" % node["itemSpacing"])
    pad = [node.get("padding" + side, 0) for side in ("Top", "Right", "Bottom", "Left")]
    if any(pad):
        out.append("pad " + _pad(pad))
    if primary not in ("MIN", "SPACE_BETWEEN") or cross != "MIN":
        out.append("align %s/%s" % (WORDS.get(primary, primary.lower()), WORDS.get(cross, cross.lower())))
    return out


def _stroke(node):
    colors = _paints(node.get("strokes"))
    if not colors:
        return None
    weight = node.get("strokeWeight", 1)
    sides = node.get("individualStrokeWeights")
    where = ""
    if sides:
        on = [k for k in ("top", "right", "bottom", "left") if sides.get(k)]
        weight = max(sides.values())
        where = " " + "+".join(on) if len(on) < 4 else ""
    align = node.get("strokeAlign", "INSIDE")
    return "stroke%s %g %s%s%s" % (where, weight, "/".join(colors), "" if align == "INSIDE" else " " + align.lower(),
                                   " dashed" if node.get("strokeDashes") else "")


def _effects(node):
    out = []
    for e in node.get("effects", []):
        if e.get("visible") is False:
            continue
        if e.get("type") in ("DROP_SHADOW", "INNER_SHADOW"):
            c = e.get("color", {})
            color = "#%02X%02X%02X %d%%" % (round(c.get("r", 0) * 255), round(c.get("g", 0) * 255),
                                            round(c.get("b", 0) * 255), round(c.get("a", 1) * 100))
            o = e.get("offset", {})
            out.append("%s %g %g %g %g %s" % ("shadow" if e["type"] == "DROP_SHADOW" else "inner shadow", o.get("x", 0),
                                               o.get("y", 0), e.get("radius", 0), e.get("spread", 0), color))
        elif e.get("type") in ("LAYER_BLUR", "BACKGROUND_BLUR"):
            out.append("%s %g" % (e["type"].lower().replace("_", " "), e.get("radius", 0)))
    return out


def _radius(node):
    radii = node.get("rectangleCornerRadii")
    if radii and len(set(radii)) > 1:
        return "radius %s" % " ".join("%g" % r for r in radii)
    value = node.get("cornerRadius") or (radii[0] if radii else 0)
    if not value:
        return None
    _, _, w, h = _box(node)
    if w and h and value >= min(w, h) / 2:
        return "radius full"
    return "radius %g" % value


def _is_icon(node):
    if node.get("type") in ("VECTOR", "BOOLEAN_OPERATION"):
        return True
    _, _, w, h = _box(node)
    if max(w, h) > 48 or node.get("type") not in ("INSTANCE", "COMPONENT", "FRAME", "GROUP"):
        return False
    if re.search(r"icon", node.get("name", ""), re.I) and not any(k.get("type") == "TEXT" for k in _all(node)):
        return True
    kids = list(_all(node))
    return bool(kids) and not _paints(node.get("fills")) and all(k.get("type") in VECTORISH for k in kids)


def _icon_color(node):
    for n in [node] + list(_all(node)):
        colors = _paints(n.get("strokes")) or _paints(n.get("fills"))
        if colors:
            return colors[0]
    return "?"


def _place(node, parent):
    """Where a layer sits when the parent's auto layout does not place it."""
    if parent is None:
        return None
    px, py, pw, ph = _box(parent)
    x, y, w, h = _box(node)
    absolute = node.get("layoutPositioning") == "ABSOLUTE"
    if parent.get("layoutMode") in ("HORIZONTAL", "VERTICAL") and not absolute:
        return None
    if not node.get("absoluteBoundingBox") or not parent.get("absoluteBoundingBox"):
        return "absolute ?" if absolute else "at ?"
    c = node.get("constraints", {})
    horiz = {"RIGHT": "right %g" % round(px + pw - x - w), "CENTER": "centered x",
             "LEFT_RIGHT": "left %g right %g" % (round(x - px), round(px + pw - x - w)),
             "SCALE": "left %g%% width %g%%" % (round((x - px) / pw * 100) if pw else 0, round(w / pw * 100) if pw else 0)
             }.get(c.get("horizontal"), "left %g" % round(x - px))
    vert = {"BOTTOM": "bottom %g" % round(py + ph - y - h), "CENTER": "centered y",
            "TOP_BOTTOM": "top %g bottom %g" % (round(y - py), round(py + ph - y - h)),
            "SCALE": "top %g%%" % (round((y - py) / ph * 100) if ph else 0)}.get(c.get("vertical"), "top %g" % round(y - py))
    return "%s %s %s" % ("absolute" if absolute else "at", vert, horiz)


def _text_line(node, parent):
    s = node.get("style", {})
    chars = node.get("characters", "")
    shown = (chars if len(chars) <= 160 else chars[:157] + "...").replace("\n", "\\n")
    font = _font(s)
    if s.get("letterSpacing"):
        font += " tracking %g" % round(s["letterSpacing"], 2)
    parts = ['"%s"' % shown, font, "/".join(_paints(node.get("fills"))) or "?",
             "%s x %s" % (_size(node, parent, "H"), _size(node, parent, "V"))]
    if s.get("textAlignHorizontal", "LEFT") not in ("LEFT", "JUSTIFIED"):
        parts.append("align " + s["textAlignHorizontal"].lower())
    if s.get("textTruncation") == "ENDING":
        lines = s.get("maxLines") or 1
        parts.append("%d line%s ..." % (lines, "" if lines == 1 else "s"))
    elif s.get("textAutoResize") == "HEIGHT":
        parts.append("wraps")
    if s.get("textCase") in ("UPPER", "LOWER", "TITLE"):
        parts.append(s["textCase"].lower() + " case")
    if s.get("textDecoration") in ("UNDERLINE", "STRIKETHROUGH"):
        parts.append(s["textDecoration"].lower())
    if any(node.get("characterStyleOverrides") or []):
        parts.append("mixed styles, see the PNG")
    return " - ".join(parts)


def _line(node, parent):
    if node.get("type") == "TEXT":
        line = _text_line(node, parent)
    elif _is_icon(node):
        line = "%s: icon %s x %s %s" % (node.get("name"), _size(node, parent, "H"), _size(node, parent, "V"),
                                        _icon_color(node))
    else:
        fills = _paints(node.get("fills"))
        kind = {"ELLIPSE": "ellipse ", "LINE": "line ", "RECTANGLE": "picture " if fills == ["picture"] else "rect "}.get(
            node.get("type"), "")
        parts = ["%s: %s%s x %s" % (node.get("name"), kind, _size(node, parent, "H"), _size(node, parent, "V"))]
        parts += _layout(node)
        if fills and fills != ["picture"]:
            parts.append("fill " + "/".join(fills))
        elif fills and kind != "picture ":
            parts.append("picture fill")
        for extra in (_stroke(node), _radius(node) if node.get("type") != "ELLIPSE" else None):
            if extra:
                parts.append(extra)
        parts += _effects(node)
        if node.get("clipsContent") and node.get("type") == "FRAME" and parent is not None:
            parts.append("clip")
        line = " - ".join(parts)
    if node.get("opacity", 1) < 1:
        line += " - opacity %d%%" % round(node["opacity"] * 100)
    for key, word in (("minWidth", "min-w"), ("maxWidth", "max-w"), ("minHeight", "min-h"), ("maxHeight", "max-h")):
        if node.get(key):
            line += " - %s %g" % (word, node[key])
    place = _place(node, parent)
    return line + (" - " + place if place else "")


def _shape(lines):
    """A layer's lines without its texts and measured sizes: two siblings with the same shape repeat one design."""
    return [re.sub(r'"[^"]*"|\((?:\d+|\?)\)|^\s*[^:]*:', "", l) for l in lines]


def _differences(node):
    """What tells repeated rows apart: their texts, icons and pictures, in order."""
    out = []

    def walk(n):
        if n.get("type") == "TEXT":
            out.append('"%s"' % n.get("characters", "").replace("\n", "\\n")[:80])
        elif _is_icon(n) and n is not node:
            out.append(n.get("name", "icon"))
        else:
            if "picture" in _paints(n.get("fills")):
                out.append("picture " + n.get("name", ""))
            for kid in _visible_kids(n):
                walk(kid)
    walk(node)
    return out


def spec_lines(node, parent=None, depth=0):
    pad = "  " * depth
    lines = [pad + "- " + _line(node, parent)]
    if node.get("type") == "TEXT" or _is_icon(node):
        return lines
    seen = []
    for kid in _visible_kids(node):
        kid_lines = spec_lines(kid, node, depth + 1)
        shape = _shape(kid_lines)
        same = next((first for first, s in seen if s == shape), None)
        if same is not None and len(kid_lines) > 1:
            diff = ", ".join(_differences(kid))
            lines.append("%s  - %s: same layers as %s%s" % (pad, kid.get("name"), same, " with " + diff if diff else ""))
        else:
            seen.append((kid.get("name"), shape))
            lines += kid_lines
    return lines


def spec(node, file_name=None):
    """The frame as a px dimensional drawing in markdown: every layer's size rule, spacing, paint and type."""
    x, y, w, h = _box(node)
    colors, fonts, radii, shadows = {}, {}, set(), set()
    for n in [node] + list(_all(node)):
        for c in _paints(n.get("fills")) + _paints(n.get("strokes")):
            if c != "picture":
                colors[c] = colors.get(c, 0) + 1
        if n.get("type") == "TEXT":
            key = _font(n.get("style", {}))
            fonts[key] = fonts.get(key, 0) + 1
        r = _radius(n)
        if r and not _is_icon(n):
            radii.add(r.replace("radius ", ""))
        shadows.update(_effects(n))
    size = "%d x %d" % (round(w), round(h)) if node.get("absoluteBoundingBox") else "? x ?"
    head = ["# %s - %s px - Figma frame %s%s" % (node.get("name"), size, node.get("id"),
                                                       ' in "%s"' % file_name if file_name else ""), "", LEGEND, "",
            "## Styles", "",
            "- Colors: " + ", ".join("%s x%d" % kv for kv in sorted(colors.items(), key=lambda kv: -kv[1])),
            "- Text: " + ", ".join("%s x%d" % kv for kv in sorted(fonts.items(), key=lambda kv: -kv[1]))]
    if radii:
        head.append("- Radius: " + ", ".join(sorted(radii, key=lambda r: (not r[0].isdigit(), float(r.split()[0]) if r[0].isdigit() else 0))))
    if shadows:
        head.append("- Effects: " + "; ".join(sorted(shadows)))
    return "\n".join(head + ["", "## Layers", ""] + spec_lines(node) + [""])


def slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name or "frame").strip("-").lower()[:60] or "frame"


def cmd_frames(a):
    key, _ = parse_url(a.url)
    doc = get("/files/%s" % key, {"depth": 2})
    print("file: %s" % doc.get("name"))
    for page in doc.get("document", {}).get("children", []):
        print("page %s" % page.get("name"))
        for frame in page.get("children", []):
            box = frame.get("absoluteBoundingBox") or {}
            print("  %-10s %-6s %4dx%-4d %s" % (frame.get("id"), frame.get("type", "")[:6], box.get("width", 0),
                                               box.get("height", 0), frame.get("name")))
    return 0


def cmd_export(a):
    key, url_node = parse_url(a.url)
    ids = [i.strip().replace("-", ":") for i in (a.ids or url_node).split(",") if i.strip()]
    if not ids:
        raise SystemExit("give --ids or a URL with ?node-id=")
    out = safe_target(a.out)
    out.mkdir(parents=True, exist_ok=True)
    nodes_file = get("/files/%s/nodes" % key, {"ids": ",".join(ids)})
    nodes = nodes_file.get("nodes", {})
    images = get("/images/%s" % key, {"ids": ",".join(ids), "format": "png", "scale": a.scale}).get("images", {})
    for node_id in ids:
        document = (nodes.get(node_id) or {}).get("document")
        if not document:
            print("%s: not found" % node_id)
            continue
        name = "%s-%s" % (slug(document.get("name")), node_id.replace(":", "-"))
        safe_target(out / (name + ".json")).write_text(json.dumps(summarise(document), ensure_ascii=False, indent=1))
        if a.md:
            safe_target(out / (name + ".md")).write_text(spec(document, nodes_file.get("name")), encoding="utf-8")
        if a.raw:
            safe_target(out / (name + ".nodes.json")).write_text(json.dumps(nodes_file, ensure_ascii=False))
        if images.get(node_id):
            with urllib.request.urlopen(images[node_id], timeout=120) as response:
                safe_target(out / (name + ".png")).write_bytes(response.read())
        print("%s -> %s.png, %s.json" % (node_id, out / name, out / name))
    return 0


def load(path):
    """A saved response and its layers: each node of /files/:key/nodes, the top layers of each page of /files/:key,
    or one bare node. Anything else stops and says what was expected."""
    try:
        data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except ValueError as e:
        raise SystemExit("%s: not JSON (%s)" % (path, e))
    docs = []
    if isinstance(data, dict) and isinstance(data.get("nodes"), dict):
        for node_id, entry in data["nodes"].items():
            if (entry or {}).get("document"):
                docs.append(entry["document"])
            else:
                print("%s: not in the response (wrong id, or no access)" % node_id, file=sys.stderr)
    elif isinstance(data, dict) and isinstance(data.get("document"), dict) and data["document"].get("type") == "DOCUMENT":
        docs = [layer for page in _visible_kids(data["document"]) for layer in _visible_kids(page)]
    elif isinstance(data, dict) and data.get("type"):
        return None, [data]
    if not docs or not all(isinstance(d, dict) and d.get("type") for d in docs):
        raise SystemExit("%s: no Figma layers in it. Give a saved /v1/files/:key/nodes or /v1/files/:key response "
                         "(export --raw keeps the first), or one node with a type." % path)
    return data.get("name"), docs


def cmd_summary(a):
    for document in load(a.file)[1]:
        print(json.dumps(summarise(document), ensure_ascii=False, indent=1))
    return 0


def cmd_spec(a):
    file_name, documents = load(a.file)
    texts = [spec(document, file_name) for document in documents]
    if a.out:
        safe_target(a.out).write_text("\n".join(texts), encoding="utf-8")
    else:
        print("\n".join(texts))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("frames")
    p.add_argument("url")
    p = sub.add_parser("export")
    p.add_argument("url")
    p.add_argument("--ids")
    p.add_argument("--out", default="docs/design")
    p.add_argument("--scale", default="2")
    p.add_argument("--md", action="store_true", help="also write <frame>.md, the px dimensional drawing")
    p.add_argument("--raw", action="store_true", help="also keep the raw nodes response as <frame>.nodes.json")
    p = sub.add_parser("summary")
    p.add_argument("file")
    p = sub.add_parser("spec")
    p.add_argument("file")
    p.add_argument("--out")
    a = ap.parse_args()
    return {"frames": cmd_frames, "export": cmd_export, "summary": cmd_summary, "spec": cmd_spec}[a.command](a)


if __name__ == "__main__":
    sys.exit(main())
