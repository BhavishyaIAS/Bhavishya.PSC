"""
The Geography of Andhra Pradesh notes book (content/data/books/ap-geography-prelims.pdf, made from the Word file as it
is, its headings as the contents) in Notes/Material → Prelims Notes of every APPSC exam, read page by page like the
other books. Stored once in the private materials area; re-running changes nothing.
"""

from pathlib import Path

from django.core.files import File
from django.core.files.storage import default_storage
from django.db import migrations

FILE = Path(__file__).resolve().parent.parent / "data" / "books" / "ap-geography-prelims.pdf"
TITLE = "Geography of Andhra Pradesh"
DESCRIPTION = "APPSC Prelims · Physical features and resources, economic, social, and fauna & floral geography of AP"


def add_book(apps, schema_editor):
    Track, StudyMaterial = apps.get_model("content", "Track"), apps.get_model("content", "StudyMaterial")
    tracks = list(Track.objects.select_related("commission", "group").filter(commission__slug="appsc"))
    added = []
    if tracks:
        stored = f"private/materials/books/{FILE.name}"
        if not default_storage.exists(stored):
            with FILE.open("rb") as fh:
                stored = default_storage.save(stored, File(fh, name=FILE.name))
        for t in tracks:
            if StudyMaterial.objects.filter(track=t, category="prelims", original_filename=FILE.name).exists():
                continue
            StudyMaterial.objects.create(
                track=t, category="prelims", title=TITLE, description=DESCRIPTION, file=stored,
                original_filename=FILE.name, content_type="application/pdf", size_bytes=FILE.stat().st_size,
                status="published",
            )
            added.append(f"{t.commission.slug}/{t.group.slug}")
    print(f"\n  {TITLE} added: {added or 'none (already there)'}")


class Migration(migrations.Migration):
    dependencies = [("content", "0032_detailed_notes_admin_only")]
    operations = [migrations.RunPython(add_book, migrations.RunPython.noop)]
