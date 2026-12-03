import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from rest_framework import status

from apps.academics.models import AcademicSession, ClassArm, ClassLevel, Term
from apps.report_cards.models import ReportCard, ReportCardRevision
from apps.results.models import AssessmentPlan, AssessmentResult
from apps.schools.models import School
from apps.students.models import Student, StudentEnrollment
from apps.billing.models import (
    CreditAccount, CreditPackage, CreditPayment, CreditPricingAuditEvent,
    CreditTransaction, ReportCardBilling, SchoolCreditPricingEligibility,
)
from apps.billing.serializers import CreditPackageSerializer
from apps.report_cards.tests import ReportCardApiTests


@override_settings(PASSWORD_HASHERS=("django.contrib.auth.hashers.MD5PasswordHasher",), PAYSTACK_SECRET_KEY="sk_test_unit-test", FRONTEND_BASE_URL="https://school.example.test", DEBUG=True)
class BillingIntegrationTests(ReportCardApiTests):
    def prepare_approved_card(self):
        card = self.generate()
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{card['id']}/review/", {}).status_code, status.HTTP_200_OK)
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{card['id']}/approve/", {}).status_code, status.HTTP_200_OK)
        return card

    def test_three_default_credit_packages_use_the_configured_volume_rates(self):
        response = self.api("get", "/api/v1/billing/packages/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        packages = {package["credits"]: package for package in response.data}
        self.assertEqual(set(packages), {100, 300, 500})
        expected = {100: (3_250_000, "325.00"), 300: (9_000_000, "300.00"), 500: (15_000_000, "300.00")}
        for credits, (total_minor, rate) in expected.items():
            self.assertEqual(packages[credits]["price_minor"], total_minor)
            self.assertEqual(packages[credits]["price_per_credit_naira"], rate)

    def test_public_pricing_endpoint_returns_the_live_tiers_without_sign_in(self):
        from rest_framework.test import APIClient

        response = APIClient().get("/api/v1/billing/public-pricing/")
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual([row["unit_price_minor"] for row in response.data["tiers"]], [35_000, 32_500, 30_000, 27_500, 25_000])
        self.assertEqual(response.data["full_session_discount_basis_points"], 300)
        self.assertEqual(response.data["grandfathered_offer"], {
            "school_limit": 2, "active_student_limit": 100, "unit_price_minor": 10_000,
        })

    def test_server_pricing_tier_boundaries_are_in_kobo(self):
        from apps.billing.pricing import quote_credit_purchase

        expected = {
            1: 35_000, 50: 35_000, 99: 35_000, 100: 32_500, 299: 32_500,
            300: 30_000, 599: 30_000, 600: 27_500, 899: 27_500,
            900: 25_000, 1_500: 25_000,
        }
        for credits, expected_unit in expected.items():
            with self.subTest(credits=credits):
                quote = quote_credit_purchase(school=self.school, credits=credits)
                self.assertEqual(quote["unit_price_minor"], expected_unit)
                self.assertEqual(quote["amount_minor"], credits * expected_unit)

    def test_full_session_discount_requires_all_three_terms_and_minimum_credits(self):
        from django.core.exceptions import ValidationError
        from apps.billing.pricing import quote_credit_purchase

        with self.assertRaises(ValidationError):
            quote_credit_purchase(school=self.school, credits=3, purchase_scope="full_session", academic_session=self.session)
        Term.objects.create(school=self.school, academic_session=self.session, name="Second Term", sequence=2, start_date=date(2027, 1, 10), end_date=date(2027, 4, 10))
        Term.objects.create(school=self.school, academic_session=self.session, name="Third Term", sequence=3, start_date=date(2027, 4, 20), end_date=date(2027, 6, 30))
        with self.assertRaises(ValidationError):
            quote_credit_purchase(school=self.school, credits=2, purchase_scope="full_session", academic_session=self.session)
        quote = quote_credit_purchase(school=self.school, credits=3, purchase_scope="full_session", academic_session=self.session)
        self.assertEqual(quote["active_student_count"], 1)
        self.assertEqual(quote["required_full_session_credits"], 3)
        self.assertEqual(quote["session_discount_minor"], 3_150)
        self.assertEqual(quote["amount_minor"], 101_850)

    def test_grandfathered_rate_is_auditable_and_does_not_stack_discounts(self):
        from apps.billing.pricing import quote_credit_purchase

        SchoolCreditPricingEligibility.objects.create(
            school=self.school, category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
            reason="Signed historical agreement reviewed.", approved_by=self.admin,
        )
        quote = quote_credit_purchase(school=self.school, credits=300, academic_session=self.session, term=self.term)
        self.assertEqual(quote["pricing_category"], CreditPayment.PricingCategory.GRANDFATHERED)
        self.assertEqual(quote["eligibility_status"], "available")
        self.assertEqual(quote["grandfathered_active_student_count"], 1)
        self.assertEqual(quote["unit_price_minor"], 10_000)
        self.assertEqual(quote["amount_minor"], 3_000_000)
        self.assertEqual(quote["volume_discount_minor"], 0)
        self.assertEqual(quote["session_discount_minor"], 0)
        self.assertEqual(quote["special_discount_minor"], 7_500_000)
        self.assertEqual(quote_credit_purchase(school=self.other_school, credits=300)["unit_price_minor"], 30_000)

        Term.objects.create(school=self.school, academic_session=self.session, name="Second Term", sequence=2, start_date=date(2027, 1, 10), end_date=date(2027, 4, 10))
        Term.objects.create(school=self.school, academic_session=self.session, name="Third Term", sequence=3, start_date=date(2027, 4, 20), end_date=date(2027, 6, 30))
        full_session = quote_credit_purchase(school=self.school, credits=3, purchase_scope="full_session", academic_session=self.session)
        self.assertEqual(full_session["pricing_category"], CreditPayment.PricingCategory.STANDARD)
        self.assertEqual(full_session["eligibility_status"], "termly_purchase_only")
        self.assertEqual(full_session["session_discount_minor"], 3_150)

    def test_grandfathered_offer_requires_at_most_100_active_students_and_no_prior_payment(self):
        from django.utils import timezone
        from apps.billing.pricing import quote_credit_purchase

        SchoolCreditPricingEligibility.objects.create(
            school=self.school, category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
            reason="Approved for the first paid term.", approved_by=self.admin,
        )
        Student.objects.bulk_create([
            Student(school=self.school, admission_number=f"GF-{index:03d}", first_name="Test", last_name="Learner")
            for index in range(2, 102)
        ])
        too_many = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(too_many["eligibility_status"], "student_limit_exceeded")
        self.assertEqual(too_many["pricing_category"], CreditPayment.PricingCategory.STANDARD)

        Student.objects.filter(school=self.school).exclude(pk=self.student.pk).delete()
        CreditPayment.objects.create(
            school=self.school, package_name="Earlier standard purchase", credits=3,
            amount_minor=105_000, reference="EDU-prior-school-payment", customer_email=self.admin.email,
            created_by=self.admin, status=CreditPayment.Status.SUCCESS, verified_at=timezone.now(),
        )
        prior_payment = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(prior_payment["eligibility_status"], "prior_paid_term")
        self.assertEqual(prior_payment["pricing_category"], CreditPayment.PricingCategory.STANDARD)

        SchoolCreditPricingEligibility.objects.create(
            school=self.other_school, category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
            reason="Second approved place.", approved_by=self.admin,
        )
        third_school = School.objects.create(name="Third Eligible Academy", slug="third-eligible-academy")
        SchoolCreditPricingEligibility.objects.create(
            school=third_school, category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
            reason="Legacy extra approval must not qualify.", approved_by=self.admin,
        )
        third_quote = quote_credit_purchase(school=third_school, credits=3)
        self.assertEqual(third_quote["eligibility_status"], "no_grandfathered_place")
        self.assertEqual(third_quote["pricing_category"], CreditPayment.PricingCategory.STANDARD)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test"})
    def test_grandfathered_rate_is_consumed_only_after_verified_success(self, _initialize):
        from apps.billing.pricing import quote_credit_purchase

        eligibility = SchoolCreditPricingEligibility.objects.create(
            school=self.school, category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
            reason="Approved for the first paid term.", approved_by=self.admin,
        )
        started = self.api("post", "/api/v1/billing/purchases/", {
            "credits": 3, "academic_session": self.session.pk, "term": self.term.pk,
        })
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        self.assertEqual(payment.pricing_category, CreditPayment.PricingCategory.GRANDFATHERED)
        self.assertEqual(payment.amount_minor, 30_000)
        self.assertEqual(quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)["eligibility_status"], "reserved")

        verified = {"id": 9982, "reference": payment.reference, "status": "success", "amount": payment.amount_minor, "currency": "NGN", "customer": {"email": payment.customer_email}}
        with patch("apps.billing.views.PaystackProvider.verify", return_value=verified):
            result = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
        self.assertEqual(result.status_code, status.HTTP_200_OK, result.data)
        self.assertEqual(result.data["status"], CreditPayment.Status.SUCCESS)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 23)
        eligibility.refresh_from_db()
        self.assertIsNotNone(eligibility.consumed_at)
        later_term = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(later_term["eligibility_status"], "consumed")
        self.assertEqual(later_term["pricing_category"], CreditPayment.PricingCategory.STANDARD)
        self.assertEqual(CreditPricingAuditEvent.objects.filter(eligibility=eligibility, action="grandfathered_benefit_consumed").count(), 1)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test"})
    def test_early_school_rate_is_first_term_only_and_consumed_after_verified_success(self, _initialize):
        from django.utils import timezone
        from apps.billing.pricing import quote_credit_purchase

        eligibility = SchoolCreditPricingEligibility.objects.create(
            school=self.school, category=SchoolCreditPricingEligibility.Category.EARLY_SCHOOL,
            reason="Approved first-term launch partner.", approved_by=self.admin,
            expires_at=timezone.now() + timedelta(days=30),
        )
        quote = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(quote["pricing_category"], CreditPayment.PricingCategory.EARLY_SCHOOL)
        self.assertEqual(quote["amount_minor"], 82_500)
        self.assertEqual(quote["session_discount_minor"], 0)

        started = self.api("post", "/api/v1/billing/purchases/", {
            "credits": 3, "academic_session": self.session.pk, "term": self.term.pk,
        })
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        self.assertEqual(payment.pricing_eligibility, eligibility)
        self.assertEqual(payment.pricing_snapshot["unit_price_minor"], 27_500)
        reserved = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(reserved["eligibility_status"], "reserved")

        verified = {"id": 9981, "reference": payment.reference, "status": "success", "amount": payment.amount_minor, "currency": "NGN", "customer": {"email": payment.customer_email}}
        with patch("apps.billing.views.PaystackProvider.verify", return_value=verified):
            result = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
        self.assertEqual(result.status_code, status.HTTP_200_OK, result.data)
        self.assertEqual(result.data["status"], CreditPayment.Status.SUCCESS)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 23)
        eligibility.refresh_from_db()
        self.assertIsNotNone(eligibility.consumed_at)
        standard = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(standard["pricing_category"], CreditPayment.PricingCategory.STANDARD)
        self.assertEqual(standard["unit_price_minor"], 35_000)
        self.assertEqual(CreditPricingAuditEvent.objects.filter(eligibility=eligibility, action="early_school_benefit_consumed").count(), 1)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test"})
    def test_failed_early_school_checkout_does_not_consume_the_benefit(self, _initialize):
        from django.utils import timezone
        from apps.billing.pricing import quote_credit_purchase

        eligibility = SchoolCreditPricingEligibility.objects.create(
            school=self.school, category=SchoolCreditPricingEligibility.Category.EARLY_SCHOOL,
            reason="Approved first-term launch partner.", approved_by=self.admin,
            expires_at=timezone.now() + timedelta(days=30),
        )
        started = self.api("post", "/api/v1/billing/purchases/", {
            "credits": 3, "academic_session": self.session.pk, "term": self.term.pk,
        })
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        with patch("apps.billing.views.PaystackProvider.verify", return_value={"reference": payment.reference, "status": "failed"}):
            result = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
        self.assertEqual(result.data["status"], CreditPayment.Status.FAILED)
        eligibility.refresh_from_db()
        self.assertIsNone(eligibility.consumed_at)
        quote = quote_credit_purchase(school=self.school, credits=3, academic_session=self.session, term=self.term)
        self.assertEqual(quote["pricing_category"], CreditPayment.PricingCategory.EARLY_SCHOOL)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)

    def test_platform_owner_can_update_prices_approve_special_rates_and_export_report(self):
        denied = self.api("get", "/api/v1/platform/billing/pricing/")
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        platform_owner = get_user_model().objects.create_user(
            username="credit-pricing-owner", email="pricing-owner@example.test", password="test-password",
            is_superuser=True,
        )
        self.client.force_authenticate(platform_owner)
        tiers = [
            {"min_credits": 1, "max_credits": 99, "unit_price_minor": 36_000},
            {"min_credits": 100, "max_credits": 299, "unit_price_minor": 32_500},
            {"min_credits": 300, "max_credits": 599, "unit_price_minor": 30_000},
            {"min_credits": 600, "max_credits": 899, "unit_price_minor": 27_500},
            {"min_credits": 900, "max_credits": None, "unit_price_minor": 25_000},
        ]
        changed = self.client.patch("/api/v1/platform/billing/pricing/", {
            "full_session_discount_basis_points": 300, "tiers": tiers,
            "reason": "Reviewed updated operating costs.",
        }, format="json")
        self.assertEqual(changed.status_code, status.HTTP_200_OK, changed.data)
        self.assertEqual(changed.data["tiers"][0]["unit_price_minor"], 36_000)

        approval = self.client.post("/api/v1/platform/billing/pricing/eligibility/", {
            "school": self.school.pk, "category": "grandfathered",
            "reason": "Signed historical agreement verified against archive.",
        }, format="json")
        self.assertEqual(approval.status_code, status.HTTP_201_CREATED, approval.data)
        second_place = self.client.post("/api/v1/platform/billing/pricing/eligibility/", {
            "school": self.other_school.pk, "category": "grandfathered",
            "reason": "Second eligible school reviewed.",
        }, format="json")
        self.assertEqual(second_place.status_code, status.HTTP_201_CREATED, second_place.data)
        third_school = School.objects.create(name="Third Academy", slug="third-academy")
        third_place = self.client.post("/api/v1/platform/billing/pricing/eligibility/", {
            "school": third_school.pk, "category": "grandfathered",
            "reason": "This should exceed the two-school limit.",
        }, format="json")
        self.assertEqual(third_place.status_code, status.HTTP_400_BAD_REQUEST)
        settings = self.client.get("/api/v1/platform/billing/pricing/")
        self.assertEqual(settings.data["grandfathered_slots_used"], 2)
        duplicate = self.client.post("/api/v1/platform/billing/pricing/eligibility/", {
            "school": self.school.pk, "category": "early_school", "expires_at": "2027-01-01T00:00:00Z",
            "reason": "Conflicting active rate.",
        }, format="json")
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertGreaterEqual(CreditPricingAuditEvent.objects.count(), 2)

        report = self.client.get("/api/v1/platform/billing/pricing/report/")
        self.assertEqual(report.status_code, status.HTTP_200_OK, report.data)
        self.assertIn("unused_balance_note", report.data)
        export = self.client.get("/api/v1/platform/billing/pricing/export/")
        self.assertEqual(export.status_code, status.HTTP_200_OK)
        self.assertIn("text/csv", export["Content-Type"])

    def test_first_finalization_charges_once_and_reprint_does_not(self):
        account = CreditAccount.objects.get(school=self.school)
        account.balance = 2
        account.save(update_fields=("balance",))
        card = self.prepare_approved_card()
        response = self.api("post", f"/api/v1/report-cards/{card['id']}/finalize/", {})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["billing"], {"credit_charged": True, "credit_balance": 1})
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 1)
        self.assertEqual(ReportCardBilling.objects.filter(school=self.school, student=self.student, academic_session=self.session, term=self.term).count(), 1)
        # A correction revision belongs to the same billable term and stays free.
        self.result.approved_total = "90"
        self.result.approved_percentage = "90"
        self.result.approved_calculation = {**self.result.approved_calculation, "calculated_total": "90", "percentage": "90"}
        self.result.save()
        correction = self.api("post", f"/api/v1/report-cards/{card['id']}/correct/", {"reason": "Corrected source"})
        self.assertEqual(correction.status_code, status.HTTP_200_OK)
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{card['id']}/review/", {}).status_code, status.HTTP_200_OK)
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{card['id']}/approve/", {}).status_code, status.HTTP_200_OK)
        revised = self.api("post", f"/api/v1/report-cards/{card['id']}/finalize/", {})
        self.assertEqual(revised.status_code, status.HTTP_200_OK, revised.data)
        self.assertFalse(revised.data["billing"]["credit_charged"])
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 1)
        self.assertEqual(CreditTransaction.objects.filter(school=self.school, kind=CreditTransaction.Kind.REPORT_CARD).count(), 1)

    def test_insufficient_credit_blocks_finalization_without_blocking_preview(self):
        CreditAccount.objects.filter(school=self.school).update(balance=0)
        card = self.prepare_approved_card()
        preview = self.api("get", f"/api/v1/report-cards/{card['id']}/pdf/?preview=true")
        self.assertEqual(preview.status_code, status.HTTP_200_OK)
        denied = self.api("post", f"/api/v1/report-cards/{card['id']}/finalize/", {})
        self.assertEqual(denied.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("credits", denied.data)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 0)
        self.assertFalse(ReportCardBilling.objects.filter(school=self.school, student=self.student, academic_session=self.session, term=self.term).exists())

    def test_download_retry_and_duplicate_finalize_do_not_charge(self):
        CreditAccount.objects.filter(school=self.school).update(balance=1)
        card = self.prepare_approved_card()
        first = self.api("post", f"/api/v1/report-cards/{card['id']}/finalize/", {})
        self.assertEqual(first.status_code, status.HTTP_200_OK, first.data)
        balance = CreditAccount.objects.get(school=self.school).balance
        pdf = self.api("get", f"/api/v1/report-cards/{card['id']}/pdf/")
        self.assertEqual(pdf.status_code, status.HTTP_200_OK)
        retry = self.api("post", f"/api/v1/report-cards/{card['id']}/finalize/", {})
        self.assertEqual(retry.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, balance)
        self.assertEqual(CreditTransaction.objects.filter(school=self.school, kind=CreditTransaction.Kind.REPORT_CARD).count(), 1)

    def test_new_term_is_a_distinct_billable_period(self):
        CreditAccount.objects.filter(school=self.school).update(balance=2)
        first = self.prepare_approved_card()
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{first['id']}/finalize/", {}).status_code, status.HTTP_200_OK)
        second_term = Term.objects.create(school=self.school, academic_session=self.session, name="Second Term", sequence=2, start_date=date(2027, 1, 10), end_date=date(2027, 4, 10))
        plan = AssessmentPlan.objects.create(
            school=self.school, academic_session=self.session, term=second_term,
            class_level=self.level, class_arm=self.arm, subject=self.subject,
            grading_scale=self.scale, name="Second Term Assessment",
            grading_scale_snapshot=self.scale_snapshot, status=AssessmentPlan.Status.PUBLISHED,
            created_by=self.admin,
        )
        result = AssessmentResult.objects.create(
            school=self.school, plan=plan, student=self.student, enrollment=self.enrollment,
            status=AssessmentResult.Status.APPROVED, approved_total="80", approved_maximum="100",
            approved_percentage="80", approved_grade="A", approved_grade_point="4",
            approved_calculation={"complete": True, "components": [{"name": "Exam", "score": "80", "max_score": "100"}]},
        )
        generated = self.api("post", "/api/v1/report-cards/generate/", {"enrollment": self.enrollment.pk, "term": second_term.pk})
        self.assertEqual(generated.status_code, status.HTTP_201_CREATED, generated.data)
        second_id = generated.data["report_card"]["id"]
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{second_id}/review/", {}).status_code, status.HTTP_200_OK)
        self.assertEqual(self.api("post", f"/api/v1/report-cards/{second_id}/approve/", {}).status_code, status.HTTP_200_OK)
        finalized = self.api("post", f"/api/v1/report-cards/{second_id}/finalize/", {})
        self.assertEqual(finalized.status_code, status.HTTP_200_OK, finalized.data)
        self.assertTrue(finalized.data["billing"]["credit_charged"])
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 0)
        self.assertEqual(ReportCardBilling.objects.filter(school=self.school, student=self.student).count(), 2)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test"})
    def test_failed_provider_status_and_cross_school_payment_lookup(self, _initialize):
        package = CreditPackage.objects.create(name="Failure pack", credits=3, price_minor=30000)
        started = self.api("post", "/api/v1/billing/purchases/", {"package": package.pk})
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        self.client.force_authenticate(self.other_admin)
        hidden = self.api("get", f"/api/v1/billing/payments/{payment.reference}/", school=self.other_school)
        self.assertEqual(hidden.status_code, status.HTTP_404_NOT_FOUND)
        self.client.force_authenticate(self.admin)
        with patch("apps.billing.views.PaystackProvider.verify", return_value={"reference": payment.reference, "status": "failed"}):
            failed = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
        self.assertEqual(failed.status_code, status.HTTP_200_OK)
        self.assertEqual(failed.data["status"], CreditPayment.Status.FAILED)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)
        self.assertFalse(CreditTransaction.objects.filter(payment=payment).exists())

    @override_settings(FLUTTERWAVE_SECRET_KEY="fw-test", FLUTTERWAVE_WEBHOOK_SECRET="fw-hook")
    @patch("apps.billing.providers.FlutterwaveProvider.initialize", return_value={"authorization_url": "https://checkout.flutterwave.com/test"})
    @patch("apps.billing.views.FlutterwaveProvider.verify")
    @patch("apps.billing.views.FlutterwaveProvider.verify_by_reference")
    def test_flutterwave_cancel_redirect_is_recorded_and_later_verified_success_can_recover(self, verify_by_reference, verify, _initialize):
        started = self.api("post", "/api/v1/billing/purchases/", {"credits": 3, "provider": "flutterwave"})
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        verify_by_reference.return_value = {"reference": payment.reference, "status": "pending"}

        cancelled = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {"status": "cancelled"})
        self.assertEqual(cancelled.status_code, status.HTTP_200_OK, cancelled.data)
        self.assertEqual(cancelled.data["status"], CreditPayment.Status.CANCELLED)
        self.assertEqual(cancelled.data["balance"], 20)
        self.assertFalse(CreditTransaction.objects.filter(payment=payment).exists())
        verify.assert_not_called()
        verify_by_reference.assert_called_once_with(payment.reference)

        verify.return_value = {
            "id": 22334455, "reference": payment.reference, "status": "success",
            "amount": payment.amount_minor, "currency": payment.currency,
            "customer": {"email": payment.customer_email},
        }
        raw = json.dumps({"event": "charge.completed", "data": {"id": 22334455, "tx_ref": payment.reference}}, separators=(",", ":")).encode()
        self.client.force_authenticate(user=None)
        delivered = self.client.post("/api/v1/webhooks/flutterwave/", data=raw, content_type="application/json", HTTP_VERIF_HASH="fw-hook")
        self.assertEqual(delivered.status_code, status.HTTP_200_OK, delivered.data)
        payment.refresh_from_db()
        self.assertEqual(payment.status, CreditPayment.Status.SUCCESS)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 23)
        self.assertEqual(CreditTransaction.objects.filter(payment=payment, kind=CreditTransaction.Kind.PURCHASE).count(), 1)
        verify.assert_called_once_with(22334455)

    @patch("apps.billing.providers.FlutterwaveProvider.initialize", return_value={"authorization_url": "https://checkout.flutterwave.com/test"})
    @patch("apps.billing.views.FlutterwaveProvider.verify_by_reference")
    def test_old_flutterwave_pending_payment_can_be_reconciled_by_reference(self, verify_by_reference, _initialize):
        started = self.api("post", "/api/v1/billing/purchases/", {"credits": 3, "provider": "flutterwave"})
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        verify_by_reference.return_value = {
            "reference": payment.reference, "status": "cancelled", "amount": payment.amount_minor,
            "currency": payment.currency, "id": "", "customer": {"email": payment.customer_email},
        }

        result = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})

        self.assertEqual(result.status_code, status.HTTP_200_OK, result.data)
        self.assertEqual(result.data["status"], CreditPayment.Status.CANCELLED)
        self.assertEqual(result.data["balance"], 20)
        verify_by_reference.assert_called_once_with(payment.reference)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test", "access_code": "test-access"})
    def test_package_price_is_server_controlled_and_verified_purchase_idempotent(self, _initialize):
        package = CreditPackage.objects.create(name="Starter", credits=5, price_minor=125000, is_active=True)
        package_details = CreditPackageSerializer(package).data
        self.assertEqual(package_details["price_naira"], "1,250.00")
        self.assertEqual(package_details["price_per_credit_naira"], "250.00")
        started = self.api("post", "/api/v1/billing/purchases/", {"package": package.pk, "amount": 1, "credits": 999})
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        self.assertEqual(started.data["amount_minor"], 175000)
        self.assertEqual(started.data["credits"], 5)
        self.assertEqual(_initialize.call_args.kwargs["amount_minor"], 175000)
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        self.assertEqual(payment.pricing_snapshot["unit_price_minor"], 35_000)
        self.assertEqual(payment.pricing_snapshot["amount_minor"], 175_000)
        pending_status = self.api("get", f"/api/v1/billing/payments/{payment.reference}/")
        self.assertEqual(pending_status.status_code, status.HTTP_200_OK)
        self.assertEqual(pending_status.data["status"], CreditPayment.Status.PENDING)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)
        verified = {"id": 12345, "reference": payment.reference, "status": "success", "amount": 175000, "currency": "NGN", "customer": {"email": payment.customer_email}}
        with patch("apps.billing.views.PaystackProvider.verify", return_value=verified) as verify:
            result = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
            self.assertEqual(result.status_code, status.HTTP_200_OK, result.data)
            self.assertEqual(result.data["status"], CreditPayment.Status.SUCCESS)
            self.assertEqual(result.data["balance"], 25)
            again = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
            self.assertEqual(again.status_code, status.HTTP_200_OK)
            self.assertEqual(again.data["balance"], 25)
            verify.assert_called_once()
        self.assertEqual(CreditTransaction.objects.filter(payment=payment, kind=CreditTransaction.Kind.PURCHASE).count(), 1)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test"})
    def test_signed_duplicate_webhooks_grant_once_and_invalid_signature_grants_nothing(self, _initialize):
        package = CreditPackage.objects.create(name="Webhook pack", credits=3, price_minor=30000)
        started = self.api("post", "/api/v1/billing/purchases/", {"package": package.pk})
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        event = {"event": "charge.success", "data": {"id": 321, "reference": payment.reference, "status": "success", "amount": payment.amount_minor, "currency": "NGN", "customer": {"email": payment.customer_email}}}
        raw = json.dumps(event, separators=(",", ":")).encode()
        signature = hmac.new(b"sk_test_unit-test", raw, hashlib.sha512).hexdigest()
        self.client.force_authenticate(user=None)
        path = "/api/v1/billing/paystack/webhook/"
        bad = self.client.post(path, data=raw, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE="invalid")
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)
        for _ in range(2):
            response = self.client.post(path, data=raw, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE=signature)
            self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 23)
        self.assertEqual(CreditTransaction.objects.filter(payment=payment).count(), 1)

    @override_settings(FLUTTERWAVE_SECRET_KEY="fw-test", FLUTTERWAVE_WEBHOOK_SECRET="fw-hook")
    @patch("apps.billing.providers.FlutterwaveProvider.initialize", return_value={"authorization_url": "https://checkout.flutterwave.com/test"})
    @patch("apps.billing.views.FlutterwaveProvider.verify")
    def test_flutterwave_credit_webhook_verifies_provider_and_credits_once(self, verify, _initialize):
        package = CreditPackage.objects.create(name="Flutterwave pack", credits=4, price_minor=40_000)
        started = self.api("post", "/api/v1/billing/purchases/", {"package": package.pk, "provider": "flutterwave"})
        self.assertEqual(started.status_code, status.HTTP_201_CREATED, started.data)
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        verify.return_value = {
            "id": 8675309, "reference": payment.reference, "status": "success",
            "amount": payment.amount_minor, "currency": payment.currency,
            "customer": {"email": payment.customer_email},
        }
        raw = json.dumps({"event": "charge.completed", "data": {"id": 8675309, "tx_ref": payment.reference}}, separators=(",", ":")).encode()
        self.client.force_authenticate(user=None)

        first = self.client.post("/api/v1/webhooks/flutterwave/", data=raw, content_type="application/json", HTTP_VERIF_HASH="fw-hook")
        duplicate = self.client.post("/api/v1/webhooks/flutterwave/", data=raw, content_type="application/json", HTTP_VERIF_HASH="fw-hook")
        self.assertEqual(first.status_code, status.HTTP_200_OK, first.data)
        self.assertEqual(duplicate.status_code, status.HTTP_200_OK, duplicate.data)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 24)
        self.assertEqual(CreditTransaction.objects.filter(payment=payment, kind=CreditTransaction.Kind.PURCHASE).count(), 1)
        verify.assert_called_once_with(8675309)

    @override_settings(BACHS_WEBHOOK_SECRET="bachs-hook")
    @patch("apps.billing.views.BachsProvider.verify")
    def test_bachs_signed_webhook_rejects_stale_signature_and_credits_once(self, verify):
        payment = CreditPayment.objects.create(
            school=self.school, package_name="Bachs pack", credits=2, amount_minor=20_000,
            provider="bachs", reference="EDU-BACHS-TEST", customer_email=self.admin.email,
            created_by=self.admin,
        )
        event = {"type": "checkout.completed", "data": {
            "checkout_id": "chk-credit-test", "reference": payment.reference,
            "status": "completed", "payment_status": "paid", "amount": "200.00",
            "currency": "NGN", "customer": {"email": payment.customer_email},
        }}
        verify.return_value = {
            "id": "charge-credit-test", "reference": payment.reference, "status": "success",
            "amount": payment.amount_minor, "currency": payment.currency,
            "customer": {"email": payment.customer_email},
        }
        raw = json.dumps(event, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        signature = hmac.new(b"bachs-hook", f"{timestamp}.".encode() + raw, hashlib.sha256).hexdigest()
        stale_timestamp = str(int(timestamp) - 301)
        stale_signature = hmac.new(b"bachs-hook", f"{stale_timestamp}.".encode() + raw, hashlib.sha256).hexdigest()
        self.client.force_authenticate(user=None)

        stale = self.client.post(
            "/api/v1/billing/bachs/webhook/", data=raw, content_type="application/json",
            HTTP_X_BACHS_SIGNATURE_V2=f"t={stale_timestamp},v1={stale_signature}",
        )
        self.assertEqual(stale.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)

        accepted = self.client.post(
            "/api/v1/billing/bachs/webhook/", data=raw, content_type="application/json",
            HTTP_X_BACHS_SIGNATURE_V2=f"t={timestamp},v1={signature}",
        )
        repeated = self.client.post(
            "/api/v1/billing/bachs/webhook/", data=raw, content_type="application/json",
            HTTP_X_BACHS_SIGNATURE_V2=f"t={timestamp},v1={signature}",
        )
        self.assertEqual(accepted.status_code, status.HTTP_200_OK, accepted.data)
        self.assertEqual(repeated.status_code, status.HTTP_200_OK, repeated.data)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 22)
        self.assertEqual(CreditTransaction.objects.filter(payment=payment, kind=CreditTransaction.Kind.PURCHASE).count(), 1)
        verify.assert_called_once_with("chk-credit-test", connected_account_id="")

    @override_settings(BACHS_WEBHOOK_SECRET="bachs-hook")
    @patch("apps.billing.views.BachsProvider.verify")
    def test_bachs_paid_webhook_does_not_credit_until_server_verification_succeeds(self, verify):
        payment = CreditPayment.objects.create(
            school=self.school, package_name="Unsettled Bachs pack", credits=5, amount_minor=50_000,
            provider="bachs", reference="EDU-BACHS-PENDING", customer_email=self.admin.email,
            created_by=self.admin,
        )
        verify.return_value = {
            "id": "charge-pending-test", "reference": payment.reference, "status": "pending",
            "amount": payment.amount_minor, "currency": payment.currency,
        }
        event = {"type": "checkout.completed", "data": {
            "checkout_id": "chk-pending-test", "reference": payment.reference,
            "status": "completed", "payment_status": "paid", "amount": "500.00", "currency": "NGN",
        }}
        raw = json.dumps(event, separators=(",", ":")).encode()
        timestamp = str(int(time.time()))
        signature = hmac.new(b"bachs-hook", f"{timestamp}.".encode() + raw, hashlib.sha256).hexdigest()
        self.client.force_authenticate(user=None)

        response = self.client.generic(
            "POST", "/api/v1/billing/bachs/webhook/", raw, content_type="application/json",
            HTTP_X_BACHS_SIGNATURE_V2=f"t={timestamp},v1={signature}",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertFalse(response.data.get("reconciliation_required", False))
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)
        self.assertFalse(CreditTransaction.objects.filter(payment=payment, kind=CreditTransaction.Kind.PURCHASE).exists())
        verify.assert_called_once_with("chk-pending-test", connected_account_id="")

    @override_settings(FLUTTERWAVE_WEBHOOK_SECRET="fw-refund-hook")
    def test_flutterwave_refund_webhook_creates_one_reconciliation_item_without_silent_credit_clawback(self):
        payment = CreditPayment.objects.create(
            school=self.school, package_name="Refunded Flutterwave pack", credits=2,
            amount_minor=20_000, provider="flutterwave", reference="EDU-FLW-REFUND",
            provider_transaction_id="778899", customer_email=self.admin.email,
            created_by=self.admin, status=CreditPayment.Status.SUCCESS,
        )
        event = {"event": "refund.completed", "data": {
            "id": "RF-22", "tx_id": "778899", "status": "completed",
            "amount_refunded": 200.00,
        }}
        raw = json.dumps(event, separators=(",", ":")).encode()
        self.client.force_authenticate(user=None)

        first = self.client.post("/api/v1/webhooks/flutterwave/", data=raw, content_type="application/json", HTTP_VERIF_HASH="fw-refund-hook")
        duplicate = self.client.post("/api/v1/webhooks/flutterwave/", data=raw, content_type="application/json", HTTP_VERIF_HASH="fw-refund-hook")

        self.assertEqual(first.status_code, status.HTTP_200_OK, first.data)
        self.assertTrue(first.data["reconciliation_required"])
        self.assertEqual(duplicate.status_code, status.HTTP_200_OK, duplicate.data)
        self.assertEqual(payment.reconciliation_issues.filter(kind="provider_refund").count(), 1)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 20)

    @patch("apps.billing.providers.PaystackProvider.initialize", return_value={"authorization_url": "https://checkout.paystack.com/test"})
    def test_processed_refund_is_audited_without_automatic_negative_balance(self, _initialize):
        package = CreditPackage.objects.create(name="Refund pack", credits=2, price_minor=20000)
        started = self.api("post", "/api/v1/billing/purchases/", {"package": package.pk})
        payment = CreditPayment.objects.get(reference=started.data["reference"])
        success = {"id": 789, "reference": payment.reference, "status": "success", "amount": payment.amount_minor, "currency": "NGN", "customer": {"email": payment.customer_email}}
        with patch("apps.billing.views.PaystackProvider.verify", return_value=success):
            paid = self.api("post", f"/api/v1/billing/payments/{payment.reference}/", {})
        self.assertEqual(paid.data["status"], CreditPayment.Status.SUCCESS)
        data = {"transaction_reference": payment.reference, "status": "processed", "amount": "20000", "currency": "NGN"}
        event = {"event": "refund.processed", "data": data}
        raw = json.dumps(event, separators=(",", ":")).encode()
        signature = hmac.new(b"sk_test_unit-test", raw, hashlib.sha512).hexdigest()
        self.client.force_authenticate(user=None)
        response = self.client.post("/api/v1/billing/paystack/webhook/", data=raw, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE=signature)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        payment.refresh_from_db()
        self.assertEqual(payment.status, CreditPayment.Status.REVERSED)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 22)
        self.assertTrue(payment.reconciliation_issues.filter(kind="payment_reversal").exists())

    def test_tenant_and_role_scoping_and_platform_adjustment_audit(self):
        self.client.force_authenticate(self.teacher_user)
        denied = self.api("get", "/api/v1/billing/credits/")
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        self.client.force_authenticate(self.other_admin)
        hidden = self.api("get", "/api/v1/billing/credits/", school=self.other_school)
        self.assertEqual(hidden.status_code, status.HTTP_200_OK)
        self.assertEqual(hidden.data["balance"], 0)
        self.client.force_authenticate(user=None)
        platform_user = self.make_user("platform-billing", "school_admin", self.school)
        platform_user.is_superuser = True
        platform_user.save(update_fields=("is_superuser",))
        self.client.force_authenticate(platform_user)
        adjusted = self.client.post("/api/v1/platform/billing/adjustments/", {"school": self.school.pk, "amount": 2, "reason": "Approved launch grant", "reference_key": "grant:launch:one"}, format="json")
        self.assertEqual(adjusted.status_code, status.HTTP_201_CREATED, adjusted.data)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 22)
        duplicate = self.client.post("/api/v1/platform/billing/adjustments/", {"school": self.school.pk, "amount": 2, "reason": "Duplicate", "reference_key": "grant:launch:one"}, format="json")
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)


@skipUnlessDBFeature("has_select_for_update")
class BillingConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        User = get_user_model()
        self.school = School.objects.create(name="Concurrency School", slug="concurrency-school")
        self.user = User.objects.create_user(username="concurrent-admin", email="concurrent@example.test", password="test-password")
        session = AcademicSession.objects.create(school=self.school, name="2026/2027", start_date=date(2026, 9, 1), end_date=date(2027, 6, 30))
        term = Term.objects.create(school=self.school, academic_session=session, name="First Term", sequence=1, start_date=date(2026, 9, 1), end_date=date(2026, 12, 20))
        level = ClassLevel.objects.create(school=self.school, name="JSS 1", code="JSS1")
        arm = ClassArm.objects.create(school=self.school, class_level=level, name="A")
        student = Student.objects.create(school=self.school, admission_number="CON-1", first_name="Test", last_name="Student")
        enrollment = StudentEnrollment.objects.create(school=self.school, student=student, academic_session=session, class_level=level, class_arm=arm, enrollment_date=date(2026, 9, 1))
        self.card = ReportCard.objects.create(school=self.school, student=student, enrollment=enrollment, academic_session=session, term=term, class_level=level, class_arm=arm, identifier="RC-CONCURRENT", created_by=self.user, status=ReportCard.Status.APPROVED)
        self.revision = ReportCardRevision.objects.create(report_card=self.card, revision_number=1, status=ReportCardRevision.Status.APPROVED, generated_by=self.user)
        CreditAccount.objects.create(school=self.school, balance=1)

    def test_parallel_finalization_spends_one_credit(self):
        from threading import Barrier
        barrier = Barrier(2)

        def finalize():
            from apps.billing.services import finalize_report_card_with_credit
            from django.core.exceptions import ValidationError
            from django.db import close_old_connections
            close_old_connections()
            barrier.wait()
            try:
                card = ReportCard.objects.get(pk=self.card.pk)
                with patch("apps.billing.services.validate_revision_ready"):
                    finalize_report_card_with_credit(card, self.user)
                return "finalized"
            except ValidationError:
                return "already-finalized"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _index: finalize(), range(2)))
        self.assertEqual(outcomes.count("finalized"), 1)
        self.assertEqual(CreditAccount.objects.get(school=self.school).balance, 0)
        self.assertEqual(CreditTransaction.objects.filter(kind=CreditTransaction.Kind.REPORT_CARD).count(), 1)
