from content.models import SiteSettings


def open_detailed_notes():
    """Detailed Notes are kept to admins on the site (migration 0032); tests about reading them as a student open them."""
    s = SiteSettings.load()
    s.note_kinds = {k: {kk: vv for kk, vv in (v or {}).items() if kk != "admin_only"} for k, v in (s.note_kinds or {}).items()}
    s.save()
