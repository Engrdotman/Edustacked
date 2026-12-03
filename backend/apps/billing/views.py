import csv
import json

from django.core.exceptions import ImproperlyConfigured, ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.http import HttpResponse
from django.db.models import Count, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import AcademicSession
from apps.schools.models import School
from apps.schools.permissions import HasSchoolPermission, IsPlatformSuperadmin
from apps.schools.tenancy import resolve_authorized_school
from apps.students.models import Student, StudentEnrollment

from .models import (
    CreditAccount, CreditPackage, CreditPayment, CreditPricingAuditEvent,
    CreditPricingSettings, CreditPricingTier, CreditTransaction,
    ReconciliationIssue, ReportCardBilling, SchoolCreditPricingEligibility,
)
from .models import StaffSeatAccount, StaffSeatPlan
from .serializers import (
    AdjustmentSerializer, CreditEligibilityGrantSerializer,
    CreditPackageSerializer, CreditPaymentSerializer, CreditPricingConfigurationSerializer,
    CreditPricingQuoteSerializer, CreditPricingTierSerializer,
    CreditTransactionSerializer, IssueResolutionSerializer, PurchaseSerializer,
    ReconciliationIssueSerializer, ReportCardBillingSerializer, SchoolCreditPricingEligibilitySerializer,
    StaffSeatPurchaseSerializer, StaffSeatPlanSerializer,
)
from .services import (
    apply_provider_result, bachs_signature_is_valid, current_balance, initialize_staff_seat_purchase,
    flutterwave_signature_is_valid,
    initialize_purchase, paystack_signature_is_valid, platform_adjustment,
)
from .providers import BachsProvider, FlutterwaveProvider, PaystackProvider
from .pricing import GRANDFATHERED_STUDENT_LIMIT, active_tiers, grandfathered_eligibilities, quote_credit_purchase


class BillingPagination(PageNumberPagination):
    page_size = 30
    page_size_query_param = "page_size"
    max_page_size = 100


class SchoolBillingView(APIView):
    permission_classes = (IsAuthenticated, HasSchoolPermission)
    required_school_permission = "billing.view"

    def school(self, request):
        return resolve_authorized_school(request.user, request.headers.get("X-School-ID"))


class BillingOverviewView(SchoolBillingView):
    def get(self, request, **kwargs):
        school = self.school(request)
        return Response({"balance": current_balance(school), "consumption_rule": "One credit for each student's first finalized report card per academic term. Preview, download, reprint, and later revisions are free."})


class CreditPricingView(SchoolBillingView):
    def get(self, request, **kwargs):
        school = self.school(request)
        pricing_settings = CreditPricingSettings.current()
        eligibility = SchoolCreditPricingEligibility.objects.filter(school=school, is_active=True).order_by("-approved_at").first()
        sessions = []
        for session in AcademicSession.objects.filter(school=school).prefetch_related("terms").order_by("-start_date"):
            active_students = StudentEnrollment.objects.filter(
                school=school, academic_session=session, status=StudentEnrollment.Status.ACTIVE,
            ).values("student_id").distinct().count()
            sessions.append({
                "id": session.pk,
                "name": session.name,
                "status": session.status,
                "active_student_count": active_students,
                "required_full_session_credits": active_students * 3,
                "terms": [{"id": row.pk, "name": row.name, "sequence": row.sequence, "status": row.status} for row in session.terms.order_by("sequence")],
            })
        eligibility_data = None
        if eligibility:
            now = timezone.now()
            state = "revoked" if not eligibility.is_active else "consumed" if eligibility.consumed_at else "expired" if eligibility.expires_at and eligibility.expires_at <= now else "active"
            eligibility_data = {"category": eligibility.category, "status": state, "expires_at": eligibility.expires_at}
        return Response({
            "tiers": CreditPricingTierSerializer(active_tiers(), many=True).data,
            "full_session_discount_basis_points": pricing_settings.full_session_discount_basis_points,
            "eligibility": eligibility_data,
            "sessions": sessions,
            "standard_base_unit_price_minor": active_tiers()[0].unit_price_minor if active_tiers() else 35_000,
        })

    def post(self, request, **kwargs):
        school = self.school(request)
        serializer = CreditPricingQuoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            quote = quote_credit_purchase(school=school, **serializer.validated_data)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", None) or exc.messages) from exc
        return Response(quote)


class PublicCreditPricingView(APIView):
    permission_classes = (AllowAny,)

    def get(self, request, **kwargs):
        pricing_settings = CreditPricingSettings.current()
        return Response({
            "tiers": CreditPricingTierSerializer(active_tiers(), many=True).data,
            "full_session_discount_basis_points": pricing_settings.full_session_discount_basis_points,
            "grandfathered_offer": {
                "school_limit": 2,
                "active_student_limit": GRANDFATHERED_STUDENT_LIMIT,
                "unit_price_minor": 10_000,
            },
        })


class CreditPackageListView(SchoolBillingView):
    def get(self, request, **kwargs):
        school = self.school(request)
        packages = list(CreditPackage.objects.filter(is_active=True))
        # Keep older clients working while reflecting the current tenant's
        # server-side price instead of the package's retired static amount.
        for package in packages:
            quote = quote_credit_purchase(school=school, credits=package.credits)
            package.price_minor = quote["amount_minor"]
        return Response(CreditPackageSerializer(packages, many=True).data)


class PlatformCreditPackageListView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        return Response(CreditPackageSerializer(CreditPackage.objects.all(), many=True).data)

    def post(self, request, **kwargs):
        serializer = CreditPackageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            package = serializer.save()
        except IntegrityError as exc:
            raise serializers.ValidationError({"name": "A package with this name already exists."}) from exc
        return Response(CreditPackageSerializer(package).data, status=status.HTTP_201_CREATED)


class PlatformCreditPackageDetailView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def patch(self, request, pk, **kwargs):
        package = CreditPackage.objects.filter(pk=pk).first()
        if package is None:
            raise Http404
        serializer = CreditPackageSerializer(package, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            package = serializer.save()
        except IntegrityError as exc:
            raise serializers.ValidationError({"name": "A package with this name already exists."}) from exc
        return Response(CreditPackageSerializer(package).data)


class PlatformCreditPricingView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        pricing_settings = CreditPricingSettings.current()
        schools = School.objects.annotate(
            current_student_count=Count("students", filter=Q(students__status=Student.Status.ACTIVE), distinct=True),
        ).order_by("created_at", "id")
        school_rows = [{
            "id": row.pk, "name": row.name, "created_at": row.created_at,
            "verification_status": row.verification_status, "current_student_count": row.current_student_count,
        } for row in schools]
        eligibilities = SchoolCreditPricingEligibility.objects.select_related("school", "approved_by", "revoked_by")
        audit_events = CreditPricingAuditEvent.objects.select_related("actor", "school").order_by("-created_at")[:30]
        sessions = AcademicSession.objects.select_related("school").order_by("-start_date", "school__name")
        return Response({
            "tiers": CreditPricingTierSerializer(active_tiers(), many=True).data,
            "full_session_discount_basis_points": pricing_settings.full_session_discount_basis_points,
            "grandfathered_school_limit": 2,
            "grandfathered_student_limit": GRANDFATHERED_STUDENT_LIMIT,
            "grandfathered_slots_used": grandfathered_eligibilities().count(),
            "schools": school_rows,
            "eligibilities": SchoolCreditPricingEligibilitySerializer(eligibilities, many=True).data,
            "sessions": [{"id": row.pk, "school_id": row.school_id, "school_name": row.school.name, "name": row.name} for row in sessions],
            "audit_events": [{
                "id": row.pk, "action": row.action, "actor": row.actor.get_full_name() or row.actor.email if row.actor else "System",
                "school": row.school.name if row.school_id else "All schools", "reason": row.reason,
                "created_at": row.created_at, "before_snapshot": row.before_snapshot,
                "after_snapshot": row.after_snapshot,
            } for row in audit_events],
        })

    @transaction.atomic
    def patch(self, request, **kwargs):
        serializer = CreditPricingConfigurationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        pricing_settings = CreditPricingSettings.objects.select_for_update().filter(pk=1).first() or CreditPricingSettings.current()
        before = {
            "full_session_discount_basis_points": pricing_settings.full_session_discount_basis_points,
            "tiers": list(CreditPricingTier.objects.order_by("min_credits").values("min_credits", "max_credits", "unit_price_minor")),
        }
        CreditPricingTier.objects.all().delete()
        CreditPricingTier.objects.bulk_create([
            CreditPricingTier(
                min_credits=row["min_credits"], max_credits=row.get("max_credits"),
                unit_price_minor=row["unit_price_minor"], display_order=index,
            ) for index, row in enumerate(data["tiers"])
        ])
        pricing_settings.full_session_discount_basis_points = data["full_session_discount_basis_points"]
        pricing_settings.save(update_fields=("full_session_discount_basis_points", "updated_at"))
        after = {
            "full_session_discount_basis_points": pricing_settings.full_session_discount_basis_points,
            "tiers": list(CreditPricingTier.objects.order_by("min_credits").values("min_credits", "max_credits", "unit_price_minor")),
        }
        CreditPricingAuditEvent.objects.create(
            action="pricing_configuration_changed", actor=request.user, reason=data["reason"],
            before_snapshot=before, after_snapshot=after,
        )
        return Response({**after, "message": "Pricing saved. Existing purchases keep their recorded prices."})


class PlatformCreditEligibilityView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        rows = SchoolCreditPricingEligibility.objects.select_related("school", "approved_by", "revoked_by")
        return Response(SchoolCreditPricingEligibilitySerializer(rows, many=True).data)

    @transaction.atomic
    def post(self, request, **kwargs):
        serializer = CreditEligibilityGrantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        school = School.objects.filter(pk=data["school"], is_active=True).first()
        if school is None:
            raise serializers.ValidationError({"school": "Select an active school."})
        if data["category"] == SchoolCreditPricingEligibility.Category.GRANDFATHERED:
            CreditPricingSettings.current()
            CreditPricingSettings.objects.select_for_update().get(pk=1)
            grandfathered_count = grandfathered_eligibilities().count()
            if grandfathered_count >= 2:
                raise serializers.ValidationError({"school": "The two grandfathered school places have already been assigned."})
            if SchoolCreditPricingEligibility.objects.filter(
                school=school,
                category=SchoolCreditPricingEligibility.Category.GRANDFATHERED,
            ).exists():
                raise serializers.ValidationError({"school": "This school has already used or been assigned a grandfathered place."})
            active_students = Student.objects.filter(school=school, status=Student.Status.ACTIVE).count()
            if active_students > GRANDFATHERED_STUDENT_LIMIT:
                raise serializers.ValidationError({"school": f"Grandfathered pricing is limited to schools with no more than {GRANDFATHERED_STUDENT_LIMIT} active students."})
            prior_or_pending_payment = CreditPayment.objects.filter(
                school=school,
                product_type=CreditPayment.ProductType.REPORT_CARD_CREDITS,
            ).filter(
                Q(status=CreditPayment.Status.PENDING)
                | Q(status__in=(CreditPayment.Status.SUCCESS, CreditPayment.Status.REVERSED), verified_at__isnull=False),
            ).exists()
            if prior_or_pending_payment:
                raise serializers.ValidationError({"school": "Grandfathered pricing must be approved before the school starts a credit checkout or completes its first credit payment."})
        if SchoolCreditPricingEligibility.objects.select_for_update().filter(school=school, is_active=True).exists():
            raise serializers.ValidationError({"school": "This school already has an active special pricing approval. Revoke it before changing its category."})
        eligibility = SchoolCreditPricingEligibility.objects.create(
            school=school, category=data["category"], reason=data["reason"],
            approved_by=request.user, expires_at=data.get("expires_at"),
        )
        snapshot = SchoolCreditPricingEligibilitySerializer(eligibility).data
        CreditPricingAuditEvent.objects.create(
            action="school_pricing_approved", actor=request.user, school=school,
            eligibility=eligibility, reason=data["reason"],
            after_snapshot={**snapshot, "active_student_count_at_approval": Student.objects.filter(school=school, status=Student.Status.ACTIVE).count()},
        )
        return Response(snapshot, status=status.HTTP_201_CREATED)


class PlatformCreditEligibilityRevokeView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    @transaction.atomic
    def post(self, request, pk, **kwargs):
        serializer = IssueResolutionSerializer(data={"resolution": request.data.get("reason", "")})
        serializer.is_valid(raise_exception=True)
        eligibility = SchoolCreditPricingEligibility.objects.select_for_update().select_related("school").filter(pk=pk, is_active=True).first()
        if eligibility is None:
            return Response({"detail": "Active pricing eligibility was not found."}, status=status.HTTP_404_NOT_FOUND)
        if eligibility.category == SchoolCreditPricingEligibility.Category.GRANDFATHERED and (
            eligibility.consumed_at is not None
            or CreditPayment.objects.filter(pricing_eligibility=eligibility).filter(
                Q(status=CreditPayment.Status.PENDING) | Q(verified_at__isnull=False),
            ).exists()
        ):
            raise serializers.ValidationError({"eligibility": "A grandfathered place cannot be reassigned after checkout begins or a payment verification is recorded."})
        before = SchoolCreditPricingEligibilitySerializer(eligibility).data
        eligibility.is_active = False
        eligibility.revoked_by = request.user
        eligibility.revoked_at = timezone.now()
        eligibility.save(update_fields=("is_active", "revoked_by", "revoked_at", "updated_at"))
        after = SchoolCreditPricingEligibilitySerializer(eligibility).data
        CreditPricingAuditEvent.objects.create(
            action="school_pricing_revoked", actor=request.user, school=eligibility.school,
            eligibility=eligibility, reason=serializer.validated_data["resolution"],
            before_snapshot=before, after_snapshot=after,
        )
        return Response(after)


def _credit_report_payments(params):
    payments = CreditPayment.objects.filter(product_type=CreditPayment.ProductType.REPORT_CARD_CREDITS).select_related("school", "academic_session", "term")
    school_id = params.get("school")
    session_id = params.get("academic_session")
    purchase_type = params.get("purchase_type")
    if school_id:
        if not str(school_id).isdigit():
            raise serializers.ValidationError({"school": "Choose a valid school."})
        payments = payments.filter(school_id=int(school_id))
    if session_id:
        if not str(session_id).isdigit():
            raise serializers.ValidationError({"academic_session": "Choose a valid academic session."})
        payments = payments.filter(academic_session_id=int(session_id))
    if purchase_type:
        if purchase_type not in CreditPayment.PurchaseScope.values:
            raise serializers.ValidationError({"purchase_type": "Choose a termly or full-session purchase."})
        payments = payments.filter(purchase_scope=purchase_type)
    for key, lookup in (("date_from", "created_at__date__gte"), ("date_to", "created_at__date__lte")):
        value = params.get(key)
        if value:
            parsed = parse_date(value)
            if parsed is None:
                raise serializers.ValidationError({key: "Use YYYY-MM-DD for dates."})
            payments = payments.filter(**{lookup: parsed})
    return payments


class PlatformCreditPricingReportView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        payments = _credit_report_payments(request.query_params)
        verified = payments.filter(status=CreditPayment.Status.SUCCESS, verified_at__isnull=False)
        metrics = verified.aggregate(
            credits_sold=Coalesce(Sum("credits"), Value(0)),
            gross_revenue_minor=Coalesce(Sum("base_amount_minor"), Value(0)),
            amount_collected_minor=Coalesce(Sum("amount_minor"), Value(0)),
            volume_discount_minor=Coalesce(Sum("volume_discount_minor"), Value(0)),
            special_discount_minor=Coalesce(Sum("special_discount_minor"), Value(0)),
            session_discount_minor=Coalesce(Sum("session_discount_minor"), Value(0)),
        )
        transaction_rows = payments.order_by("-created_at", "-id")[:100]
        schools = School.objects.all()
        if request.query_params.get("school"):
            schools = schools.filter(pk=request.query_params["school"])
        available = CreditAccount.objects.filter(school__in=schools).aggregate(total=Coalesce(Sum("balance"), Value(0)))["total"]
        usage = CreditTransaction.objects.filter(kind=CreditTransaction.Kind.REPORT_CARD)
        if request.query_params.get("school"):
            usage = usage.filter(school_id=request.query_params["school"])
        if request.query_params.get("academic_session"):
            usage = usage.filter(report_card_billing__academic_session_id=request.query_params["academic_session"])
        for key, lookup in (("date_from", "created_at__date__gte"), ("date_to", "created_at__date__lte")):
            value = request.query_params.get(key)
            if value:
                usage = usage.filter(**{lookup: parse_date(value)})
        consumed = abs(usage.aggregate(total=Coalesce(Sum("amount"), Value(0)))["total"])
        categories = list(verified.values("pricing_category").annotate(
            payment_count=Count("id"), credits=Coalesce(Sum("credits"), Value(0)),
            gross_revenue_minor=Coalesce(Sum("base_amount_minor"), Value(0)),
            amount_collected_minor=Coalesce(Sum("amount_minor"), Value(0)),
            discounts_minor=Coalesce(Sum("volume_discount_minor") + Sum("special_discount_minor") + Sum("session_discount_minor"), Value(0)),
        ).order_by("pricing_category"))
        return Response({
            "metrics": {
                **metrics, "credits_consumed": consumed, "credits_unused_current": available,
                "total_discounts_minor": metrics["volume_discount_minor"] + metrics["special_discount_minor"] + metrics["session_discount_minor"],
                "verified_payment_count": verified.count(),
            },
            "revenue_by_category": categories,
            "transactions": CreditPaymentSerializer(transaction_rows, many=True).data,
            "unused_balance_note": "Current wallet balance is a live total and is not attributed to a purchase date or academic session because credits share one school wallet.",
        })


class PlatformCreditPricingExportView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        payments = _credit_report_payments(request.query_params).order_by("-created_at", "-id")
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="edustacked-credit-purchases.csv"'
        writer = csv.writer(response)
        writer.writerow(["Created", "School", "Reference", "Status", "Purchase type", "Academic session", "Term", "Pricing category", "Credits", "Unit price (kobo)", "Base amount (kobo)", "Volume discount (kobo)", "Special discount (kobo)", "Session discount (kobo)", "Amount paid (kobo)", "Currency"])
        for payment in payments.iterator():
            writer.writerow([
                payment.created_at.isoformat(), payment.school.name, payment.reference, payment.status,
                payment.purchase_scope, payment.academic_session.name if payment.academic_session_id else "",
                payment.term.name if payment.term_id else "", payment.pricing_category, payment.credits,
                payment.unit_price_minor, payment.base_amount_minor, payment.volume_discount_minor,
                payment.special_discount_minor, payment.session_discount_minor, payment.amount_minor, payment.currency,
            ])
        return response


class PurchaseInitializeView(SchoolBillingView):
    required_school_permission = "billing.purchase"

    def post(self, request, **kwargs):
        school = self.school(request)
        serializer = PurchaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        package = None
        if data.get("package"):
            package = CreditPackage.objects.filter(pk=data["package"], is_active=True).first()
            if package is None:
                raise serializers.ValidationError({"package": "Select an active credit package."})
        try:
            payment = initialize_purchase(
                school, request.user, package, data["provider"],
                credits=data.get("credits"), academic_session=data.get("academic_session"),
                term=data.get("term"), purchase_scope=data["purchase_scope"],
            )
        except (DjangoValidationError, ImproperlyConfigured) as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", None) or getattr(exc, "messages", [str(exc)])) from exc
        return Response(CreditPaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


class StaffSeatCapacityView(SchoolBillingView):
    required_school_permission = "staff.view"

    def get(self, request, **kwargs):
        school = self.school(request)
        plan = StaffSeatPlan.current()
        account, _ = StaffSeatAccount.objects.get_or_create(school=school)
        from apps.staff.models import StaffProfile
        active_count = StaffProfile.objects.filter(school=school).exclude(status=StaffProfile.Status.FORMER).count()
        return Response({"included_seats": plan.included_seats, "purchased_seats": account.purchased_seats, "staff_count": active_count, "seat_limit": plan.included_seats + account.purchased_seats, "additional_seat_price_minor": plan.additional_seat_price_minor})


class StaffSeatPurchaseView(SchoolBillingView):
    required_school_permission = "billing.purchase"

    def post(self, request, **kwargs):
        school = self.school(request)
        serializer = StaffSeatPurchaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            payment = initialize_staff_seat_purchase(school, request.user, serializer.validated_data["seats"], serializer.validated_data["provider"])
        except (DjangoValidationError, ImproperlyConfigured) as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", None) or getattr(exc, "messages", [str(exc)])) from exc
        return Response(CreditPaymentSerializer(payment).data, status=status.HTTP_201_CREATED)


class PlatformStaffSeatPlanView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        return Response(StaffSeatPlanSerializer(StaffSeatPlan.current()).data)

    def patch(self, request, **kwargs):
        plan = StaffSeatPlan.current()
        serializer = StaffSeatPlanSerializer(plan, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class PaymentHistoryView(SchoolBillingView):
    def get(self, request, **kwargs):
        school = self.school(request)
        return self.paginate(CreditPayment.objects.filter(school=school), request)

    @staticmethod
    def paginate(queryset, request):
        paginator = BillingPagination()
        page = paginator.paginate_queryset(queryset, request)
        return paginator.get_paginated_response(CreditPaymentSerializer(page, many=True).data)


class TransactionHistoryView(SchoolBillingView):
    def get(self, request, **kwargs):
        school = self.school(request)
        paginator = BillingPagination()
        page = paginator.paginate_queryset(CreditTransaction.objects.filter(school=school), request)
        return paginator.get_paginated_response(CreditTransactionSerializer(page, many=True).data)


class ReportCardBillingHistoryView(SchoolBillingView):
    def get(self, request, **kwargs):
        school = self.school(request)
        paginator = BillingPagination()
        page = paginator.paginate_queryset(ReportCardBilling.objects.filter(school=school).select_related("student", "academic_session", "term"), request)
        return paginator.get_paginated_response(ReportCardBillingSerializer(page, many=True).data)


class PaymentDetailView(SchoolBillingView):
    def get_payment(self, request, reference):
        school = self.school(request)
        return CreditPayment.objects.filter(school=school, reference=reference).first()

    def get(self, request, reference, **kwargs):
        payment = self.get_payment(request, reference)
        if payment is None:
            return Response({"detail": "Payment was not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(CreditPaymentSerializer(payment).data)

    def post(self, request, reference, **kwargs):
        payment = self.get_payment(request, reference)
        if payment is None:
            return Response({"detail": "Payment was not found."}, status=status.HTTP_404_NOT_FOUND)
        if payment.status == CreditPayment.Status.PENDING:
            try:
                if payment.provider == "flutterwave":
                    transaction_id = request.data.get("transaction_id") or payment.provider_transaction_id
                    callback_status = str(request.data.get("status") or "").strip().lower()
                    if not transaction_id:
                        # Flutterwave's cancel redirect does not include a transaction_id.
                        # Verify using our reference before updating the ledger.
                        data = FlutterwaveProvider().verify_by_reference(payment.reference)
                        if callback_status in {"cancelled", "canceled"} and data.get("status") != "success":
                            data["status"] = "cancelled"
                    else:
                        data = FlutterwaveProvider().verify(transaction_id)
                elif payment.provider == "bachs":
                    checkout_id = request.data.get("checkout_id") or payment.provider_transaction_id
                    data = BachsProvider().verify(checkout_id)
                else:
                    data = PaystackProvider().verify(payment.reference)
                payment = apply_provider_result(payment, data)
            except (DjangoValidationError, ImproperlyConfigured) as exc:
                raise serializers.ValidationError(getattr(exc, "message_dict", None) or getattr(exc, "messages", [str(exc)])) from exc
        result = CreditPaymentSerializer(payment).data
        result["balance"] = current_balance(payment.school)
        return Response(result)


class PaystackWebhookView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()

    def post(self, request, **kwargs):
        if not paystack_signature_is_valid(request.body, request.headers.get("x-paystack-signature", "")):
            return Response({"detail": "Invalid webhook signature."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            event = json.loads(request.body)
        except (TypeError, ValueError):
            return Response({"detail": "Invalid event body."}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(event, dict) or not isinstance(event.get("data", {}), dict):
            return Response({"detail": "Invalid event body."}, status=status.HTTP_400_BAD_REQUEST)
        data = event.get("data") or {}
        reference = data.get("reference") or data.get("transaction_reference")
        payment = CreditPayment.objects.filter(provider="paystack", reference=reference).first()
        if payment is None:
            # Valid provider event but not an order managed by this installation.
            return Response({"received": True})
        if event.get("event") == "charge.success":
            try:
                apply_provider_result(payment, data)
            except DjangoValidationError as exc:
                ReconciliationIssue.objects.get_or_create(
                    kind="payment_mismatch", provider_reference=str(reference or ""),
                    defaults={"school": payment.school, "payment": payment,
                              "description": "Signed provider success did not match the internal payment amount, currency, email, or reference. Manual reconciliation is required."},
                )
                return Response({"received": True, "reconciliation_required": True})
        elif event.get("event") in {"refund.pending", "refund.processing", "refund.processed", "refund.failed", "refund.needs-attention", "charge.dispute.create", "charge.dispute.resolve"}:
            if event.get("event") == "refund.processed":
                apply_provider_result(payment, {"status": "reversed", "reference": reference})
            ReconciliationIssue.objects.get_or_create(
                kind=event["event"], provider_reference=str(reference or ""),
                defaults={"school": payment.school, "payment": payment,
                          "description": f"Paystack reported {event['event']}. Review the transaction and approved refund policy."},
            )
        return Response({"received": True})


class FlutterwaveWebhookView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = ()

    def post(self, request, **kwargs):
        if not flutterwave_signature_is_valid(request.headers.get("verif-hash", "")):
            return Response({"detail": "Invalid webhook signature."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            event = json.loads(request.body)
        except (TypeError, ValueError):
            return Response({"detail": "Invalid event body."}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
            return Response({"detail": "Invalid event body."}, status=status.HTTP_400_BAD_REQUEST)

        data = event["data"]
        if event.get("event") != "charge.completed":
            return Response({"received": True})
        reference = data.get("tx_ref")
        transaction_id = data.get("id")
        if not reference or not str(transaction_id or "").isdigit():
            return Response({"detail": "Payment notification is missing its transaction reference."}, status=status.HTTP_400_BAD_REQUEST)
        payment = CreditPayment.objects.filter(provider="flutterwave", reference=reference).select_related("school").first()
        if payment is None:
            return Response({"received": True})
        # Once a verified charge is applied, repeated delivery of the same
        # success notification needs no extra provider API request.
        if payment.status in {CreditPayment.Status.SUCCESS, CreditPayment.Status.REVERSED}:
            return Response({"received": True, "duplicate": True})

        # Never grant credits from webhook fields alone; recheck the transaction with Flutterwave.
        try:
            verified = FlutterwaveProvider().verify(transaction_id)
        except (DjangoValidationError, ImproperlyConfigured):
            # Ask Flutterwave to retry transient verification/configuration failures.
            return Response({"detail": "Payment verification is temporarily unavailable."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            apply_provider_result(payment, verified)
        except DjangoValidationError:
            ReconciliationIssue.objects.get_or_create(
                kind="payment_mismatch", provider_reference=str(reference)[:100],
                defaults={"school": payment.school, "payment": payment,
                          "description": "Signed Flutterwave transaction did not match the internal credit purchase amount, currency, or reference. Manual reconciliation is required."},
            )
            return Response({"received": True, "reconciliation_required": True})
        return Response({"received": True})


class BachsWebhookView(APIView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    throttle_classes = ()

    def post(self, request, **kwargs):
        if not bachs_signature_is_valid(request.body, request.headers):
            return Response({"detail": "Invalid webhook signature."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            event = json.loads(request.body)
        except (TypeError, ValueError):
            return Response({"detail": "Invalid event body."}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(event, dict) or not isinstance(event.get("data"), dict):
            return Response({"detail": "Invalid event body."}, status=status.HTTP_400_BAD_REQUEST)
        event_data = event["data"]
        reference = str(event_data.get("reference") or "").strip()
        if not reference:
            return Response({"detail": "Payment notification is missing its reference."}, status=status.HTTP_400_BAD_REQUEST)

        # Bachs uses this one signed endpoint for platform purchases and direct
        # charges from connected school accounts. A webhook is only a signal to
        # verify; the signed payload itself never updates a balance.
        credit_payment = CreditPayment.objects.filter(provider="bachs", reference=reference).select_related("school").first()
        if credit_payment is not None:
            payment_kind, payment = "credits", credit_payment
        else:
            from apps.school_fees.models import SchoolFeePayment
            fee_payment = SchoolFeePayment.objects.filter(
                provider="bachs", reference=reference, channel=SchoolFeePayment.Channel.ONLINE,
            ).select_related("school").first()
            if fee_payment is not None:
                payment_kind, payment = "school_fees", fee_payment
            else:
                from apps.sms_management.models import SMSPurchase
                sms_purchase = SMSPurchase.objects.filter(provider="bachs", reference=reference).select_related("school").first()
                if sms_purchase is None:
                    return Response({"received": True})
                payment_kind, payment = "sms", sms_purchase

        event_type = str(event.get("type") or event.get("event") or "").lower()
        if event_type in {"checkout.expired", "collection.failed"}:
            if payment_kind == "credits":
                apply_provider_result(payment, {"status": "failed", "reference": reference})
            elif payment_kind == "school_fees":
                from apps.school_fees.models import SchoolFeePayment
                with transaction.atomic():
                    locked = SchoolFeePayment.objects.select_for_update().get(pk=payment.pk)
                    if locked.status == SchoolFeePayment.Status.PENDING:
                        locked.status = SchoolFeePayment.Status.FAILED
                        locked.save(update_fields=("status", "updated_at"))
            else:
                from apps.sms_management.services import apply_sms_purchase_result
                apply_sms_purchase_result(payment, {"status": "failed", "reference": reference})
            return Response({"received": True})

        if event_type not in {"checkout.completed", "collection.succeeded"}:
            return Response({"received": True})
        if event_type == "checkout.completed" and str(event_data.get("payment_status") or "").lower() not in {"paid", "succeeded"}:
            # A completed checkout can be a setup or a no-payment checkout.
            return Response({"received": True, "payment_collected": False})

        checkout_id = str(event_data.get("checkout_id") or "").strip()
        if not checkout_id:
            checkout_id = str(
                payment.provider_metadata.get("checkout_id")
                if payment_kind == "school_fees"
                else payment.provider_transaction_id
            ).strip()
        if payment.status in {"success", "partially_reversed", "reversed", "refunded"}:
            return Response({"received": True, "duplicate": True})
        if not checkout_id:
            return Response({"detail": "Payment notification is missing its checkout ID."}, status=status.HTTP_400_BAD_REQUEST)

        connected_account_id = ""
        if payment_kind == "school_fees":
            connected_account_id = str(payment.provider_metadata.get("provider_account_id") or "")
            if not connected_account_id:
                return Response({"detail": "School payment is missing its connected account."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            verified = BachsProvider().verify(checkout_id, connected_account_id=connected_account_id)
        except (DjangoValidationError, ImproperlyConfigured):
            # Transient provider failures should be retried by Bachs.
            return Response({"detail": "Bachs confirmation is temporarily unavailable."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        if verified.get("status") == "pending":
            return Response({"received": True, "payment_collected": False})

        try:
            if payment_kind == "credits":
                apply_provider_result(payment, verified)
            elif payment_kind == "school_fees":
                from apps.school_fees.services import confirm_online_payment
                confirm_online_payment(payment, verified)
            else:
                from apps.sms_management.services import apply_sms_purchase_result
                apply_sms_purchase_result(payment, verified)
        except DjangoValidationError:
            ReconciliationIssue.objects.get_or_create(
                kind="bachs_payment_mismatch", provider_reference=reference[:100],
                defaults={
                    "school": payment.school,
                    "payment": payment if payment_kind == "credits" else None,
                    "description": "Bachs confirmed a checkout that did not match this EDUstacked order's reference, amount, or currency. No balance was updated; review this payment manually.",
                },
            )
            return Response({"received": True, "reconciliation_required": True})
        return Response({"received": True})


class PlatformBillingAdjustmentView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def post(self, request, **kwargs):
        serializer = AdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        school = School.objects.filter(pk=data["school"], is_active=True).first()
        if school is None:
            raise serializers.ValidationError({"school": "Select an active school."})
        try:
            entry = platform_adjustment(school, request.user, data["amount"], data["reason"], data["reference_key"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError(getattr(exc, "message_dict", None) or exc.messages) from exc
        return Response(CreditTransactionSerializer(entry).data, status=status.HTTP_201_CREATED)


class PlatformBillingIssuesView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformSuperadmin)

    def get(self, request, **kwargs):
        paginator = BillingPagination()
        page = paginator.paginate_queryset(ReconciliationIssue.objects.filter(status=ReconciliationIssue.Status.OPEN).select_related("school", "payment"), request)
        return paginator.get_paginated_response(ReconciliationIssueSerializer(page, many=True).data)

    @transaction.atomic
    def post(self, request, pk, **kwargs):
        issue = ReconciliationIssue.objects.select_for_update().filter(pk=pk, status=ReconciliationIssue.Status.OPEN).first()
        if issue is None:
            return Response({"detail": "Open issue was not found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = IssueResolutionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        issue.status = ReconciliationIssue.Status.RESOLVED
        issue.resolution = serializer.validated_data["resolution"]
        issue.resolved_by = request.user
        issue.resolved_at = timezone.now()
        issue.save(update_fields=("status", "resolution", "resolved_by", "resolved_at"))
        return Response(ReconciliationIssueSerializer(issue).data)
