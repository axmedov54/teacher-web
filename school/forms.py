from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.utils import timezone
from .models import Attendance, Conversation, Homework, Material, Membership, Payment, StudyGroup, Submission, User


class UzbekFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in list(self.fields.items()):
            if isinstance(field, forms.FileField) and not settings.FILE_UPLOADS:
                del self.fields[name]
            field.widget.attrs.setdefault("class", "input")


class LoginForm(UzbekFormMixin, AuthenticationForm):
    username = forms.CharField(label="Login")
    password = forms.CharField(label="Parol", widget=forms.PasswordInput)


class TeacherSignupForm(UzbekFormMixin, UserCreationForm):
    first_name = forms.CharField(label="Ism")
    last_name = forms.CharField(label="Familiya")
    phone = forms.CharField(label="Telefon", required=False)
    center_name = forms.CharField(label="O‘quv markazi", required=False)
    city = forms.CharField(label="Shahar", required=False)
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "phone", "center_name", "city", "password1", "password2")
        labels = {"username": "Login", "password1": "Parol", "password2": "Parolni takrorlang"}


class GroupForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = StudyGroup
        fields = ("name", "level", "lesson_days", "lesson_time", "monthly_price")
        labels = {"name": "Guruh nomi", "level": "Daraja", "lesson_days": "Dars kunlari", "lesson_time": "Dars vaqti", "monthly_price": "Oylik to‘lov (so‘m)"}
        widgets = {"lesson_time": forms.TimeInput(attrs={"type": "time"})}


class StudentForm(UzbekFormMixin, forms.ModelForm):
    password = forms.CharField(label="Boshlang‘ich parol", widget=forms.PasswordInput)
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "phone", "parent_phone")
        labels = {"username": "Login", "first_name": "Ism", "last_name": "Familiya", "phone": "Telefon", "parent_phone": "Ota-ona telefoni"}
    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = User.Role.STUDENT
        user.set_password(self.cleaned_data["password"])
        if commit: user.save()
        return user


class HomeworkForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = Homework
        fields = ("group", "title", "description", "due_at")
        labels = {"group": "Guruh", "title": "Vazifa nomi", "description": "Topshiriq", "due_at": "Muddat"}
        widgets = {"due_at": forms.DateTimeInput(attrs={"type": "datetime-local"})}


class SubmissionForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = Submission
        fields = ("text", "attachment")
        labels = {"text": "Javob", "attachment": "Fayl biriktirish"}
        widgets = {"text": forms.Textarea(attrs={"rows": 5})}


class ReviewForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = Submission
        fields = ("grade", "comment")
        labels = {"grade": "Baho (0–100)", "comment": "Izoh"}
        widgets = {"comment": forms.Textarea(attrs={"rows": 3})}
    def clean_grade(self):
        value = self.cleaned_data["grade"]
        if value is not None and value > 100: raise forms.ValidationError("Baho 100 dan oshmasligi kerak.")
        return value


class AttendanceForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = Attendance
        fields = ("group", "student", "day", "present", "note")
        labels = {"group": "Guruh", "student": "O‘quvchi", "day": "Sana", "present": "Darsda qatnashdi", "note": "Izoh"}
        widgets = {"day": forms.DateInput(attrs={"type": "date"})}


class PaymentForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = Payment
        fields = ("group", "student", "period", "amount", "status")
        labels = {"group": "Guruh", "student": "O‘quvchi", "period": "Oy", "amount": "To‘lov (so‘m)", "status": "Holat"}
        widgets = {"period": forms.DateInput(attrs={"type": "date"})}
    def clean_period(self):
        return self.cleaned_data["period"].replace(day=1)


class MaterialForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = Material
        fields = ("group", "kind", "title", "description", "file", "url")
        labels = {"group": "Guruh", "kind": "Turi", "title": "Sarlavha", "description": "Tavsif", "file": "Fayl", "url": "Havola"}


class MessageForm(UzbekFormMixin, forms.Form):
    text = forms.CharField(label="Xabar", max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))


class ConversationForm(UzbekFormMixin, forms.Form):
    title = forms.CharField(label="Suhbat nomi", max_length=160, required=False)
    recipient = forms.ModelChoiceField(label="Suhbatdosh", queryset=User.objects.none())


class ProfileForm(UzbekFormMixin, forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "phone", "center_name", "city", "language", "theme")
        labels = {"first_name": "Ism", "last_name": "Familiya", "phone": "Telefon", "center_name": "Markaz", "city": "Shahar", "language": "Til", "theme": "Mavzu"}
