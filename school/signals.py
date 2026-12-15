"""Dars davomida a’zolik o‘zgarsa, LiveKit’dagi ulanishni ham darhol uzish."""
from functools import partial

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from . import live, recordings
from .models import LiveLesson, LiveRecording, Membership


@receiver(post_delete, sender=Membership)
def disconnect_removed_student(sender, instance, **kwargs):
    lesson = LiveLesson.objects.filter(group_id=instance.group_id, status=LiveLesson.Status.LIVE).first()
    if lesson:
        transaction.on_commit(partial(live.remove_participant, lesson.room_name, live.participant_identity(instance.student_id)))


@receiver(post_delete, sender=LiveLesson)
def close_deleted_lesson_room(sender, instance, **kwargs):
    if instance.status == LiveLesson.Status.LIVE:
        transaction.on_commit(partial(live.close_room, instance.room_name))


@receiver(post_delete, sender=LiveRecording)
def remove_recording_file(sender, instance, **kwargs):
    """Guruh yoki dars o‘chirilganda video xotirada egasiz qolmasin. Xato bo‘lsa, sababi logda qoladi."""
    def remove():
        try:
            recordings.remove_file(instance)
        except recordings.RecordingError:
            pass
    transaction.on_commit(remove)
