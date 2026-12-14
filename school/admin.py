from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Attendance, Conversation, Homework, LiveLesson, Material, Membership, Message, Notification, Payment, StudyGroup, Submission, User

@admin.register(User)
class SchoolUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("O‘quv markazi", {"fields": ("role", "phone", "center_name", "city", "parent_phone", "language", "theme")}),)
    list_display = ("username", "first_name", "last_name", "role", "phone", "is_active")
    list_filter = ("role", "is_active")

admin.site.register([StudyGroup, Membership, Attendance, Homework, Submission, Payment, Material, Notification, Conversation, Message])


@admin.register(LiveLesson)
class LiveLessonAdmin(admin.ModelAdmin):
    """Faqat ko‘rish uchun: holatni qo‘lda o‘zgartirish LiveKit xonasini yopmaydi."""
    list_display = ("group", "status", "started_at", "ended_at")
    list_filter = ("status",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
