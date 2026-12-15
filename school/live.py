"""Jonli darslar xizmati: LiveKit xonalari, tokenlar va darsning boshlanish/tugash qoidalari.

Xavfsizlik chegarasi shu yerda: brauzer LiveKit’ga faqat `create_token` bergan, bitta xonaga
bog‘langan va qisqa muddatli token bilan ulana oladi.
"""
import logging
import ssl
import time
from datetime import timedelta

import aiohttp
import certifi
from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone
from livekit import api

from . import recordings
from .models import LiveLesson, LiveSpeaker, StudyGroup, User

logger = logging.getLogger(__name__)

# Token faqat ulanish paytida kerak; uzilganda brauzer backenddan yangisini so‘raydi.
TOKEN_TTL = timedelta(minutes=2)
API_TIMEOUT_SECONDS = 5


# Ruxsat olgan o‘quvchi mikrofon va ekranini ulasha oladi, kamerasini emas.
SPEAKER_SOURCES = ["microphone", "screen_share", "screen_share_audio"]
TEACHER_SOURCES = ["camera", *SPEAKER_SOURCES]


class LiveError(Exception):
    """LiveKit sozlanmagan yoki javob bermayapti."""


def is_configured():
    return bool(settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET)


def participant_identity(user_id):
    return f"user-{user_id}"


def _ssl_context():
    """Tizim sertifikatlari + certifi: macOS’dagi python.org Python’ida tizim ro‘yxati bo‘sh bo‘ladi."""
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())
    return context


@async_to_sync
async def _call(method, request):
    async with aiohttp.ClientSession(
        connector=aiohttp.TCPConnector(ssl=_ssl_context()), timeout=aiohttp.ClientTimeout(total=API_TIMEOUT_SECONDS),
    ) as session:
        client = api.LiveKitAPI(
            settings.LIVEKIT_API_URL, settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET,
            timeout=aiohttp.ClientTimeout(total=API_TIMEOUT_SECONDS), session=session,
        )
        return await getattr(client.room, method)(request)


def _room_api(method, request):
    if not is_configured():
        raise LiveError("Jonli dars serveri (LiveKit) sozlanmagan.")
    try:
        return _call(method, request)
    except (api.ServerError, aiohttp.ClientError, TimeoutError, ValueError) as error:
        logger.warning("LiveKit %s bajarilmadi: %s", method, error)
        raise LiveError("Jonli dars serveri javob bermayapti.") from error


def ensure_room(lesson):
    """Xonani ochadi; xona allaqachon bor bo‘lsa LiveKit o‘shani qaytaradi."""
    timeout = int(LiveLesson.TEACHER_TIMEOUT.total_seconds())
    _room_api("create_room", api.CreateRoomRequest(name=lesson.room_name, empty_timeout=timeout, departure_timeout=timeout))


def close_room(room_name):
    """Xonani yopib, hammani uzadi. Xato bo‘lsa ham dars bazada tugagan bo‘lib qoladi."""
    try:
        _room_api("delete_room", api.DeleteRoomRequest(room=room_name))
    except LiveError as error:
        logger.warning("LiveKit xonasi yopilmadi (%s): %s", room_name, error.__cause__ or error)


def remove_participant(room_name, identity):
    """Ishtirokchini xonadan chiqaradi.

    Avval berilgan tokenni faqat LiveKit Cloud bekor qiladi (`revoke_token_ts`); o‘z serverimizdagi
    LiveKit buni e’tiborsiz qoldiradi, shuning uchun `remove_outsiders` ham kerak.
    """
    try:
        _room_api("remove_participant", api.RoomParticipantIdentity(
            room=room_name, identity=identity, revoke_token_ts=int(time.time())))
    except LiveError as error:
        logger.info("Ishtirokchi xonada topilmadi (%s): %s", room_name, error.__cause__ or error)


def _set_publishing(lesson, student_id, allowed):
    """Ulanib turgan o‘quvchining ruxsatini darhol o‘zgartiradi; olib qo‘yilsa, LiveKit uning mikrofoni va ekranini to‘xtatadi."""
    _room_api("update_participant", api.UpdateParticipantRequest(
        room=lesson.room_name, identity=participant_identity(student_id),
        permission=api.ParticipantPermission(
            can_subscribe=True, can_publish=allowed, can_publish_data=False,
            can_publish_sources=[api.TrackSource.Value(name.upper()) for name in SPEAKER_SOURCES] if allowed else [],
        )))


def set_speaker(lesson, student, allowed):
    """O‘quvchiga gapirish va ekran ulashish ruxsatini beradi yoki qo‘lini tushirib, ruxsatni olib qo‘yadi."""
    if allowed:
        LiveSpeaker.objects.update_or_create(lesson=lesson, student=student, defaults={"allowed": True})
    else:
        LiveSpeaker.objects.filter(lesson=lesson, student=student).delete()
    try:
        _set_publishing(lesson, student.pk, allowed)
    except LiveError as error:
        # O‘quvchi hozir xonada bo‘lmasa, ruxsat keyingi ulanishdagi tokenda hisobga olinadi.
        if getattr(error.__cause__, "code", None) != "not_found":
            raise


def remove_outsiders(lesson):
    """Xonadagilarni baza bilan solishtiradi: begonalarni chiqaradi, eski token bilan qolgan ortiqcha ruxsatlarni oladi."""
    try:
        people = _room_api("list_participants", api.ListParticipantsRequest(room=lesson.room_name)).participants
    except LiveError as error:
        logger.warning("Ishtirokchilar ro‘yxati olinmadi (%s): %s", lesson.room_name, error.__cause__ or error)
        return
    students = {participant_identity(pk): pk for pk in lesson.group.students.filter(is_active=True).values_list("pk", flat=True)}
    speakers = set(lesson.speakers.filter(allowed=True).values_list("student_id", flat=True))
    for person in people:
        if person.identity == participant_identity(lesson.group.teacher_id):
            continue
        if person.identity not in students:
            remove_participant(lesson.room_name, person.identity)
        elif person.permission.can_publish and students[person.identity] not in speakers:
            try:
                _set_publishing(lesson, students[person.identity], False)
            except LiveError:
                pass  # sababi logda; keyingi tekshiruvda qayta uriniladi


def create_token(lesson, user):
    """Faqat shu dars xonasiga yaroqli token. Ruxsat chaqiruvchi tomonda allaqachon tekshirilgan bo‘lishi shart."""
    if user.role == User.Role.TEACHER:
        sources = TEACHER_SOURCES
    else:
        sources = SPEAKER_SOURCES if lesson.speakers.filter(student=user, allowed=True).exists() else None
    grants = api.VideoGrants(
        room_join=True, room=lesson.room_name, can_subscribe=True,
        can_publish=bool(sources), can_publish_data=False, can_update_own_metadata=False,
        can_publish_sources=sources,
    )
    return (
        api.AccessToken(settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET)
        .with_identity(participant_identity(user.pk)).with_name(user.display_name)
        .with_ttl(TOKEN_TTL).with_grants(grants).to_jwt()
    )


def end_lesson(lesson):
    ended = LiveLesson.objects.filter(pk=lesson.pk, status=LiveLesson.Status.LIVE).update(
        status=LiveLesson.Status.ENDED, ended_at=timezone.now())
    if ended:
        close_room(lesson.room_name)
        recordings.finish_all(lesson)


def end_stale_lessons(groups):
    """O‘qituvchi «tugatish»ni bosmay chiqib ketgan darslarni yopadi."""
    for lesson in LiveLesson.objects.stale().filter(group__in=groups):
        end_lesson(lesson)


def groups_with_live(user):
    """Foydalanuvchining o‘z guruhlari; faol dars bo‘lsa `group.active_lessons` ichida keladi."""
    groups = StudyGroup.objects.accessible_to(user)
    end_stale_lessons(groups)
    return groups.prefetch_related(Prefetch("live_lessons", queryset=LiveLesson.objects.active(), to_attr="active_lessons"))


def start_lesson(group):
    """Guruhning faol darsini qaytaradi yoki yangisini boshlaydi."""
    end_stale_lessons([group])
    try:
        with transaction.atomic():
            lesson = LiveLesson.objects.create(group=group)
    except IntegrityError:
        # Guruhda dars allaqachon ketyapti (masalan, tugma ikki marta bosilgan).
        return LiveLesson.objects.get(group=group, status=LiveLesson.Status.LIVE)
    try:
        ensure_room(lesson)
    except LiveError:
        lesson.delete()
        raise
    return lesson
