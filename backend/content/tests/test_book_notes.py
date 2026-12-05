from pathlib import Path

from django.apps import apps
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from content import book_notes as bn
from content import notes_syllabus as ns
from content.tests.helpers import open_detailed_notes
from content.models import MicroTheme, Note

XHR = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
DATA = Path(__file__).resolve().parent.parent / "data"
get = lambda name: apps.get_model("content", name)  # noqa: E731


def para(text):
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


class BuildTests(TestCase):
    def books(self):
        ch = bn.Chapter(1, "The Guptas")
        ch.head = [para("Intro.")]
        for p in (1, 2, 3):
            ch.parts[p] = [para(f"Part {p}.")]
            ch.order.append(p)
        return {"anc": {1: ch}}

    def test_every_part_is_placed_exactly_once(self):
        notes = bn.build(self.books(), {"A": [("anc", 1, [1, 2])], "B": [("anc", 1, [3])]})
        self.assertEqual([b["type"] for b in notes["A"]["content"]], ["heading", "paragraph", "paragraph", "paragraph"])
        self.assertEqual(notes["B"]["content"][0]["content"][0]["text"], "The Guptas")  # each piece opens with its chapter
        self.assertEqual(len(notes["B"]["content"]), 2)  # …but the chapter's introduction comes once
        with self.assertRaisesRegex(ValueError, "not placed"):
            bn.build(self.books(), {"A": [("anc", 1, [1, 2])]})
        with self.assertRaisesRegex(ValueError, "placed twice"):
            bn.build(self.books(), {"A": [("anc", 1, None)], "B": [("anc", 1, [3])]})
        with self.assertRaisesRegex(ValueError, "no part"):
            bn.build(self.books(), {"A": [("anc", 1, [1, 2, 3, 4])]})

    def test_all_caps_headings_become_title_case(self):
        self.assertEqual(bn.nice("THE DELHI SULTANATE (1206–1526)"), "The Delhi Sultanate (1206–1526)")
        self.assertEqual(bn.nice("Module 6 · The Rise of Magadha"), "Module 6 · The Rise of Magadha")

    def test_headings_keep_their_numbers_apart_and_start_with_a_capital(self):
        self.assertEqual(bn.tidy_heading("6.1Who They Were"), "6.1 Who They Were")
        self.assertEqual(bn.tidy_heading("Part 2 · the Timeline"), "Part 2 · The Timeline")
        self.assertEqual(bn.tidy_heading("3. the Toolkit"), "3. The Toolkit")
        self.assertEqual(bn.tidy_heading("1857 and after"), "1857 and after")
        doc = {"type": "doc", "content": [{"type": "heading", "attrs": {"level": 4}, "content": [{"type": "text", "text": "2.1Why"}]}]}
        self.assertTrue(bn.tidy_doc(doc))
        self.assertFalse(bn.tidy_doc(doc))  # once tidy, left alone


class HistoryNotesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=open("/dev/null", "w"))
        open_detailed_notes()  # these tests read Detailed Notes as a student
        ns.load(ns.read(DATA / "appsc-g1-notes-syllabi.json.gz"), get)
        cls.bundle = bn.read(DATA / "appsc-g1-history-notes.json.gz")
        cls.counts = bn.load(cls.bundle, get)

    def test_the_books_fill_the_history_sections_once(self):
        self.assertEqual(self.counts, {"created": 64, "filled": 0, "kept": 0, "missing": 0})
        self.assertTrue(all(code.startswith("NC-P2-1-") for code in self.bundle["notes"]))
        self.assertEqual(bn.load(self.bundle, get), {"created": 0, "filled": 0, "kept": 64, "missing": 0})
        note = Note.objects.get(micro_theme__code="NC-P2-1-01-02", kind="comprehensive")
        self.assertEqual(note.status, "published")
        self.assertIn("Harappa", note.body_text)
        self.assertTrue(Note.objects.filter(pk=note.pk, search_vector__isnull=False).exists())
        # the sections the books don't cover stay empty
        self.assertFalse(Note.objects.filter(micro_theme__code__in=["NC-P2-1-02-07", "NC-P2-1-05-14"]).exists())

    def test_a_long_chapter_can_be_read_section_by_section(self):
        c = APIClient()
        self.assertEqual(c.post("/api/auth/login/", {"email": "student@bhavishya.app", "password": "Student@2026"}, format="json", **XHR).status_code, 200)
        topic = MicroTheme.objects.get(code="NC-P2-1-01-01").topic_id
        url = f"/api/tracks/appsc/group-1/notes/?kind=comprehensive&topic={topic}"
        outline = c.get(url + "&fields=outline").json()["results"]
        self.assertEqual(len(outline), 17)
        self.assertNotIn("body", outline[0]["note"])
        self.assertGreater(sum(r["note"]["size"] for r in outline), 90_000)
        one = c.get(url + f"&micro_theme={outline[3]['micro_theme']['id']}").json()["results"]
        self.assertEqual([r["micro_theme"]["code"] for r in one], ["NC-P2-1-01-04"])
        self.assertEqual(one[0]["note"]["body"]["type"], "doc")


class EconomyNotesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=open("/dev/null", "w"))
        ns.load(ns.read(DATA / "appsc-g1-notes-syllabi.json.gz"), get)
        cls.bundle = bn.read(DATA / "appsc-g1-economy-notes.json.gz")
        cls.counts = bn.load(cls.bundle, get)

    def test_the_book_fills_the_economy_sections_it_covers(self):
        self.assertEqual(self.counts, {"created": 72, "filled": 0, "kept": 0, "missing": 0})
        self.assertTrue(all(code.startswith("NC-P4-1-") for code in self.bundle["notes"]))
        note = Note.objects.get(micro_theme__code="NC-P4-1-02-04", kind="comprehensive")
        self.assertEqual(note.status, "published")
        self.assertIn("Balance of Payments", note.body_text)
        # text diagrams are kept line for line, in a fixed-width block
        self.assertTrue(any(b["type"] == "codeBlock" and "CURRENT ACCOUNT" in b["content"][0]["text"] for b in note.body["content"]))
        # a split section: land goes to land reforms, water to irrigation
        self.assertIn("operational holding", Note.objects.get(micro_theme__code="NC-P4-1-08-06").body_text)
        self.assertIn("4.2 Water and irrigation", Note.objects.get(micro_theme__code="NC-P4-1-08-05").body_text)
        # the sections the book doesn't cover stay empty, to be written later
        empty = ["NC-P4-1-01-01", "NC-P4-1-02-05", "NC-P4-1-03-09", "NC-P4-1-03-11", "NC-P4-1-04-01", "NC-P4-1-05-07",
                 "NC-P4-1-07-15", "NC-P4-1-10-13", "NC-P4-1-13-01"]
        self.assertFalse(Note.objects.filter(micro_theme__code__in=empty).exists())
        # loading again changes nothing, and a note someone has written is never replaced
        self.assertEqual(bn.load(self.bundle, get), {"created": 0, "filled": 0, "kept": 72, "missing": 0})


class APHistoryMainsNotesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=open("/dev/null", "w"))
        ns.load(ns.read(DATA / "appsc-g1-notes-syllabi.json.gz"), get)
        cls.bundle = bn.read(DATA / "appsc-g1-ap-history-mains-notes.json.gz")
        cls.counts = bn.load(cls.bundle, get)

    def test_the_book_fills_the_ap_history_mains_sections_it_covers(self):
        self.assertEqual(self.counts, {"created": 21, "filled": 0, "kept": 0, "missing": 0})
        self.assertEqual(self.bundle["kind"], "mains")
        self.assertTrue(all(code.startswith("NM-P2-2-") for code in self.bundle["notes"]))
        note = Note.objects.get(micro_theme__code="NM-P2-2-01-01", kind="mains")
        self.assertEqual(note.status, "published")
        self.assertEqual(note.body["content"][0]["content"][0]["text"], "The Satavahanas")
        # a chapter split by person: Annie Besant goes with the social reformers, the others with Brown and Munro
        self.assertIn("Annie Besant", Note.objects.get(micro_theme__code="NM-P2-2-03-08").body_text)
        self.assertIn("C.P. Brown", Note.objects.get(micro_theme__code="NM-P2-2-03-05").body_text)
        # only mains notes are written; the sections the book doesn't cover stay empty
        self.assertFalse(Note.objects.filter(micro_theme__code__startswith="NM-P2-2-", kind="comprehensive").exists())
        empty = ["NM-P2-2-01-06", "NM-P2-2-02-04", "NM-P2-2-03-09", "NM-P2-2-04-13", "NM-P2-2-05-01"]
        self.assertFalse(Note.objects.filter(micro_theme__code__in=empty).exists())
        self.assertEqual(bn.load(self.bundle, get), {"created": 0, "filled": 0, "kept": 21, "missing": 0})


class EthicsNotesTests(TestCase):
    """The ethics book replaces what the Ethics sections hold, and the subject is put back in its syllabus shape."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=open("/dev/null", "w"))
        cls.syllabus = ns.read(DATA / "appsc-g1-notes-syllabi.json.gz")
        ns.load(cls.syllabus, get)
        cls.bundle = bn.read(DATA / "appsc-g1-ethics-notes.json.gz")

    def tidy(self):
        return bn.tidy_syllabus_subject(
            get, track_ref=self.bundle["track"], kind="comprehensive", paper_code="P3", subject_index=3,
            syllabus=self.syllabus, hide_subjects=r"ethic",
        )

    def test_a_word_import_is_tidied_away_and_the_book_replaces_old_notes(self):
        from content.models import Subject, Topic

        subject = Subject.objects.get(paper__notes_kind="comprehensive", paper__code="P3", code="P3-3")
        human = Topic.objects.get(subject=subject, code="3.1")
        # what a Word import of the book into this subject leaves behind: its own chapters, numbered 1, 2, …,
        # and the syllabus chapters pushed about
        imported = Topic.objects.create(subject=subject, title="Chapter 1 — Ethics and Human Interface", code="01", order=1, status="published")
        stray = MicroTheme.objects.create(topic=imported, track=human.subject.paper.track, code="ETH-01-01", title="Part 1", order=1, status="published")
        Note.objects.create(micro_theme=stray, kind="comprehensive", body={"type": "doc", "content": [para("Imported.")]}, status="published")
        Topic.objects.filter(pk=human.pk).update(order=7, title="Ethics & Human Interface (old)")
        side = Subject.objects.create(paper=subject.paper, title="Ethics, Integrity and Aptitude", code="ETH", order=4, status="published")
        old = MicroTheme.objects.get(code="NC-P3-3-01-02")
        Note.objects.create(micro_theme=old, kind="comprehensive", body={"type": "doc", "content": [para("An old note.")]}, status="published")

        report = self.tidy()
        self.assertEqual(report["chapters_fixed"], 1)
        self.assertEqual(report["hidden"], ["subject: Ethics, Integrity and Aptitude", "Chapter 1 — Ethics and Human Interface"])
        human.refresh_from_db()
        self.assertEqual((human.order, human.title), (1, "Ethics and Human Interface"))
        self.assertEqual(
            list(Topic.objects.filter(subject=subject, status="published").order_by("order").values_list("code", flat=True)),
            ["3.1", "3.2", "3.3", "3.4", "3.5"],
        )
        imported.refresh_from_db()
        side.refresh_from_db()
        self.assertEqual((imported.status, side.status), ("draft", "draft"))  # hidden, not deleted
        self.assertEqual(Note.objects.get(micro_theme=stray).status, "draft")
        self.assertEqual(self.tidy()["chapters_fixed"], 0)  # once tidy, left alone

        counts = bn.load(self.bundle, get)
        self.assertEqual(counts, {"created": 22, "filled": 0, "kept": 0, "missing": 0, "replaced": 1})
        note = Note.objects.get(micro_theme=old, kind="comprehensive")
        self.assertIn("Dimensions of Ethics", note.body_text)
        self.assertNotIn("An old note.", note.body_text)
        self.assertEqual(note.status, "published")
        self.assertEqual(note.body["content"][0]["content"][0]["text"], "Chapter 1 — Ethics and Human Interface")
        self.assertFalse(Note.objects.filter(micro_theme__code__startswith="NC-P3-3-05-").exists())  # laws: not in the book

    def test_deleted_syllabus_chapters_come_back_and_get_their_notes(self):
        from content.models import Subject, Topic

        subject = Subject.objects.get(paper__notes_kind="comprehensive", paper__code="P3", code="P3-3")
        Topic.objects.filter(subject=subject, code__in=["3.1", "3.3"]).delete()  # their nine sections go with them
        self.assertEqual(bn.load(self.bundle, get)["missing"], 9)
        report = self.tidy()
        self.assertEqual((report["chapters_restored"], report["sections_restored"]), (2, 9))
        self.assertEqual(
            list(Topic.objects.filter(subject=subject).order_by("order").values_list("code", "title")),
            [(f"3.{i}", t["title"]) for i, t in enumerate(ns.read(DATA / "appsc-g1-notes-syllabi.json.gz")["syllabi"]["comprehensive"][4]["subjects"][2]["topics"], 1)],
        )
        counts = bn.load(self.bundle, get)
        self.assertEqual((counts["missing"], counts["created"], counts["replaced"]), (0, 9, 14))
        mt = MicroTheme.objects.get(code="NC-P3-3-03-04")
        self.assertEqual((mt.topic.code, mt.order, mt.status), ("3.3", 4, "published"))
        self.assertEqual(self.tidy()["sections_restored"], 0)


class PrelimsPdfBooksTests(TestCase):
    """The Prelims PDF books: added once to every APPSC / UPSC / TGPSC exam, readable through a signed link."""

    def test_ap_geography_book_goes_to_appsc_only_once(self):
        import importlib

        from content.models import StudyMaterial, Track

        call_command("seed_demo", stdout=open("/dev/null", "w"))
        mig = importlib.import_module("content.migrations.0033_ap_geography_book")
        mig.add_book(apps, None)
        mig.add_book(apps, None)  # again: nothing new
        books = StudyMaterial.objects.filter(original_filename="ap-geography-prelims.pdf")
        self.assertEqual(books.count(), Track.objects.filter(commission__slug="appsc").count())
        self.assertEqual(set(books.values_list("track__commission__slug", flat=True)), {"appsc"})
        self.assertEqual(set(books.values_list("category", "title", "status")), {("prelims", "Geography of Andhra Pradesh", "published")})
        self.assertEqual(books.values("file").distinct().count(), 1)

    def test_books_added_to_each_exam_once_and_kept_while_shared(self):
        import importlib

        from django.core.files.storage import default_storage

        from content.models import StudyMaterial, Track

        call_command("seed_demo", stdout=open("/dev/null", "w"))
        mig = importlib.import_module("content.migrations.0031_prelims_pdf_books")
        mig.add_books(apps, None)
        mig.add_books(apps, None)  # again: nothing new
        tracks = Track.objects.filter(commission__slug__in=["appsc", "upsc", "tgpsc"]).count()
        books = StudyMaterial.objects.filter(category="prelims", content_type="application/pdf", original_filename__endswith="-prelims.pdf")
        self.assertEqual(books.count(), 2 * tracks)
        self.assertEqual(set(books.values_list("title", flat=True)), {"Geography", "History & Culture"})
        self.assertEqual(books.values("file").distinct().count(), 2)  # each stored once
        # a student opens one through a signed link, inline
        c = APIClient()
        self.assertEqual(c.post("/api/auth/login/", {"email": "student@bhavishya.app", "password": "Student@2026"}, format="json", **XHR).status_code, 200)
        geo = books.get(track__commission__slug="appsc", track__group__slug="group-1", title="Geography")
        url = c.post(f"/api/materials/{geo.id}/link/", **XHR).json()["url"]
        res = c.get(url + "?inline=1")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(res.streaming_content).startswith(b"%PDF"))
        # an admin deleting it from one exam leaves the file for the others
        a = APIClient()
        a.post("/api/auth/login/", {"email": "admin@bhavishya.app", "password": "Admin@2026"}, format="json", **XHR)
        self.assertEqual(a.delete(f"/api/manage/materials/{geo.id}/", **XHR).status_code, 204)
        self.assertTrue(default_storage.exists(books.filter(title="Geography").first().file.name))
