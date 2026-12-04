import logging

from django.core.mail import send_mail
from django.db import transaction

logger = logging.getLogger(__name__)


def notify_account(user, subject, message):
    email = user.email
    account_id = user.pk
    if not email:
        return

    def deliver():
        try:
            if send_mail(subject, message, None, [email]):
                return
        except Exception as error:
            logger.warning('Account email failed for user %s (%s)', account_id, type(error).__name__)
        else:
            logger.warning('No account email sent for user %s', account_id)

    transaction.on_commit(deliver)
