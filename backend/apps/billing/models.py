from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.schools.models import School


class CreditPricingTier(models.Model):
    min_credits = models.PositiveIntegerField()
    max_credits = models.PositiveIntegerField(null=True, blank=True)
    unit_price_minor = models.PositiveBigIntegerField(help_text="Price per credit in kobo.")
    display_order = models.PositiveSmallIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("min_credits",)
        constraints = [
            models.UniqueConstraint(fields=("min_credits",), name="credit_pricing_tier_min_uniq"),
            models.CheckConstraint(condition=Q(unit_price_minor__gt=0), name="credit_pricing_tier_positive_price"),
            models.CheckConstraint(condition=Q(max_credits__isnull=True) | Q(max_credits__gte=models.F("min_credits")), name="credit_pricing_tier_bounds_valid"),
        ]


class CreditPricingSettings(models.Model):
    full_session_discount_basis_points = models.PositiveSmallIntegerField(default=300)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(full_session_discount_basis_points__lte=10000), name="credit_session_discount_bps_valid")]

    @classmethod
    def current(cls):
        settings_row, _ = cls.objects.get_or_create(pk=1)
        return settings_row


class SchoolCreditPricingEligibility(models.Model):
    class Category(models.TextChoices):
        GRANDFATHERED = "grandfathered", "Grandfathered ₦100 rate"
        EARLY_SCHOOL = "early_school", "Early-school first-term rate"

    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="credit_pricing_eligibilities")
    category = models.CharField(max_length=20, choices=Category.choices)
    is_active = models.BooleanField(default=True)
    reason = models.TextField()
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="credit_pricing_approvals")
    approved_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="credit_pricing_revocations")
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-approved_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=("school",), condition=Q(is_active=True), name="school_active_credit_eligibility_uniq"),
            models.CheckConstraint(condition=Q(category__in=("grandfathered", "early_school")), name="credit_eligibility_category_valid"),
        ]


class CreditPricingAuditEvent(models.Model):
    action = models.CharField(max_length=40)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="credit_pricing_audit_events")
    school = models.ForeignKey(School, null=True, blank=True, on_delete=models.PROTECT, related_name="credit_pricing_audit_events")
    eligibility = models.ForeignKey(SchoolCreditPricingEligibility, null=True, blank=True, on_delete=models.PROTECT, related_name="audit_events")
    payment = models.ForeignKey("billing.CreditPayment", null=True, blank=True, on_delete=models.PROTECT, related_name="pricing_audit_events")
    reason = models.TextField(blank=True)
    before_snapshot = models.JSONField(default=dict, blank=True)
    after_snapshot = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Credit-pricing audit events are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Credit-pricing audit events cannot be deleted.")


class CreditAccount(models.Model):
    school = models.OneToOneField(School, on_delete=models.CASCADE, related_name="credit_account")
    balance = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class CreditPackage(models.Model):
    name = models.CharField(max_length=100, unique=True)
    credits = models.PositiveIntegerField()
    price_minor = models.PositiveBigIntegerField(help_text="Price in kobo (NGN subunit).")
    description = models.CharField(max_length=240, blank=True)
    is_active = models.BooleanField(default=True)
    display_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("display_order", "price_minor", "id")
        constraints = [
            models.CheckConstraint(condition=Q(credits__gt=0), name="credit_package_positive_credits"),
            models.CheckConstraint(condition=Q(price_minor__gt=0), name="credit_package_positive_price"),
        ]

    def __str__(self):
        return f"{self.name} ({self.credits} credits)"


class StaffSeatPlan(models.Model):
    included_seats = models.PositiveSmallIntegerField(default=15)
    additional_seat_price_minor = models.PositiveBigIntegerField(default=300_000, help_text="One-time price in kobo per additional staff seat.")
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def current(cls):
        plan, _ = cls.objects.get_or_create(pk=1)
        return plan


class StaffSeatAccount(models.Model):
    school = models.OneToOneField(School, on_delete=models.CASCADE, related_name="staff_seat_account")
    purchased_seats = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class CreditPayment(models.Model):
    class ProductType(models.TextChoices):
        REPORT_CARD_CREDITS = "credits", "Report-card credits"
        STAFF_SEATS = "staff_seats", "Additional staff seats"
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Successful"
        CANCELLED = "cancelled", "Cancelled"
        FAILED = "failed", "Failed"
        REVERSED = "reversed", "Reversed / under review"

    class PricingCategory(models.TextChoices):
        LEGACY = "legacy", "Legacy package price"
        STANDARD = "standard", "Standard volume price"
        GRANDFATHERED = "grandfathered", "Grandfathered school rate"
        EARLY_SCHOOL = "early_school", "Early-school partner rate"

    class PurchaseScope(models.TextChoices):
        TERM = "term", "Termly purchase"
        FULL_SESSION = "full_session", "Three-term session purchase"

    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="credit_payments")
    product_type = models.CharField(max_length=16, choices=ProductType.choices, default=ProductType.REPORT_CARD_CREDITS)
    seat_count = models.PositiveSmallIntegerField(default=0)
    package = models.ForeignKey(CreditPackage, null=True, on_delete=models.PROTECT, related_name="payments")
    package_name = models.CharField(max_length=100)
    credits = models.PositiveIntegerField()
    amount_minor = models.PositiveBigIntegerField()
    base_amount_minor = models.PositiveBigIntegerField(default=0)
    gross_amount_minor = models.PositiveBigIntegerField(default=0)
    unit_price_minor = models.PositiveBigIntegerField(default=0)
    volume_discount_minor = models.PositiveBigIntegerField(default=0)
    special_discount_minor = models.PositiveBigIntegerField(default=0)
    session_discount_minor = models.PositiveBigIntegerField(default=0)
    pricing_category = models.CharField(max_length=20, choices=PricingCategory.choices, default=PricingCategory.LEGACY)
    purchase_scope = models.CharField(max_length=20, choices=PurchaseScope.choices, default=PurchaseScope.TERM)
    academic_session = models.ForeignKey("academics.AcademicSession", null=True, blank=True, on_delete=models.PROTECT, related_name="credit_payments")
    term = models.ForeignKey("academics.Term", null=True, blank=True, on_delete=models.PROTECT, related_name="credit_payments")
    pricing_eligibility = models.ForeignKey(SchoolCreditPricingEligibility, null=True, blank=True, on_delete=models.PROTECT, related_name="payments")
    pricing_snapshot = models.JSONField(default=dict, blank=True)
    currency = models.CharField(max_length=3, default="NGN")
    provider = models.CharField(max_length=30, default="paystack")
    reference = models.CharField(max_length=100, unique=True)
    provider_transaction_id = models.CharField(max_length=100, blank=True)
    authorization_url = models.URLField(max_length=500, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    customer_email = models.EmailField()
    verified_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="credit_payments_created")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    provider_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=("school", "status", "created_at"), name="billing_payment_school_idx")]


class ReportCardBilling(models.Model):
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="report_card_billings")
    student = models.ForeignKey("students.Student", on_delete=models.PROTECT, related_name="report_card_billings")
    academic_session = models.ForeignKey("academics.AcademicSession", on_delete=models.PROTECT, related_name="report_card_billings")
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT, related_name="report_card_billings")
    report_card = models.ForeignKey("report_cards.ReportCard", on_delete=models.PROTECT, related_name="billing_records")
    revision = models.ForeignKey("report_cards.ReportCardRevision", on_delete=models.PROTECT, related_name="billing_records")
    charged_at = models.DateTimeField(null=True, blank=True)
    legacy_waived = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("school", "student", "academic_session", "term"), name="report_card_billing_period_uniq")]
        indexes = [models.Index(fields=("school", "academic_session", "term"), name="billing_report_period_idx")]


class CreditTransaction(models.Model):
    class Kind(models.TextChoices):
        PURCHASE = "purchase", "Verified purchase"
        REPORT_CARD = "report_card", "Report-card finalization"
        ADJUSTMENT = "adjustment", "Platform adjustment"
        REVERSAL = "reversal", "Payment reversal"

    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="credit_transactions")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    amount = models.IntegerField(help_text="Signed credit movement.")
    description = models.CharField(max_length=240)
    payment = models.ForeignKey(CreditPayment, null=True, blank=True, on_delete=models.PROTECT, related_name="credit_transactions")
    report_card_billing = models.ForeignKey(ReportCardBilling, null=True, blank=True, on_delete=models.PROTECT, related_name="credit_transactions")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="credit_transactions")
    reference_key = models.CharField(max_length=140, unique=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="credit_transaction_nonzero")]
        indexes = [models.Index(fields=("school", "created_at"), name="billing_ledger_school_idx")]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Credit ledger entries are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Credit ledger entries cannot be deleted.")


class ReconciliationIssue(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="billing_issues")
    payment = models.ForeignKey(CreditPayment, null=True, blank=True, on_delete=models.PROTECT, related_name="reconciliation_issues")
    kind = models.CharField(max_length=40)
    description = models.CharField(max_length=500)
    provider_reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    resolution = models.CharField(max_length=500, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="billing_issues_resolved")
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [models.UniqueConstraint(fields=("kind", "provider_reference"), condition=~Q(provider_reference=""), name="billing_issue_provider_ref_uniq")]
