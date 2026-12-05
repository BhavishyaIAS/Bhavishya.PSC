"""
Domain model.

    Commission ─┐
                ├─ Track (commission × group)  ← every piece of content hangs off a track
    ExamGroup ──┘
        Track → Paper (stage: prelims/mains) → Subject → Topic → MicroTheme
        MicroTheme → Note (×3 kinds) / Video / GlossaryTerm
    A track's general syllabus (Paper.notes_kind = "") is what PYQs are filed under and what the Syllabus
    and Progress pages show. A Notes module (comprehensive / prelims / mains) may have a syllabus of its
    own (Paper.notes_kind = that kind; see notes_syllabus.py); otherwise it uses the general one.
        Track → Question (prelims MCQ or mains descriptive) → MicroTheme
        Track → StudyMaterial (file) → optional Paper/Subject/Topic/MicroTheme

Visibility rules live in the `visible_to(user)` queryset methods below — every
read endpoint goes through them, so a student can never load draft content.
"""

import uuid
from pathlib import Path

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVector, SearchVectorField
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from accounts.models import is_admin

SEARCH_CONFIG = "english"


class Status(models.TextChoices):
    DRAFT = "draft", "Draft"
    PUBLISHED = "published", "Published"


class Stage(models.TextChoices):
    PRELIMS = "prelims", "Prelims"
    MAINS = "mains", "Mains"


class Priority(models.TextChoices):
    CORE = "core", "Core"
    IMPORTANT = "important", "Important"
    SUPPORTING = "supporting", "Supporting"


class NoteKind(models.TextChoices):
    COMPREHENSIVE = "comprehensive", "Detailed Notes"
    PRELIMS = "prelims", "Prelims Notes"
    MAINS = "mains", "Mains Notes"


class MaterialCategory(models.TextChoices):
    COMPREHENSIVE = "comprehensive", "Detailed Notes"
    PRELIMS = "prelims", "Prelims Notes"
    MAINS = "mains", "Mains Notes"


P = Status.PUBLISHED


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


# ─────────────────────────────── Exams ────────────────────────────────


class CommissionQuerySet(models.QuerySet):
    def visible_to(self, user):
        qs = self.filter(is_active=True)
        return qs if is_admin(user) else qs.filter(status=P)


class Commission(TimeStamped):
    """
    An examining body. `status` hides a whole commission (all its tracks and
    content) from students — e.g. while it's being prepared — while admins keep
    full access. `is_active=False` switches it off for everyone.
    """

    slug = models.SlugField(unique=True)  # "appsc"
    short_name = models.CharField(max_length=20)  # "APPSC"
    name = models.CharField(max_length=160)  # "Andhra Pradesh Public Service Commission"
    description = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PUBLISHED)
    # Colour of its card on the site: a palette name from the frontend's brand.config ("" = automatic).
    theme = models.CharField(max_length=20, blank=True)

    objects = CommissionQuerySet.as_manager()

    class Meta:
        ordering = ["order", "short_name"]

    def __str__(self):
        return self.short_name


class ExamGroup(models.Model):
    slug = models.SlugField(unique=True)  # "group-1"
    name = models.CharField(max_length=40)  # "Group 1"
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.name


class TrackQuerySet(models.QuerySet):
    def visible_to(self, user):
        qs = self.filter(commission__is_active=True)
        return qs if is_admin(user) else qs.filter(commission__status=P, status=P)


class Track(models.Model):
    """One exam = commission × group. The unit of content segregation."""

    commission = models.ForeignKey(Commission, on_delete=models.CASCADE, related_name="tracks")
    group = models.ForeignKey(ExamGroup, on_delete=models.PROTECT, related_name="tracks")
    tagline = models.CharField(max_length=200, blank=True)
    order = models.PositiveIntegerField(default=0)  # position among its commission's exams
    # an exam can be hidden from students (draft), as a whole commission can: admins still see it, marked
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PUBLISHED, db_index=True)

    objects = TrackQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["commission", "group"], name="uniq_track")]
        ordering = ["commission__order", "order", "group__order"]

    def __str__(self):
        return f"{self.commission.short_name} {self.group.name}"

    @property
    def key(self):
        return f"{self.commission.slug}/{self.group.slug}"


class SiteSettings(TimeStamped):
    """
    Site-wide choices an admin makes from Manage → Site settings. One row (pk=1).

    `focus_commission` dedicates the platform to a single exam (say UPSC): the
    home page opens straight on it. Hiding the others from students is done with
    their ordinary `status`, so every visibility rule keeps working unchanged;
    `restore_visible` remembers which commissions to show again afterwards.
    """

    focus_commission = models.ForeignKey(Commission, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    restore_visible = models.JSONField(default=list, blank=True)
    hero_eyebrow = models.CharField(max_length=160, blank=True)  # small line above the home page title
    hero_lead = models.CharField(max_length=320, blank=True)  # sentence under the tagline
    # Per note type: {"prelims": {"label": "...", "blurb": "...", "enabled": true}} — missing keys use the defaults.
    note_kinds = models.JSONField(default=dict, blank=True)
    reader_font = models.CharField(max_length=5, choices=[("sans", "Sans"), ("serif", "Serif")], default="sans")
    reader_size = models.PositiveSmallIntegerField(default=2)  # 1 (small) … 4 (largest)
    show_codes = models.BooleanField(default=True)  # section codes (MIH-01-01) beside headings, for students
    show_contents = models.BooleanField(default=True)  # the "Contents" box above a chapter
    backdrops = models.BooleanField(default=True)  # the 3D scenes behind pages
    # The look of the whole site: "living" (the Living Universe: ocean, rainforest, autumn), "sky" (glass over
    # stars, round portals) or "classic" (the worlds). Only how pages look; a visitor may pick their own.
    skin = models.CharField(
        max_length=8, choices=[("living", "Living Universe"), ("sky", "Sky"), ("classic", "Classic")], default="living"
    )
    # The preparation tools (dashboard, recorded answers, Keep, answer writing, topic status and revision, a topic's
    # PYQs below its notes). Off: the pages are as they were before them; students' records are kept.
    study_tools = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "site settings"

    @classmethod
    def load(cls):
        return cls.objects.get_or_create(pk=1)[0]


# ───────────────────────────── Syllabus ───────────────────────────────


def admin_only_kinds() -> list[str]:
    """Note types an admin has kept to admins (Manage → Site settings): students get none of their notes, files or
    module syllabi."""
    kinds = SiteSettings.objects.filter(pk=1).values_list("note_kinds", flat=True).first() or {}
    return [k for k, cfg in kinds.items() if isinstance(cfg, dict) and cfg.get("admin_only")]


class PaperQuerySet(models.QuerySet):
    def visible_to(self, user):
        if is_admin(user):
            return self
        return self.filter(status=P, track__commission__status=P).exclude(notes_kind__in=admin_only_kinds())


class SubjectQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self if is_admin(user) else self.filter(
            status=P, paper__status=P, paper__track__commission__status=P
        )


class TopicQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self if is_admin(user) else self.filter(
            status=P, subject__status=P, subject__paper__status=P, subject__paper__track__commission__status=P
        )


_MT_VISIBLE_FIELDS = (
    "status", "topic__status", "topic__subject__status", "topic__subject__paper__status", "track__commission__status",
)


def mt_visible_q(prefix: str = "") -> Q:
    """MicroTheme visibility (itself + every ancestor published), optionally relative to a relation."""
    return Q(**{f"{prefix}{field}": P for field in _MT_VISIBLE_FIELDS})


MT_VISIBLE = mt_visible_q()


class MicroThemeQuerySet(models.QuerySet):
    def visible_to(self, user):
        if is_admin(user):
            return self
        return self.filter(MT_VISIBLE).exclude(topic__subject__paper__notes_kind__in=admin_only_kinds())


class SyllabusNode(TimeStamped):
    code = models.CharField(max_length=40, blank=True)
    title = models.CharField(max_length=255)
    order = models.PositiveIntegerField(default=0, db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)

    class Meta:
        abstract = True
        ordering = ["order", "id"]

    def __str__(self):
        return f"{self.code} {self.title}".strip()


class Paper(SyllabusNode):
    track = models.ForeignKey(Track, on_delete=models.CASCADE, related_name="papers")
    stage = models.CharField(max_length=10, choices=Stage.choices, db_index=True)
    description = models.TextField(blank=True)
    # "" = the track's general syllabus; a note kind = this paper belongs to that Notes module's own syllabus
    notes_kind = models.CharField(max_length=16, choices=NoteKind.choices, blank=True, default="", db_index=True)

    objects = PaperQuerySet.as_manager()

    class Meta(SyllabusNode.Meta):
        indexes = [models.Index(fields=["track", "stage", "order"])]


class Subject(SyllabusNode):
    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name="subjects")
    # How the topic is presented (icon, colour, 3D scene): "history", "polity"… ("" = guessed from its title).
    look = models.CharField(max_length=20, blank=True)

    objects = SubjectQuerySet.as_manager()


class Topic(SyllabusNode):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="topics")

    objects = TopicQuerySet.as_manager()


class MicroTheme(SyllabusNode):
    """The atomic unit of the syllabus. Code is unique within its track (e.g. PRE-PI-HC-005)."""

    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="micro_themes")
    # Denormalised for fast track-scoped lookups and the (track, code) uniqueness rule.
    track = models.ForeignKey(Track, on_delete=models.CASCADE, related_name="micro_themes", editable=False)
    priority = models.CharField(max_length=12, choices=Priority.choices, blank=True)
    estimated_minutes = models.PositiveIntegerField(null=True, blank=True)
    is_dual_stage = models.BooleanField(default=False, help_text="Relevant to both Prelims and Mains")

    objects = MicroThemeQuerySet.as_manager()

    class Meta(SyllabusNode.Meta):
        constraints = [
            models.UniqueConstraint(fields=["track", "code"], name="uniq_micro_theme_code_per_track"),
        ]
        indexes = [models.Index(fields=["track", "status"])]

    def clean(self):
        if not self.code:
            raise ValidationError({"code": "Micro-themes need a code."})

    def save(self, *args, **kwargs):
        self.code = (self.code or "").strip().upper()
        self.track_id = Topic.objects.values_list("subject__paper__track_id", flat=True).get(pk=self.topic_id)
        super().save(*args, **kwargs)


# ───────────────────────── Micro-theme content ────────────────────────


class NoteQuerySet(models.QuerySet):
    def visible_to(self, user):
        if is_admin(user):
            return self
        return self.filter(mt_visible_q("micro_theme__"), status=P).exclude(kind__in=admin_only_kinds())


class Note(TimeStamped):
    """A rich document (TipTap/ProseMirror JSON). One per micro-theme per kind."""

    micro_theme = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="notes")
    kind = models.CharField(max_length=16, choices=NoteKind.choices)
    body = models.JSONField(default=dict)
    body_text = models.TextField(blank=True, editable=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    search_vector = SearchVectorField(null=True, editable=False)

    objects = NoteQuerySet.as_manager()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["micro_theme", "kind"], name="uniq_note_kind")]
        indexes = [GinIndex(fields=["search_vector"])]

    def save(self, *args, **kwargs):
        from .richtext import doc_to_text

        self.body_text = doc_to_text(self.body)
        super().save(*args, **kwargs)
        Note.objects.filter(pk=self.pk).update(
            search_vector=SearchVector("body_text", config=SEARCH_CONFIG)
        )


class Video(models.Model):
    micro_theme = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="videos")
    title = models.CharField(max_length=200)
    url = models.URLField(max_length=500)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]


class GlossaryTerm(models.Model):
    micro_theme = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="glossary")
    term = models.CharField(max_length=160)
    definition = models.TextField()
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "term"]
        indexes = [models.Index(fields=["term"])]


class StudyProgress(models.Model):
    """
    A student's state on one section: studying it, completed (studied), or needing more attention; and when it
    is next due for revision. Revisions follow an expanding schedule (REVISION_DAYS). Rows from before statuses
    existed are "completed" with no revision scheduled.
    """

    class State(models.TextChoices):
        STUDYING = "studying", "Studying"
        COMPLETED = "completed", "Completed"
        ATTENTION = "attention", "Needs attention"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="study_progress")
    micro_theme = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="progress")
    completed_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=12, choices=State.choices, default=State.COMPLETED)
    revisions = models.PositiveSmallIntegerField(default=0)
    next_due = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "micro_theme"], name="uniq_progress")]


REVISION_DAYS = [1, 3, 7, 21, 45]  # after completing, then after each revision


class SyllabusLink(models.Model):
    """
    A topic of a Notes module's own syllabus covers a section of the general syllabus (content/syllabus_links.py):
    the notes topic then shows that section's PYQs, and reading it counts towards the general progress.
    Suggested from the titles; an editor confirms, rejects or adds links in Manage.
    """

    class State(models.TextChoices):
        SUGGESTED = "suggested", "Suggested"
        CONFIRMED = "confirmed", "Confirmed"
        REJECTED = "rejected", "Rejected"

    notes_mt = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="links_out")
    general_mt = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="links_in")
    score = models.FloatField(default=0)
    status = models.CharField(max_length=10, choices=State.choices, default=State.SUGGESTED)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["notes_mt", "general_mt"], name="uniq_syllabus_link")]
        indexes = [models.Index(fields=["notes_mt", "status"]), models.Index(fields=["general_mt", "status"])]


def live_links(qs):
    """The links in use: confirmed ones, and strong suggestions an editor has not yet looked at."""
    from .syllabus_links import STRONG

    return qs.filter(models.Q(status="confirmed") | models.Q(status="suggested", score__gte=STRONG))


class Attempt(models.Model):
    """One answer a student chose to a Prelims question."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attempts")
    question = models.ForeignKey("Question", on_delete=models.CASCADE, related_name="attempts")
    chosen = models.CharField(max_length=1)
    correct = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "question"]), models.Index(fields=["user", "-created_at"])]


class Bookmark(models.Model):
    """A question a student kept to come back to."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bookmarks")
    question = models.ForeignKey("Question", on_delete=models.CASCADE, related_name="bookmarks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "question"], name="uniq_bookmark")]


class AnswerDraft(models.Model):
    """A student's own answer to a Mains question: kept as a draft, with their self-assessment (1–5)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="answer_drafts")
    question = models.ForeignKey("Question", on_delete=models.CASCADE, related_name="answer_drafts")
    text = models.TextField(blank=True)
    words = models.PositiveIntegerField(default=0)
    self_score = models.PositiveSmallIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "question"], name="uniq_answer_draft")]


class TopicBookmark(models.Model):
    """A topic a student kept to come back to (its notes)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="topic_bookmarks")
    micro_theme = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="bookmarks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "micro_theme"], name="uniq_topic_bookmark")]


class Activity(models.Model):
    """The last time a student opened a section's notes (for "Continue where you left off")."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="activity")
    track = models.ForeignKey(Track, on_delete=models.CASCADE, related_name="+")
    micro_theme = models.ForeignKey(MicroTheme, on_delete=models.CASCADE, related_name="+")
    note_kind = models.CharField(max_length=16, blank=True)
    seen_at = models.DateTimeField(auto_now=True)
    position = models.FloatField(default=0)  # how far down the notes the student had read (0 to 1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "micro_theme"], name="uniq_activity")]
        indexes = [models.Index(fields=["user", "track", "-seen_at"])]


# ─────────────────────────────── PYQs ────────────────────────────────


class Tag(models.Model):
    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=70, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


def question_search_vector():
    return (
        SearchVector("text", weight="A", config=SEARCH_CONFIG)
        + SearchVector("keywords", weight="B", config=SEARCH_CONFIG)
        + SearchVector("option_a", "option_b", "option_c", "option_d", weight="C", config=SEARCH_CONFIG)
        + SearchVector("explanation", "model_answer_text", weight="D", config=SEARCH_CONFIG)
    )


def prelims_option_errors(a, b, c, d, correct):
    """
    A prelims question has four options and the letter of the right one, or is answer-only:
    the answer in option A and B–D left empty (a previous-year question recorded without its
    distractors). Returns {field: message}.
    """
    opts = {"option_a": a, "option_b": b, "option_c": c, "option_d": d}
    filled = {f for f, v in opts.items() if (v or "").strip()}
    errors = {}
    if filled == {"option_a"}:
        if correct != "A":
            errors["correct_option"] = "An answer-only question keeps its answer in option A."
        return errors
    for f in opts:
        if f not in filled:
            errors[f] = "Required — or leave B, C and D all empty for an answer-only question."
    if correct not in ("A", "B", "C", "D", "N"):
        errors["correct_option"] = "Choose A, B, C, D or None of the options."
    return errors


class QuestionQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self if is_admin(user) else self.filter(status=P, track__commission__status=P)

    def update_search_vectors(self):
        return self.update(search_vector=question_search_vector())


class Question(TimeStamped):
    """
    A previous-year question. Prelims rows use the option/answer fields; Mains
    rows use directive/marks/model_answer.

    (track, stage, year, paper_label, question_no) is the natural key used by the
    bulk importer — re-importing a sheet updates rows instead of duplicating them.
    """

    class Option(models.TextChoices):
        A = "A", "A"
        B = "B", "B"
        C = "C", "C"
        D = "D", "D"
        NONE = "N", "None of the options"  # a PYQ whose official wording leaves no option correct

    track = models.ForeignKey(Track, on_delete=models.CASCADE, related_name="questions")
    stage = models.CharField(max_length=10, choices=Stage.choices)
    year = models.PositiveSmallIntegerField()
    paper_label = models.CharField(max_length=80)
    question_no = models.PositiveIntegerField()
    micro_theme = models.ForeignKey(
        MicroTheme, null=True, blank=True, on_delete=models.SET_NULL, related_name="questions"
    )
    text = models.TextField()

    option_a = models.TextField(blank=True)
    option_b = models.TextField(blank=True)
    option_c = models.TextField(blank=True)
    option_d = models.TextField(blank=True)
    correct_option = models.CharField(max_length=1, choices=Option.choices, blank=True)
    explanation = models.TextField(blank=True)

    directive = models.CharField(max_length=40, blank=True)
    marks = models.PositiveSmallIntegerField(null=True, blank=True)
    model_answer = models.JSONField(default=dict, blank=True)
    model_answer_text = models.TextField(blank=True, editable=False)

    keywords = models.CharField(max_length=400, blank=True)
    tags = models.ManyToManyField(Tag, blank=True, related_name="questions")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    search_vector = SearchVectorField(null=True, editable=False)

    objects = QuestionQuerySet.as_manager()

    class Meta:
        ordering = ["-year", "paper_label", "question_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["track", "stage", "year", "paper_label", "question_no"], name="uniq_question_natural_key"
            ),
        ]
        indexes = [
            models.Index(fields=["track", "stage", "status", "year"]),
            models.Index(fields=["micro_theme"]),
            GinIndex(fields=["search_vector"]),
        ]

    def clean(self):
        errors = {}
        if self.stage == Stage.PRELIMS:
            errors.update(prelims_option_errors(self.option_a, self.option_b, self.option_c, self.option_d, self.correct_option))
        if self.micro_theme_id and self.micro_theme.track_id != self.track_id:
            errors["micro_theme"] = "Micro-theme belongs to a different exam track."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        from .richtext import doc_to_text

        self.model_answer_text = doc_to_text(self.model_answer)
        super().save(*args, **kwargs)
        Question.objects.filter(pk=self.pk).update_search_vectors()


# ──────────────────────────── Materials ──────────────────────────────


def material_upload_to(instance, filename):
    ext = Path(filename).suffix.lower()
    return f"private/materials/{instance.track_id}/{uuid.uuid4().hex}{ext}"


class MaterialQuerySet(models.QuerySet):
    def visible_to(self, user):
        if is_admin(user):
            return self
        return self.filter(status=P, track__commission__status=P).exclude(category__in=admin_only_kinds())


class StudyMaterial(TimeStamped):
    track = models.ForeignKey(Track, on_delete=models.CASCADE, related_name="materials")
    category = models.CharField(max_length=16, choices=MaterialCategory.choices, db_index=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    file = models.FileField(upload_to=material_upload_to, max_length=255)
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120, blank=True)
    size_bytes = models.PositiveBigIntegerField(default=0)
    # Optional mapping to any one level of the syllabus (most specific wins).
    paper = models.ForeignKey(Paper, null=True, blank=True, on_delete=models.SET_NULL, related_name="materials")
    subject = models.ForeignKey(Subject, null=True, blank=True, on_delete=models.SET_NULL, related_name="materials")
    topic = models.ForeignKey(Topic, null=True, blank=True, on_delete=models.SET_NULL, related_name="materials")
    micro_theme = models.ForeignKey(
        MicroTheme, null=True, blank=True, on_delete=models.SET_NULL, related_name="materials"
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    objects = MaterialQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["track", "category", "status"])]

    def __str__(self):
        return self.title
