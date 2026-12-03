import hashlib
import hmac
import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.report_cards.models import ReportCard, ReportCardAuditEvent, ReportCardRevision
from apps.report_cards.services import validate_revision_ready
from apps.schools.models import School
from apps.academics.models import AcademicSession, Term

from .models import (
    CreditAccount, CreditPayment, CreditTransaction, ReconciliationIssue,
    ReportCardBilling, StaffSeatAccount, StaffSeatPlan, CreditPricingAuditEvent,
    CreditPricingSettings, CreditPricingTier, SchoolCreditPricingEligibility,
)
from .providers import BachsProvider, FlutterwaveProvider, PaystackProvider
from .pricing import quote_credit_purchase


def paystack_signature_is_valid(raw_body, signature):
    secret = getattr(settings, "PAYSTACK_SECRET_KEY", "")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


def flutterwave_signature_is_valid(signature):
    secret = getattr(settings, "FLUTTERWAVE_WEBHOOK_SECRET", "")
    return bool(secret and signature and hmac.compare_digest(secret, signature))


def bachs_signature_is_valid(raw_body, headers):
    secret = getattr(settings, "BACHS_WEBHOOK_SECRET", "")
    if not secret:
        return False
    v2 = headers.get("x-bachs-signature-v2", "")
    timestamp_header = headers.get("x-bachs-timestamp", "")
    signatures = []
    timestamp = ""
    if v2:
        for part in v2.split(","):
            key, separator, value = part.strip().partition("=")
            if separator and key == "t":
                timestamp = value
            elif separator and key == "v1":
                signatures.append(value)
    else:
        timestamp = timestamp_header
        signature = headers.get("x-bachs-signature", "")
        if signature:
            signatures.append(signature)
    try:
        sent_at = int(timestamp)
    except (TypeError, ValueError):
        return False
    if not signatures or abs(timezone.now().timestamp() - sent_at) > 300:
        return False
    signed_payload = f"{sent_at}.".encode("ascii") + raw_body
    expected = hmac.new(secret.encode(), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, signature) for signature in signatures)


@transaction.atomic
def _locked_account(school):
    # Locking the parent school serializes account creation and balance changes even
    # when two first-ever requests race before a CreditAccount row exists.
    School.objects.select_for_update().get(pk=school.pk)
    account, _ = CreditAccount.objects.get_or_create(school=school)
    return CreditAccount.objects.select_for_update().get(pk=account.pk)


def current_balance(school):
    account, _ = CreditAccount.objects.get_or_create(school=school)
    return account.balance


@transaction.atomic
def initialize_purchase(school, user, package=None, provider_name="paystack", provider=None, *, credits=None, academic_session=None, term=None, purchase_scope=CreditPayment.PurchaseScope.TERM):
    provider_name = (provider_name or "flutterwave").lower()
    providers = {"flutterwave": FlutterwaveProvider, "bachs": BachsProvider, "paystack": PaystackProvider}
    provider_class = providers.get(provider_name)
    if provider_class is None:
        raise ValidationError({"provider": "Choose Flutterwave, Bachs, or Paystack."})
    provider = provider or provider_class()
    email = (user.email or "").strip()
    if not email:
        raise ValidationError({"email": "A valid account email is required to purchase credits."})
    if credits is None:
        if package is None:
            raise ValidationError({"credits": "Enter a credit quantity."})
        credits = package.credits
    quote = quote_credit_purchase(
        school=school, credits=credits, purchase_scope=purchase_scope,
        academic_session=academic_session, term=term, lock_eligibility=True,
    )
    if quote["eligibility_status"] == "reserved":
        raise ValidationError({"pricing": "This special school rate is reserved by a pending checkout. Verify or complete that payment first."})
    reference = f"EDU{secrets.token_hex(14)}"
    pricing_snapshot = dict(quote["pricing_snapshot"])
    pricing_snapshot.update({
        "total_discount_minor": quote["total_discount_minor"],
        "academic_session_id": quote["academic_session_id"],
        "academic_session_name": quote["academic_session_name"],
        "term_id": quote["term_id"],
        "term_name": quote["term_name"],
        "eligibility_id": quote["eligibility_id"],
        "eligibility_expires_at": quote["eligibility_expires_at"],
        "active_student_count": quote["active_student_count"],
        "required_full_session_credits": quote["required_full_session_credits"],
    })
    payment = CreditPayment.objects.create(
        school=school, package=package,
        package_name=package.name if package else f"{int(credits):,} report-card credits",
        credits=quote["credits"], amount_minor=quote["amount_minor"],
        base_amount_minor=quote["base_amount_minor"], gross_amount_minor=quote["gross_amount_minor"],
        unit_price_minor=quote["unit_price_minor"], volume_discount_minor=quote["volume_discount_minor"],
        special_discount_minor=quote["special_discount_minor"], session_discount_minor=quote["session_discount_minor"],
        pricing_category=quote["pricing_category"], purchase_scope=purchase_scope,
        academic_session_id=quote["academic_session_id"], term_id=quote["term_id"],
        pricing_eligibility_id=quote["eligibility_id"], pricing_snapshot=pricing_snapshot,
        provider=provider_name,
        reference=reference, customer_email=email, created_by=user,
    )
    CreditPricingAuditEvent.objects.create(
        action="purchase_initialized", actor=user, school=school, eligibility_id=quote["eligibility_id"],
        payment=payment, reason="Server-calculated credit pricing saved before provider checkout.",
        after_snapshot=pricing_snapshot,
    )
    callback_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/app/billing?reference={reference}"
    if not settings.DEBUG and not callback_url.startswith("https://"):
        raise ValidationError({"callback_url": "Billing checkout requires an HTTPS frontend callback in production."})
    checkout = provider.initialize(email=email, amount_minor=quote["amount_minor"], reference=reference, callback_url=callback_url)
    if not checkout.get("authorization_url", "").startswith("https://"):
        raise ValidationError({"payment": "The provider returned an invalid checkout URL."})
    payment.authorization_url = checkout["authorization_url"]
    payment.provider_metadata = {
        "access_code": checkout.get("access_code", ""),
        "checkout_id": checkout.get("checkout_id", ""),
    }
    if checkout.get("checkout_id"):
        payment.provider_transaction_id = str(checkout["checkout_id"])
    payment.save(update_fields=("authorization_url", "provider_metadata", "provider_transaction_id", "updated_at"))
    return payment


@transaction.atomic
def initialize_staff_seat_purchase(school, user, seats, provider_name="flutterwave"):
    provider_name = (provider_name or "flutterwave").lower()
    providers = {"flutterwave": FlutterwaveProvider, "bachs": BachsProvider, "paystack": PaystackProvider}
    provider_class = providers.get(provider_name)
    if provider_class is None:
        raise ValidationError({"provider": "Choose Flutterwave, Bachs, or Paystack."})
    email = (user.email or "").strip()
    if not email:
        raise ValidationError({"email": "A valid account email is required to purchase staff seats."})
    seats = int(seats)
    plan = StaffSeatPlan.current()
    amount_minor = plan.additional_seat_price_minor * seats
    reference = f"EDU{secrets.token_hex(14)}"
    payment = CreditPayment.objects.create(
        school=school, product_type=CreditPayment.ProductType.STAFF_SEATS, seat_count=seats,
        package_name=f"{seats} additional staff seat{'s' if seats != 1 else ''}",
        credits=0, amount_minor=amount_minor, provider=provider_name, reference=reference,
        customer_email=email, created_by=user,
    )
    callback_url = f"{settings.FRONTEND_BASE_URL.rstrip('/')}/app/staff?reference={reference}"
    if not settings.DEBUG and not callback_url.startswith("https://"):
        raise ValidationError({"callback_url": "Checkout requires an HTTPS frontend callback in production."})
    provider = provider_class()
    if provider_name == "flutterwave":
        checkout = provider.initialize(email=email, amount_minor=amount_minor, reference=reference, callback_url=callback_url, title="EDUstacked staff seats", description=payment.package_name)
    else:
        checkout = provider.initialize(email=email, amount_minor=amount_minor, reference=reference, callback_url=callback_url)
    if not checkout.get("authorization_url", "").startswith("https://"):
        raise ValidationError({"payment": "The provider returned an invalid checkout URL."})
    payment.authorization_url = checkout["authorization_url"]
    payment.provider_metadata = {"access_code": checkout.get("access_code", ""), "checkout_id": checkout.get("checkout_id", "")}
    payment.provider_transaction_id = str(checkout.get("checkout_id", ""))
    payment.save(update_fields=("authorization_url", "provider_metadata", "provider_transaction_id", "updated_at"))
    return payment


def _validated_success(payment, data):
    expected_amount = payment.amount_minor
    try:
        amount = int(data.get("amount"))
    except (TypeError, ValueError):
        amount = -1
    if (
        data.get("status") != "success"
        or data.get("reference") != payment.reference
        or amount != expected_amount
        or data.get("currency") != payment.currency
    ):
        raise ValidationError({"payment": "Verified provider transaction does not match this purchase."})


@transaction.atomic
def apply_provider_result(payment, data):
    payment = CreditPayment.objects.select_for_update().select_related("school").get(pk=payment.pk)
    reference = data.get("reference")
    if reference != payment.reference:
        raise ValidationError({"payment": "Provider reference does not match this purchase."})
    status = data.get("status")
    if status == "success":
        _validated_success(payment, data)
        if payment.status == CreditPayment.Status.REVERSED:
            return payment
        special_eligibility = None
        if payment.pricing_category in {
            CreditPayment.PricingCategory.GRANDFATHERED,
            CreditPayment.PricingCategory.EARLY_SCHOOL,
        } and payment.pricing_eligibility_id:
            special_eligibility = SchoolCreditPricingEligibility.objects.select_for_update().get(pk=payment.pricing_eligibility_id)
            prior_verified_purchase = CreditPayment.objects.filter(
                school=payment.school,
                product_type=CreditPayment.ProductType.REPORT_CARD_CREDITS,
                status__in=(CreditPayment.Status.SUCCESS, CreditPayment.Status.REVERSED),
                verified_at__isnull=False,
            ).exclude(pk=payment.pk).exists()
            already_used = payment.status != CreditPayment.Status.SUCCESS and (
                bool(special_eligibility.consumed_at)
                or (payment.pricing_category == CreditPayment.PricingCategory.GRANDFATHERED and prior_verified_purchase)
            )
            if already_used:
                issue_kind = "early_school_discount_reuse" if payment.pricing_category == CreditPayment.PricingCategory.EARLY_SCHOOL else "grandfathered_discount_reuse"
                payment.status = CreditPayment.Status.REVERSED
                payment.verified_at = timezone.now()
                payment.provider_transaction_id = str(data.get("id", ""))
                payment.save(update_fields=("status", "verified_at", "provider_transaction_id", "updated_at"))
                ReconciliationIssue.objects.get_or_create(
                    kind=issue_kind, provider_reference=payment.reference,
                    defaults={"school": payment.school, "payment": payment,
                              "description": "A second checkout using a one-time special school rate completed after the benefit had already been consumed. Credits were not added; refund or manual pricing reconciliation is required."},
                )
                CreditPricingAuditEvent.objects.create(
                    action="purchase_price_reconciliation", actor=None, school=payment.school,
                    eligibility=special_eligibility, payment=payment,
                    reason="Verified provider payment arrived after the one-time special school rate was consumed.",
                    before_snapshot={"status": CreditPayment.Status.PENDING},
                    after_snapshot={"status": CreditPayment.Status.REVERSED, "credit_allocation": "held_for_reconciliation"},
                )
                return payment
        if payment.status != CreditPayment.Status.SUCCESS:
            if payment.product_type == CreditPayment.ProductType.STAFF_SEATS:
                account, _ = StaffSeatAccount.objects.select_for_update().get_or_create(school=payment.school)
                account.purchased_seats += payment.seat_count
                account.save(update_fields=("purchased_seats", "updated_at"))
            else:
                account = _locked_account(payment.school)
                account.balance += payment.credits
                account.save(update_fields=("balance", "updated_at"))
                CreditTransaction.objects.create(
                    school=payment.school, kind=CreditTransaction.Kind.PURCHASE,
                    amount=payment.credits, description=f"Verified purchase: {payment.package_name}",
                    payment=payment, actor=None, reference_key=f"payment:{payment.reference}",
                    metadata={"provider": payment.provider, "provider_transaction_id": str(data.get("id", "")), "pricing": payment.pricing_snapshot},
                )
            if special_eligibility and special_eligibility.consumed_at is None:
                special_eligibility.consumed_at = timezone.now()
                special_eligibility.save(update_fields=("consumed_at", "updated_at"))
                consumed_action = "early_school_benefit_consumed" if payment.pricing_category == CreditPayment.PricingCategory.EARLY_SCHOOL else "grandfathered_benefit_consumed"
                CreditPricingAuditEvent.objects.create(
                    action=consumed_action, actor=None, school=payment.school,
                    eligibility=special_eligibility, payment=payment,
                    reason="The one-time special school rate was consumed by a verified payment.",
                    after_snapshot=payment.pricing_snapshot,
                )
            CreditPricingAuditEvent.objects.create(
                action="purchase_verified", actor=None, school=payment.school, eligibility=special_eligibility,
                payment=payment, reason="Provider payment verified and credits added to the school wallet.",
                after_snapshot={**payment.pricing_snapshot, "provider_transaction_id": str(data.get("id", "")), "verified_at": timezone.now().isoformat()},
            )
        payment.status = CreditPayment.Status.SUCCESS
        payment.verified_at = timezone.now()
        payment.provider_transaction_id = str(data.get("id", ""))
        payment.save(update_fields=("status", "verified_at", "provider_transaction_id", "updated_at"))
    elif status in {"failed", "abandoned", "cancelled", "canceled", "reversed"}:
        if status == "reversed" and payment.status == CreditPayment.Status.SUCCESS:
            payment.status = CreditPayment.Status.REVERSED
            payment.save(update_fields=("status", "updated_at"))
            ReconciliationIssue.objects.get_or_create(
                kind="payment_reversal", provider_reference=payment.reference,
                defaults={"school": payment.school, "payment": payment,
                          "description": "Provider reports a reversal. Credits were not automatically removed; reconcile against the remaining balance and approved refund policy."},
            )
        elif payment.status == CreditPayment.Status.PENDING:
            payment.status = (
                CreditPayment.Status.CANCELLED
                if status in {"cancelled", "canceled", "abandoned"}
                else CreditPayment.Status.FAILED
            )
            payment.save(update_fields=("status", "updated_at"))
            CreditPricingAuditEvent.objects.create(
                action="purchase_cancelled" if payment.status == CreditPayment.Status.CANCELLED else "purchase_failed",
                actor=None, school=payment.school,
                eligibility=payment.pricing_eligibility, payment=payment,
                reason=(
                    "Provider checkout was cancelled or abandoned; no credits were added."
                    if payment.status == CreditPayment.Status.CANCELLED
                    else "Provider verification confirmed that the payment was not completed; no credits were added."
                ),
                after_snapshot={**payment.pricing_snapshot, "status": payment.status},
            )
    return payment


@transaction.atomic
def finalize_report_card_with_credit(card, actor, reason=""):
    card = ReportCard.objects.select_for_update().select_related(
        "school", "student", "academic_session", "term"
    ).get(pk=card.pk)
    revision = card.revisions.select_for_update().get(revision_number=card.current_revision)
    if card.status != ReportCard.Status.APPROVED or revision.status != ReportCardRevision.Status.APPROVED:
        raise ValidationError({"status": "Only an approved report card can be finalized."})
    validate_revision_ready(revision, card)
    School.objects.select_for_update().get(pk=card.school_id)
    existing = ReportCardBilling.objects.filter(
        school_id=card.school_id, student_id=card.student_id,
        academic_session_id=card.academic_session_id, term_id=card.term_id,
    ).first()
    account = None
    if existing is None:
        account = _locked_account(card.school)
        if account.balance < 1:
            raise ValidationError({"credits": "No report-card credits are available. Purchase credits to publish this student's first report card for the term."})
    now = timezone.now()
    revision.status = ReportCardRevision.Status.FINALIZED
    revision.finalized_by = actor
    revision.finalized_at = now
    revision.save(update_fields=("status", "finalized_by", "finalized_at"))
    card.status = ReportCard.Status.FINALIZED
    card.finalized_by = actor
    card.finalized_at = now
    card.save(update_fields=("status", "finalized_by", "finalized_at", "updated_at"))
    if existing is None:
        billing = ReportCardBilling.objects.create(
            school=card.school, student=card.student,
            academic_session=card.academic_session, term=card.term,
            report_card=card, revision=revision, charged_at=now,
        )
        account.balance -= 1
        account.save(update_fields=("balance", "updated_at"))
        CreditTransaction.objects.create(
            school=card.school, kind=CreditTransaction.Kind.REPORT_CARD,
            amount=-1, description=f"First publication for {card.student} — {card.term}",
            report_card_billing=billing, actor=actor,
            reference_key=f"report-card:{card.school_id}:{card.student_id}:{card.academic_session_id}:{card.term_id}",
        )
        charged = True
        balance = account.balance
    else:
        existing.report_card = card
        existing.revision = revision
        existing.save(update_fields=("report_card", "revision"))
        charged = False
        balance = current_balance(card.school)
    ReportCardAuditEvent.objects.create(
        report_card=card, revision=revision, actor=actor, action="finalized",
        reason=reason, metadata={"credit_charged": charged, "credit_balance": balance},
    )
    from apps.parent_portal.services import notify_guardians_for_student

    notify_guardians_for_student(
        card.student, f"report-card:{card.pk}:revision:{revision.pk}:published",
        "report_card_published", "Report card published",
        "A finalized report card is available in the parent portal.",
    )
    return card, revision, {"credit_charged": charged, "credit_balance": balance}


@transaction.atomic
def platform_adjustment(school, actor, amount, reason, reference_key):
    if not reason.strip():
        raise ValidationError({"reason": "An adjustment reason is required."})
    if not reference_key.strip():
        raise ValidationError({"reference_key": "An idempotency reference is required."})
    if CreditTransaction.objects.filter(reference_key=reference_key).exists():
        raise ValidationError({"reference_key": "This adjustment reference has already been used."})
    account = _locked_account(school)
    if amount == 0 or account.balance + amount < 0:
        raise ValidationError({"amount": "Adjustment must be nonzero and cannot make the credit balance negative."})
    account.balance += amount
    account.save(update_fields=("balance", "updated_at"))
    return CreditTransaction.objects.create(
        school=school, kind=CreditTransaction.Kind.ADJUSTMENT, amount=amount,
        description=reason.strip(), actor=actor, reference_key=reference_key.strip(),
    )
