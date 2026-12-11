from django.db import models
from django.contrib.auth.models import User  # Do przypisywania danych do użytkownika
from django.db.models.functions import Lower, Trim


class Category(models.Model):
    TYPE_CHOICES = (
        ('INCOME', 'Dochód'),
        ('EXPENSE', 'Wydatek'),
    )
    name = models.CharField(max_length=100, verbose_name="Nazwa kategorii")
    type = models.CharField(max_length=7, choices=TYPE_CHOICES, default='EXPENSE')

    user = models.ForeignKey(
    User,
    on_delete=models.CASCADE,
    )

    class Meta:
        verbose_name = "Kategoria"
        verbose_name_plural = "Kategorie"

        constraints = [
                        models.CheckConstraint(
                            check=(
                                models.Q(type="INCOME") |
                                models.Q(type="EXPENSE")
                            ),
                            name="dopuszczalne_typy"
                        ),
                        models.UniqueConstraint(
                            models.F("user"),
                            Lower(Trim("name")),
                             models.F("type"),
                            name="indekso_kat"
                        )

                    ]

    def __str__(self):
        return f"{self.name} ({self.get_type_display()})"


class Transaction(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)  # Każdy widzi tylko swoje finanse
    category = models.ForeignKey(Category, on_delete=models.RESTRICT, null=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Kwota")
    description = models.TextField(blank=True, verbose_name="Opis")
    date = models.DateField(verbose_name="Data transakcji")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date']  # Najnowsze na górze
        verbose_name = "Transakcja"
        verbose_name_plural = "Transakcje"

        constraints = [
                    models.CheckConstraint(

                        check=(
                            models.Q(amount__gt=0)
                        ),
                        name="wieksze_od_zera"
                    )
                ]

        indexes = [
            models.Index(
                fields=["user", "date"],
                name="index_trans_finans"
            )
        ]



    def __str__(self):
        return f"{self.amount} PLN - {self.category.name}"


class BudgetLimit(models.Model):
    """Limit wydatków na daną kategorię w danym miesiącu"""
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    category = models.ForeignKey(Category, on_delete=models.RESTRICT)
    limit_amount = models.DecimalField(max_digits=10, decimal_places=2)
    month = models.DateField(help_text="Wybierz pierwszy dzień miesiąca, którego dotyczy limit")

    class Meta:
        unique_together = ('user', 'category', 'month')  # Unikalny limit dla usera/kategorii/miesiąca

        constraints =  [
            models.CheckConstraint(
                check=(
                    models.Q(limit_amount__gt=0)
                ),
                name="limit_wiekszy_od_zera"
            )
        ]


    def __str__(self):
        return f"Limit {self.category.name}: {self.limit_amount}"



class Subscription(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    name = models.CharField(max_length=100, verbose_name="Nazwa subskrypcji")
    amount = models.DecimalField(max_digits=10, decimal_places=2, verbose_name="Kwota")
    # Dzień miesiąca, w którym pobierana jest opłata (np. 10-go każdego miesiąca)
    payment_day = models.PositiveIntegerField(verbose_name="Dzień płatności (1-31)")


    class Meta:
        constraints = [
            models.CheckConstraint(
                check=
                    models.Q(amount__gt=0),
                    name="sub_wiekszy_od_zera"
                ),
                models.CheckConstraint(
                check=
                    models.Q(payment_day__range=(1, 31)),
                    name="poprawny_dzien"
                )

        ]

    def __str__(self):
        return f"{self.name} ({self.amount} zł)"
