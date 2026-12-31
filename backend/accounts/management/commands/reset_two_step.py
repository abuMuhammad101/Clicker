from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.models import TwoStep


class Command(BaseCommand):
    help = 'Turn two-step sign-in off for someone who has lost their app and recovery codes.'

    def add_arguments(self, parser):
        parser.add_argument('username')

    def handle(self, *args, username, **options):
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError('No such user.')
        removed, _ = TwoStep.objects.filter(user=user).delete()
        self.stdout.write('Turned off.' if removed else 'It wasn’t on.')
