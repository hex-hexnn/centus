from datetime import date
from decimal import Decimal
import io
import shutil
import tempfile
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .ai_service import build_gemini_endpoint_url, redact_sensitive_text
from .forms import BudgetLimitForm, TransactionForm
from .models import (
    BudgetLimit,
    CachedRecommendation,
    Category,
    Receipt,
    Subscription,
    Transaction,
)


def _make_test_image_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (120, 180), color=(255, 255, 255))
    img.save(buf, format="PNG")
    return buf.getvalue()


class CentusAuditRemediationTests(TestCase):
    def setUp(self):
        self.temp_media = tempfile.mkdtemp()
        self.media_override = override_settings(MEDIA_ROOT=self.temp_media)
        self.media_override.enable()

        self.user_a = User.objects.create_user(username="alice", password="StrongPassword123!")
        self.user_b = User.objects.create_user(username="bob", password="StrongPassword123!")

        self.cat_a_exp = Category.objects.create(user=self.user_a, name="Jedzenie", type="EXPENSE")
        self.cat_a_inc = Category.objects.create(user=self.user_a, name="Pensja", type="INCOME")
        self.cat_b_exp = Category.objects.create(user=self.user_b, name="TajnaKategoriaBoba", type="EXPENSE")

    def tearDown(self):
        self.media_override.disable()
        shutil.rmtree(self.temp_media, ignore_errors=True)

    def test_register_seeds_default_categories(self):
        resp = self.client.post(
            reverse("register"),
            {
                "username": "new_user",
                "password1": "BezpieczneHaslo2026!",
                "password2": "BezpieczneHaslo2026!",
            },
        )
        self.assertEqual(resp.status_code, 302)
        created_user = User.objects.get(username="new_user")
        self.assertGreaterEqual(Category.objects.filter(user=created_user).count(), 6)

    def test_cross_tenant_category_and_income_budget_limit_blocked(self):
        # Próba powiązania transakcji Alice z kategorią Boba
        bad_tx = Transaction(
            user=self.user_a,
            category=self.cat_b_exp,
            amount=Decimal("50.00"),
            date=date(2026, 12, 10),
        )
        with self.assertRaises(ValidationError):
            bad_tx.full_clean()

        # Próba utworzenia limitu wydatków dla kategorii przychodowej
        bad_limit = BudgetLimit(
            user=self.user_a,
            category=self.cat_a_inc,
            limit_amount=Decimal("500.00"),
            month=date(2026, 12, 15),
        )
        with self.assertRaises(ValidationError):
            bad_limit.full_clean()

        # Normalizacja dnia miesiąca w BudgetLimit do pierwszego dnia
        good_limit = BudgetLimit.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            limit_amount=Decimal("800.00"),
            month=date(2026, 12, 19),
        )
        self.assertEqual(good_limit.month, date(2026, 12, 1))

    def test_html5_date_and_month_widgets_preserve_iso_format_on_edit(self):
        tx = Transaction.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            amount=Decimal("42.50"),
            date=date(2026, 5, 19),
            description="Obiad",
        )
        tx_form = TransactionForm(instance=tx, user=self.user_a)
        self.assertIn('value="2026-05-19"', str(tx_form["date"]))

        bl = BudgetLimit.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            limit_amount=Decimal("1000.00"),
            month=date(2026, 5, 1),
        )
        bl_form = BudgetLimitForm(instance=bl, user=self.user_a)
        self.assertIn('value="2026-05"', str(bl_form["month"]))

    def test_error_messages_render_bootstrap_alert_danger_not_alert_error(self):
        self.client.force_login(self.user_a)
        Transaction.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            amount=Decimal("10.00"),
            date=date(2026, 12, 1),
        )
        resp = self.client.post(
            reverse("category_delete", args=[self.cat_a_exp.pk]),
            follow=True,
        )
        html = resp.content.decode("utf-8")
        self.assertIn("alert-danger", html)
        self.assertNotIn("alert-error", html)

    def test_calendar_invalid_params_and_subscription_crud(self):
        self.client.force_login(self.user_a)
        # Dawniej zwracało HTTP 500
        self.assertEqual(self.client.get("/calendar/?month=13").status_code, 200)
        self.assertEqual(self.client.get("/calendar/?month=abc&year=xyz").status_code, 200)

        # Dodanie subskrypcji na 31. dzień miesiąca -> widoczna w lutym 28. dnia
        add_resp = self.client.post(
            "/calendar/?month=2&year=2026",
            {
                "name": "Streaming HD",
                "amount": "49.99",
                "payment_day": 31,
                "billing_cycle": "MONTHLY",
                "is_active": True,
            },
            follow=True,
        )
        self.assertEqual(add_resp.status_code, 200)
        sub = Subscription.objects.get(user=self.user_a, name="Streaming HD")
        self.assertEqual(sub.effective_day_in_month(2026, 2), 28)
        self.assertIn("Luty 2026", add_resp.content.decode("utf-8"))
        self.assertIn("Streaming HD", add_resp.content.decode("utf-8"))

        # Wstrzymanie subskrypcji
        self.client.post(reverse("subscription_toggle", args=[sub.pk]))
        sub.refresh_from_db()
        self.assertFalse(sub.is_active)

        # Usunięcie subskrypcji
        self.client.post(reverse("subscription_delete", args=[sub.pk]))
        self.assertFalse(Subscription.objects.filter(pk=sub.pk).exists())

    def test_pii_redaction_before_llm_calls(self):
        raw = "Przelew na PL12 1020 3040 5060 7080 9010 2030 dla jan.kowalski@example.com PESEL 92051212345"
        cleaned = redact_sensitive_text(raw)
        self.assertNotIn("1020", cleaned)
        self.assertNotIn("jan.kowalski@example.com", cleaned)
        self.assertNotIn("92051212345", cleaned)
        self.assertIn("[NR_KONTA]", cleaned)
        self.assertIn("[EMAIL]", cleaned)

    def test_endpoint_routing_for_vertex_express_and_ai_studio_keys(self):
        default_url = build_gemini_endpoint_url("gemini-2.5-flash", "AQ.Ab8RN6ExampleKey")
        self.assertIn("generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent", default_url)
        with patch.dict("os.environ", {"GEMINI_USE_VERTEX": "1"}):
            vertex_url = build_gemini_endpoint_url("gemini-2.5-flash", "AQ.Ab8RN6ExampleKey")
            self.assertIn("aiplatform.googleapis.com/v1/publishers/google/models/gemini-2.5-flash:generateContent", vertex_url)

    @patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-gemini-key"})
    @patch("finance.ai_service.call_gemini_json")
    def test_ai_recommendations_month_parsing_caching_and_invalidation(self, mock_gemini):
        mock_gemini.return_value = (
            [
                {
                    "level": "warning",
                    "title": "Wysokie wydatki na jedzenie",
                    "message": "W maju wydałeś 400 PLN na Jedzenie. Spróbuj zaplanować listę zakupów.",
                }
            ],
            None,
        )
        self.client.force_login(self.user_a)
        Transaction.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            amount=Decimal("400.00"),
            date=date(2026, 5, 10),
            description="Zakupy majowe",
        )

        # 1. Pierwsze zapytanie dla YYYY-MM -> odpytuje Gemini i zapisuje w bazie CachedRecommendation
        resp1 = self.client.get("/recommendations/?month=2026-05")
        self.assertEqual(resp1.status_code, 200)
        html1 = resp1.content.decode("utf-8")
        self.assertIn("2026-05", html1)
        self.assertIn("Wysokie wydatki na jedzenie", html1)
        self.assertIn("Asystent AI", html1)
        self.assertEqual(mock_gemini.call_count, 1)
        self.assertEqual(CachedRecommendation.objects.filter(user=self.user_a, month=date(2026, 5, 1)).count(), 1)

        # 2. Drugie zapytanie bez zmian w finansach -> trafia w cache (0 nowych zapytań do API!)
        resp2 = self.client.get("/recommendations/?month=2026-05")
        self.assertEqual(resp2.status_code, 200)
        self.assertEqual(mock_gemini.call_count, 1)
        self.assertIn("z cache", resp2.content.decode("utf-8"))

        # 3. Dodanie nowej transakcji w tym miesiącu automatycznie unieważnia hash cache'u
        Transaction.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            amount=Decimal("150.00"),
            date=date(2026, 5, 20),
            description="Kolejne zakupy",
        )
        resp3 = self.client.get("/recommendations/?month=2026-05")
        self.assertEqual(resp3.status_code, 200)
        self.assertEqual(mock_gemini.call_count, 2)

        # 4. Ręczne wymuszenie odświeżenia przez POST refresh_ai=1
        resp4 = self.client.post("/recommendations/", {"month": "2026-05", "refresh_ai": "1"})
        self.assertEqual(resp4.status_code, 200)
        self.assertEqual(mock_gemini.call_count, 3)

    @patch.dict("os.environ", {"GEMINI_API_KEY": "fake-test-gemini-key"})
    @patch("finance.ai_service.call_gemini_json")
    def test_multimodal_receipt_ocr_tenant_isolation_and_booking(self, mock_gemini):
        mock_gemini.return_value = (
            {
                "extracted_text": "BIEDRONKA\nCHLEB 5.50\nSUMA PLN 55.40",
                "total_amount": 55.40,
                "date": "2026-12-11",
                "description": "Biedronka — spożywcze",
                "suggested_category_name": "Apteka i leki",
                "justification": "Nowa kategoria dopasowana z paragonu.",
            },
            None,
        )
        self.client.force_login(self.user_a)
        image_file = SimpleUploadedFile(
            "paragon.png",
            _make_test_image_bytes(),
            content_type="image/png",
        )

        upload_resp = self.client.post(
            reverse("upload_receipt"),
            {"image": image_file},
            follow=True,
        )
        self.assertEqual(upload_resp.status_code, 200)
        self.assertEqual(mock_gemini.call_count, 1)

        # Upewniamy się, że do promptu NIE wyciekła prywatna kategoria Boba
        sent_parts = mock_gemini.call_args.kwargs["parts"]
        prompt_sent = sent_parts[1]["text"]
        self.assertIn("Jedzenie", prompt_sent)
        self.assertNotIn("TajnaKategoriaBoba", prompt_sent)

        receipt = Receipt.objects.get(user=self.user_a)
        self.assertTrue(receipt.is_processed)
        self.assertEqual(receipt.suggested_amount, Decimal("55.40"))
        self.assertEqual(receipt.suggested_category.user, self.user_a)

        # Próba zaksięgowania paragonu na cudzą kategorię (Boba) musi zostać odrzucona
        idor_resp = self.client.post(
            reverse("receipt_list"),
            {
                "receipt_id": receipt.id,
                "description": "Próba IDOR",
                "amount": "55.40",
                "category": self.cat_b_exp.id,
                "date": "2026-12-11",
            },
        )
        self.assertEqual(idor_resp.status_code, 200)
        self.assertTrue(Receipt.objects.filter(pk=receipt.pk).exists())
        self.assertFalse(Transaction.objects.filter(description="Próba IDOR").exists())

        # Poprawne zaksięgowanie paragonu do budżetu Alice
        book_resp = self.client.post(
            reverse("receipt_list"),
            {
                "receipt_id": receipt.id,
                "description": receipt.suggested_description,
                "amount": "55.40",
                "category": receipt.suggested_category.id,
                "date": "2026-12-11",
            },
            follow=True,
        )
        self.assertEqual(book_resp.status_code, 200)
        self.assertFalse(Receipt.objects.filter(pk=receipt.pk).exists())
        self.assertTrue(
            Transaction.objects.filter(
                user=self.user_a,
                amount=Decimal("55.40"),
                description="Biedronka — spożywcze",
            ).exists()
        )

    def test_all_ui_views_and_budget_limit_progress_render_cleanly(self):
        self.client.force_login(self.user_a)
        tx = Transaction.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            amount=Decimal("250.00"),
            date=date(2026, 12, 5),
            description="Zakupy świąteczne",
        )
        Transaction.objects.create(
            user=self.user_a,
            category=self.cat_a_inc,
            amount=Decimal("5000.00"),
            date=date(2026, 12, 1),
            description="Wynagrodzenie grudzień",
        )
        bl = BudgetLimit.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            limit_amount=Decimal("500.00"),
            month=date(2026, 12, 1),
        )
        sub = Subscription.objects.create(
            user=self.user_a,
            category=self.cat_a_exp,
            name="Spotify",
            amount=Decimal("23.99"),
            payment_day=10,
        )

        endpoints = [
            reverse("transaction_list"),
            f"{reverse('transaction_list')}?month=2026-12&type=EXPENSE&q=Zakupy",
            reverse("transaction_create"),
            reverse("transaction_update", args=[tx.pk]),
            reverse("transaction_delete", args=[tx.pk]),
            reverse("analysis"),
            reverse("category_list"),
            reverse("category_create"),
            reverse("category_update", args=[self.cat_a_exp.pk]),
            reverse("category_delete", args=[self.cat_a_exp.pk]),
            reverse("budget_limits"),
            reverse("budget_limit_create"),
            reverse("budget_limit_update", args=[bl.pk]),
            reverse("budget_limit_delete", args=[bl.pk]),
            reverse("calendar"),
            reverse("subscription_update", args=[sub.pk]),
            reverse("subscription_delete", args=[sub.pk]),
            reverse("recommendations"),
            reverse("receipt_list"),
            reverse("upload_receipt"),
        ]
        for url in endpoints:
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)

        limits_html = self.client.get(reverse("budget_limits")).content.decode("utf-8")
        self.assertIn("50%", limits_html)
        self.assertIn("250,00", limits_html)

