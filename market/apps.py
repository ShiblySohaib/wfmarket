import os
import sys

from django.apps import AppConfig, apps


class MarketConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "market"

    def ready(self):
        if "runserver" not in sys.argv:
            return
        # With the autoreloader on, only its child process serves requests.
        if os.environ.get("RUN_MAIN") != "true" and "--noreload" not in sys.argv:
            return

        from threading import Thread

        def start():
            apps.ready_event.wait()
            from .services import manager
            manager.start()

        Thread(target=start, daemon=True).start()
