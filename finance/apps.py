import sys

import django
from django.apps import AppConfig


class FinanceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "finance"
    verbose_name = "Finanse domowe"

    def ready(self):
        # Kompatybilność Django 5.0.x z Pythonem 3.14+ (naprawa upstream buga BaseContext.__copy__)
        if sys.version_info >= (3, 14) and django.VERSION < (5, 1):
            from django.template.context import BaseContext

            def _py314_base_context_copy(ctx):
                duplicate = ctx.__class__.__new__(ctx.__class__)
                duplicate.__dict__ = ctx.__dict__.copy()
                duplicate.dicts = ctx.dicts[:]
                return duplicate

            BaseContext.__copy__ = _py314_base_context_copy
