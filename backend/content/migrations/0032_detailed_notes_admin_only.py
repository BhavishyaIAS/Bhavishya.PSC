"""Detailed Notes are kept to admins for now (Manage → Site settings can open them to students again)."""

from django.db import migrations


def admins_only(apps, schema_editor):
    SiteSettings = apps.get_model("content", "SiteSettings")
    settings, _ = SiteSettings.objects.get_or_create(pk=1)
    kinds = dict(settings.note_kinds or {})
    kinds["comprehensive"] = {**(kinds.get("comprehensive") or {}), "admin_only": True}
    settings.note_kinds = kinds
    settings.save(update_fields=["note_kinds"])
    print("\n  Detailed Notes: admins only")


def open_again(apps, schema_editor):
    SiteSettings = apps.get_model("content", "SiteSettings")
    settings = SiteSettings.objects.filter(pk=1).first()
    if settings and isinstance((settings.note_kinds or {}).get("comprehensive"), dict):
        settings.note_kinds["comprehensive"].pop("admin_only", None)
        settings.save(update_fields=["note_kinds"])


class Migration(migrations.Migration):
    dependencies = [("content", "0031_prelims_pdf_books")]
    operations = [migrations.RunPython(admins_only, open_again)]
