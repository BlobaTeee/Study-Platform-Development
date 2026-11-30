from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import timezone

from quizzes.models import PlannedTest
from quizzes.services.reminder_email import build_reminder
from quizzes.services.reminders import due_reminders, missed_reminders
from users.timezones import zone_for

NON_DELIVERING_EMAIL_BACKENDS = {
    'django.core.mail.backends.console.EmailBackend',
    'django.core.mail.backends.dummy.EmailBackend',
    'django.core.mail.backends.locmem.EmailBackend',
}


class _Stamped:
    def __init__(self, wrapped, stamp):
        self._wrapped, self._stamp = wrapped, stamp

    def write(self, msg='', *args, **kwargs):
        self._wrapped.write(f'{self._stamp} {msg}', *args, **kwargs)


class Command(BaseCommand):
    help = 'Email reminders for planned tests whose lead time has arrived.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Report what would be sent without sending, stamping, or skipping.')

    def handle(self, *args, **options):
        now = timezone.now()
        dry_run = options['dry_run']
        stamp = timezone.localtime(now).strftime('%Y-%m-%d %H:%M:%S')
        self.stdout = _Stamped(self.stdout, stamp)
        self.stderr = _Stamped(self.stderr, stamp)

        candidates = list(
            PlannedTest.objects.filter(
                reminder_sent_at__isnull=True,
                reminder_skipped_at__isnull=True,
            ).select_related('user', 'user__profile', 'notebook')
        )
        rows = [{
            'id': plan.id,
            'scheduled_for': plan.scheduled_for,
            'reminder_lead_hours': plan.reminder_lead_hours,
            'reminder_sent_at': plan.reminder_sent_at,
            'reminder_skipped_at': plan.reminder_skipped_at,
            'taken': plan.sat_at is not None or plan.mock_test_id is not None,
        } for plan in candidates]

        by_id = {plan.id: plan for plan in candidates}
        due = [by_id[row['id']] for row in due_reminders(rows, now)]
        missed = [by_id[row['id']] for row in missed_reminders(rows, now)]

        if missed:
            if dry_run:
                self.stderr.write(
                    f'{len(missed)} planned test reminder(s) missed their window '
                    '(scheduled time passed before they were ever sent) — would '
                    'be marked skipped so this is reported once, not every run '
                    '(dry run: nothing written). Check whether the reminder cron '
                    'job has been running.')
            else:
                for plan in missed:
                    plan.reminder_skipped_at = now
                    plan.save(update_fields=['reminder_skipped_at'])
                self.stderr.write(
                    f'{len(missed)} planned test reminder(s) missed their window '
                    '(scheduled time passed before they were ever sent) — marked '
                    'skipped so this is reported once, not every run. Check '
                    'whether the reminder cron job has been running.')

        if not due:
            self.stdout.write('No reminders due.')
            return

        sent = 0
        skipped_no_email = 0
        skipped_undelivered = 0
        for plan in due:
            recipient = (plan.user.email or '').strip()
            if not recipient:
                self.stderr.write(f'Plan {plan.id}: user has no email address.')
                if dry_run:
                    self.stderr.write(
                        f'Plan {plan.id}: would be marked skipped (dry run).')
                else:
                    plan.reminder_skipped_at = now
                    plan.save(update_fields=['reminder_skipped_at'])
                    skipped_no_email += 1
                continue

            subject, body = build_reminder(
                notebook_title=plan.notebook.title,
                scheduled_for=timezone.localtime(plan.scheduled_for, zone_for(plan.user)),
                question_count=plan.question_count,
                duration_minutes=plan.duration_minutes,
                url=f'{settings.FRONTEND_URL}/dashboard/tests',
                lang=getattr(getattr(plan.user, 'profile', None), 'preferred_language', 'vi'),
            )

            if dry_run:
                self.stdout.write(f'Would send to {recipient}: {subject}')
                continue

            try:
                send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient])
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(f'Plan {plan.id}: send failed ({exc}).')
                continue

            if settings.EMAIL_BACKEND in NON_DELIVERING_EMAIL_BACKENDS:
                self.stderr.write(
                    f'Plan {plan.id}: reminder printed via '
                    f'{settings.EMAIL_BACKEND}, not delivered (no real mail '
                    'backend configured) — left unsent for a future run.')
                skipped_undelivered += 1
                continue

            plan.reminder_sent_at = timezone.now()
            plan.save(update_fields=['reminder_sent_at'])
            sent += 1

        self.stdout.write(f'Sent {sent} reminder(s).')
        if skipped_undelivered:
            self.stdout.write(
                f'{skipped_undelivered} reminder(s) printed but not delivered '
                f'(EMAIL_BACKEND={settings.EMAIL_BACKEND}) — left unsent for a '
                'future run.')
        if skipped_no_email:
            self.stdout.write(
                f'{skipped_no_email} reminder(s) skipped permanently (user has '
                'no email address).')
