from rest_framework import serializers
from decimal import Decimal
from django.utils import timezone

from .models import (
    CreditPackage, CreditPayment, CreditPricingTier, CreditTransaction,
    ReportCardBilling, ReconciliationIssue, SchoolCreditPricingEligibility,
)
from .models import StaffSeatPlan


class CreditPackageSerializer(serializers.ModelSerializer):
    price_naira = serializers.SerializerMethodField()
    price_per_credit_naira = serializers.SerializerMethodField()

    class Meta:
        model = CreditPackage
        fields = ("id", "name", "credits", "price_minor", "price_naira", "price_per_credit_naira", "description", "is_active", "display_order")
        read_only_fields = ("id", "price_naira", "price_per_credit_naira")

    def validate(self, attrs):
        credits = attrs.get("credits", getattr(self.instance, "credits", 0))
        price = attrs.get("price_minor", getattr(self.instance, "price_minor", 0))
        if credits < 1:
            raise serializers.ValidationError({"credits": "Enter at least one credit."})
        if price < 1:
            raise serializers.ValidationError({"price_minor": "Enter a price greater than zero, in kobo."})
        return attrs

    def get_price_naira(self, obj):
        return f"{Decimal(obj.price_minor) / Decimal(100):,.2f}"

    def get_price_per_credit_naira(self, obj):
        return f"{Decimal(obj.price_minor) / Decimal(100) / Decimal(obj.credits):,.2f}"


class CreditPaymentSerializer(serializers.ModelSerializer):
    amount_naira = serializers.SerializerMethodField()
    school_name = serializers.CharField(source="school.name", read_only=True)
    academic_session_name = serializers.CharField(source="academic_session.name", read_only=True, allow_null=True)
    term_name = serializers.CharField(source="term.name", read_only=True, allow_null=True)

    class Meta:
        model = CreditPayment
        fields = (
            "reference", "school_name", "product_type", "seat_count", "package_name", "credits",
            "amount_minor", "amount_naira", "base_amount_minor", "gross_amount_minor", "unit_price_minor",
            "volume_discount_minor", "special_discount_minor", "session_discount_minor", "pricing_category",
            "purchase_scope", "academic_session", "academic_session_name", "term", "term_name",
            "pricing_snapshot", "currency", "status", "authorization_url", "created_at", "verified_at",
        )

    def get_amount_naira(self, obj):
        return f"{obj.amount_minor / 100:,.2f}"


class CreditTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditTransaction
        fields = ("id", "kind", "amount", "description", "payment", "report_card_billing", "reference_key", "created_at")


class ReportCardBillingSerializer(serializers.ModelSerializer):
    student_name = serializers.SerializerMethodField()
    session_name = serializers.CharField(source="academic_session.name", read_only=True)
    term_name = serializers.CharField(source="term.name", read_only=True)

    class Meta:
        model = ReportCardBilling
        fields = ("id", "student", "student_name", "academic_session", "session_name", "term", "term_name", "report_card", "revision", "charged_at", "legacy_waived")

    def get_student_name(self, obj):
        return obj.student.get_full_name()


class PurchaseSerializer(serializers.Serializer):
    package = serializers.IntegerField(min_value=1, required=False)
    credits = serializers.IntegerField(min_value=1, max_value=1_000_000, required=False)
    academic_session = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    term = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    purchase_scope = serializers.ChoiceField(choices=CreditPayment.PurchaseScope.choices, default=CreditPayment.PurchaseScope.TERM)
    provider = serializers.ChoiceField(choices=("flutterwave", "bachs", "paystack"), default="paystack")

    def validate(self, attrs):
        if attrs.get("package"):
            # Older clients may send both fields. The active package fixes the
            # quantity; never trust a separate client-supplied credit count.
            attrs["credits"] = None
        elif not attrs.get("credits"):
            raise serializers.ValidationError("Provide a credit quantity or a legacy package ID.")
        if attrs.get("purchase_scope") == CreditPayment.PurchaseScope.FULL_SESSION and attrs.get("term"):
            raise serializers.ValidationError({"term": "Do not select an individual term for a full-session purchase."})
        return attrs


class CreditPricingQuoteSerializer(serializers.Serializer):
    credits = serializers.IntegerField(min_value=1, max_value=1_000_000)
    purchase_scope = serializers.ChoiceField(choices=CreditPayment.PurchaseScope.choices, default=CreditPayment.PurchaseScope.TERM)
    academic_session = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    term = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    def validate(self, attrs):
        if attrs.get("purchase_scope") == CreditPayment.PurchaseScope.FULL_SESSION and attrs.get("term"):
            raise serializers.ValidationError({"term": "Do not select an individual term for a full-session quote."})
        return attrs


class CreditPricingTierSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditPricingTier
        fields = ("id", "min_credits", "max_credits", "unit_price_minor", "display_order")
        read_only_fields = ("id",)


class CreditPricingTierInputSerializer(serializers.Serializer):
    min_credits = serializers.IntegerField(min_value=1)
    max_credits = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    unit_price_minor = serializers.IntegerField(min_value=1)


class CreditPricingConfigurationSerializer(serializers.Serializer):
    full_session_discount_basis_points = serializers.IntegerField(min_value=0, max_value=10000)
    tiers = CreditPricingTierInputSerializer(many=True, allow_empty=False)
    reason = serializers.CharField(max_length=1000, trim_whitespace=True)

    def validate_tiers(self, tiers):
        ordered = sorted(tiers, key=lambda row: row["min_credits"])
        if ordered[0]["min_credits"] != 1:
            raise serializers.ValidationError("The first tier must start at 1 credit.")
        for index, row in enumerate(ordered):
            maximum = row.get("max_credits")
            if index == len(ordered) - 1:
                if maximum is not None:
                    raise serializers.ValidationError("The final tier must have no upper limit.")
            else:
                if maximum is None or maximum < row["min_credits"]:
                    raise serializers.ValidationError("Every tier except the final tier needs a valid upper limit.")
                if ordered[index + 1]["min_credits"] != maximum + 1:
                    raise serializers.ValidationError("Pricing tiers must be contiguous and cannot overlap.")
                if ordered[index + 1]["unit_price_minor"] > row["unit_price_minor"]:
                    raise serializers.ValidationError("Higher-volume tiers cannot cost more per credit than the tier before them.")
        if ordered[-1].get("max_credits") is not None:
            raise serializers.ValidationError("The final tier must cover all larger purchases.")
        return ordered

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("Explain why this pricing configuration is changing.")
        return value


class CreditEligibilityGrantSerializer(serializers.Serializer):
    school = serializers.IntegerField(min_value=1)
    category = serializers.ChoiceField(choices=SchoolCreditPricingEligibility.Category.choices)
    reason = serializers.CharField(max_length=1000, trim_whitespace=True)
    expires_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        category = attrs["category"]
        expires_at = attrs.get("expires_at")
        if category == SchoolCreditPricingEligibility.Category.EARLY_SCHOOL and not expires_at:
            raise serializers.ValidationError({"expires_at": "Set an expiry date for the early-school first-term benefit."})
        if category == SchoolCreditPricingEligibility.Category.GRANDFATHERED and expires_at:
            raise serializers.ValidationError({"expires_at": "The grandfathered agreement does not expire; leave this blank."})
        if expires_at and expires_at <= timezone.now():
            raise serializers.ValidationError({"expires_at": "Choose an expiry date in the future."})
        if not attrs["reason"].strip():
            raise serializers.ValidationError({"reason": "Record why this school is approved and what evidence supports it."})
        return attrs


class SchoolCreditPricingEligibilitySerializer(serializers.ModelSerializer):
    school_name = serializers.CharField(source="school.name", read_only=True)
    approved_by_name = serializers.SerializerMethodField()
    revoked_by_name = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()

    class Meta:
        model = SchoolCreditPricingEligibility
        fields = ("id", "school", "school_name", "category", "is_active", "reason", "approved_by_name", "approved_at", "expires_at", "consumed_at", "revoked_by_name", "revoked_at", "status")

    def get_approved_by_name(self, obj):
        return obj.approved_by.get_full_name() or obj.approved_by.email

    def get_revoked_by_name(self, obj):
        if not obj.revoked_by_id:
            return ""
        return obj.revoked_by.get_full_name() or obj.revoked_by.email

    def get_status(self, obj):
        if not obj.is_active:
            return "revoked"
        if obj.consumed_at:
            return "consumed"
        if obj.expires_at and obj.expires_at <= timezone.now():
            return "expired"
        return "active"


class StaffSeatPurchaseSerializer(serializers.Serializer):
    seats = serializers.IntegerField(min_value=1, max_value=500)
    provider = serializers.ChoiceField(choices=("flutterwave", "bachs", "paystack"), default="flutterwave")


class StaffSeatPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = StaffSeatPlan
        fields = ("included_seats", "additional_seat_price_minor", "updated_at")
        read_only_fields = ("updated_at",)

    def validate_included_seats(self, value):
        if value > 10000:
            raise serializers.ValidationError("Included seats cannot exceed 10,000.")
        return value

    def validate_additional_seat_price_minor(self, value):
        if value < 1:
            raise serializers.ValidationError("Seat price must be greater than zero, in kobo.")
        return value


class AdjustmentSerializer(serializers.Serializer):
    school = serializers.IntegerField(min_value=1)
    amount = serializers.IntegerField()
    reason = serializers.CharField(max_length=500)
    reference_key = serializers.CharField(max_length=140)


class IssueResolutionSerializer(serializers.Serializer):
    resolution = serializers.CharField(max_length=500)


class ReconciliationIssueSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReconciliationIssue
        fields = ("id", "school", "payment", "kind", "description", "provider_reference", "status", "resolution", "created_at", "resolved_at")
