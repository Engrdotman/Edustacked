"""Formatted account and platform emails delivered through Django's email backend."""

from datetime import timedelta
from hashlib import sha256
from html import escape
from urllib.parse import urlencode
import logging
import secrets

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

logger = logging.getLogger(__name__)


def _send_formatted_email(subject, text_body, recipient, *, action_url="", action_label="", fail_silently=True):
    """Send a plain-text fallback and a compact, readable branded HTML email."""
    html_body = escape(text_body).replace("\n", "<br>\n")
    action = ""
    if action_url:
        safe_url = escape(action_url, quote=True)
        visible_url = escape(action_url)
        html_body = html_body.replace(
            visible_url,
            f'<a href="{safe_url}" style="color:#087f8c;overflow-wrap:anywhere">{visible_url}</a>',
        )
        action = (
            '<p style="margin:28px 0;text-align:center">'
            f'<a href="{safe_url}" style="display:inline-block;padding:13px 24px;'
            'border-radius:7px;background:#174a43;color:#fff;font-weight:700;'
            'text-decoration:none">'
            f'{escape(action_label or "Continue", quote=True)}</a></p>'
        )

    html_message = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        '<body style="margin:0;padding:28px 12px;background:#f3f6f5;'
        'font-family:Arial,Helvetica,sans-serif;color:#24333a">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'
        '<tr><td align="center"><table role="presentation" width="600" '
        'cellspacing="0" cellpadding="0" style="max-width:600px;width:100%;'
        'background:#fff;border:1px solid #e2e9e6;border-radius:12px;overflow:hidden">'
        '<tr><td style="padding:22px 28px;background:#174a43;color:#fff;'
        'font-size:20px;font-weight:700">EDUstacked</td></tr>'
        '<tr><td style="padding:30px 28px;font-size:15px;line-height:1.75">'
        f'<h1 style="margin:0 0 18px;color:#172b35;font-size:22px;line-height:1.3">'
        f'{escape(subject, quote=True)}</h1><div>{html_body}</div>{action}'
        '<p style="margin:30px 0 0;color:#718078;font-size:12px">'
        'If you did not expect this email, you can ignore it.</p></td></tr>'
        '<tr><td style="padding:16px 28px;background:#f8faf9;color:#718078;'
        'font-size:12px;text-align:center">EDUstacked · School management, made clearer</td>'
        '</tr></table></td></tr></table></body></html>'
    )
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[recipient],
    )
    message.attach_alternative(html_message, "text/html")
    return message.send(fail_silently=fail_silently)


def _send_password_action_email(user, *, action, school_name="", fail_silently=True):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    reset_url = (
        f"{settings.PASSWORD_RESET_FRONTEND_URL}/reset-password?"
        f"{urlencode({'uid': uid, 'token': token})}"
    )
    is_reset = action == "reset"
    subject = "Reset your EDUstacked password" if is_reset else "Set up your EDUstacked account"
    timeout_minutes = max(1, (int(settings.PASSWORD_RESET_TIMEOUT) + 59) // 60)
    verb = "reset" if is_reset else "set up"
    button_label = "Reset password" if is_reset else "Set up account"
    body = (
        f"Use this secure link to {verb} your EDUstacked password. "
        f"The link expires after {timeout_minutes} minutes:\n\n"
        f"{reset_url}\n"
    )
    return _send_formatted_email(
        subject, body, user.email, action_url=reset_url,
        action_label=button_label, fail_silently=fail_silently,
    )


def send_password_setup_email(user, *, school_name="", fail_silently=True):
    return _send_password_action_email(
        user, action="setup", school_name=school_name, fail_silently=fail_silently,
    )


def send_password_reset_email(user, *, fail_silently=True):
    return _send_password_action_email(user, action="reset", fail_silently=fail_silently)


def issue_email_verification(user):
    from .models import EmailVerificationToken

    now = timezone.now()
    EmailVerificationToken.objects.filter(user=user, consumed_at__isnull=True).update(consumed_at=now)
    secret = secrets.token_urlsafe(32)
    token = EmailVerificationToken.objects.create(
        user=user,
        token_hash=sha256(secret.encode("utf-8")).hexdigest(),
        expires_at=now + timedelta(seconds=getattr(settings, "EMAIL_VERIFICATION_TIMEOUT", 86400)),
    )
    return token, secret


def send_email_verification(user, selector, secret, *, school_name="", fail_silently=True):
    verification_url = (
        f"{settings.FRONTEND_BASE_URL}/verify-email?selector={selector}&token={secret}"
    )
    subject = "Verify your EDUstacked email address"
    expiry_hours = max(1, getattr(settings, "EMAIL_VERIFICATION_TIMEOUT", 86400) // 3600)
    body = (
        "Verify your email address to activate access to your school workspace. "
        f"This one-time link expires after {expiry_hours} hours:\n\n"
        f"{verification_url}\n"
    )
    return _send_formatted_email(
        subject, body, user.email, action_url=verification_url,
        action_label="Verify email address", fail_silently=fail_silently,
    )


def send_school_signup_notification(school, owner):
    """Notify EDUstacked when a school workspace is registered; never block signup."""
    recipient = getattr(settings, "PLATFORM_SIGNUP_NOTIFICATION_EMAIL", "").strip()
    if not recipient:
        return 0

    subject = f"New school registration: {school.name}"
    review_url = f"{settings.FRONTEND_BASE_URL}/platform/schools"
    admin_name = owner.get_full_name().strip() or owner.email
    body = (
        "A new school workspace has been registered on EDUstacked.\n\n"
        f"School: {school.name}\n"
        f"Administrator: {admin_name}\n"
        f"Administrator email: {owner.email}\n"
        f"School email: {school.contact_email or 'Not provided'}\n"
        f"School phone: {school.contact_phone or 'Not provided'}\n"
        f"Location: {', '.join(value for value in (school.local_government_area, school.state, school.country) if value) or 'Not provided'}\n"
        f"School type: {school.get_school_type_display()}\n"
        f"Registration status: {school.get_verification_status_display()}\n"
        f"Registered at: {school.created_at.isoformat()}\n\n"
        f"Review registrations: {review_url}\n"
    )
    try:
        return _send_formatted_email(
            subject, body, recipient, action_url=review_url,
            action_label="Review school registrations", fail_silently=False,
        )
    except Exception:
        # Signup has already committed; a provider outage must not make the new
        # owner think registration failed. Keep the delivery failure observable.
        logger.exception("Platform school signup notification delivery failed.")
        return 0


def send_demo_request_notification(demo_request):
    """Alert EDUstacked about a public demo or assisted-onboarding request."""
    recipient = getattr(settings, "PLATFORM_DEMO_REQUEST_NOTIFICATION_EMAIL", "").strip()
    if not recipient:
        logger.error("Platform demo request notification email is not configured.")
        return "failed"

    subject = f"New EDUstacked demo or onboarding request: {demo_request.school_name}"
    request_message = demo_request.message.strip() or "No additional details provided."
    body = (
        "A new product demo or assisted-onboarding request was submitted.\n\n"
        f"Request ID: {demo_request.pk}\n"
        f"School: {demo_request.school_name}\n"
        f"Administrator: {demo_request.administrator_name}\n"
        f"Email: {demo_request.email}\n"
        f"Phone: {demo_request.phone_number}\n"
        f"Request details:\n{request_message}\n\n"
        f"Received: {demo_request.created_at.isoformat()}\n"
    )
    try:
        sent = _send_formatted_email(subject, body, recipient, fail_silently=False)
    except Exception:
        logger.exception("Platform demo request notification delivery failed.")
        return "failed"

    if not sent:
        logger.error("Platform demo request notification was not accepted by the email backend.")
        return "failed"
    if settings.EMAIL_BACKEND.endswith(("locmem.EmailBackend", "console.EmailBackend", "filebased.EmailBackend")):
        return "local_only"
    return "sent"


def send_staff_invitation_emails(user, verification=None, *, school_name=""):
    """Send needed staff access emails and report delivery without losing the membership."""
    statuses = {}
    jobs = []
    if not user.has_usable_password():
        jobs.append(("password_setup", lambda: send_password_setup_email(user, school_name=school_name, fail_silently=False)))
    if user.email_verified_at is None and verification:
        selector, secret = verification
        jobs.append(("email_verification", lambda: send_email_verification(user, selector, secret, school_name=school_name, fail_silently=False)))

    if not jobs:
        return {"password_setup": "not_needed", "email_verification": "not_needed"}

    if settings.EMAIL_BACKEND.endswith(("locmem.EmailBackend", "console.EmailBackend", "filebased.EmailBackend")):
        return {name: "local_only" for name, _ in jobs} | {
            name: "not_needed" for name in ("password_setup", "email_verification")
            if name not in {job_name for job_name, _ in jobs}
        }

    for name, send in jobs:
        try:
            statuses[name] = "accepted" if send() == 1 else "failed"
        except Exception:
            logger.exception("Staff invitation email delivery failed (%s).", name)
            statuses[name] = "failed"
    for name in ("password_setup", "email_verification"):
        statuses.setdefault(name, "not_needed")
    return statuses