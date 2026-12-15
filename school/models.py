import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        TEACHER = "TEACHER", "O‘qituvchi"
        STUDENT = "STUDENT", "O‘quvchi"

    role = models.CharField(max_length=12, choices=Role.choices, default=Role.TEACHER)
    phone = models.CharField(max_length=32, blank=True)
    center_name = models.CharField(max_length=160, blank=True)
    city = models.CharField(max_length=100, blank=True)
    parent_phone = models.CharField(max_length=32, blank=True)
    language = models.CharField(max_length=2, choices=[("UZ", "O‘zbekcha"), ("EN", "English")], default="UZ")
    theme = models.CharField(max_length=5, choices=[("LIGHT", "Yorug‘"), ("DARK", "Qorong‘i")], default="LIGHT")

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    def __str__(self):
        return self.display_name


class StudyGroupQuerySet(models.QuerySet):
    def accessible_to(self, user):
        """O‘qituvchi faqat o‘zi ochgan, o‘quvchi faqat o‘zi a’zo bo‘lgan guruhlarni ko‘radi."""
        if user.role == User.Role.TEACHER:
            return self.filter(teacher=user)
        if user.role == User.Role.STUDENT:
            return self.filter(pk__in=Membership.objects.filter(student=user).values("group_id"))
        return self.none()


class StudyGroup(models.Model):
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teaching_groups")
    name = models.CharField(max_length=120)
    level = models.CharField(max_length=80, blank=True)
    lesson_days = models.CharField(max_length=80, blank=True, help_text="Masalan: Dushanba, Chorshanba")
    lesson_time = models.TimeField(null=True, blank=True)
    monthly_price = models.PositiveIntegerField(default=0)
    students = models.ManyToManyField(settings.AUTH_USER_MODEL, through="Membership", related_name="study_groups")
    created_at = models.DateTimeField(default=timezone.now)

    objects = StudyGroupQuerySet.as_manager()

    class Meta:
        ordering = ["name"]
        verbose_name = "Guruh"
        verbose_name_plural = "Guruhlar"

    def __str__(self):
        return self.name


class Membership(models.Model):
    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE)
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, limit_choices_to={"role": User.Role.STUDENT})
    custom_price = models.PositiveIntegerField(null=True, blank=True)
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "student"], name="unique_group_student")]


class Attendance(models.Model):
    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE, related_name="attendance_records")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attendance_records")
    day = models.DateField(default=timezone.localdate)
    present = models.BooleanField(default=True)
    note = models.CharField(max_length=240, blank=True)

    class Meta:
        ordering = ["-day", "student__last_name"]
        constraints = [models.UniqueConstraint(fields=["group", "student", "day"], name="unique_daily_attendance")]

    def __str__(self):
        return f"{self.student} · {self.day}"


class Homework(models.Model):
    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE, related_name="homeworks")
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class Submission(models.Model):
    homework = models.ForeignKey(Homework, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    text = models.TextField(blank=True)
    attachment = models.FileField(upload_to="submissions/%Y/%m/", blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    grade = models.PositiveSmallIntegerField(null=True, blank=True)
    comment = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["homework", "student"], name="unique_homework_submission")]


class Payment(models.Model):
    class Status(models.TextChoices):
        PAID = "PAID", "To‘langan"
        PARTIAL = "PARTIAL", "Qisman"
        UNPAID = "UNPAID", "To‘lanmagan"
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="managed_payments")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="payments")
    group = models.ForeignKey(StudyGroup, on_delete=models.SET_NULL, null=True, related_name="payments")
    period = models.DateField(help_text="Oyning istalgan kuni")
    amount = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.UNPAID)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-period", "student__last_name"]
        constraints = [models.UniqueConstraint(fields=["student", "group", "period"], name="unique_student_group_period")]


class Material(models.Model):
    class Kind(models.TextChoices):
        VIDEO = "VIDEO", "Video"
        IMAGE = "IMAGE", "Rasm"
        LINK = "LINK", "Havola"
        FILE = "FILE", "Fayl"
    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE, related_name="materials")
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.FILE)
    title = models.CharField(max_length=180)
    description = models.TextField(blank=True)
    file = models.FileField(upload_to="materials/%Y/%m/", blank=True)
    url = models.URLField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    title = models.CharField(max_length=180)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=240, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]


class ConversationQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Shaxsiy suhbatlar ishtirokchilar bo‘yicha, guruh chati esa faqat guruhning joriy a’zolari bo‘yicha."""
        return self.filter(
            models.Q(group__isnull=True, participants=user)
            | models.Q(group__in=StudyGroup.objects.accessible_to(user))
        ).distinct()


class Conversation(models.Model):
    # Guruh chatida `participants` ishlatilmaydi: kirish huquqi har safar guruh a’zoligidan olinadi.
    group = models.OneToOneField(StudyGroup, on_delete=models.CASCADE, null=True, blank=True, related_name="conversation")
    participants = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="conversations", blank=True)
    title = models.CharField(max_length=160, blank=True)
    updated_at = models.DateTimeField(default=timezone.now)

    objects = ConversationQuerySet.as_manager()

    class Meta:
        ordering = ["-updated_at"]

    def post(self, sender, text):
        message = self.messages.create(sender=sender, text=text)
        self.updated_at = message.created_at
        self.save(update_fields=["updated_at"])
        return message


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at"]


class LiveLessonQuerySet(models.QuerySet):
    def active(self):
        return self.filter(status=LiveLesson.Status.LIVE, teacher_seen_at__gte=timezone.now() - LiveLesson.TEACHER_TIMEOUT)

    def stale(self):
        return self.filter(status=LiveLesson.Status.LIVE, teacher_seen_at__lt=timezone.now() - LiveLesson.TEACHER_TIMEOUT)

    def accessible_to(self, user):
        return self.filter(group__in=StudyGroup.objects.accessible_to(user))


def new_room_name():
    return f"lesson-{uuid.uuid4().hex}"


class LiveLesson(models.Model):
    """Bitta guruhning bitta jonli darsi. Har bir dars uchun LiveKit’da alohida xona ochiladi."""

    class Status(models.TextChoices):
        LIVE = "LIVE", "Jonli efirda"
        ENDED = "ENDED", "Tugagan"

    # O‘qituvchi shu vaqt davomida qaytmasa, dars avtomatik tugagan hisoblanadi.
    TEACHER_TIMEOUT = timedelta(minutes=10)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    group = models.ForeignKey(StudyGroup, on_delete=models.CASCADE, related_name="live_lessons")
    room_name = models.CharField(max_length=64, unique=True, default=new_room_name, editable=False)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.LIVE)
    started_at = models.DateTimeField(default=timezone.now)
    teacher_seen_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)

    objects = LiveLessonQuerySet.as_manager()

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "Jonli dars"
        verbose_name_plural = "Jonli darslar"
        constraints = [models.UniqueConstraint(fields=["group"], condition=models.Q(status="LIVE"), name="one_live_lesson_per_group")]

    @property
    def is_active(self):
        return self.status == self.Status.LIVE and self.teacher_seen_at >= timezone.now() - self.TEACHER_TIMEOUT

    def __str__(self):
        return f"{self.group} · {self.started_at:%d.%m.%Y %H:%M}"


class LiveSpeaker(models.Model):
    """Darsda qo‘l ko‘targan yoki gapirishga ruxsat olgan o‘quvchi. Yozuv yo‘q bo‘lsa, o‘quvchi faqat tomosha qiladi."""

    lesson = models.ForeignKey(LiveLesson, on_delete=models.CASCADE, related_name="speakers")
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name="live_speaker_records")
    allowed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Darsda gapiruvchi"
        verbose_name_plural = "Darsda gapiruvchilar"
        constraints = [models.UniqueConstraint(fields=["lesson", "student"], name="one_speaker_record_per_lesson")]


class LiveRecordingQuerySet(models.QuerySet):
    def accessible_to(self, user):
        return self.filter(lesson__group__in=StudyGroup.objects.accessible_to(user))


class LiveRecording(models.Model):
    """Jonli darsning video yozuvi. Sahifa dars ichida yangilansa, bitta darsda bir nechta qism bo‘ladi."""

    class Status(models.TextChoices):
        UPLOADING = "UPLOADING", "Yozilmoqda"
        READY = "READY", "Tayyor"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lesson = models.ForeignKey(LiveLesson, on_delete=models.CASCADE, related_name="recordings")
    key = models.CharField(max_length=200, unique=True, editable=False)  # xotiradagi fayl nomi
    upload_id = models.TextField(editable=False)
    content_type = models.CharField(max_length=32)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UPLOADING)
    duration = models.PositiveIntegerField(default=0)  # soniya
    size = models.PositiveBigIntegerField(default=0)  # bayt
    created_at = models.DateTimeField(default=timezone.now)

    objects = LiveRecordingQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Dars yozuvi"
        verbose_name_plural = "Dars yozuvlari"

    @property
    def duration_text(self):
        minutes, seconds = divmod(self.duration, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"

    def __str__(self):
        return f"{self.lesson.group} · {timezone.localtime(self.created_at):%d.%m.%Y %H:%M}"


class RecordingView(models.Model):
    """Videoning bir marta ochilishi: oylik trafikni hisoblash uchun. Video o‘chirilsa ham hisob saqlanadi."""

    recording = models.ForeignKey(LiveRecording, null=True, on_delete=models.SET_NULL, related_name="views")
    user = models.ForeignKey(User, null=True, on_delete=models.SET_NULL, related_name="+")
    size = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
