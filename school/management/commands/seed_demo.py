import secrets

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from school.models import Membership, StudyGroup, User

ACCOUNTS_FILE = settings.BASE_DIR / "demo-accounts.txt"


class Command(BaseCommand):
    help = "Lokal sinov uchun ikki guruh, ikki o‘qituvchi va uch o‘quvchi yaratadi. Parollar demo-accounts.txt ga yoziladi."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Sinov hisoblari faqat DJANGO_DEBUG=1 rejimida yaratiladi.")
        lines = ["Teacher Web — faqat lokal sinov uchun hisoblar", ""]
        for number, students in ((1, ["demo_oquvchi1", "demo_oquvchi2"]), (2, ["demo_oquvchi3"])):
            teacher = self.account(lines, f"demo_ustoz{number}", User.Role.TEACHER, f"Ustoz {number}", number)
            group, _ = StudyGroup.objects.get_or_create(teacher=teacher, name=f"{number}-guruh (sinov)")
            for username in students:
                student = self.account(lines, username, User.Role.STUDENT, f"O‘quvchi {username[-1]}", number)
                Membership.objects.get_or_create(group=group, student=student)
        ACCOUNTS_FILE.write_text("\n".join(lines) + "\n")
        ACCOUNTS_FILE.chmod(0o600)
        self.stdout.write(self.style.SUCCESS(f"Tayyor. Login va parollar: {ACCOUNTS_FILE}"))

    def account(self, lines, username, role, name, group_number):
        """Qayta ishga tushirilsa, hisob saqlanadi va faqat paroli yangilanadi."""
        password = secrets.token_hex(4)
        user, _ = User.objects.get_or_create(username=username, defaults={"role": role, "first_name": name})
        user.set_password(password)
        user.save()
        lines.append(f"{group_number}-guruh  {role.label:<10}  login: {username:<14}  parol: {password}")
        return user
