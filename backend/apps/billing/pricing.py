"""Server-authoritative report-card credit pricing and quote generation."""
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from apps.academics.models import AcademicSession, Term
from apps.students.models import Student, StudentEnrollment

from .models import (
    CreditPayment, CreditPricingSettings, CreditPricingTier,
    SchoolCreditPricingEligibility,
)

STANDARD_BASE_PRICE_MINOR = 35_000  # ₦350 in kobo
GRANDFATHERED_UNIT_PRICE_MINOR = 10_000  # ₦100 in kobo
EARLY_SCHOOL_UNIT_PRICE_MINOR = 27_500  # ₦275 in kobo
GRANDFATHERED_STUDENT_LIMIT = 100


def grandfathered_eligibilities():
    return SchoolCreditPricingEligibility.objects.filter(
        category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
    ).filter(
        Q(is_active=True)
        | Q(consumed_at__isnull=False)
        | Q(payments__status__in=(CreditPayment.Status.PENDING, CreditPayment.Status.SUCCESS)),
    ).distinct()


def active_tiers():
    return list(CreditPricingTier.objects.order_by("min_credits", "id"))


def quote_credit_purchase(*, school, credits, purchase_scope="term", academic_session=None, term=None, lock_eligibility=False):
    try:
        credits = int(credits)
    except (TypeError, ValueError):
        raise ValidationError({"credits": "Enter a whole-number credit quantity."}) from None
    if credits < 1 or credits > 1_000_000:
        raise ValidationError({"credits": "Choose between 1 and 1,000,000 credits."})
    if purchase_scope not in CreditPayment.PurchaseScope.values:
        raise ValidationError({"purchase_scope": "Choose a termly or full-session purchase."})

    if academic_session is not None and not isinstance(academic_session, AcademicSession):
        academic_session = AcademicSession.objects.filter(pk=academic_session, school=school).first()
        if academic_session is None:
            raise ValidationError({"academic_session": "Choose an academic session belonging to this school."})
    if term is not None and not isinstance(term, Term):
        term = Term.objects.filter(pk=term, school=school).select_related("academic_session").first()
        if term is None:
            raise ValidationError({"term": "Choose a term belonging to this school."})
    if academic_session and academic_session.school_id != school.pk:
        raise ValidationError({"academic_session": "Choose an academic session belonging to this school."})
    if term and term.school_id != school.pk:
        raise ValidationError({"term": "Choose a term belonging to this school."})
    if term and academic_session and term.academic_session_id != academic_session.pk:
        raise ValidationError({"term": "The selected term does not belong to the selected academic session."})
    if term and academic_session is None:
        academic_session = term.academic_session

    required_full_session_credits = 0
    active_student_count = 0
    if purchase_scope == CreditPayment.PurchaseScope.FULL_SESSION:
        if academic_session is None or term is not None:
            raise ValidationError({"academic_session": "Choose one academic session and leave the individual term blank for a full-session purchase."})
        sequences = list(academic_session.terms.order_by("sequence").values_list("sequence", flat=True))
        if sequences != [1, 2, 3]:
            raise ValidationError({"academic_session": "A full-session purchase needs all three terms set up for that session."})
        active_student_count = StudentEnrollment.objects.filter(
            school=school,
            academic_session=academic_session,
            status=StudentEnrollment.Status.ACTIVE,
        ).values("student_id").distinct().count()
        required_full_session_credits = active_student_count * 3
        if required_full_session_credits < 1:
            raise ValidationError({"purchase_scope": "A full-session purchase requires at least one active student enrollment in this session."})
        if credits < required_full_session_credits:
            raise ValidationError({"credits": f"A full-session purchase must cover at least {required_full_session_credits} credits for {active_student_count} active students across three terms."})
    elif term and academic_session is None:
        raise ValidationError({"academic_session": "Choose the academic session for the selected term."})

    tiers = active_tiers()
    tier = next((item for item in tiers if item.min_credits <= credits and (item.max_credits is None or credits <= item.max_credits)), None)
    if tier is None:
        raise ValidationError({"credits": "No active standard price tier covers this quantity. Contact the platform owner."})
    base_unit_price = tiers[0].unit_price_minor if tiers else STANDARD_BASE_PRICE_MINOR
    unit_price = tier.unit_price_minor
    pricing_category = CreditPayment.PricingCategory.STANDARD
    eligibility = None
    eligibility_status = "not_applicable"
    grandfathered_active_students = None
    now = timezone.now()
    eligibility_query = SchoolCreditPricingEligibility.objects.filter(school=school, is_active=True).order_by("-approved_at")
    if lock_eligibility:
        eligibility_query = eligibility_query.select_for_update()
    eligibility = eligibility_query.first()

    is_expired = bool(eligibility and eligibility.expires_at and eligibility.expires_at <= now)
    if is_expired:
        eligibility_status = "expired"
    elif eligibility and eligibility.category == SchoolCreditPricingEligibility.Category.GRANDFATHERED:
        grandfathered_active_students = Student.objects.filter(school=school, status=Student.Status.ACTIVE).count()
        place_ids = list(grandfathered_eligibilities().order_by("approved_at", "id").values_list("id", flat=True)[:2])
        pending_reservation = CreditPayment.objects.filter(
            pricing_eligibility=eligibility,
            status=CreditPayment.Status.PENDING,
        ).exists()
        prior_paid_term = CreditPayment.objects.filter(
            school=school,
            product_type=CreditPayment.ProductType.REPORT_CARD_CREDITS,
            status__in=(CreditPayment.Status.SUCCESS, CreditPayment.Status.REVERSED),
            verified_at__isnull=False,
        ).exists()
        another_pending_checkout = CreditPayment.objects.filter(
            school=school,
            product_type=CreditPayment.ProductType.REPORT_CARD_CREDITS,
            status=CreditPayment.Status.PENDING,
        ).exists()
        if eligibility.pk not in place_ids:
            eligibility_status = "no_grandfathered_place"
        elif grandfathered_active_students > GRANDFATHERED_STUDENT_LIMIT:
            eligibility_status = "student_limit_exceeded"
        elif eligibility.consumed_at:
            eligibility_status = "consumed"
        elif prior_paid_term:
            eligibility_status = "prior_paid_term"
        elif purchase_scope != CreditPayment.PurchaseScope.TERM or term is None:
            eligibility_status = "termly_purchase_only"
        elif pending_reservation:
            eligibility_status = "reserved"
        elif another_pending_checkout:
            eligibility_status = "checkout_pending"
        else:
            pricing_category = CreditPayment.PricingCategory.GRANDFATHERED
            unit_price = GRANDFATHERED_UNIT_PRICE_MINOR
            eligibility_status = "available"
    elif eligibility and eligibility.category == SchoolCreditPricingEligibility.Category.EARLY_SCHOOL:
        if eligibility.consumed_at:
            eligibility_status = "consumed"
        elif term and term.sequence == 1 and purchase_scope == CreditPayment.PurchaseScope.TERM:
            pending_reservation = CreditPayment.objects.filter(
                pricing_eligibility=eligibility,
                status=CreditPayment.Status.PENDING,
            ).exists()
            if pending_reservation:
                eligibility_status = "reserved"
            else:
                pricing_category = CreditPayment.PricingCategory.EARLY_SCHOOL
                unit_price = EARLY_SCHOOL_UNIT_PRICE_MINOR
                eligibility_status = "available"
        else:
            eligibility_status = "first_term_only"
    elif eligibility and eligibility.category == SchoolCreditPricingEligibility.Category.EARLY_SCHOOL:
        eligibility_status = "expired"

    base_amount_minor = credits * base_unit_price
    gross_amount_minor = credits * unit_price
    volume_discount_minor = max(0, (base_unit_price - unit_price) * credits) if pricing_category == CreditPayment.PricingCategory.STANDARD else 0
    special_discount_minor = max(0, base_amount_minor - gross_amount_minor) if pricing_category in {
        CreditPayment.PricingCategory.GRANDFATHERED,
        CreditPayment.PricingCategory.EARLY_SCHOOL,
    } else 0
    pricing_settings = CreditPricingSettings.current()
    session_discount_minor = 0
    if purchase_scope == CreditPayment.PurchaseScope.FULL_SESSION and pricing_category == CreditPayment.PricingCategory.STANDARD:
        session_discount_minor = int((Decimal(gross_amount_minor) * Decimal(pricing_settings.full_session_discount_basis_points) / Decimal(10_000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    amount_minor = gross_amount_minor - session_discount_minor
    total_discount_minor = volume_discount_minor + special_discount_minor + session_discount_minor
    snapshot = {
        "credits": credits,
        "pricing_category": pricing_category,
        "purchase_scope": purchase_scope,
        "unit_price_minor": unit_price,
        "base_amount_minor": base_amount_minor,
        "gross_amount_minor": gross_amount_minor,
        "volume_discount_minor": volume_discount_minor,
        "special_discount_minor": special_discount_minor,
        "session_discount_minor": session_discount_minor,
        "full_session_discount_basis_points": pricing_settings.full_session_discount_basis_points if session_discount_minor else 0,
        "amount_minor": amount_minor,
        "tier_min_credits": tier.min_credits,
        "tier_max_credits": tier.max_credits,
    }
    return {
        **snapshot,
        "total_discount_minor": total_discount_minor,
        "tier_min_credits": tier.min_credits,
        "tier_max_credits": tier.max_credits,
        "academic_session_id": academic_session.pk if academic_session else None,
        "academic_session_name": academic_session.name if academic_session else "",
        "term_id": term.pk if term else None,
        "term_name": term.name if term else "",
        "eligibility_id": eligibility.pk if pricing_category in {CreditPayment.PricingCategory.GRANDFATHERED, CreditPayment.PricingCategory.EARLY_SCHOOL} else None,
        "eligibility_status": eligibility_status,
        "eligibility_expires_at": eligibility.expires_at.isoformat() if eligibility and eligibility.expires_at else None,
        "active_student_count": active_student_count,
        "grandfathered_active_student_count": grandfathered_active_students,
        "grandfathered_student_limit": GRANDFATHERED_STUDENT_LIMIT,
        "required_full_session_credits": required_full_session_credits,
        "pricing_snapshot": snapshot,
    }
