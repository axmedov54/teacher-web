from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import live, recordings
from .forms import MessageForm
from .models import Conversation, LiveLesson, LiveRecording, LiveSpeaker, StudyGroup, User
from .views import role_required

CHAT_PAGE_SIZE = 100
HEARTBEAT_INTERVAL = timedelta(seconds=15)


def get_lesson(user, lesson_id):
    """Ruxsatning yagona tekshiruvi. Begona guruh darsi uchun 404: uning borligi ham oshkor bo‘lmaydi."""
    return get_object_or_404(LiveLesson.objects.accessible_to(user).select_related("group"), pk=lesson_id)


def group_conversation(group):
    return Conversation.objects.get_or_create(group=group)[0]


def message_data(message, user):
    return {"id": message.pk, "sender": message.sender.display_name, "text": message.text, "mine": message.sender_id == user.pk,
            "time": timezone.localtime(message.created_at).strftime("%H:%M")}


def lesson_ended_response():
    return JsonResponse({"live": False, "error": "Jonli dars tugagan."}, status=410)


@role_required(User.Role.TEACHER, User.Role.STUDENT)
def live_index(request):
    return render(request, "school/live_index.html", {"live_groups": live.groups_with_live(request.user)})


@require_GET
@never_cache
@role_required(User.Role.STUDENT)
def live_status(request):
    """O‘quvchi sahifasi ochiq turganda dars boshlansa tugma chiqishi uchun."""
    return render(request, "school/_live_groups.html", {"live_groups": live.groups_with_live(request.user), "show_idle": "all" in request.GET})


@require_POST
@role_required(User.Role.TEACHER)
def live_start(request, group_id):
    group = get_object_or_404(StudyGroup.objects.accessible_to(request.user), pk=group_id)
    try:
        lesson = live.start_lesson(group)
    except live.LiveError as error:
        messages.error(request, f"Dars boshlanmadi. {error}")
        return redirect("live_index")
    return redirect("live_room", lesson_id=lesson.pk)


@never_cache
@login_required
def live_room(request, lesson_id):
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        live.end_stale_lessons([lesson.group])
        messages.info(request, "Bu jonli dars tugagan.")
        return redirect("live_index")
    return render(request, "school/live_room.html", {"lesson": lesson, "group": lesson.group, "is_teacher": request.user.role == User.Role.TEACHER,
                                                    "can_record": recordings.is_configured()})


@require_POST
@never_cache
@login_required
def live_token(request, lesson_id):
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        return lesson_ended_response()
    try:
        if request.user.role == User.Role.TEACHER:
            # LiveKit qayta ishga tushgan bo‘lsa xonani tiklaydi; o‘quvchi xona ocholmaydi.
            live.ensure_room(lesson)
        elif not live.is_configured():
            raise live.LiveError("Jonli dars serveri (LiveKit) sozlanmagan.")
    except live.LiveError as error:
        return JsonResponse({"error": str(error)}, status=503)
    return JsonResponse({"url": settings.LIVEKIT_URL, "token": live.create_token(lesson, request.user)})


@require_GET
@never_cache
@login_required
def live_state(request, lesson_id):
    """Dars holati va `after` dan keyingi chat xabarlari."""
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        return lesson_ended_response()
    now = timezone.now()
    if request.user.role == User.Role.TEACHER and now - lesson.teacher_seen_at > HEARTBEAT_INTERVAL:
        LiveLesson.objects.filter(pk=lesson.pk).update(teacher_seen_at=now)
        live.remove_outsiders(lesson)
    try:
        after = int(request.GET.get("after", 0))
    except ValueError:
        after = 0
    chat = group_conversation(lesson.group).messages.select_related("sender").order_by("-pk")
    if after > 0:
        chat = chat.filter(pk__gt=after)
    # O‘qituvchi hamma so‘rovlarni, o‘quvchi faqat o‘zinikini ko‘radi. Qiymat: true — ruxsat berilgan, false — qo‘l ko‘targan.
    speakers = lesson.speakers.all() if request.user.role == User.Role.TEACHER else lesson.speakers.filter(student=request.user)
    return JsonResponse({
        "live": True,
        "messages": [message_data(item, request.user) for item in reversed(chat[:CHAT_PAGE_SIZE])],
        "recording": lesson.recordings.filter(status=LiveRecording.Status.UPLOADING).exists(),
        "speakers": {live.participant_identity(item.student_id): item.allowed for item in speakers},
    })


@require_POST
@login_required
def live_message(request, lesson_id):
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        return lesson_ended_response()
    form = MessageForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"error": form.errors["text"][0]}, status=400)
    message = group_conversation(lesson.group).post(request.user, form.cleaned_data["text"])
    return JsonResponse(message_data(message, request.user), status=201)


@require_POST
@role_required(User.Role.STUDENT)
def live_hand(request, lesson_id):
    """O‘quvchi qo‘l ko‘taradi (`raised=1`) yoki tushiradi; tushirsa, berilgan ruxsat ham bekor bo‘ladi."""
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        return lesson_ended_response()
    if request.POST.get("raised") == "1":
        LiveSpeaker.objects.get_or_create(lesson=lesson, student=request.user)
        return JsonResponse({})
    return change_speaker(lesson, request.user, False)


@require_POST
@role_required(User.Role.TEACHER)
def live_speaker(request, lesson_id, student_id):
    """O‘qituvchi o‘z guruhidagi o‘quvchiga gapirish ruxsatini beradi (`allowed=1`) yoki olib qo‘yadi."""
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        return lesson_ended_response()
    student = get_object_or_404(lesson.group.students.filter(is_active=True), pk=student_id)
    return change_speaker(lesson, student, request.POST.get("allowed") == "1")


def change_speaker(lesson, student, allowed):
    try:
        live.set_speaker(lesson, student, allowed)
    except live.LiveError as error:
        return JsonResponse({"error": str(error)}, status=503)
    return JsonResponse({})


@require_POST
@role_required(User.Role.TEACHER)
def live_end(request, lesson_id):
    lesson = get_lesson(request.user, lesson_id)
    live.end_lesson(lesson)
    if lesson.recordings.filter(status=LiveRecording.Status.READY).exists():
        messages.success(request, "Jonli dars tugatildi va yozuvi saqlandi.")
        return redirect("recording_list")
    messages.success(request, "Jonli dars tugatildi.")
    return redirect("live_index")
