import urllib.request
import uuid
from types import SimpleNamespace

from django.core.management.base import BaseCommand, CommandError

from school import recordings
from school.models import LiveRecording


class Command(BaseCommand):
    help = "Yozuvlar xotirasini tayyorlaydi va kichik sinov fayli bilan yuklash, o‘qish va o‘chirishni tekshiradi."

    def handle(self, *args, **options):
        if not recordings.is_configured():
            raise CommandError("Yozuvlar xotirasi sozlanmagan (README → «Dars yozuvlari»).")
        data = b"teacher-web"
        # Bazaga yozilmaydi: faqat xotiradagi nom va yuklash raqami kerak.
        test = SimpleNamespace(key=f"check/{uuid.uuid4()}", upload_id="", status=LiveRecording.Status.READY)
        target = recordings._target(test)
        try:
            recordings.prepare_bucket()
            test.upload_id = recordings._s3("create_multipart_upload", ContentType="video/webm", **target)["UploadId"]
            request = urllib.request.Request(recordings.part_url(test, 1), data=data, method="PUT", headers={"Origin": "https://example.com", "Content-Type": "application/octet-stream"})
            etag = urllib.request.urlopen(request, timeout=20).headers["ETag"]
            listed = recordings._s3("list_parts", UploadId=test.upload_id, **target)["Parts"]
            if [part["ETag"].strip('"') for part in listed] != [etag.strip('"')]:
                raise CommandError("Yuklangan bo‘lak ro‘yxatda ko‘rinmadi.")
            recordings._s3("complete_multipart_upload", UploadId=test.upload_id, MultipartUpload={"Parts": [{"PartNumber": 1, "ETag": etag}]}, **target)
            # Pleyer videoni bo‘lak-bo‘lak so‘raydi (Range), shuning uchun shu ham tekshiriladi.
            request = urllib.request.Request(recordings._signed_url("get_object", 60, target), headers={"Range": "bytes=0-6", "Origin": "https://example.com"})
            response = urllib.request.urlopen(request, timeout=20)
            if (response.status, response.read()) != (206, data[:7]):
                raise CommandError("Fayl noto‘g‘ri o‘qildi.")
            cors = response.headers.get("Access-Control-Allow-Origin")
            recordings.remove_file(test)
        except recordings.RecordingError as error:
            raise CommandError(f"{error} Sabab: {error.__cause__ or error}")
        except OSError as error:
            raise CommandError(f"Vaqtinchalik manzil ishlamadi: {error}")
        self.stdout.write(self.style.SUCCESS(f"Yozuvlar xotirasi ishlayapti (CORS: {cors})"))
