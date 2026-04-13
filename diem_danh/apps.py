from django.apps import AppConfig


class DiemDanhConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = 'diem_danh'

    def ready(self):
        import diem_danh.signals  # noqa: F401
