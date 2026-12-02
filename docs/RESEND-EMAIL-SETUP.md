# Resend email setup

EDUstacked uses Django’s built-in SMTP email backend to send account verification, password setup/reset, staff invitations, and platform notifications. Messages include formatted HTML and a plain-text fallback.

## 1. Verify a sending domain

1. Add a domain you control in the Resend dashboard.
2. Add the SPF and DKIM DNS records shown by Resend at your DNS provider.
3. Wait for Resend to mark the domain verified.
4. Choose a sender on that domain, for example notifications@yourdomain.com.

Use the records provided for your domain; do not copy another domain’s DNS values. The onboarding@resend.dev sender is for setup/testing and should not be used as the production sender for school accounts.

## 2. Create a Resend API key

Create an API key in Resend and store it only in the backend host’s secret variables. Do not put it in Netlify, browser code, or the repository.

## 3. Set the backend environment

On the service hosting Django (Railway for the current backend), configure:

| Variable | Value |
| --- | --- |
| EMAIL_BACKEND | django.core.mail.backends.smtp.EmailBackend |
| EMAIL_HOST | smtp.resend.com |
| EMAIL_PORT | 587 |
| EMAIL_HOST_USER | resend |
| RESEND_API_KEY | Your Resend API key (re_...); keep it secret |
| EMAIL_USE_TLS | true |
| EMAIL_USE_SSL | false |
| DEFAULT_FROM_EMAIL | EDUstacked <notifications@yourdomain.com> using the verified domain |

The project maps RESEND_API_KEY to Django’s SMTP password. Port 465 is also supported with EMAIL_USE_SSL=true and EMAIL_USE_TLS=false.

Keep FRONTEND_BASE_URL and PASSWORD_RESET_FRONTEND_URL pointed at the public frontend. These control the links inside emails; they are separate from Resend SMTP settings.

## 4. Retire SendGrid settings

Remove old SENDGRID_* variables from the backend deployment after adding the Resend values. An old EMAIL_BACKEND=apps.core.sendgrid_backend.SendgridBackend value is treated as a request for Resend SMTP, but the Resend host, key, and verified sender must still be configured.

## 5. Check delivery

After the backend redeploys, request one email each for account verification, password reset, and a staff invitation. Confirm the button opens the expected EDUstacked page and that the fallback link is readable and complete. Check Resend email activity if delivery is delayed or rejected.

Official references: [Resend SMTP with Django](https://resend.com/django), [Resend SMTP service](https://resend.com/changelog/smtp-service), and [Resend domain verification](https://resend.com/docs/dashboard/domains/introduction).