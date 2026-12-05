"""
Import a Word (.docx) book of notes into the syllabus.

    Heading 1  → a chapter  → Topic       ("PART I — …" headings stay inside the chapter)
    Heading 2  → a section  → MicroTheme  (a leading "12. " is dropped from the title)
    the rest   → that section's Note (rich document, same format as the editor)

An unnumbered Heading 2 straight after a chapter title, before any text, is the
chapter's subtitle and joins its title. Text between a chapter title and its
first section becomes an "Introduction" section.

Inline bold / italic / underline / strike, headings 3–6, bullet and numbered
lists (nested), tables and line breaks are kept; everything is plain text in a
whitelisted document, so nothing in the file can run in the browser.

Re-importing is idempotent: micro-themes are keyed on their code
(PREFIX-chapter-section), topics on their title within the subject.
"""

import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from django.db import transaction
from docx import Document
from docx.oxml.ns import qn

from .models import MicroTheme, Note, NoteKind, Paper, Status, Subject, Topic
from .richtext import validate_doc

MAX_BYTES = 15 * 1024 * 1024
SMALL_WORDS = {"a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "into", "its", "of", "on", "or", "the", "to", "with"}
NUMBERED = re.compile(r"^\s*(\d+)[.)]\s+")


class DocxImportError(ValueError):
    pass


@dataclass
class Section:
    title: str
    blocks: list = field(default_factory=list)

    def doc(self):
        return {"type": "doc", "content": self.blocks}

    def words(self):
        return len(_text(self.blocks).split())

    def tables(self):
        return sum(1 for b in self.blocks if b["type"] == "table")


@dataclass
class Chapter:
    title: str
    subtitle: str = ""
    intro: list = field(default_factory=list)
    sections: list = field(default_factory=list)

    def full_title(self):
        if not self.subtitle:
            return self.title
        sep = " " if self.subtitle[:1].islower() else ": "
        return f"{self.title}{sep}{self.subtitle}"


# ─────────────────────────── text helpers ───────────────────────────


def title_case(text: str) -> str:
    """'THE DELHI SULTANATE (1206–1526)' → 'The Delhi Sultanate (1206–1526)'. Mixed case is left alone."""
    text = " ".join(text.split())
    if any(c.islower() for c in text):
        return text
    out = []
    for i, word in enumerate(text.split(" ")):
        core = word.strip("(),.:;—–-'’\"")
        if core and re.fullmatch(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", core):  # roman numerals
            out.append(word)
        elif i and core.lower() in SMALL_WORDS:
            out.append(word.lower())
        else:
            lw = word.lower()
            j = next((k for k, c in enumerate(lw) if c.isalpha()), None)
            out.append(lw if j is None else lw[:j] + lw[j].upper() + lw[j + 1:])
    return " ".join(out)


def _text(nodes) -> str:
    parts = []
    for n in nodes or []:
        if n.get("type") == "text":
            parts.append(n.get("text", ""))
        parts.append(_text(n.get("content")))
        parts.append(" ")
    return "".join(parts)


# ─────────────────────────── inline runs ───────────────────────────


def _on(rpr, tag):
    el = rpr.find(qn(tag)) if rpr is not None else None
    if el is None:
        return False
    val = el.get(qn("w:val"))
    return val not in ("0", "false", "none")


def _inline(p_el):
    """A <w:p> element → list of text / hardBreak nodes with marks (adjacent equal marks merged)."""
    nodes = []

    def push(text, marks):
        if not text:
            return
        if nodes and nodes[-1]["type"] == "text" and nodes[-1].get("marks", []) == marks:
            nodes[-1]["text"] += text
        else:
            node = {"type": "text", "text": text}
            if marks:
                node["marks"] = marks
            nodes.append(node)

    for r in p_el.iter(qn("w:r")):
        rpr = r.find(qn("w:rPr"))
        style = rpr.find(qn("w:rStyle")) if rpr is not None else None
        style_id = (style.get(qn("w:val")) or "").lower() if style is not None else ""
        marks = []
        if _on(rpr, "w:b") or style_id in ("strong", "strongemphasis"):
            marks.append({"type": "bold"})
        if _on(rpr, "w:i") or style_id in ("emphasis",):
            marks.append({"type": "italic"})
        if rpr is not None and rpr.find(qn("w:u")) is not None and rpr.find(qn("w:u")).get(qn("w:val")) not in ("none", None):
            marks.append({"type": "underline"})
        if _on(rpr, "w:strike"):
            marks.append({"type": "strike"})
        for child in r:
            if child.tag == qn("w:t"):
                push(child.text or "", marks)
            elif child.tag == qn("w:tab"):
                push(" ", marks)
            elif child.tag in (qn("w:br"), qn("w:cr")):
                nodes.append({"type": "hardBreak"})
    # trim edge whitespace / breaks
    while nodes and nodes[-1]["type"] == "hardBreak":
        nodes.pop()
    if nodes and nodes[0]["type"] == "text":
        nodes[0]["text"] = nodes[0]["text"].lstrip()
    if nodes and nodes[-1]["type"] == "text":
        nodes[-1]["text"] = nodes[-1]["text"].rstrip()
    return [n for n in nodes if n["type"] != "text" or n["text"]]


def _para(content):
    return {"type": "paragraph", "content": content} if content else {"type": "paragraph"}


# ─────────────────────────── the parser ───────────────────────────


class _Parser:
    def __init__(self, document):
        self.doc = document
        self.styles = {s.style_id: s.name for s in document.styles}
        self.num_fmt = self._numbering()
        self.title = ""
        self.subtitle = ""
        self.chapters: list[Chapter] = []
        self.warnings: list[str] = []
        self.pending_part = None

    def _numbering(self):
        """numId → {ilvl: 'bullet' | 'decimal' | …}."""
        try:
            root = self.doc.part.numbering_part.element
        except (KeyError, NotImplementedError, AttributeError):
            return {}
        abstract = {}
        for an in root.findall(qn("w:abstractNum")):
            levels = {}
            for lvl in an.findall(qn("w:lvl")):
                fmt = lvl.find(qn("w:numFmt"))
                levels[lvl.get(qn("w:ilvl"))] = fmt.get(qn("w:val")) if fmt is not None else "bullet"
            abstract[an.get(qn("w:abstractNumId"))] = levels
        out = {}
        for num in root.findall(qn("w:num")):
            ref = num.find(qn("w:abstractNumId"))
            if ref is not None:
                out[num.get(qn("w:numId"))] = abstract.get(ref.get(qn("w:val")), {})
        return out

    # ── paragraph classification ──

    def _style_name(self, p_el):
        ppr = p_el.find(qn("w:pPr"))
        st = ppr.find(qn("w:pStyle")) if ppr is not None else None
        sid = st.get(qn("w:val")) if st is not None else ""
        return self.styles.get(sid, sid or "Normal")

    def _list_info(self, p_el, style):
        ppr = p_el.find(qn("w:pPr"))
        numpr = ppr.find(qn("w:numPr")) if ppr is not None else None
        if numpr is not None and numpr.find(qn("w:numId")) is not None:
            num_id = numpr.find(qn("w:numId")).get(qn("w:val"))
            if num_id == "0":
                return None
            ilvl_el = numpr.find(qn("w:ilvl"))
            ilvl = int(ilvl_el.get(qn("w:val"))) if ilvl_el is not None else 0
            fmt = self.num_fmt.get(num_id, {}).get(str(ilvl), "bullet")
            return ilvl, ("bulletList" if fmt in ("bullet", "none") else "orderedList")
        if style.startswith("List Bullet"):
            return 0, "bulletList"
        if style.startswith("List Number"):
            return 0, "orderedList"
        return None

    # ── the walk ──

    def parse(self):
        body = self.doc.element.body
        blocks_pending_list = []  # (ilvl, kind, inline)
        for el in body.iterchildren():
            if el.tag == qn("w:p"):
                style = self._style_name(el)
                li = self._list_info(el, style)
                if li is not None:
                    inline = _inline(el)
                    if inline:
                        blocks_pending_list.append((li[0], li[1], inline))
                    continue
                if blocks_pending_list:
                    self._emit(self._build_list(blocks_pending_list))
                    blocks_pending_list = []
                self._paragraph(el, style)
            elif el.tag == qn("w:tbl"):
                if blocks_pending_list:
                    self._emit(self._build_list(blocks_pending_list))
                    blocks_pending_list = []
                table = self._table(el)
                if table:
                    self._emit(table)
        if blocks_pending_list:
            self._emit(self._build_list(blocks_pending_list))
        self._finish()
        return self

    def _paragraph(self, el, style):
        text = "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()
        level = None
        m = re.match(r"(?i)heading\s*(\d)", style)
        if m:
            level = int(m.group(1))
        if style == "Title":
            if not self.title:
                self.title = title_case(text)
            return
        if style == "Subtitle":
            if not self.subtitle:
                self.subtitle = text
            return
        if not text:
            return
        if level == 1:
            if re.match(r"(?i)^part\s+[ivxlc\d]+\b", text) and self.chapters:
                self.pending_part = title_case(text)
                return
            self.chapters.append(Chapter(title=title_case(text)))
            self.pending_part = None
            return
        if level == 2:
            ch = self._chapter()
            if not ch.sections and not ch.intro and not ch.subtitle and not NUMBERED.match(text):
                ch.subtitle = text
                return
            ch.sections.append(Section(title=NUMBERED.sub("", text).strip() or text))
            if self.pending_part:
                ch.sections[-1].blocks.append(
                    {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": self.pending_part}]}
                )
                self.pending_part = None
            return
        if level:  # 3+ → headings inside the note (h2…h4)
            self._emit({"type": "heading", "attrs": {"level": min(max(level - 1, 2), 4)}, "content": _inline(el) or [{"type": "text", "text": text}]})
            return
        inline = _inline(el)
        if not inline:
            return
        if style in ("Block Text", "Quote", "Intense Quote"):
            self._emit({"type": "blockquote", "content": [_para(inline)]})
        else:
            self._emit(_para(inline))

    def _chapter(self):
        if not self.chapters:
            self.chapters.append(Chapter(title=self.title or "Chapter 1"))
        return self.chapters[-1]

    def _emit(self, block):
        if not self.chapters:
            return  # front matter before the first chapter (book title page etc.)
        ch = self.chapters[-1]
        (ch.sections[-1].blocks if ch.sections else ch.intro).append(block)

    def _build_list(self, items):
        """[(ilvl, kind, inline)] → a nested bullet/ordered list node."""

        def build(i, depth):
            kind = items[i][1]
            node = {"type": kind, "content": []}
            while i < len(items) and items[i][0] >= depth:
                lvl, k, inline = items[i]
                if lvl > depth and node["content"]:
                    sub, i = build(i, lvl)
                    node["content"][-1]["content"].append(sub)
                    continue
                node["content"].append({"type": "listItem", "content": [_para(inline)]})
                i += 1
            return node, i

        out, i = build(0, items[0][0])
        # A run can break back to a shallower level than it started at; append those as siblings.
        extra = []
        while i < len(items):
            more, i = build(i, items[i][0])
            extra.append(more)
        if extra:
            return [out, *extra]
        return out

    def _table(self, tbl):
        rows = []
        for r_index, tr in enumerate(tbl.findall(qn("w:tr"))):
            cells = []
            for tc in tr.findall(qn("w:tc")):
                tcpr = tc.find(qn("w:tcPr"))
                span = tcpr.find(qn("w:gridSpan")) if tcpr is not None else None
                vmerge = tcpr.find(qn("w:vMerge")) if tcpr is not None else None
                if vmerge is not None and vmerge.get(qn("w:val")) in (None, "continue"):
                    continue  # covered by the cell above
                paras = [_para(_inline(p)) for p in tc.findall(qn("w:p"))]
                paras = [p for p in paras if p.get("content")] or [_para([])]
                cell = {"type": "tableHeader" if r_index == 0 else "tableCell", "content": paras}
                if span is not None and (span.get(qn("w:val")) or "1") != "1":
                    cell["attrs"] = {"colspan": int(span.get(qn("w:val")))}
                cells.append(cell)
            if cells:
                rows.append({"type": "tableRow", "content": cells})
        return {"type": "table", "content": rows} if rows else None

    def _finish(self):
        for ch in self.chapters:
            # lists built as [node, node] were emitted as one block; flatten
            for holder in [ch.intro, *[s.blocks for s in ch.sections]]:
                flat = []
                for b in holder:
                    flat.extend(b if isinstance(b, list) else [b])
                holder[:] = flat
            if ch.intro:
                ch.sections.insert(0, Section(title="Introduction", blocks=ch.intro))
                ch.intro = []
            if not ch.sections:
                self.warnings.append(f"Chapter “{ch.full_title()}” has no text and was skipped.")
        self.chapters = [c for c in self.chapters if c.sections]
        if not self.chapters:
            raise DocxImportError(
                "No chapters found. Chapters must use the Word style “Heading 1” and sections “Heading 2”."
            )


def parse_docx(upload):
    """An uploaded .docx → _Parser with .title, .subtitle, .chapters, .warnings."""
    return _Parser(parse_docx_document(upload)).parse()


# ─────────────────────────── applying it ───────────────────────────


def default_prefix(title: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z]+", title) if w.lower() not in SMALL_WORDS]
    return ("".join(w[0] for w in words[:4]).upper() or "NOTES")[:8]


def _words(text: str) -> set:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if w not in SMALL_WORDS}


def suggest_subject(paper: Paper, doc_title: str):
    """The paper's subject a document belongs in: every word of its title appears in the document
    title ("Medieval History" for "Medieval Indian History"); the most specific match wins."""
    words, best = _words(doc_title), None
    for subject in Subject.objects.filter(paper=paper):
        sw = _words(subject.title)
        if sw and sw <= words and (best is None or len(sw) > len(_words(best.title))):
            best = subject
    return best.title if best else None


SECTION_CODE = re.compile(r"^([A-Z0-9]+)-\d{2}-\d{2}$")


def existing_prefix(paper: Paper, subject_title: str):
    """The code prefix an earlier import into this subject used, so a re-import updates the same sections."""
    codes = MicroTheme.objects.filter(topic__subject__paper=paper, topic__subject__title=subject_title).values_list(
        "code", flat=True
    )
    found = Counter(m.group(1) for c in codes if (m := SECTION_CODE.match(c)))
    return found.most_common(1)[0][0] if found else None


def section_code(prefix, ci, si):
    return f"{prefix}-{ci:02d}-{si:02d}"


def outline(parsed, prefix):
    return [
        {
            "title": ch.full_title(),
            "sections": [
                {"code": section_code(prefix, ci, si), "title": s.title, "words": s.words(), "tables": s.tables()}
                for si, s in enumerate(ch.sections, 1)
            ],
        }
        for ci, ch in enumerate(parsed.chapters, 1)
    ]


def check_conflicts(parsed, paper: Paper, subject_title: str, prefix: str):
    """Codes this import would take that already belong to a different subject in the track."""
    codes = [section_code(prefix, ci, si) for ci, ch in enumerate(parsed.chapters, 1) for si in range(1, len(ch.sections) + 1)]
    clash = (
        MicroTheme.objects.filter(track=paper.track, code__in=codes)
        .exclude(topic__subject__paper=paper, topic__subject__title=subject_title)
        .values_list("code", flat=True)
    )
    return sorted(clash)


@transaction.atomic
def apply_import(parsed, *, paper: Paper, subject_title: str, prefix: str, status: str, kind: str, user):
    """Create/update subject → topics → micro-themes → notes. New items get `status`; existing ones keep theirs."""
    if kind not in NoteKind.values:
        raise DocxImportError("Unknown note type.")
    if status not in Status.values:
        raise DocxImportError("Unknown status.")
    clash = check_conflicts(parsed, paper, subject_title, prefix)
    if clash:
        raise DocxImportError(f"Codes already used by another subject in this exam: {', '.join(clash[:5])}… — choose a different code prefix.")

    counts = {"topics_created": 0, "micro_themes_created": 0, "micro_themes_updated": 0, "notes_written": 0}
    subject = Subject.objects.filter(paper=paper, title=subject_title).first()
    if subject is None:
        last = Subject.objects.filter(paper=paper).order_by("-order").first()
        subject = Subject.objects.create(
            paper=paper, title=subject_title, code=prefix, status=status, order=(last.order + 1) if last else 1
        )
    for ci, ch in enumerate(parsed.chapters, 1):
        title = ch.full_title()[:255]
        topic = Topic.objects.filter(subject=subject, title=title).first()
        if topic is None:
            topic = Topic(subject=subject, title=title, status=status)
            counts["topics_created"] += 1
        topic.order = ci
        topic.code = f"{ci:02d}"
        topic.save()
        for si, sec in enumerate(ch.sections, 1):
            code = section_code(prefix, ci, si)
            mt = MicroTheme.objects.filter(track=paper.track, code=code).first()
            if mt is None:
                mt = MicroTheme(code=code, status=status)
                counts["micro_themes_created"] += 1
            else:
                counts["micro_themes_updated"] += 1
            mt.topic, mt.title, mt.order = topic, sec.title[:255], si
            mt.save()
            note = Note.objects.filter(micro_theme=mt, kind=kind).first() or Note(micro_theme=mt, kind=kind, status=status)
            note.body = validate_doc(sec.doc())
            note.updated_by = user
            note.save()
            counts["notes_written"] += 1
    return subject, counts


# ─────────────────────── one topic's notes from Word ───────────────────────
#
# On the notes pages an admin can upload a Word file for one sub-topic (the whole file becomes its note) or for a
# chapter (the file is cut where its Heading 1 / Heading 2 lines match the chapter's sub-topics). Nothing is saved
# here: the result is shown in the editor, and the admin saves it. The text goes in as it is in the file.


@dataclass
class Part:
    level: int  # 1 or 2 (0: text before the first heading)
    title: str
    blocks: list = field(default_factory=list)


class _FlatParser(_Parser):
    """The whole document, cut at every Heading 1 / Heading 2 (and Title) into parts; nothing is left out."""

    def __init__(self, document):
        super().__init__(document)
        self.parts = [Part(0, "")]

    def _paragraph(self, el, style):
        text = "".join(t.text or "" for t in el.iter(qn("w:t"))).strip()
        if not text:
            return
        m = re.match(r"(?i)heading\s*(\d)", style)
        level = int(m.group(1)) if m else (1 if style == "Title" else None)
        if level in (1, 2):
            self.parts.append(Part(level, text))
            return
        if level:  # kept with its own level for now; set to the note's levels at the end
            self._emit({"type": "heading", "attrs": {"level": level}, "content": _inline(el) or [{"type": "text", "text": text}]})
            return
        inline = _inline(el)
        if inline:
            if style in ("Block Text", "Quote", "Intense Quote"):
                self._emit({"type": "blockquote", "content": [_para(inline)]})
            else:
                self._emit(_para(inline))

    def _emit(self, block):
        self.parts[-1].blocks.append(block)

    def _finish(self):
        for part in self.parts:
            flat = []
            for b in part.blocks:
                flat.extend(b if isinstance(b, list) else [b])
            part.blocks[:] = flat
        if not any(p.title or p.blocks for p in self.parts):
            raise DocxImportError("This document has no text in it.")


def parse_flat(upload) -> list[Part]:
    """An uploaded .docx → its parts (checked as for the book import)."""
    return _FlatParser(parse_docx_document(upload)).parse().parts


def parse_docx_document(upload):
    """The checks of parse_docx, giving the python-docx Document."""
    name = (getattr(upload, "name", "") or "").lower()
    if not name.endswith(".docx"):
        raise DocxImportError("Choose a Word .docx file (in Word: File → Save As → Word Document).")
    if upload.size > MAX_BYTES:
        raise DocxImportError("The file is too large (max 15 MB).")
    upload.seek(0)
    if upload.read(4) != b"PK\x03\x04":
        raise DocxImportError("This isn't a valid .docx file.")
    upload.seek(0)
    try:
        with zipfile.ZipFile(upload) as z:
            if sum(i.file_size for i in z.infolist()) > 25 * MAX_BYTES:
                raise DocxImportError("The file expands to an unreasonable size.")
        upload.seek(0)
        return Document(upload)
    except DocxImportError:
        raise
    except Exception as exc:  # corrupt zip / not a Word file
        raise DocxImportError(f"Couldn't read the document ({exc.__class__.__name__}).")


_LEAD = re.compile(r"^\s*(?:(?:\d+(?:\.\d+)*|[ivxlc]+|[a-z])[.):]|\d+(?:\.\d+)+|\(\s*[a-z0-9]+\s*\))\s*", re.I)


def _key(title: str) -> set:
    t = _LEAD.sub("", title or "").lower().replace("&", " and ")
    return {w for w in re.findall(r"[a-z0-9]+", t) if w not in SMALL_WORDS}


def _likeness(a: str, b: str) -> float:
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    common = len(ka & kb)
    if min(len(ka), len(kb)) >= 2 and common == min(len(ka), len(kb)):
        return max(0.8, common / max(len(ka), len(kb)))
    return common / max(len(ka), len(kb))


def _heading(level, title):
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": title}]}


def _as_note(blocks: list) -> dict:
    """Blocks with the file's own heading levels → a note: the highest level there becomes the note's h2."""
    levels = [b["attrs"]["level"] for b in blocks if b.get("type") == "heading"]
    top = min(levels) if levels else 2
    out = []
    for b in blocks:
        if b.get("type") == "heading":
            b = {**b, "attrs": {**b.get("attrs", {}), "level": min(2 + b["attrs"]["level"] - top, 4)}}
        out.append(b)
    return validate_doc({"type": "doc", "content": out})


def note_from_parts(parts: list[Part], title: str = "") -> dict:
    """The whole file as one note. A first heading that only repeats the topic's own title is left out."""
    blocks = []
    for p in parts:
        repeats_title = p.title and not blocks and title and _likeness(p.title, title) >= 0.99
        if p.title and not repeats_title:
            blocks.append(_heading(p.level, p.title))
        blocks.extend(p.blocks)
    return _as_note(blocks)


def split_for_chapter(parts: list[Part], micro_themes) -> dict:
    """
    A chapter's file cut into its sub-topics' notes: a Heading 1 / 2 line that reads like a sub-topic's title starts
    that sub-topic's note; any other heading stays inside the note it falls in. Text before the first such heading
    is reported, not placed.
    """
    mts = list(micro_themes)
    used: set[int] = set()
    found: list[dict] = []
    unplaced: list[str] = []
    for p in parts:
        best, score = None, 0.0
        if p.title:
            for mt in mts:
                if mt.id in used:
                    continue
                s = _likeness(p.title, mt.title)
                if s > score:
                    best, score = mt, s
        if best is not None and score >= 0.6:
            used.add(best.id)
            found.append({"mt": best, "heading": p.title, "blocks": list(p.blocks)})
            continue
        if not found:
            if p.blocks:
                unplaced.append(p.title or "Text before the first heading")
            continue
        if p.title:
            found[-1]["blocks"].append(_heading(p.level, p.title))
        found[-1]["blocks"].extend(p.blocks)
    order = {mt.id: i for i, mt in enumerate(mts)}
    found.sort(key=lambda f: order[f["mt"].id])
    sections = []
    for f in found:
        doc = _as_note(f["blocks"])
        sections.append({
            "micro_theme": {"id": f["mt"].id, "code": f["mt"].code, "title": f["mt"].title},
            "heading": f["heading"],
            "doc": doc,
            "words": len(_text(doc["content"]).split()),
        })
    return {
        "sections": sections,
        "missing": [{"id": mt.id, "title": mt.title} for mt in mts if mt.id not in used],
        "unplaced": unplaced,
    }
