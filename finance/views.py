import calendar as calendar_module
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.db.models.deletion import RestrictedError
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from finance.ai_service import get_gemini_api_key, process_and_categorize_receipt
from finance.forms import (
    BudgetLimitForm,
    CategoryForm,
    ReceiptBookForm,
    ReceiptForm,
    SubscriptionForm,
    TransactionForm,
)
from finance.models import (
    BudgetLimit,
    Category,
    Receipt,
    Subscription,
    Transaction,
    ensure_default_categories,
)
from finance.recommendations import get_recommendations_bundle

POLISH_MONTHS = [
    "",
    "Styczeń",
    "Luty",
    "Marzec",
    "Kwiecień",
    "Maj",
    "Czerwiec",
    "Lipiec",
    "Sierpień",
    "Wrzesień",
    "Październik",
    "Listopad",
    "Grudzień",
]


def _parse_month_param(month_str: str | None) -> date | None:
    """Bezpiecznie parsuje ciąg YYYY-MM lub YYYY-MM-DD do pierwszego dnia miesiąca."""
    if not month_str:
        return None
    cleaned = month_str.strip()
    try:
        normalized = f"{cleaned}-01" if len(cleaned) == 7 else cleaned
        parsed = date.fromisoformat(normalized)
        return date(parsed.year, parsed.month, 1)
    except ValueError:
        return None


@login_required
def transaction_list(request):
    base_qs = (
        Transaction.objects.filter(user=request.user)
        .select_related("category")
        .order_by("-date", "-id")
    )

    month_param = (request.GET.get("month") or "").strip()
    selected_month = _parse_month_param(month_param)
    category_param = (request.GET.get("category") or "").strip()
    type_param = (request.GET.get("type") or "").strip().upper()
    search_query = (request.GET.get("q") or "").strip()

    filtered_qs = base_qs
    if selected_month:
        next_m = (selected_month + timedelta(days=32)).replace(day=1)
        filtered_qs = filtered_qs.filter(date__gte=selected_month, date__lt=next_m)
    if category_param.isdigit():
        filtered_qs = filtered_qs.filter(category_id=int(category_param))
    if type_param in ("INCOME", "EXPENSE"):
        filtered_qs = filtered_qs.filter(category__type=type_param)
    if search_query:
        filtered_qs = filtered_qs.filter(
            Q(description__icontains=search_query) | Q(category__name__icontains=search_query)
        )

    total_income = (
        filtered_qs.filter(category__type="INCOME").aggregate(s=Sum("amount"))["s"]
        or Decimal("0")
    )
    total_expense = (
        filtered_qs.filter(category__type="EXPENSE").aggregate(s=Sum("amount"))["s"]
        or Decimal("0")
    )
    balance = total_income - total_expense

    has_data = total_income > 0 or total_expense > 0
    chart_data = None
    if has_data:
        chart_data = {
            "labels": ["Przychody", "Wydatki"],
            "values": [float(total_income), float(total_expense)],
        }

    paginator = Paginator(filtered_qs, 20)
    page_obj = paginator.get_page(request.GET.get("page"))

    user_categories = Category.objects.filter(user=request.user).order_by("type", "name")
    pending_receipts_count = Receipt.objects.filter(user=request.user).count()

    query_params = request.GET.copy()
    query_params.pop("page", None)
    filter_querystring = query_params.urlencode()

    return render(
        request,
        "finance/transaction_list.html",
        {
            "transactions": page_obj,
            "page_obj": page_obj,
            "total_income": total_income,
            "total_expense": total_expense,
            "balance": balance,
            "has_data": has_data,
            "chart_data": chart_data,
            "categories": user_categories,
            "selected_month": selected_month,
            "selected_category": int(category_param) if category_param.isdigit() else None,
            "selected_type": type_param if type_param in ("INCOME", "EXPENSE") else "",
            "search_query": search_query,
            "has_active_filters": bool(selected_month or category_param or type_param or search_query),
            "filter_querystring": filter_querystring,
            "pending_receipts_count": pending_receipts_count,
        },
    )


@login_required
def transaction_create(request):
    has_categories = Category.objects.filter(user=request.user).exists()
    if request.method == "POST":
        form = TransactionForm(request.POST, user=request.user)
        if form.is_valid():
            transaction_obj = form.save(commit=False)
            transaction_obj.user = request.user
            transaction_obj.save()
            messages.success(request, "Transakcja została dodana.")
            return redirect("transaction_list")
    else:
        form = TransactionForm(user=request.user)

    return render(
        request,
        "finance/transaction_form.html",
        {
            "form": form,
            "title": "Dodaj nową transakcję",
            "has_categories": has_categories,
        },
    )


@login_required
def transaction_update(request, pk):
    transaction_obj = get_object_or_404(Transaction, pk=pk, user=request.user)

    if request.method == "POST":
        form = TransactionForm(request.POST, instance=transaction_obj, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Transakcja została zaktualizowana.")
            return redirect("transaction_list")
    else:
        form = TransactionForm(instance=transaction_obj, user=request.user)

    return render(
        request,
        "finance/transaction_form.html",
        {
            "form": form,
            "title": "Edytuj transakcję",
            "has_categories": True,
        },
    )


@login_required
def transaction_delete(request, pk):
    transaction_obj = get_object_or_404(Transaction, pk=pk, user=request.user)

    if request.method == "POST":
        transaction_obj.delete()
        messages.success(request, "Transakcja została usunięta.")
        return redirect("transaction_list")

    return render(
        request,
        "finance/transaction_confirm_delete.html",
        {"transaction": transaction_obj},
    )


def register(request):
    if request.user.is_authenticated:
        return redirect("transaction_list")

    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            ensure_default_categories(user)
            login(request, user)
            messages.success(
                request,
                "Konto zostało utworzone! Dodaliśmy zestaw startowych kategorii, aby ułatwić start.",
            )
            return redirect("transaction_list")
    else:
        form = UserCreationForm()

    return render(request, "registration/register.html", {"form": form})


@login_required
def category_list(request):
    categories = Category.objects.filter(user=request.user).order_by("type", "name")
    return render(request, "finance/category_list.html", {"categories": categories})


@login_required
@require_POST
def category_seed_defaults(request):
    ensure_default_categories(request.user)
    messages.success(request, "Dodano zestaw domyślnych kategorii.")
    return redirect("category_list")


@login_required
def category_create(request):
    if request.method == "POST":
        form = CategoryForm(request.POST, user=request.user)
        if form.is_valid():
            category = form.save(commit=False)
            category.user = request.user
            try:
                with transaction.atomic():
                    category.save()
            except IntegrityError:
                form.add_error(
                    "name",
                    "Nie udało się zapisać kategorii. Taka kategoria już istnieje.",
                )
            else:
                messages.success(request, f"Dodano kategorię „{category.name}”.")
                return redirect("category_list")
    else:
        form = CategoryForm(user=request.user)

    return render(
        request,
        "finance/category_form.html",
        {"form": form, "title": "Dodaj kategorię"},
    )


@login_required
def category_update(request, pk):
    category = get_object_or_404(Category, pk=pk, user=request.user)

    if request.method == "POST":
        form = CategoryForm(request.POST, instance=category, user=request.user)
        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
            except IntegrityError:
                form.add_error(
                    "name",
                    "Nie udało się zapisać kategorii. Taka kategoria już istnieje.",
                )
            else:
                messages.success(request, "Kategoria została zaktualizowana.")
                return redirect("category_list")
    else:
        form = CategoryForm(instance=category, user=request.user)

    return render(
        request,
        "finance/category_form.html",
        {"form": form, "title": "Edytuj kategorię"},
    )


@login_required
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk, user=request.user)

    if request.method == "POST":
        if (
            Transaction.objects.filter(category=category).exists()
            or BudgetLimit.objects.filter(category=category).exists()
        ):
            messages.error(
                request,
                "Nie można usunąć kategorii, która posiada przypisane transakcje lub limity budżetowe.",
            )
            return redirect("category_list")

        try:
            category.delete()
        except RestrictedError:
            messages.error(request, "Nie można usunąć używanej kategorii.")
            return redirect("category_list")

        messages.success(request, "Kategoria została usunięta.")
        return redirect("category_list")

    return render(request, "finance/category_confirm_delete.html", {"category": category})


@login_required
def analysis(request):
    transactions = Transaction.objects.filter(user=request.user)

    expenses = (
        transactions.filter(category__type="EXPENSE")
        .values("category__name")
        .annotate(sum=Sum("amount"))
        .order_by("-sum")
    )

    pie_data = None
    if expenses:
        total_expense = sum(float(item["sum"]) for item in expenses) or 0.0
        pie_data = [
            {
                "label": item["category__name"],
                "value": float(item["sum"]),
                "pct": (float(item["sum"]) / total_expense * 100.0) if total_expense else 0.0,
            }
            for item in expenses
        ]

    monthly_data = (
        transactions.annotate(month=TruncMonth("date"))
        .values("month", "category__type")
        .annotate(total=Sum("amount"))
        .order_by("month")
    )

    bar_data = None
    if monthly_data:
        data_dict = {}
        for item in monthly_data:
            month_str = item["month"].strftime("%Y-%m")
            data_dict.setdefault(month_str, {"INCOME": 0.0, "EXPENSE": 0.0})
            data_dict[month_str][item["category__type"]] = float(item["total"])

        bar_data = [
            {
                "month": m,
                "income": data_dict[m]["INCOME"],
                "expense": data_dict[m]["EXPENSE"],
                "balance": data_dict[m]["INCOME"] - data_dict[m]["EXPENSE"],
            }
            for m in sorted(data_dict.keys())
        ]

    return render(
        request,
        "finance/analysis.html",
        {"pie_data": pie_data, "bar_data": bar_data},
    )


@login_required
def calendar_view(request):
    today = date.today()
    try:
        year = int(request.GET.get("year", today.year))
        month = int(request.GET.get("month", today.month))
        if not (1970 <= year <= 2100 and 1 <= month <= 12):
            raise ValueError
        first = date(year, month, 1)
    except (TypeError, ValueError):
        year, month = today.year, today.month
        first = date(year, month, 1)

    prev_date = (first - timedelta(days=1)).replace(day=1)
    next_date = (first + timedelta(days=32)).replace(day=1)

    open_sub_modal = False
    if request.method == "POST":
        form = SubscriptionForm(request.POST, user=request.user)
        if form.is_valid():
            sub = form.save(commit=False)
            sub.user = request.user
            sub.save()
            messages.success(request, f"Dodano subskrypcję „{sub.name}”.")
            return redirect(f"{reverse('calendar')}?month={month}&year={year}")
        open_sub_modal = True
    else:
        form = SubscriptionForm(user=request.user)

    transactions = Transaction.objects.filter(
        user=request.user,
        date__year=year,
        date__month=month,
    ).select_related("category")

    all_subscriptions = list(
        Subscription.objects.filter(user=request.user)
        .select_related("category")
        .order_by("-is_active", "payment_day", "name")
    )

    days_data: dict[int, list[dict]] = {}
    for trans in transactions:
        days_data.setdefault(trans.date.day, []).append(
            {
                "type": "trans",
                "name": trans.category.name if trans.category_id else "Inne",
                "description": trans.description,
                "amount": trans.amount,
                "is_income": (trans.category.type == "INCOME") if trans.category_id else False,
            }
        )

    monthly_sub_total = Decimal("0")
    for sub in all_subscriptions:
        if sub.is_due_in_month(year, month):
            eff_day = sub.effective_day_in_month(year, month)
            monthly_sub_total += sub.amount
            days_data.setdefault(eff_day, []).append(
                {
                    "type": "sub",
                    "name": sub.name,
                    "description": sub.get_billing_cycle_display(),
                    "amount": sub.amount,
                    "is_income": False,
                }
            )

    raw_cal = calendar_module.monthcalendar(year, month)
    calendar_weeks = [
        [
            {
                "day": day,
                "is_today": (day != 0 and year == today.year and month == today.month and day == today.day),
                "events": days_data.get(day, []) if day != 0 else [],
            }
            for day in week
        ]
        for week in raw_cal
    ]

    context = {
        "calendar_weeks": calendar_weeks,
        "current_year": year,
        "current_month": month,
        "month_name": POLISH_MONTHS[month],
        "prev_month": prev_date.month,
        "prev_year": prev_date.year,
        "next_month": next_date.month,
        "next_year": next_date.year,
        "form": form,
        "open_sub_modal": open_sub_modal,
        "subscriptions": all_subscriptions,
        "monthly_sub_total": monthly_sub_total,
    }
    return render(request, "finance/calendar.html", context)


@login_required
def subscription_update(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    if request.method == "POST":
        form = SubscriptionForm(request.POST, instance=sub, user=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, f"Zaktualizowano subskrypcję „{sub.name}”.")
            return redirect("calendar")
    else:
        form = SubscriptionForm(instance=sub, user=request.user)

    return render(
        request,
        "finance/subscription_form.html",
        {"form": form, "subscription": sub, "title": "Edytuj subskrypcję"},
    )


@login_required
@require_POST
def subscription_toggle(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    sub.is_active = not sub.is_active
    sub.save(update_fields=["is_active", "updated_at"])
    state_label = "aktywowana" if sub.is_active else "wstrzymana"
    messages.info(request, f"Subskrypcja „{sub.name}” została {state_label}.")
    return redirect("calendar")


@login_required
def subscription_delete(request, pk):
    sub = get_object_or_404(Subscription, pk=pk, user=request.user)
    if request.method == "POST":
        name = sub.name
        sub.delete()
        messages.success(request, f"Subskrypcja „{name}” została usunięta.")
        return redirect("calendar")

    return render(request, "finance/subscription_confirm_delete.html", {"subscription": sub})


@login_required
def recommendations_view(request):
    month_str = request.POST.get("month") if request.method == "POST" else request.GET.get("month")
    selected_month = _parse_month_param(month_str)

    force_refresh = request.method == "POST" and request.POST.get("refresh_ai") == "1"

    bundle = get_recommendations_bundle(
        request.user,
        for_month=selected_month,
        force_refresh=force_refresh,
    )

    if force_refresh and bundle.source == "ai_live":
        messages.success(request, "Pomyślnie wygenerowano i zapisano w cache nową analizę AI.")

    context = {
        "recommendations": bundle.items,
        "bundle": bundle,
        "selected_month": selected_month,
    }
    return render(request, "finance/recommendations.html", context)


@login_required
def budget_limits_list(request):
    limits = list(
        BudgetLimit.objects.filter(user=request.user)
        .select_related("category")
        .order_by("-month", "category__name")
    )

    # Pojedyncze zapytanie grupujące wydatki po miesiącu i kategorii (brak N+1)
    spent_rows = (
        Transaction.objects.filter(user=request.user, category__type="EXPENSE")
        .annotate(tx_month=TruncMonth("date"))
        .values("tx_month", "category_id")
        .annotate(total=Sum("amount"))
    )
    spent_lookup = {
        (row["tx_month"], row["category_id"]): row["total"] or Decimal("0")
        for row in spent_rows
        if row["tx_month"] is not None
    }

    enriched_limits = []
    for lim in limits:
        month_key = date(lim.month.year, lim.month.month, 1)
        spent = spent_lookup.get((month_key, lim.category_id), Decimal("0"))
        remaining = lim.limit_amount - spent
        raw_pct = float((spent / lim.limit_amount) * Decimal("100")) if lim.limit_amount > 0 else 0.0
        if raw_pct >= 100.0:
            bar_class = "bg-danger"
        elif raw_pct >= 80.0:
            bar_class = "bg-warning text-dark"
        else:
            bar_class = "bg-success"
        enriched_limits.append(
            {
                "obj": lim,
                "spent": spent,
                "remaining": remaining,
                "raw_pct": raw_pct,
                "bar_width": min(raw_pct, 100.0),
                "bar_class": bar_class,
            }
        )

    return render(
        request,
        "finance/budget_limits_list.html",
        {"limits": enriched_limits},
    )


@login_required
def budget_limit_create(request):
    has_expense_categories = Category.objects.filter(user=request.user, type="EXPENSE").exists()
    if request.method == "POST":
        form = BudgetLimitForm(request.POST, user=request.user)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.user = request.user
            try:
                with transaction.atomic():
                    obj.save()
                messages.success(request, "Limit budżetowy został zapisany.")
                return redirect("budget_limits")
            except IntegrityError:
                form.add_error(
                    "month",
                    "Limit dla tej kategorii i miesiąca już istnieje. Edytuj istniejący.",
                )
    else:
        form = BudgetLimitForm(user=request.user)

    return render(
        request,
        "finance/budget_limit_form.html",
        {
            "form": form,
            "title": "Dodaj limit wydatków",
            "has_expense_categories": has_expense_categories,
        },
    )


@login_required
def budget_limit_update(request, pk):
    obj = get_object_or_404(BudgetLimit, pk=pk, user=request.user)

    if request.method == "POST":
        form = BudgetLimitForm(request.POST, instance=obj, user=request.user)
        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
                messages.success(request, "Limit budżetowy został zaktualizowany.")
                return redirect("budget_limits")
            except IntegrityError:
                form.add_error(
                    "month",
                    "Limit dla tej kategorii i miesiąca już istnieje.",
                )
    else:
        form = BudgetLimitForm(instance=obj, user=request.user)

    return render(
        request,
        "finance/budget_limit_form.html",
        {
            "form": form,
            "title": "Edytuj limit wydatków",
            "has_expense_categories": True,
        },
    )


@login_required
def budget_limit_delete(request, pk):
    obj = get_object_or_404(BudgetLimit, pk=pk, user=request.user)
    if request.method == "POST":
        obj.delete()
        messages.success(request, "Limit budżetowy został usunięty.")
        return redirect("budget_limits")
    return render(request, "finance/budget_limit_delete.html", {"obj": obj})


@login_required
def upload_receipt(request):
    ai_configured = bool(get_gemini_api_key())
    if request.method == "POST":
        form = ReceiptForm(request.POST, request.FILES)
        if form.is_valid():
            receipt = form.save(commit=False)
            receipt.user = request.user
            receipt.save()

            ok, err_msg = process_and_categorize_receipt(receipt)
            if ok:
                amount_info = (
                    f" (kwota: {receipt.suggested_amount:.2f} PLN)"
                    if receipt.suggested_amount
                    else ""
                )
                messages.success(
                    request,
                    f"Paragon został odczytany przez AI{amount_info}. Zweryfikuj dane i zaksięguj wydatek.",
                )
            else:
                messages.warning(
                    request,
                    f"Zapisano zdjęcie paragonu, ale automatyczny OCR nie powiódł się: {err_msg} "
                    "Możesz uzupełnić kwotę i kategorię ręcznie poniżej.",
                )
            return redirect("receipt_list")
    else:
        form = ReceiptForm()

    return render(
        request,
        "finance/upload_receipt.html",
        {"form": form, "ai_configured": ai_configured},
    )


@login_required
def receipt_list(request):
    receipts = Receipt.objects.filter(user=request.user).select_related("suggested_category")
    expense_categories = Category.objects.filter(user=request.user, type="EXPENSE").order_by("name")
    ai_configured = bool(get_gemini_api_key())

    if request.method == "POST":
        book_form = ReceiptBookForm(request.POST, user=request.user)
        if book_form.is_valid():
            receipt = get_object_or_404(
                Receipt,
                pk=book_form.cleaned_data["receipt_id"],
                user=request.user,
            )
            category = book_form.cleaned_data["category"]
            tx = Transaction.objects.create(
                user=request.user,
                category=category,
                amount=book_form.cleaned_data["amount"],
                description=book_form.cleaned_data["description"],
                date=book_form.cleaned_data["date"],
            )
            receipt.delete()
            messages.success(
                request,
                f"Zaksięgowano wydatek „{tx.description}” ({tx.amount:.2f} PLN) w kategorii {category.name}.",
            )
            return redirect("receipt_list")
        messages.error(
            request,
            "Nie udało się zaksięgować paragonu — sprawdź poprawność kwoty, daty oraz kategorii.",
        )

    today_iso = date.today().isoformat()
    processed_receipts = []
    for r in receipts:
        lines = [line.strip() for line in r.extracted_text.splitlines() if line.strip()]
        processed_receipts.append(
            {
                "object": r,
                "lines": lines,
                "default_date": r.suggested_date.isoformat() if r.suggested_date else today_iso,
            }
        )

    return render(
        request,
        "finance/receipt_list.html",
        {
            "receipts": processed_receipts,
            "categories": expense_categories,
            "ai_configured": ai_configured,
        },
    )


@login_required
@require_POST
def receipt_reanalyze(request, pk):
    receipt = get_object_or_404(Receipt, pk=pk, user=request.user)
    ok, err_msg = process_and_categorize_receipt(receipt)
    if ok:
        messages.success(request, "Ponowna analiza AI paragonu zakończyła się powodzeniem.")
    else:
        messages.warning(request, f"Analiza AI nie powiodła się: {err_msg}")
    return redirect("receipt_list")


@login_required
@require_POST
def receipt_delete(request, pk):
    receipt = get_object_or_404(Receipt, pk=pk, user=request.user)
    receipt.delete()
    messages.success(request, "Paragon został usunięty.")
    return redirect("receipt_list")
