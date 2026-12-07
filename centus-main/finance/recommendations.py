from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import os
from typing import Optional, List
import urllib.error
import urllib.request

from django.db.models import Sum
from django.utils import timezone

from .models import Transaction, BudgetLimit, Subscription


@dataclass
class Recommendation:
    level: str   # "info" | "warning" | "success"
    title: str
    message: str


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


def _build_financial_snapshot(user, start: date, end: date) -> dict:
    """Zbiera dane o przychodach, wydatkach, limitach i subskrypcjach do analizy AI."""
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
        .values("category__name")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    )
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
            "typ": t.category.type if t.category else "UNKNOWN",
            "kategoria": t.category.name if t.category else "Bez kategorii",
            "kwota_pln": float(t.amount),
            "opis": (t.description or "").strip()[:120],
        }
        for t in qs.order_by("-date", "-id")[:20]
    ]

    limits_data = []
    limits = BudgetLimit.objects.filter(user=user, month=start).select_related("category")
    for lim in limits:
        spent = (
            qs.filter(category=lim.category, category__type="EXPENSE")
            .aggregate(s=Sum("amount"))["s"] or Decimal("0")
        )
        limits_data.append({
            "kategoria": lim.category.name,
            "limit_pln": float(lim.limit_amount),
            "wydano_pln": float(spent),
        })

    subs = Subscription.objects.filter(user=user)
    subs_data = [
        {
            "nazwa": s.name,
            "kwota_pln": float(s.amount),
            "dzien_platnosci": s.payment_day,
        }
        for s in subs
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


def _generate_ai_recommendations(snapshot: dict) -> Optional[List[dict]]:
    """Odpytuje darmowe Google Gemini API i zwraca listę rekomendacji w formacie aplikacji."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("BŁĄD GEMINI API: Brak klucza GEMINI_API_KEY w środowisku / pliku .env!")
        return None

    if snapshot["przychody_pln"] == 0 and snapshot["wydatki_pln"] == 0 and not snapshot["subskrypcje"]:
        return None

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    prompt = (
        "Jesteś praktycznym asystentem finansów osobistych w polskiej aplikacji budżetowej Centuś.\n"
        "Przeanalizuj poniższe dane finansowe użytkownika (kwoty w PLN) i wygeneruj od 3 do 5 konkretnych, "
        "spersonalizowanych rekomendacji zarządzania pieniędzmi.\n\n"
        "Zasady:\n"
        "- Odwołuj się do konkretnych kwot, kategorii, opisów transakcji, limitów lub subskrypcji z danych.\n"
        "- Pisz po polsku, konkretnie i życzliwie (2-4 zdania na kartę).\n"
        "- Zwróć WYŁĄCZNIE poprawną tablicę JSON obiektów o polach:\n"
        '  * "level": jedna z wartości "success", "warning", "info"\n'
        '  * "title": krótki tytuł rekomendacji\n'
        '  * "message": treść porady z konkretnymi liczbami i działaniem do podjęcia\n\n'
        f"Dane finansowe użytkownika:\n{json.dumps(snapshot, ensure_ascii=False)}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.4,
            "responseMimeType": "application/json",
        },
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        text = raw["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)

        if not isinstance(parsed, list):
            return None

        valid_levels = {"info", "warning", "success"}
        results: List[dict] = []
        for item in parsed[:5]:
            if not isinstance(item, dict):
                continue
            level = str(item.get("level", "info")).lower()
            if level not in valid_levels:
                level = "info"
            title = str(item.get("title", "")).strip()
            message = str(item.get("message", "")).strip()
            if title and message:
                results.append({
                    "level": level,
                    "title": title,
                    "message": message,
                    "is_ai": True,
                })

        return results or None
    except Exception as e:
        details = e.read().decode("utf-8", errors="ignore") if hasattr(e, "read") else repr(e)
        print("BŁĄD GEMINI API:", details)
        return None


def _get_rule_based_recommendations(user, start: date, end: date) -> List[dict]:
    """Dotychczasowy silnik regułowy – działa jako fallback, gdy brak klucza API lub sieci."""
    recs: list[Recommendation] = []
    qs = Transaction.objects.filter(user=user, date__gte=start, date__lt=end)

    income = qs.filter(category__type="INCOME").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    expense = qs.filter(category__type="EXPENSE").aggregate(s=Sum("amount"))["s"] or Decimal("0")
    balance = income - expense

    recs.append(Recommendation(
        level="info",
        title="Podsumowanie miesiąca",
        message=f"Przychody: {money(income)} • Wydatki: {money(expense)} • Bilans: {money(balance)}"
    ))

    if expense == 0:
        recs.append(Recommendation(
            level="warning",
            title="Brak wydatków",
            message="Nie masz jeszcze wydatków w tym miesiącu. Dodaj transakcje, aby Centuś mógł wygenerować konkretne porady."
        ))
    else:
        if income > 0:
            savings_rate = (balance / income) * Decimal("100")
            if savings_rate < 0:
                recs.append(Recommendation(
                    level="warning",
                    title="Bilans na minusie",
                    message="W tym miesiącu wydatki przewyższają przychody. Spróbuj ograniczyć największą kategorię wydatków lub ustaw limity."
                ))
            elif savings_rate < 10:
                recs.append(Recommendation(
                    level="warning",
                    title="Niski poziom oszczędności",
                    message=f"Oszczędzasz ok. {savings_rate:.1f}% przychodu. Cel 10–20% miesięcznie często jest osiągalny po ograniczeniu 1–2 kategorii."
                ))
            else:
                recs.append(Recommendation(
                    level="success",
                    title="Dobra kontrola budżetu",
                    message=f"Oszczędzasz ok. {savings_rate:.1f}% przychodu. Tak trzymaj — warto utrzymać trend."
                ))

        top = (
            qs.filter(category__type="EXPENSE")
            .values("category__name")
            .annotate(total=Sum("amount"))
            .order_by("-total")[:3]
        )

        if top:
            lines = [f"• {row['category__name']}: {money(row['total'])}" for row in top]
            recs.append(Recommendation(
                level="info",
                title="Największe kategorie wydatków",
                message="Najwięcej wydajesz na:\n" + "\n".join(lines)
            ))

            biggest = top[0]
            recs.append(Recommendation(
                level="warning",
                title=f"Sugestia: ogranicz {biggest['category__name']}",
                message=f"To Twoja największa kategoria wydatków ({money(biggest['total'])}). Spróbuj obniżyć ją o 5–10% w kolejnym miesiącu."
            ))

    limits = BudgetLimit.objects.filter(user=user, month=start).select_related("category")
    if limits.exists():
        for lim in limits:
            spent = (
                qs.filter(category=lim.category, category__type="EXPENSE")
                .aggregate(s=Sum("amount"))["s"] or Decimal("0")
            )
            ratio = (spent / lim.limit_amount) if lim.limit_amount > 0 else Decimal("0")

            if ratio >= Decimal("1.0"):
                recs.append(Recommendation(
                    level="warning",
                    title=f"Limit przekroczony: {lim.category.name}",
                    message=f"Wydano {money(spent)} przy limicie {money(lim.limit_amount)}. Rozważ podniesienie limitu lub ograniczenie tej kategorii."
                ))
            elif ratio >= Decimal("0.8"):
                recs.append(Recommendation(
                    level="info",
                    title=f"Blisko limitu: {lim.category.name}",
                    message=f"Wykorzystano {ratio*Decimal('100'):.0f}% limitu ({money(spent)} / {money(lim.limit_amount)}). Uważaj do końca miesiąca."
                ))
    else:
        recs.append(Recommendation(
            level="info",
            title="Wskazówka: ustaw limity",
            message="Nie masz ustawionych limitów na kategorie w tym miesiącu. Limity pomagają kontrolować wydatki i generować lepsze rekomendacje."
        ))

    subs = Subscription.objects.filter(user=user)
    if subs.exists():
        subs_total = subs.aggregate(s=Sum("amount"))["s"] or Decimal("0")
        if subs_total > 0:
            recs.append(Recommendation(
                level="info",
                title="Subskrypcje",
                message=f"Łącznie płacisz za subskrypcje ok. {money(subs_total)} / miesiąc. Sprawdź, czy wszystkie są potrzebne."
            ))

    return [{"level": r.level, "title": r.title, "message": r.message, "is_ai": False} for r in recs]


def get_savings_recommendations(user, for_month: Optional[date] = None) -> List[dict]:
    """
    Generuje rekomendacje oszczędnościowe przy użyciu darmowego AI (Gemini)
    z automatycznym fallbackiem do analizy regułowej.
    """
    today = timezone.localdate()
    target = for_month or today
    start = month_start(target)
    end = next_month_start(start)

    snapshot = _build_financial_snapshot(user, start, end)
    ai_recs = _generate_ai_recommendations(snapshot)

    if ai_recs:
        summary_card = {
            "level": "info",
            "title": f"Podsumowanie miesiąca ({snapshot['analizowany_miesiac']})",
            "message": (
                f"Przychody: {money(Decimal(str(snapshot['przychody_pln'])))} • "
                f"Wydatki: {money(Decimal(str(snapshot['wydatki_pln'])))} • "
                f"Bilans: {money(Decimal(str(snapshot['bilans_pln'])))}"
            ),
            "is_ai": False,
        }
        return [summary_card] + ai_recs

    return _get_rule_based_recommendations(user, start, end)
