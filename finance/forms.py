from datetime import date
from decimal import Decimal

from django import forms
from PIL import Image, UnidentifiedImageError

from .models import BudgetLimit, Category, Receipt, Subscription, Transaction


class TransactionForm(forms.ModelForm):
    date = forms.DateField(
        label="Data transakcji",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )

    class Meta:
        model = Transaction
        fields = ["category", "amount", "date", "description"]
        widgets = {
            "amount": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
            "description": forms.Textarea(
                attrs={
                    "rows": 2,
                    "placeholder": "Opcjonalny opis, np. Biedronka — zakupy spożywcze",
                }
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.instance.user = user
        self.fields["category"].queryset = Category.objects.filter(user=user).order_by("type", "name")
        if not self.instance.pk and not self.initial.get("date"):
            self.initial["date"] = date.today()


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "type"]
        labels = {
            "name": "Nazwa kategorii",
            "type": "Rodzaj (Dochód / Wydatek)",
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user or getattr(self.instance, "user", None)
        if self.user:
            self.instance.user = self.user
        if self.instance.pk is not None and (
            Transaction.objects.filter(category=self.instance).exists()
            or BudgetLimit.objects.filter(category=self.instance).exists()
        ):
            self.fields["type"].disabled = True
            self.fields["type"].help_text = "Nie można zmienić typu kategorii, która posiada przypisane operacje lub limity."

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("Nazwa kategorii nie może być pusta.")
        return name

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get("name")
        cat_type = cleaned.get("type") or self.instance.type
        if self.user and name and cat_type:
            dup_qs = Category.objects.filter(
                user=self.user,
                type=cat_type,
                name__iexact=name.strip(),
            )
            if self.instance.pk:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                self.add_error("name", "Kategoria o takiej nazwie i rodzaju już istnieje.")
        return cleaned


class SubscriptionForm(forms.ModelForm):
    start_date = forms.DateField(
        label="Data rozpoczęcia (opcjonalnie)",
        required=False,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    end_date = forms.DateField(
        label="Data zakończenia (opcjonalnie)",
        required=False,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    class Meta:
        model = Subscription
        fields = [
            "name",
            "amount",
            "payment_day",
            "billing_cycle",
            "category",
            "is_active",
            "start_date",
            "end_date",
        ]
        widgets = {
            "amount": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
            "payment_day": forms.NumberInput(attrs={"min": 1, "max": 31}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.instance.user = user
        self.fields["category"].queryset = Category.objects.filter(
            user=user, type="EXPENSE"
        ).order_by("name")


class BudgetLimitForm(forms.ModelForm):
    month = forms.DateField(
        label="Miesiąc limitu",
        input_formats=["%Y-%m", "%Y-%m-%d"],
        widget=forms.DateInput(
            format="%Y-%m",
            attrs={"type": "month", "class": "form-control"},
        ),
        help_text="Wybierz miesiąc, którego dotyczy limit wydatków.",
    )

    class Meta:
        model = BudgetLimit
        fields = ["category", "limit_amount", "month"]
        widgets = {
            "category": forms.Select(attrs={"class": "form-select"}),
            "limit_amount": forms.NumberInput(
                attrs={"class": "form-control", "min": "0.01", "step": "0.01"}
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.instance.user = user
        self.fields["category"].queryset = Category.objects.filter(
            type="EXPENSE", user=user
        ).order_by("name")
        if self.instance and self.instance.pk and self.instance.month:
            self.initial["month"] = self.instance.month.replace(day=1)
        elif not self.initial.get("month"):
            self.initial["month"] = date.today().replace(day=1)

    def clean_month(self):
        m = self.cleaned_data["month"]
        return date(m.year, m.month, 1)

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get("category")
        month = cleaned.get("month")
        if self.user and category and month:
            dup_qs = BudgetLimit.objects.filter(
                user=self.user,
                category=category,
                month=month,
            )
            if self.instance.pk:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                self.add_error(
                    "month",
                    "Limit dla wybranej kategorii w tym miesiącu już istnieje. Edytuj istniejący wpis.",
                )
        return cleaned


class ReceiptForm(forms.ModelForm):
    MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

    class Meta:
        model = Receipt
        fields = ["image"]
        labels = {
            "image": "Zdjęcie paragonu (JPG, PNG, WEBP — maks. 10 MB)",
        }

    def clean_image(self):
        uploaded = self.cleaned_data.get("image")
        if not uploaded:
            raise forms.ValidationError("Wybierz plik ze zdjęciem paragonu.")
        if uploaded.size > self.MAX_UPLOAD_BYTES:
            raise forms.ValidationError("Plik jest zbyt duży. Maksymalny rozmiar zdjęcia to 10 MB.")
        try:
            img = Image.open(uploaded)
            img.verify()
            uploaded.seek(0)
        except (UnidentifiedImageError, OSError, ValueError):
            raise forms.ValidationError("Przesłany plik nie jest prawidłowym obrazem.")
        return uploaded


class ReceiptBookForm(forms.Form):
    """Formularz weryfikacji i księgowania paragonu jako wydatku użytkownika."""

    receipt_id = forms.IntegerField(widget=forms.HiddenInput())
    description = forms.CharField(
        max_length=255,
        label="Opis wydatku",
        required=True,
    )
    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        label="Kwota (PLN)",
    )
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(),
        label="Kategoria wydatku",
    )
    date = forms.DateField(
        input_formats=["%Y-%m-%d"],
        label="Data zakupu",
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(
            user=user, type="EXPENSE"
        ).order_by("name")
