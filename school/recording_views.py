from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import cache_page, never_cache
from django.views.decorators.http import require_GET, require_POST

from . import recordings
from .live_views import get_lesson, lesson_ended_response
from .models import LiveRecording, User
from .views import role_required

MAX_PART_NUMBER = 10_000  # S3 chegarasi


def get_recording(user, recording_id):
    """Begona guruh yozuvi uchun 404: jonli darsdagi kabi uning borligi ham oshkor bo‘lmaydi."""
    return get_object_or_404(LiveRecording.objects.accessible_to(user).select_related("lesson__group"), pk=recording_id)


@require_POST
@role_required(User.Role.TEACHER)
def recording_start(request, lesson_id):
    lesson = get_lesson(request.user, lesson_id)
    if not lesson.is_active:
        return lesson_ended_response()
    content_type = request.POST.get("type", "")
    if content_type not in recordings.CONTENT_TYPES:
        return JsonResponse({"error": "Bu video turi qo‘llanmaydi."}, status=400)
    try:
        recording = recordings.start(lesson, content_type)
    except recordings.RecordingError as error:
        return JsonResponse({"error": str(error)}, status=503)
    return JsonResponse({"id": str(recording.pk)}, status=201)


@require_POST
@role_required(User.Role.TEACHER)
def recording_part(request, recording_id):
    """Bitta bo‘lakni xotiraga yuklash uchun vaqtinchalik manzil."""
    recording = get_recording(request.user, recording_id)
    if recording.status != LiveRecording.Status.UPLOADING:
        return lesson_ended_response()
    number = request.POST.get("number", "")
    if not (number.isascii() and number.isdigit() and 1 <= int(number) <= MAX_PART_NUMBER):
        return JsonResponse({"error": "Bo‘lak raqami noto‘g‘ri."}, status=400)
    try:
        return JsonResponse({"url": recordings.part_url(recording, int(number))})
    except recordings.RecordingError as error:
        return JsonResponse({"error": str(error)}, status=503)


@require_POST
@role_required(User.Role.TEACHER)
def recording_finish(request, recording_id):
    recording = get_recording(request.user, recording_id)
    duration = request.POST.get("duration", "")
    try:
        recordings.finish(recording, int(duration) if duration.isascii() and duration.isdigit() and len(duration) < 7 else 0)
    except recordings.RecordingError as error:
        return JsonResponse({"error": str(error)}, status=503)
    return JsonResponse({})


@require_GET
@cache_page(60)
def recording_health(request):
    """Kirishsiz ochiladigan holat tekshiruvi: faqat ha/yo‘q qaytaradi."""
    return JsonResponse({"recordings": recordings.is_healthy()})


@never_cache
@role_required(User.Role.TEACHER, User.Role.STUDENT)
def recording_list(request):
    recordings.finish_abandoned(request.user)
    items = LiveRecording.objects.accessible_to(request.user).filter(status=LiveRecording.Status.READY).select_related("lesson__group")
    context = {"recordings": items, "configured": recordings.is_configured()}
    if request.user.role == User.Role.TEACHER:
        context["total_size"] = sum(item.size for item in items)
    return render(request, "school/recording_list.html", context)


@never_cache
@role_required(User.Role.TEACHER, User.Role.STUDENT)
def recording_watch(request, recording_id):
    recording = get_recording(request.user, recording_id)
    if recording.status != LiveRecording.Status.READY:
        return redirect("recording_list")
    try:
        url = recordings.watch_url(recording, request.user)
    except recordings.RecordingError as error:
        messages.error(request, str(error))
        return redirect("recording_list")
    return render(request, "school/recording_watch.html", {"recording": recording, "url": url})


@require_POST
@role_required(User.Role.TEACHER)
def recording_delete(request, recording_id):
    recording = get_recording(request.user, recording_id)
    try:
        recordings.remove_file(recording)
    except recordings.RecordingError as error:
        messages.error(request, f"Yozuv o‘chmadi. {error}")
    else:
        recording.delete()
        messages.success(request, "Yozuv o‘chirildi.")
    return redirect("recording_list")
