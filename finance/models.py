import calendar as calendar_module
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower, Trim
from django.utils import timezone


DEFAULT_USER_CATEGORIES = [
    ("Jedzenie i zakupy", "EXPENSE"),
    ("Mieszkanie i rachunki", "EXPENSE"),
    ("Transport", "EXPENSE"),
    ("Zdrowie i apteka", "EXPENSE"),
    ("Rozrywka i subskrypcje", "EXPENSE"),
    ("Inne wydatki", "EXPENSE"),
    ("Wynagrodzenie", "INCOME"),
    ("Inne wpływy", "INCOME"),
]


def ensure_default_categories(user: User) -> None:
    """Tworzy zestaw domyślnych kategorii dla nowego użytkownika, jeśli nie ma jeszcze żadnej."""
    if not user or not user.pk:
        return
    if Category.objects.filter(user=user).exists():
        return
    Category.objects.bulk_create(
        [Category(user=user, name=name, type=cat_type) for name, cat_type in DEFAULT_USER_CATEGORIES]
    )


class Category(models.Model):
    TYPE_CHOICES = (
        ("INCOME", "Dochód"),
        ("EXPENSE", "Wydatek"),
    )
    name = models.CharField(max_length=100, verbose_name="Nazwa kategorii")
    type = models.CharField(max_length=7, choices=TYPE_CHOICES, default="EXPENSE", verbose_name="Typ")
    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Użytkownik")

    class Meta:
        verbose_name = "Kategoria"
        verbose_name_plural = "Kategorie"
        ordering = ["type", "name"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(type="INCOME") | models.Q(type="EXPENSE"),
                name="dopuszczalne_typy",
                violation_error_message="Typ kategorii musi mieć wartość Dochód lub Wydatek.",
            ),
            models.UniqueConstraint(
                models.F("user"),
                Lower(Trim("name")),
                models.F("type"),
                name="indekso_kat",
                violation_error_message="Kategoria o tej nazwie i typie już istnieje.",
            ),
        ]

    def clean(self):
        super().clean()
        if self.name:
            self.name = self.name.strip()

    def __str__(self):
        return f"{self.name} ({self.get_type_display()})"


class Transaction(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Użytkownik")
    category = models.ForeignKey(Category, on_delete=models.RESTRICT, verbose_name="Kategoria")
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"), message="Kwota musi wynosić co najmniej 0,01 PLN.")],
        verbose_name="Kwota",
    )
    description = models.TextField(blank=True, verbose_name="Opis")
    date = models.DateField(verbose_name="Data transakcji")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name = "Transakcja"
        verbose_name_plural = "Transakcje"
        constraints = [
            models.CheckConstraint(
                check=models.Q(amount__gt=0),
                name="wieksze_od_zera",
                violation_error_message="Kwota transakcji musi być większa od zera.",
            )
        ]
        indexes = [
            models.Index(
                fields=["user", "date"],
                name="index_trans_finans",
            )
        ]

    def clean(self):
        super().clean()
        if self.category_id and self.user_id and self.category.user_id != self.user_id:
            raise ValidationError({"category": "Wybrana kategoria nie należy do Twojego konta."})

    def __str__(self):
        cat_name = self.category.name if self.category_id else "Bez kategorii"
        return f"{self.amount} PLN - {cat_name}"


class BudgetLimit(models.Model):
    """Limit wydatków na daną kategorię w danym miesiącu."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Użytkownik")
    category = models.ForeignKey(Category, on_delete=models.RESTRICT, verbose_name="Kategoria")
    limit_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"), message="Kwota limitu musi wynosić co najmniej 0,01 PLN.")],
        verbose_name="Kwota limitu",
    )
    month = models.DateField(
        verbose_name="Miesiąc",
        help_text="Wybierz pierwszy dzień miesiąca, którego dotyczy limit",
    )

    class Meta:
        verbose_name = "Limit budżetowy"
        verbose_name_plural = "Limity budżetowe"
        ordering = ["-month", "category__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "category", "month"],
                name="unikalny_limit_miesieczny",
                violation_error_message="Limit dla tej kategorii w wybranym miesiącu już istnieje.",
            ),
            models.CheckConstraint(
                check=models.Q(limit_amount__gt=0),
                name="limit_wiekszy_od_zera",
                violation_error_message="Kwota limitu musi być większa od zera.",
            ),
        ]

    def clean(self):
        super().clean()
        if self.month:
            self.month = date(self.month.year, self.month.month, 1)
        if self.category_id:
            if self.user_id and self.category.user_id != self.user_id:
                raise ValidationError({"category": "Wybrana kategoria nie należy do Twojego konta."})
            if self.category.type != "EXPENSE":
                raise ValidationError({"category": "Limity budżetowe można ustawiać tylko dla kategorii wydatków."})

    def save(self, *args, **kwargs):
        if self.month:
            self.month = date(self.month.year, self.month.month, 1)
        super().save(*args, **kwargs)

    def __str__(self):
        cat_name = self.category.name if self.category_id else "?"
        return f"Limit {cat_name} ({self.month:%Y-%m}): {self.limit_amount} PLN"


class Subscription(models.Model):
    BILLING_CHOICES = (
        ("MONTHLY", "Miesięcznie"),
        ("YEARLY", "Rocznie"),
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Użytkownik")
    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Kategoria (opcjonalnie)",
    )
    name = models.CharField(max_length=100, verbose_name="Nazwa subskrypcji")
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"), message="Kwota subskrypcji musi wynosić co najmniej 0,01 PLN.")],
        verbose_name="Kwota",
    )
    payment_day = models.PositiveIntegerField(
        validators=[
            MinValueValidator(1, message="Dzień płatności musi być z zakresu 1–31."),
            MaxValueValidator(31, message="Dzień płatności musi być z zakresu 1–31."),
        ],
        verbose_name="Dzień płatności (1-31)",
    )
    billing_cycle = models.CharField(
        max_length=10,
        choices=BILLING_CHOICES,
        default="MONTHLY",
        verbose_name="Cykl rozliczeniowy",
    )
    is_active = models.BooleanField(default=True, verbose_name="Aktywna")
    start_date = models.DateField(null=True, blank=True, verbose_name="Data rozpoczęcia")
    end_date = models.DateField(null=True, blank=True, verbose_name="Data zakończenia")
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Subskrypcja"
        verbose_name_plural = "Subskrypcje"
        ordering = ["-is_active", "payment_day", "name"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(amount__gt=0),
                name="sub_wiekszy_od_zera",
                violation_error_message="Kwota subskrypcji musi być większa od zera.",
            ),
            models.CheckConstraint(
                check=models.Q(payment_day__range=(1, 31)),
                name="poprawny_dzien",
                violation_error_message="Dzień płatności musi mieścić się w przedziale 1–31.",
            ),
        ]

    def clean(self):
        super().clean()
        if self.category_id:
            if self.user_id and self.category.user_id != self.user_id:
                raise ValidationError({"category": "Wybrana kategoria nie należy do Twojego konta."})
            if self.category.type != "EXPENSE":
                raise ValidationError({"category": "Subskrypcja może być przypisana wyłącznie do kategorii wydatków."})
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "Data zakończenia nie może być wcześniejsza niż data rozpoczęcia."})

    def effective_day_in_month(self, year: int, month: int) -> int:
        max_days = calendar_module.monthrange(year, month)[1]
        return min(self.payment_day, max_days)

    def is_due_in_month(self, year: int, month: int) -> bool:
        if not self.is_active:
            return False
        eff_day = self.effective_day_in_month(year, month)
        occurrence = date(year, month, eff_day)
        if self.start_date and occurrence < self.start_date:
            return False
        if self.end_date and occurrence > self.end_date:
            return False
        if self.billing_cycle == "YEARLY" and self.start_date and self.start_date.month != month:
            return False
        return True

    @property
    def monthly_equivalent(self) -> Decimal:
        if self.billing_cycle == "YEARLY":
            return (self.amount / Decimal("12")).quantize(Decimal("0.01"))
        return self.amount

    def __str__(self):
        return f"{self.name} ({self.amount} PLN)"


class Receipt(models.Model):
    """Paragon wgrany przez użytkownika do analizy multimodalnej OCR przez Gemini AI."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Użytkownik")
    image = models.ImageField(upload_to="receipts/%Y/%m/", verbose_name="Zdjęcie paragonu")
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="Data wgrania")
    extracted_text = models.TextField(blank=True, default="", verbose_name="Odczytany tekst")
    suggested_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="Sugerowana kwota",
    )
    suggested_date = models.DateField(null=True, blank=True, verbose_name="Sugerowana data")
    suggested_description = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name="Sugerowany opis",
    )
    suggested_category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Sugerowana kategoria",
    )
    ai_justification = models.TextField(blank=True, default="", verbose_name="Uzasadnienie AI")
    is_processed = models.BooleanField(default=False, verbose_name="Przeanalizowany przez AI")

    class Meta:
        verbose_name = "Paragon"
        verbose_name_plural = "Paragony"
        ordering = ["-uploaded_at"]

    def delete(self, *args, **kwargs):
        storage = self.image.storage if self.image else None
        image_name = self.image.name if self.image else None
        super().delete(*args, **kwargs)
        if storage and image_name:
            try:
                storage.delete(image_name)
            except OSError:
                pass

    def __str__(self):
        desc = self.suggested_description or f"Paragon #{self.pk}"
        return f"{desc} ({self.uploaded_at:%Y-%m-%d %H:%M})"


class CachedRecommendation(models.Model):
    """Cache wygenerowanych przez AI rekomendacji dla użytkownika i miesiąca."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name="Użytkownik")
    month = models.DateField(verbose_name="Analizowany miesiąc")
    snapshot_hash = models.CharField(max_length=64, verbose_name="Hash stanu finansów")
    payload = models.JSONField(default=list, verbose_name="Dane rekomendacji")
    model_name = models.CharField(max_length=64, blank=True, default="", verbose_name="Model AI")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Cache rekomendacji AI"
        verbose_name_plural = "Cache rekomendacji AI"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "month"],
                name="unikalny_cache_rekomendacji",
            )
        ]

    def __str__(self):
        return f"Rekomendacje AI: {self.user.username} ({self.month:%Y-%m})"
