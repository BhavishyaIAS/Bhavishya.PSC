"""
The Prelims PDF books (content/data/books/): Geography and History & Culture, shown as they are - page by page, with
their own contents - in Notes/Material → Prelims Notes. Each is stored once in the private materials area (served only
through short-lived signed links, like every study material) and added, published, to the Prelims materials of every
APPSC, UPSC and TSPSC / TGPSC exam. Re-running changes nothing: a book an exam already has is skipped.
"""

from pathlib import Path

from django.core.files import File
from django.core.files.storage import default_storage
from django.db import migrations
from django.db.models import Q

BOOKS = Path(__file__).resolve().parent.parent / "data" / "books"
LIST = [
    ("history-culture-prelims.pdf", "History & Culture", "APPSC Group-I & II Prelims · Ancient, Medieval and Modern India, Art & Culture"),
    ("geography-prelims.pdf", "Geography", "UPSC & APPSC Prelims · World, India and Andhra Pradesh"),
]
COMMISSIONS = ["appsc", "upsc", "tgpsc", "tspsc"]


def add_books(apps, schema_editor):
    Track, StudyMaterial = apps.get_model("content", "Track"), apps.get_model("content", "StudyMaterial")
    tracks = list(
        Track.objects.select_related("commission", "group").filter(
            Q(commission__slug__in=COMMISSIONS) | Q(commission__short_name__in=[c.upper() for c in COMMISSIONS])
        )
    )
    added = []
    for filename, title, description in LIST:
        src = BOOKS / filename
        stored = f"private/materials/books/{filename}"
        if not default_storage.exists(stored):
            with src.open("rb") as fh:
                stored = default_storage.save(stored, File(fh, name=filename))
        for t in tracks:
            if StudyMaterial.objects.filter(track=t, category="prelims", original_filename=filename).exists():
                continue
            StudyMaterial.objects.create(
                track=t, category="prelims", title=title, description=description, file=stored,
                original_filename=filename, content_type="application/pdf", size_bytes=src.stat().st_size,
                status="published",
            )
            added.append(f"{t.commission.slug}/{t.group.slug}: {title}")
    print(f"\n  Prelims PDF books added: {added or 'none (already there)'}")


class Migration(migrations.Migration):
    dependencies = [("content", "0030_detailed_notes_label")]
    operations = [migrations.RunPython(add_books, migrations.RunPython.noop)]
