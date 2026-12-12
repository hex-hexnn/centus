from django.contrib import admin

from .models import (
    BudgetLimit,
    CachedRecommendation,
    Category,
    Receipt,
    Subscription,
    Transaction,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "type", "user")
    list_filter = ("type",)
    search_fields = ("name", "user__username")


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "category", "amount", "description")
    list_filter = ("category__type", "date")
    search_fields = ("description", "category__name", "user__username")
    date_hierarchy = "date"


@admin.register(BudgetLimit)
class BudgetLimitAdmin(admin.ModelAdmin):
    list_display = ("month", "user", "category", "limit_amount")
    list_filter = ("month",)
    search_fields = ("category__name", "user__username")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "amount", "billing_cycle", "payment_day", "is_active")
    list_filter = ("is_active", "billing_cycle")
    search_fields = ("name", "user__username")


@admin.register(Receipt)
class ReceiptAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "user",
        "suggested_description",
        "suggested_amount",
        "suggested_category",
        "is_processed",
        "uploaded_at",
    )
    list_filter = ("is_processed", "uploaded_at")
    search_fields = ("suggested_description", "extracted_text", "user__username")


@admin.register(CachedRecommendation)
class CachedRecommendationAdmin(admin.ModelAdmin):
    list_display = ("user", "month", "model_name", "updated_at")
    list_filter = ("month", "model_name")
    search_fields = ("user__username",)
