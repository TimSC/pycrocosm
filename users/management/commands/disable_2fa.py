from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from users.models import SecondFactor
from users.second_factor import remove_factor


class Command(BaseCommand):
    help = 'Disable two-factor authentication for an account by exact username.'

    def add_arguments(self, parser):
        parser.add_argument('username', help='Exact username of the account.')

    def handle(self, *args, username, **options):
        User = get_user_model()
        try:
            user = User._default_manager.get_by_natural_key(username)
        except User.DoesNotExist as error:
            raise CommandError(f'No user with username {username!r}.') from error

        with transaction.atomic():
            factor = SecondFactor.objects.select_for_update().filter(user=user).first()
            removed = factor is not None and remove_factor(user, factor)

        if removed:
            self.stdout.write(self.style.SUCCESS(f'Disabled two-factor authentication for {username!r}.'))
        else:
            self.stdout.write(f'Two-factor authentication is already disabled for {username!r}.')
