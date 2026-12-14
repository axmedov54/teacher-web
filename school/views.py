from functools import wraps

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db.models import Count, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from . import live
from .forms import (AttendanceForm, ConversationForm, GroupForm, HomeworkForm, LoginForm, MaterialForm,
                    MessageForm, PaymentForm, ProfileForm, ReviewForm,
                    StudentForm, SubmissionForm, TeacherSignupForm)
from .models import (Attendance, Conversation, Homework, Material, Membership,
                     Notification, Payment, StudyGroup, Submission, User)


def role_required(*roles):
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.user.role not in roles and not (request.user.is_superuser and User.Role.ADMIN in roles):
                return HttpResponseForbidden("Bu sahifaga kirish uchun ruxsat yo‘q.")
            return view(request, *args, **kwargs)
        return login_required(wrapped)
    return decorate


def login_page(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return LoginView.as_view(template_name="school/login.html", authentication_form=LoginForm, redirect_authenticated_user=True)(request)


def signup(request):
    if request.method == "POST":
        form = TeacherSignupForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.role = User.Role.TEACHER
            user.save()
            login(request, user)
            messages.success(request, "Hisobingiz yaratildi.")
            return redirect("dashboard")
    else:
        form = TeacherSignupForm()
    return render(request, "school/form_page.html", {"form": form, "title": "O‘qituvchi sifatida ro‘yxatdan o‘tish", "submit_label": "Ro‘yxatdan o‘tish"})


@login_required
def logout_view(request):
    if request.method == "POST":
        logout(request)
    return redirect("login")


@login_required
def dashboard(request):
    user = request.user
    if user.role == User.Role.ADMIN:
        return redirect("admin_teachers")
    if user.role == User.Role.STUDENT:
        groups = user.study_groups.all().prefetch_related("homeworks")
        homework = Homework.objects.filter(group__students=user).distinct().order_by("due_at")[:8]
        return render(request, "school/dashboard_student.html", {"groups": groups, "live_groups": live.groups_with_live(user), "homework": homework,
            "attendance_count": Attendance.objects.filter(student=user, present=True).count(),
            "payments": Payment.objects.filter(student=user).order_by("-period")[:5]})
    groups = StudyGroup.objects.filter(teacher=user).annotate(student_count=Count("students", distinct=True))
    month = timezone.localdate().replace(day=1)
    paid = Payment.objects.filter(teacher=user, period__year=month.year, period__month=month.month).aggregate(total=Sum("amount"))["total"] or 0
    unpaid_count = Payment.objects.filter(teacher=user, period__year=month.year, period__month=month.month, status=Payment.Status.UNPAID).count()
    return render(request, "school/dashboard_teacher.html", {"groups": groups, "students_count": Membership.objects.filter(group__teacher=user).values("student_id").distinct().count(),
        "paid": paid, "unpaid_count": unpaid_count, "homework": Homework.objects.filter(group__teacher=user)[:6], "month": month})


@role_required(User.Role.TEACHER)
def groups(request):
    form = GroupForm(request.POST or None)
    if form.is_valid():
        obj = form.save(commit=False)
        obj.teacher = request.user
        obj.save()
        messages.success(request, "Guruh yaratildi.")
        return redirect("groups")
    return render(request, "school/list_form.html", {"title": "Guruhlar", "items": StudyGroup.objects.filter(teacher=request.user), "form": form,
        "columns": [("name", "Guruh"), ("level", "Daraja"), ("lesson_days", "Dars kunlari"), ("monthly_price", "Oylik to‘lov")], "empty_text": "Hozircha guruh yo‘q."})


@role_required(User.Role.TEACHER)
def students(request):
    form = StudentForm(request.POST or None)
    teacher_groups = StudyGroup.objects.filter(teacher=request.user)
    if form.is_valid():
        student = form.save()
        group_id = request.POST.get("group")
        if group_id:
            group = get_object_or_404(teacher_groups, pk=group_id)
            Membership.objects.get_or_create(group=group, student=student)
        messages.success(request, f"{student.display_name} o‘quvchi sifatida qo‘shildi.")
        return redirect("students")
    roster = User.objects.filter(role=User.Role.STUDENT, study_groups__teacher=request.user).distinct().prefetch_related("study_groups")
    return render(request, "school/students.html", {"title": "O‘quvchilar", "items": roster, "form": form, "groups": teacher_groups})


@role_required(User.Role.TEACHER)
def attendance(request):
    form = AttendanceForm(request.POST or None)
    form.fields["group"].queryset = StudyGroup.objects.filter(teacher=request.user)
    form.fields["student"].queryset = User.objects.filter(role=User.Role.STUDENT, study_groups__teacher=request.user).distinct()
    if form.is_valid():
        record = form.save(commit=False)
        if not record.group.students.filter(pk=record.student_id).exists():
            form.add_error("student", "Bu o‘quvchi tanlangan guruhda yo‘q.")
        else:
            record.save()
            messages.success(request, "Davomat saqlandi.")
            return redirect("attendance")
    rows = Attendance.objects.filter(group__teacher=request.user).select_related("student", "group")[:100]
    return render(request, "school/list_form.html", {"title": "Davomat", "items": rows, "form": form,
        "columns": [("day", "Sana"), ("group", "Guruh"), ("student", "O‘quvchi"), ("present", "Qatnashdi")], "empty_text": "Davomat yozuvlari hali yo‘q."})


@role_required(User.Role.TEACHER)
def homework(request):
    form = HomeworkForm(request.POST or None)
    form.fields["group"].queryset = StudyGroup.objects.filter(teacher=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, "Vazifa yaratildi.")
        return redirect("homework")
    items = Homework.objects.filter(group__teacher=request.user).select_related("group").prefetch_related("submissions")
    return render(request, "school/list_form.html", {"title": "Uy vazifalari", "items": items, "form": form, "kind": "homework",
        "columns": [("title", "Vazifa"), ("group", "Guruh"), ("due_at", "Muddat"), ("submission_count", "Topshiriqlar")], "empty_text": "Vazifalar hali yo‘q."})


@role_required(User.Role.STUDENT)
def student_homework(request):
    items = Homework.objects.filter(group__students=request.user).distinct().select_related("group").prefetch_related("submissions")
    return render(request, "school/student_homework.html", {"title": "Mening vazifalarim", "items": items})


@role_required(User.Role.STUDENT)
def submit_homework(request, pk):
    homework_obj = get_object_or_404(Homework, pk=pk, group__students=request.user)
    submission, _ = Submission.objects.get_or_create(homework=homework_obj, student=request.user)
    form = SubmissionForm(request.POST or None, request.FILES or None, instance=submission)
    if form.is_valid():
        obj = form.save(commit=False)
        obj.submitted_at = timezone.now()
        obj.save()
        messages.success(request, "Javob topshirildi.")
        return redirect("student_homework")
    return render(request, "school/form_page.html", {"form": form, "title": homework_obj.title, "submit_label": "Javobni yuborish"})


@role_required(User.Role.TEACHER)
def review_submission(request, pk):
    submission = get_object_or_404(Submission, pk=pk, homework__group__teacher=request.user)
    form = ReviewForm(request.POST or None, instance=submission)
    if form.is_valid():
        obj = form.save(commit=False)
        obj.reviewed_at = timezone.now()
        obj.save()
        Notification.objects.create(user=submission.student, title="Vazifa baholandi", body=submission.homework.title, link="/my-homework/")
        messages.success(request, "Baho saqlandi.")
        return redirect("homework")
    return render(request, "school/form_page.html", {"form": form, "title": f"{submission.student} — {submission.homework}", "submit_label": "Bahoni saqlash"})


@role_required(User.Role.TEACHER)
def payments(request):
    form = PaymentForm(request.POST or None)
    form.fields["group"].queryset = StudyGroup.objects.filter(teacher=request.user)
    form.fields["student"].queryset = User.objects.filter(role=User.Role.STUDENT, study_groups__teacher=request.user).distinct()
    if form.is_valid():
        obj = form.save(commit=False)
        obj.teacher = request.user
        if obj.status != Payment.Status.UNPAID: obj.paid_at = timezone.now()
        obj.save()
        messages.success(request, "To‘lov yozuvi saqlandi.")
        return redirect("payments")
    items = Payment.objects.filter(teacher=request.user).select_related("group", "student")
    return render(request, "school/list_form.html", {"title": "To‘lovlar", "items": items, "form": form,
        "columns": [("period", "Oy"), ("student", "O‘quvchi"), ("group", "Guruh"), ("amount", "Summa"), ("get_status_display", "Holat")], "empty_text": "To‘lovlar hali yo‘q."})


@role_required(User.Role.STUDENT)
def student_payments(request):
    items = Payment.objects.filter(student=request.user).select_related("group")
    return render(request, "school/list_page.html", {"title": "Mening to‘lovlarim", "items": items,
        "columns": [("period", "Oy"), ("group", "Guruh"), ("amount", "Summa"), ("get_status_display", "Holat")], "empty_text": "To‘lov yozuvi yo‘q."})


@role_required(User.Role.TEACHER)
def materials(request):
    form = MaterialForm(request.POST or None, request.FILES or None)
    form.fields["group"].queryset = StudyGroup.objects.filter(teacher=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, "Material joylandi.")
        return redirect("materials")
    items = Material.objects.filter(group__teacher=request.user).select_related("group")
    return render(request, "school/list_form.html", {"title": "Materiallar", "items": items, "form": form,
        "columns": [("title", "Sarlavha"), ("group", "Guruh"), ("get_kind_display", "Turi"), ("created_at", "Sana")], "empty_text": "Materiallar hali yo‘q."})


@role_required(User.Role.STUDENT)
def student_materials(request):
    items = Material.objects.filter(group__students=request.user).distinct().select_related("group")
    return render(request, "school/list_page.html", {"title": "Dars materiallari", "items": items,
        "columns": [("title", "Sarlavha"), ("group", "Guruh"), ("get_kind_display", "Turi"), ("created_at", "Sana")], "empty_text": "Materiallar hali yo‘q."})


@login_required
def notifications(request):
    if request.method == "POST":
        request.user.notifications.filter(is_read=False).update(is_read=True)
        messages.success(request, "Bildirishnomalar o‘qilgan deb belgilandi.")
        return redirect("notifications")
    return render(request, "school/list_page.html", {"title": "Bildirishnomalar", "items": request.user.notifications.all(),
        "columns": [("title", "Sarlavha"), ("body", "Xabar"), ("created_at", "Vaqt"), ("is_read", "O‘qildi")], "empty_text": "Bildirishnoma yo‘q.", "mark_all": True})


@login_required
def chat(request):
    own_groups = StudyGroup.objects.accessible_to(request.user)
    Conversation.objects.bulk_create([Conversation(group=group) for group in own_groups.filter(conversation__isnull=True)], ignore_conflicts=True)
    conversations = Conversation.objects.visible_to(request.user).select_related("group").prefetch_related("participants", "messages__sender")
    if request.user.role == User.Role.TEACHER:
        recipients = User.objects.filter(role=User.Role.STUDENT, study_groups__teacher=request.user).distinct()
    elif request.user.role == User.Role.STUDENT:
        recipients = User.objects.filter(role=User.Role.TEACHER, teaching_groups__students=request.user).distinct()
    else:
        recipients = User.objects.filter(role=User.Role.TEACHER)
    conversation_form = ConversationForm(request.POST if request.POST.get("action") == "create" else None)
    conversation_form.fields["recipient"].queryset = recipients
    if request.method == "POST" and request.POST.get("action") == "create" and conversation_form.is_valid():
        recipient = conversation_form.cleaned_data["recipient"]
        active = Conversation.objects.create(title=conversation_form.cleaned_data["title"])
        active.participants.add(request.user, recipient)
        return redirect(f"/chat/?c={active.pk}")
    active = None
    conversation_id = request.GET.get("c")
    if conversation_id:
        active = get_object_or_404(conversations, pk=conversation_id)
    elif conversations.exists():
        active = conversations.first()
    form = MessageForm(request.POST or None)
    if request.method == "POST" and active and form.is_valid():
        active.post(request.user, form.cleaned_data["text"])
        return redirect(f"/chat/?c={active.pk}")
    return render(request, "school/chat.html", {"conversations": conversations, "active": active, "form": form, "conversation_form": conversation_form})


@login_required
def settings_page(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if form.is_valid():
        form.save()
        messages.success(request, "Profil saqlandi.")
        return redirect("settings_page")
    return render(request, "school/form_page.html", {"form": form, "title": "Profil sozlamalari", "submit_label": "Saqlash"})


@role_required(User.Role.TEACHER)
def statistics(request):
    groups = StudyGroup.objects.filter(teacher=request.user).annotate(students_count=Count("students", distinct=True), homework_count=Count("homeworks", distinct=True))
    attendances = Attendance.objects.filter(group__teacher=request.user)
    present = attendances.filter(present=True).count()
    total = attendances.count()
    income = Payment.objects.filter(teacher=request.user, status__in=[Payment.Status.PAID, Payment.Status.PARTIAL]).aggregate(total=Sum("amount"))["total"] or 0
    return render(request, "school/statistics.html", {"groups": groups, "present": present, "total": total, "income": income,
        "attendance_rate": round(present * 100 / total) if total else 0})


@role_required(User.Role.STUDENT)
def student_group(request):
    groups = request.user.study_groups.all().prefetch_related("materials", "homeworks")
    attendance = Attendance.objects.filter(student=request.user)
    return render(request, "school/student_group.html", {"groups": groups, "live_groups": live.groups_with_live(request.user), "attendance": attendance[:20]})


@role_required(User.Role.STUDENT)
def student_grades(request):
    submissions = Submission.objects.filter(student=request.user, grade__isnull=False).select_related("homework", "homework__group")
    return render(request, "school/list_page.html", {"title": "Baholarim", "items": submissions,
        "columns": [("homework", "Vazifa"), ("grade", "Baho"), ("comment", "Izoh"), ("reviewed_at", "Tekshirilgan sana")], "empty_text": "Baholangan vazifalar yo‘q."})


@role_required(User.Role.ADMIN)
def admin_teachers(request):
    teachers = User.objects.filter(role=User.Role.TEACHER).annotate(group_count=Count("teaching_groups", distinct=True))
    return render(request, "school/list_page.html", {"title": "O‘qituvchilar", "items": teachers,
        "columns": [("display_name", "O‘qituvchi"), ("phone", "Telefon"), ("center_name", "Markaz"), ("group_count", "Guruhlar")], "empty_text": "O‘qituvchilar yo‘q."})
