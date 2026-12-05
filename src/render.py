"""Anki-style card template rendering and HTML sanitizing for Qt RichText."""

from __future__ import annotations

import html
import re
import struct
from pathlib import Path
from urllib.parse import quote, unquote

CLOZE_RE = re.compile(r"\{\{c(\d+)::(.*?)(?:::(.*?))?\}\}", re.DOTALL)
SOUND_RE = re.compile(r"\[sound:([^\]]+)\]")
TAG_TOKEN_RE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)

CLOZE_COLOR = "#2F80ED"


# ----------------------------------------------------------- template engine

def _tokenize(template: str):
    """Yield ('text', s) / ('tag', s) tokens."""
    pos = 0
    for m in TAG_TOKEN_RE.finditer(template):
        if m.start() > pos:
            yield "text", template[pos:m.start()]
        yield "tag", m.group(1).strip()
        pos = m.end()
    if pos < len(template):
        yield "text", template[pos:]


def _parse(tokens, closing=None):
    """Build nested node list: ('text', s) | ('field', s) | ('sec', name, neg, children)."""
    nodes = []
    for kind, val in tokens:
        if kind == "text":
            nodes.append(("text", val))
            continue
        if val.startswith("#") or val.startswith("^"):
            name = val[1:].strip()
            children = _parse(tokens, name)
            nodes.append(("sec", name, val.startswith("^"), children))
        elif val.startswith("/"):
            # tolerate mismatched closers by ending current section
            return nodes
        elif val.startswith("!"):
            continue
        else:
            nodes.append(("field", val))
    return nodes


def strip_html(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", "", text or "")
    text = re.sub(r"(?i)<br\s*/?>", " ", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).replace("\xa0", " ").strip()


def field_is_nonempty(value: str) -> bool:
    return bool(strip_html(SOUND_RE.sub("x", value or "")) or re.search(r"(?i)<img", value or ""))


class RenderContext:
    def __init__(self, fields: dict, card_ord: int = 0, is_cloze: bool = False, side: str = "q",
                 front_side: str = "", extra: dict | None = None, revealed_hints=None):
        self.fields = fields
        self.card_ord = card_ord
        self.is_cloze = is_cloze
        self.side = side
        self.front_side = front_side
        self.extra = extra or {}
        self.revealed_hints = set(revealed_hints or [])
        self.hint_counter = 0


def _lookup(ctx: RenderContext, name: str):
    if name == "FrontSide":
        return ctx.front_side
    if name in ctx.fields:
        return ctx.fields[name]
    if name in ctx.extra:
        return ctx.extra[name]
    # case-insensitive fallback
    lname = name.lower()
    for k, v in ctx.fields.items():
        if k.lower() == lname:
            return v
    return None


def render_cloze(text: str, ordinal: int, side: str) -> str:
    """ordinal is 1-based cloze number."""

    def repl(m):
        n = int(m.group(1))
        answer = m.group(2)
        hint = m.group(3)
        if n != ordinal:
            return answer
        if side == "q":
            label = "[%s]" % (hint if hint else "...")
            return '<b><font color="%s">%s</font></b>' % (CLOZE_COLOR, label)
        return '<b><font color="%s">%s</font></b>' % (CLOZE_COLOR, answer)

    prev = None
    out = text or ""
    # repeat to handle simple nesting (innermost first via non-greedy match)
    for _ in range(5):
        prev = out
        out = CLOZE_RE.sub(repl, out)
        if out == prev:
            break
    return out


def cloze_numbers(text: str) -> set[int]:
    nums = set()
    for m in CLOZE_RE.finditer(text or ""):
        try:
            n = int(m.group(1))
        except ValueError:
            continue
        if n > 0:
            nums.add(n)
    return nums


def _apply_filters(ctx: RenderContext, filters: list[str], value: str, field_name: str) -> str:
    for f in reversed(filters):
        fl = f.lower()
        if fl == "text":
            value = html.escape(strip_html(value), quote=False)
        elif fl == "cloze":
            if ctx.is_cloze:
                value = render_cloze(value, ctx.card_ord + 1, ctx.side)
        elif fl == "type":
            value = value if ctx.side == "a" else ""
        elif fl == "hint":
            if not field_is_nonempty(value):
                value = ""
            else:
                idx = ctx.hint_counter
                ctx.hint_counter += 1
                if idx in ctx.revealed_hints:
                    value = '<i><font color="#888888">%s</font></i>' % value
                else:
                    value = '<a href="hint:%d">Show %s</a>' % (idx, html.escape(field_name))
        elif fl in ("kana", "furigana", "kanji"):
            if fl == "kanji":
                value = re.sub(r"\[[^\]]*\]", "", value)
            elif fl == "kana":
                value = re.sub(r"\s?[^\s\[\]]+\[([^\]]*)\]", r"\1", value)
            else:
                value = re.sub(r"\s?([^\s\[\]]+)\[([^\]]*)\]", r"\1(\2)", value)
        elif fl.startswith("type") or fl.startswith("tts"):
            value = "" if ctx.side == "q" else value
        # unknown filters: pass value through
    return value


def _render_nodes(nodes, ctx: RenderContext) -> str:
    out = []
    for node in nodes:
        if node[0] == "text":
            out.append(node[1])
        elif node[0] == "field":
            spec = node[1]
            parts = spec.split(":")
            name = parts[-1].strip()
            filters = [p.strip() for p in parts[:-1]]
            if name.startswith("type") and False:
                pass
            val = _lookup(ctx, name)
            if val is None:
                if name == "":
                    continue
                # unknown field: Anki shows an error; we render nothing
                val = ""
            out.append(_apply_filters(ctx, filters, val, name))
        else:
            _, name, neg, children = node
            val = _lookup(ctx, name.split(":")[-1].strip())
            nonempty = field_is_nonempty(val or "")
            if ctx.is_cloze and name.lower().startswith("c") and name[1:].isdigit():
                nonempty = int(name[1:]) == ctx.card_ord + 1
            if nonempty != neg:
                out.append(_render_nodes(children, ctx))
    return "".join(out)


def render_template(template: str, ctx: RenderContext) -> str:
    return _render_nodes(_parse(iter(list(_tokenize(template or "")))), ctx)


def render_card(qfmt: str, afmt: str, fields: dict, card_ord: int = 0, is_cloze: bool = False,
                extra: dict | None = None, revealed_hints=None) -> tuple[str, str]:
    qctx = RenderContext(fields, card_ord, is_cloze, "q", "", extra, revealed_hints)
    question = render_template(qfmt, qctx)
    actx = RenderContext(fields, card_ord, is_cloze, "a", question, extra, revealed_hints)
    actx.hint_counter = 0
    answer = render_template(afmt, actx)
    return question, answer


def template_generates_card(qfmt: str, fields: dict, card_ord: int = 0, is_cloze: bool = False) -> bool:
    """Anki rule: a card is non-empty if its front renders any non-empty field."""
    if is_cloze:
        return True
    rendered = render_template(qfmt, RenderContext(fields, card_ord, False, "q"))
    empty = render_template(qfmt, RenderContext({k: "" for k in fields}, card_ord, False, "q"))
    return strip_html(rendered) != strip_html(empty) or (
        rendered != empty and re.search(r"(?i)<img", rendered) is not None)


def cloze_ordinals_for_note(qfmt: str, fields: dict) -> list[int]:
    """Return sorted 0-based card ordinals for a cloze note."""
    names = set()
    for m in TAG_TOKEN_RE.finditer(qfmt or ""):
        spec = m.group(1).strip()
        parts = spec.split(":")
        if len(parts) >= 2 and any(p.strip().lower() == "cloze" for p in parts[:-1]):
            names.add(parts[-1].strip())
    nums = set()
    for name, val in fields.items():
        if not names or name in names:
            nums |= cloze_numbers(val)
    if not nums:
        return [0]
    return sorted(n - 1 for n in nums)


# ------------------------------------------------------------ HTML cleaning

ALLOWED_TAGS = {
    "b", "i", "u", "s", "strong", "em", "br", "p", "div", "span", "font", "img", "ul", "ol",
    "li", "table", "tr", "td", "th", "thead", "tbody", "sub", "sup", "h1", "h2", "h3", "h4",
    "h5", "h6", "hr", "a", "center", "pre", "code", "blockquote", "big", "small", "del", "ins",
    "strike", "tt", "dl", "dt", "dd", "ruby", "rt",
}
ALLOWED_ATTRS = {"color", "size", "face", "src", "width", "height", "align", "href", "style",
                 "colspan", "rowspan", "valign", "bgcolor", "border", "cellpadding", "cellspacing"}
ATTR_RE = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*(?:=\s*("[^"]*"|'[^']*'|[^\s>]+))?""")
TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)([^>]*)>")


def image_size(path: Path):
    """Return (w, h) for PNG/JPEG/GIF/WebP files, or None."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64 * 1024)
    except OSError:
        return None
    try:
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
        if head[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", head[6:10])
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            if head[12:16] == b"VP8X":
                w = int.from_bytes(head[24:27], "little") + 1
                h = int.from_bytes(head[27:30], "little") + 1
                return w, h
            if head[12:16] == b"VP8 ":
                w, h = struct.unpack("<HH", head[26:30])
                return w & 0x3FFF, h & 0x3FFF
            if head[12:16] == b"VP8L":
                b = head[21:25]
                w = 1 + (((b[1] & 0x3F) << 8) | b[0])
                h = 1 + (((b[3] & 0xF) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
                return w, h
        if head[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(head):
                if head[i] != 0xFF:
                    i += 1
                    continue
                marker = head[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", head[i + 5:i + 9])
                    return w, h
                seg_len = struct.unpack(">H", head[i + 2:i + 4])[0]
                i += 2 + seg_len
    except (struct.error, IndexError):
        return None
    return None


def _safe_media_name(name: str) -> str:
    name = unquote(name or "").strip()
    name = name.replace("\\", "/").split("/")[-1]
    if name in ("", ".", ".."):
        return ""
    return name


def sanitize_html(text: str, media_dir: Path | None = None, max_width: int = 0) -> tuple[str, list[str]]:
    """Return (qt_safe_html, sound_urls)."""
    text = text or ""
    text = re.sub(r"(?is)<(script|style|head|title)\b.*?</\1\s*>", "", text)
    text = re.sub(r"(?is)<(script|style)\b[^>]*/?>", "", text)
    text = re.sub(r"(?s)<!--.*?-->", "", text)

    sounds: list[str] = []

    def sound_repl(m):
        fname = _safe_media_name(m.group(1))
        if fname and media_dir is not None:
            sounds.append("file://" + quote(str(Path(media_dir) / fname)))
        elif fname:
            sounds.append(fname)
        return ' <font color="#888888">&#9835;</font> '

    text = SOUND_RE.sub(sound_repl, text)

    def tag_repl(m):
        closing, tag, attrs = m.group(1), m.group(2).lower(), m.group(3)
        if tag not in ALLOWED_TAGS:
            if tag in ("audio", "video", "source", "iframe", "object", "embed", "input", "button", "form"):
                return ""
            return ""
        if closing:
            return "</%s>" % tag
        kept = []
        src_val = None
        for am in ATTR_RE.finditer(attrs):
            aname = am.group(1).lower()
            aval = am.group(2) or ""
            if aval[:1] in ("'", '"'):
                aval = aval[1:-1]
            if aname.startswith("on") or aname not in ALLOWED_ATTRS:
                continue
            if aname == "href" and re.match(r"(?i)\s*javascript:", aval):
                continue
            if aname == "src":
                src_val = aval
                continue
            if tag == "img" and aname in ("width", "height"):
                continue
            kept.append((aname, aval))
        if tag == "img":
            if not src_val:
                return ""
            if re.match(r"(?i)^(https?|data):", src_val):
                return ""  # no networking; data URIs unsupported in RichText
            fname = _safe_media_name(src_val)
            if not fname:
                return ""
            if media_dir is not None:
                path = Path(media_dir) / fname
                url = "file://" + quote(str(path))
                kept.insert(0, ("src", url))
                size = image_size(path)
                if size and size[0] > 0:
                    w, h = size
                    if max_width and w > max_width:
                        h = int(h * max_width / float(w))
                        w = int(max_width)
                    kept.append(("width", str(w)))
                    kept.append(("height", str(h)))
                elif max_width:
                    kept.append(("width", str(int(max_width))))
            else:
                kept.insert(0, ("src", fname))
        self_close = tag in ("br", "hr", "img")
        attr_txt = "".join(' %s="%s"' % (k, html.escape(v, quote=True)) for k, v in kept)
        return "<%s%s%s>" % (tag, attr_txt, " /" if self_close else "")

    text = TAG_RE.sub(tag_repl, text)
    # strip stray angle-bracket fragments that aren't tags
    text = re.sub(r"<(?![a-zA-Z/])", "&lt;", text)
    return text.strip(), sounds


def referenced_media(text: str) -> set[str]:
    names = set()
    for m in re.finditer(r"""(?i)<img[^>]*?src\s*=\s*["']?([^"' >]+)""", text or ""):
        n = _safe_media_name(m.group(1))
        if n and not re.match(r"(?i)^(https?|data):", m.group(1)):
            names.add(n)
    for m in SOUND_RE.finditer(text or ""):
        n = _safe_media_name(m.group(1))
        if n:
            names.add(n)
    return names
