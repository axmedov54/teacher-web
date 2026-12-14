from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from school import live
from school.models import LiveLesson


class Command(BaseCommand):
    help = "LiveKit manzili va kalitlarini tekshiradi: vaqtinchalik xona ochib, darhol yopadi."

    def handle(self, *args, **options):
        # Bazaga yozilmaydi: faqat tasodifiy xona nomi kerak.
        lesson = LiveLesson()
        try:
            live.ensure_room(lesson)
        except live.LiveError as error:
            raise CommandError(f"{error} Sabab: {error.__cause__ or '.env dagi LIVEKIT_ qiymatlari to‘liq emas'}")
        live.close_room(lesson.room_name)
        self.stdout.write(self.style.SUCCESS(f"LiveKit ulandi: {settings.LIVEKIT_URL}"))
