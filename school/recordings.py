"""Jonli dars yozuvlari: S3 turidagi xotira bilan ishlash va chegaralar.

Videoni o‘qituvchining brauzeri yozadi va bo‘lak-bo‘lak to‘g‘ridan-to‘g‘ri xotiraga yuklaydi (multipart upload),
shuning uchun katta fayl Django orqali o‘tmaydi. Brauzer faqat bitta bo‘lak yoki bitta video uchun vaqtinchalik imzoli manzil oladi.
"""
import logging
from functools import lru_cache

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .models import LiveRecording, RecordingView

logger = logging.getLogger(__name__)

PART_URL_SECONDS = 15 * 60
WATCH_URL_SECONDS = 6 * 60 * 60  # uzun darsni to‘xtatib-to‘xtatib ko‘rishga yetsin
CONTENT_TYPES = {"video/webm": "webm", "video/mp4": "mp4"}


class RecordingError(Exception):
    """Xotira sozlanmagan, to‘lgan yoki javob bermayapti."""


def is_configured():
    return all(settings.RECORDING_S3.values())


@lru_cache(maxsize=1)
def _client():
    import boto3  # og‘ir kutubxona: faqat yozuvlar bilan ishlaganda yuklanadi
    from botocore.config import Config
    options = settings.RECORDING_S3
    return boto3.client(
        "s3", endpoint_url=options["endpoint"], region_name=options["region"],
        aws_access_key_id=options["key"], aws_secret_access_key=options["secret"],
        config=Config(
            signature_version="s3v4", s3={"addressing_style": "path"}, connect_timeout=5, read_timeout=20, retries={"max_attempts": 2},
            request_checksum_calculation="when_required", response_checksum_validation="when_required",
        ),
    )


def _s3(method, **params):
    if not is_configured():
        raise RecordingError("Yozuvlar xotirasi sozlanmagan.")
    from botocore.exceptions import BotoCoreError, ClientError
    try:
        return getattr(_client(), method)(**params)
    except (BotoCoreError, ClientError) as error:
        logger.warning("Yozuvlar xotirasi %s bajarilmadi: %s", method, error)
        raise RecordingError("Yozuvlar xotirasi javob bermayapti.") from error


def _target(recording):
    return {"Bucket": settings.RECORDING_S3["bucket"], "Key": recording.key}


def _signed_url(operation, seconds, params):
    return _s3("generate_presigned_url", ClientMethod=operation, Params=params, ExpiresIn=seconds)


def stored_bytes():
    return LiveRecording.objects.aggregate(total=Sum("size"))["total"] or 0


def traffic_bytes():
    """Shu oyda ko‘rilgan videolar hajmi (har bir ochish to‘liq hajm deb hisoblanadi)."""
    month = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return RecordingView.objects.filter(created_at__gte=month).aggregate(total=Sum("size"))["total"] or 0


def start(lesson, content_type):
    """Yangi yozuv ochadi. Sahifa yangilangan bo‘lsa, oldingi yozuv alohida qism bo‘lib saqlanib qoladi."""
    if stored_bytes() >= settings.RECORDING_STORAGE_LIMIT:
        raise RecordingError("Yozuvlar xotirasi to‘lgan. «Yozuvlar» bo‘limidan eskilarini o‘chiring.")
    finish_all(lesson)
    recording = LiveRecording(lesson=lesson, content_type=content_type)
    recording.key = f"recordings/{lesson.pk}/{recording.pk}.{CONTENT_TYPES[content_type]}"
    recording.upload_id = _s3("create_multipart_upload", ContentType=content_type, **_target(recording))["UploadId"]
    recording.save()
    return recording


def part_url(recording, number):
    return _signed_url("upload_part", PART_URL_SECONDS, {**_target(recording), "UploadId": recording.upload_id, "PartNumber": number})


def finish(recording, duration=0):
    """Yuklangan bo‘laklarni bitta videoga yig‘adi. Brauzer to‘satdan yopilgan bo‘lsa, ulgurgan qismi saqlanadi."""
    if recording.status == LiveRecording.Status.READY:
        return
    upload = {**_target(recording), "UploadId": recording.upload_id}
    parts, marker = [], 0
    while True:
        page = _s3("list_parts", PartNumberMarker=marker, **upload)
        parts += page.get("Parts", [])
        if not page.get("IsTruncated"):
            break
        marker = page["NextPartNumberMarker"]
    if not parts:
        recording.delete()
        return
    _s3("complete_multipart_upload", MultipartUpload={"Parts": [{"PartNumber": part["PartNumber"], "ETag": part["ETag"]} for part in parts]}, **upload)
    recording.status = LiveRecording.Status.READY
    recording.size = sum(part["Size"] for part in parts)
    recording.duration = duration or max(0, int((timezone.now() - recording.created_at).total_seconds()))
    recording.save(update_fields=["status", "size", "duration"])


def finish_all(lesson):
    """Darsning ochiq qolgan yozuvlarini yopadi. Xato bo‘lsa, keyingi urinishda qayta sinaladi."""
    for recording in lesson.recordings.filter(status=LiveRecording.Status.UPLOADING):
        try:
            finish(recording)
        except RecordingError as error:
            logger.warning("Yozuv yakunlanmadi (%s): %s", recording.pk, error.__cause__ or error)


def finish_abandoned(user):
    """Dars tugagan, lekin yozuvi yakunlanmay qolgan bo‘lsa (masalan, xotira javob bermagan), hozir yakunlaydi."""
    if not is_configured():
        return
    lessons = {item.lesson for item in LiveRecording.objects.accessible_to(user).filter(
        status=LiveRecording.Status.UPLOADING, lesson__status="ENDED").select_related("lesson")}
    for lesson in lessons:
        finish_all(lesson)


def watch_url(recording, user):
    """Vaqtinchalik ko‘rish manzili. Oylik trafik chegarasi bazani (Neon bilan umumiy limit) to‘xtab qolishdan saqlaydi."""
    limit = settings.RECORDING_TRAFFIC_LIMIT
    if limit and traffic_bytes() + recording.size > limit:
        raise RecordingError("Bu oy uchun video ko‘rish chegarasi tugadi. Keyingi oy boshida yana ochiladi.")
    url = _signed_url("get_object", WATCH_URL_SECONDS, _target(recording))
    RecordingView.objects.create(recording=recording, user=user, size=recording.size)
    return url


def remove_file(recording):
    """Faylni (yoki tugallanmagan yuklashni) xotiradan o‘chiradi."""
    if recording.status == LiveRecording.Status.READY:
        _s3("delete_object", **_target(recording))
    else:
        _s3("abort_multipart_upload", UploadId=recording.upload_id, **_target(recording))


def is_healthy():
    """Ishlab turgan serverdagi kalitlar xotiraga haqiqatan kirita oladimi (build bosqichidagi tekshiruv buni ko‘rsatmaydi)."""
    try:
        _s3("head_bucket", Bucket=settings.RECORDING_S3["bucket"])
    except RecordingError:
        return False
    return True


def prepare_bucket():
    """Yopiq bucket ochadi va brauzerdan to‘g‘ridan-to‘g‘ri yuklash/ko‘rishga ruxsat beradi."""
    from botocore.exceptions import ClientError
    bucket = settings.RECORDING_S3["bucket"]
    try:
        _s3("head_bucket", Bucket=bucket)
    except RecordingError as error:
        if not isinstance(error.__cause__, ClientError):
            raise
        _s3("create_bucket", Bucket=bucket)
    _s3("put_bucket_cors", Bucket=bucket, CORSConfiguration={"CORSRules": [
        {"AllowedOrigins": ["*"], "AllowedMethods": ["GET", "PUT", "HEAD"], "AllowedHeaders": ["*"], "MaxAgeSeconds": 3600}]})
