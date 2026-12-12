from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
from typing import List, Optional

from django.db.models import Sum
from django.utils import timezone

from .ai_service import generate_ai_recommendations, get_gemini_api_key, redact_sensitive_text
from .models import BudgetLimit, CachedRecommendation, Subscription, Transaction


@dataclass
class Recommendation:
    level: str   # "info" | "warning" | "success"
    title: str
    message: str
    is_ai: bool = False


@dataclass
class RecommendationBundle:
    items: List[dict]
    source: str  # "ai_live" | "ai_cache" | "rules"
    cached_at: Optional[datetime] = None
    model_name: str = ""
    fallback_reason: Optional[str] = None
    ai_configured: bool = False


def month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def next_month_start(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def prev_month_start(d: date) -> date:
    if d.month == 1:
        return date(d.year - 1, 12, 1)
    return date(d.year, d.month - 1, 1)


def money(x) -> str:
    if x is None:
        x = Decimal("0")
    return f"{x:.2f} PLN"


def _compute_snapshot_hash(snapshot: dict) -> str:
    serialized = json.dumps(snapshot, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _build_financial_snapshot(user, start: date, end: date) -> dict:
    """Zbiera zagregowane i zanonimizowane dane budżetu użytkownika bez zapytań N+1."""
    qs = Transaction.objects.filter(user=user, date__gte=start, date__lt=end).select_related("category")

    income = qs.filter(category__type="INCOME").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    expense = qs.filter(category__type="EXPENSE").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    balance = income - expense

    p_start = prev_month_start(start)
    p_qs = Transaction.objects.filter(user=user, date__gte=p_start, date__lt=start)
    prev_income = p_qs.filter(category__type="INCOME").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    prev_expense = p_qs.filter(category__type="EXPENSE").aggregate(s=Sum("amount"))["s"] or Decimal("0")

    categories_breakdown = list(
        qs.filter(category__type="EXPENSE")
        .values("category_id", "category__name")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    )
    spent_by_category_id = {
        row["category_id"]: row["total"] or Decimal("0")
        for row in categories_breakdown
    }
    categories_list = [
        {
            "kategoria": row["category__name"] or "Bez kategorii",
            "kwota_pln": float(row["total"]),
        }
        for row in categories_breakdown
    ]

    recent_transactions = [
        {
            "data": t.date.isoformat(),
            "typ": t.category.type if t.category_id else "EXPENSE",
            "kategoria": t.category.name if t.category_id else "Bez kategorii",
            "kwota_pln": float(t.amount),
            "opis": redact_sensitive_text(t.description or "", max_len=120),
        }
        for t in qs.order_by("-date", "-id")[:20]
    ]

    limits_data = []
    limits = BudgetLimit.objects.filter(user=user, month=start).select_related("category")
    for lim in limits:
        spent = spent_by_category_id.get(lim.category_id, Decimal("0"))
        limits_data.append(
            {
                "kategoria": lim.category.name,
                "limit_pln": float(lim.limit_amount),
                "wydano_pln": float(spent),
            }
        )

    active_subs = [
        s for s in Subscription.objects.filter(user=user, is_active=True)
        if s.is_due_in_month(start.year, start.month)
    ]
    subs_data = [
        {
            "nazwa": redact_sensitive_text(s.name, max_len=80),
            "kwota_pln": float(s.amount),
            "cykl": s.billing_cycle,
            "dzien_platnosci": s.effective_day_in_month(start.year, start.month),
        }
        for s in active_subs
    ]

    return {
        "analizowany_miesiac": start.strftime("%Y-%m"),
        "przychody_pln": float(income),
        "wydatki_pln": float(expense),
        "bilans_pln": float(balance),
        "poprzedni_miesiac_przychody_pln": float(prev_income),
        "poprzedni_miesiac_wydatki_pln": float(prev_expense),
        "wydatki_wg_kategorii": categories_list,
        "limity_budzetowe": limits_data,
        "subskrypcje": subs_data,
        "ostatnie_transakcje": recent_transactions,
    }


def _make_summary_card(snapshot: dict) -> dict:
    return {
        "level": "info",
        "title": f"Podsumowanie miesiąca ({snapshot['analizowany_miesiac']})",
        "message": (
            f"Przychody: {money(Decimal(str(snapshot['przychody_pln'])))} • "
            f"Wydatki: {money(Decimal(str(snapshot['wydatki_pln'])))} • "
            f"Bilans: {money(Decimal(str(snapshot['bilans_pln'])))}"
        ),
        "is_ai": False,
    }


def _get_rule_based_recommendations(user, start: date, end: date) -> List[dict]:
    """Silnik regułowy bez zapytań N+1 – działa jako natychmiastowy fallback."""
    recs: list[Recommendation] = []
    qs = Transaction.objects.filter(user=user, date__gte=start, date__lt=end)

    income = qs.filter(category__type="INCOME").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    expense = qs.filter(category__type="EXPENSE").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    balance = income - expense

    recs.append(
        Recommendation(
            level="info",
            title=f"Podsumowanie miesiąca ({start:%Y-%m})",
            message=f"Przychody: {money(income)} • Wydatki: {money(expense)} • Bilans: {money(balance)}",
        )
    )

    expense_by_category = list(
        qs.filter(category__type="EXPENSE")
        .values("category_id", "category__name")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    )
    spent_map = {row["category_id"]: row["total"] or Decimal("0") for row in expense_by_category}

    if expense == 0:
        recs.append(
            Recommendation(
                level="warning",
                title="Brak wydatków",
                message="Nie masz jeszcze wydatków w tym miesiącu. Dodaj transakcje lub zeskanuj paragon, aby Centus wygenerował szczegółowe porady.",
            )
        )
    else:
        if income > 0:
            savings_rate = (balance / income) * Decimal("100")
            if savings_rate < 0:
                recs.append(
                    Recommendation(
                        level="warning",
                        title="Bilans na minusie",
                        message="W tym miesiącu wydatki przewyższają przychody. Spróbuj ograniczyć największą kategorię wydatków lub ustaw limity.",
                    )
                )
            elif savings_rate < 10:
                recs.append(
                    Recommendation(
                        level="warning",
                        title="Niski poziom oszczędności",
                        message=f"Oszczędzasz ok. {savings_rate:.1f}% przychodu. Cel 10–20% miesięcznie często jest osiągalny po ograniczeniu 1–2 kategorii.",
                    )
                )
            else:
                recs.append(
                    Recommendation(
                        level="success",
                        title="Dobra kontrola budżetu",
                        message=f"Oszczędzasz ok. {savings_rate:.1f}% przychodu. Tak trzymaj — warto utrzymać ten trend.",
                    )
                )

        top = expense_by_category[:3]
        if top:
            lines = [f"• {row['category__name']}: {money(row['total'])}" for row in top]
            recs.append(
                Recommendation(
                    level="info",
                    title="Największe kategorie wydatków",
                    message="Najwięcej wydajesz na:\n" + "\n".join(lines),
                )
            )
            biggest = top[0]
            recs.append(
                Recommendation(
                    level="warning",
                    title=f"Sugestia: ogranicz {biggest['category__name']}",
                    message=f"To Twoja największa kategoria wydatków ({money(biggest['total'])}). Spróbuj obniżyć ją o 5–10% w kolejnym miesiącu.",
                )
            )

    limits = list(BudgetLimit.objects.filter(user=user, month=start).select_related("category"))
    if limits:
        for lim in limits:
            spent = spent_map.get(lim.category_id, Decimal("0"))
            ratio = (spent / lim.limit_amount) if lim.limit_amount > 0 else Decimal("0")
            if ratio >= Decimal("1.0"):
                recs.append(
                    Recommendation(
                        level="warning",
                        title=f"Limit przekroczony: {lim.category.name}",
                        message=f"Wydano {money(spent)} przy limicie {money(lim.limit_amount)}. Rozważ korektę budżetu lub wstrzymanie wydatków w tej kategorii.",
                    )
                )
            elif ratio >= Decimal("0.8"):
                recs.append(
                    Recommendation(
                        level="info",
                        title=f"Blisko limitu: {lim.category.name}",
                        message=f"Wykorzystano {ratio * Decimal('100'):.0f}% limitu ({money(spent)} / {money(lim.limit_amount)}). Zachowaj ostrożność do końca miesiąca.",
                    )
                )
    else:
        recs.append(
            Recommendation(
                level="info",
                title="Wskazówka: ustaw limity",
                message="Nie masz ustawionych limitów na kategorie w tym miesiącu. Limity pomagają kontrolować wydatki i generować trafniejsze rekomendacje.",
            )
        )

    due_subs = [
        s for s in Subscription.objects.filter(user=user, is_active=True)
        if s.is_due_in_month(start.year, start.month)
    ]
    if due_subs:
        subs_total = sum((s.amount for s in due_subs), Decimal("0"))
        if subs_total > 0:
            recs.append(
                Recommendation(
                    level="info",
                    title="Aktywne subskrypcje w tym miesiącu",
                    message=f"Łączne obciążenie z tytułu subskrypcji w tym miesiącu wynosi {money(subs_total)} ({len(due_subs)} poz.). Sprawdź, czy ze wszystkich regularnie korzystasz.",
                )
            )

    return [{"level": r.level, "title": r.title, "message": r.message, "is_ai": r.is_ai} for r in recs]


def get_recommendations_bundle(
    user,
    for_month: Optional[date] = None,
    force_refresh: bool = False,
) -> RecommendationBundle:
    """
    Zwraca pełny pakiet rekomendacji z wykorzystaniem cache'u bazodanowego (`CachedRecommendation`).
    Cache jest automatycznie unieważniany, gdy zmieni się hash stanu finansowego miesiąca,
    lub na wyraźne żądanie użytkownika (`force_refresh=True`).
    """
    today = timezone.localdate()
    target = for_month or today
    start = month_start(target)
    end = next_month_start(start)

    ai_configured = bool(get_gemini_api_key())
    snapshot = _build_financial_snapshot(user, start, end)
    snapshot_hash = _compute_snapshot_hash(snapshot)

    has_financial_activity = (
        snapshot["przychody_pln"] > 0
        or snapshot["wydatki_pln"] > 0
        or bool(snapshot["subskrypcje"])
    )

    cached = CachedRecommendation.objects.filter(user=user, month=start).first()
    if (
        not force_refresh
        and has_financial_activity
        and cached is not None
        and cached.snapshot_hash == snapshot_hash
        and cached.payload
    ):
        return RecommendationBundle(
            items=[_make_summary_card(snapshot)] + list(cached.payload),
            source="ai_cache",
            cached_at=cached.updated_at,
            model_name=cached.model_name,
            ai_configured=ai_configured,
        )

    ai_err = None
    used_model = ""
    if ai_configured and has_financial_activity:
        ai_recs, ai_err, used_model = generate_ai_recommendations(snapshot)
        if ai_recs:
            saved_cache, _ = CachedRecommendation.objects.update_or_create(
                user=user,
                month=start,
                defaults={
                    "snapshot_hash": snapshot_hash,
                    "payload": ai_recs,
                    "model_name": used_model,
                },
            )
            return RecommendationBundle(
                items=[_make_summary_card(snapshot)] + ai_recs,
                source="ai_live",
                cached_at=saved_cache.updated_at,
                model_name=used_model,
                ai_configured=True,
            )

        # Jeśli API chwilowo zawiodło (np. HTTP 429), ale mamy starszy cache dla tego miesiąca – możemy go zwrócić z ostrzeżeniem
        if cached is not None and cached.payload:
            return RecommendationBundle(
                items=[_make_summary_card(snapshot)] + list(cached.payload),
                source="ai_cache",
                cached_at=cached.updated_at,
                model_name=cached.model_name,
                fallback_reason=f"{ai_err} Wyświetlono ostatnią zapisaną analizę AI.",
                ai_configured=True,
            )

    rule_items = _get_rule_based_recommendations(user, start, end)
    return RecommendationBundle(
        items=rule_items,
        source="rules",
        model_name=used_model,
        fallback_reason=ai_err,
        ai_configured=ai_configured,
    )


def get_savings_recommendations(
    user,
    for_month: Optional[date] = None,
    force_refresh: bool = False,
) -> List[dict]:
    """Zachowuje kompatybilność wsteczną interfejsu zwracającego listę słowników."""
    return get_recommendations_bundle(user, for_month=for_month, force_refresh=force_refresh).items
