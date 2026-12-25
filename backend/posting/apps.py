from django.apps import AppConfig


class PostingConfig(AppConfig):
    name = "posting"
    verbose_name = "Posting: the GL and the stock ledger"

    def ready(self):
        from posting import (  # noqa: F401  (register attachment, lock, reset hooks)
            contra,
            journal,
            locks,
            reset,
        )
