from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import jwt
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import live
from .models import Conversation, LiveLesson, Membership, StudyGroup, User

SECRET = "test-secret-that-is-long-enough-for-hs256"


@override_settings(LIVEKIT_URL="ws://livekit.test", LIVEKIT_API_URL="http://livekit.test", LIVEKIT_API_KEY="key", LIVEKIT_API_SECRET=SECRET)
class LiveLessonTests(TestCase):
    def setUp(self):
        patcher = patch("school.live._call")
        self.livekit = patcher.start()
        self.addCleanup(patcher.stop)
        self.teacher, self.group, self.student = self.make_group("1")
        self.other_teacher, self.other_group, self.other_student = self.make_group("2")

    def make_group(self, suffix):
        teacher = User.objects.create_user(f"teacher{suffix}", role=User.Role.TEACHER)
        student = User.objects.create_user(f"student{suffix}", role=User.Role.STUDENT)
        group = StudyGroup.objects.create(teacher=teacher, name=f"Guruh-{suffix}")
        Membership.objects.create(group=group, student=student)
        return teacher, group, student

    def start(self, group=None):
        group = group or self.group
        self.client.force_login(group.teacher)
        self.client.post(reverse("live_start", args=[group.pk]))
        return group.live_lessons.get(status=LiveLesson.Status.LIVE)

    def call(self, user, name, lesson, data=None):
        self.client.force_login(user)
        url = reverse(name, args=[lesson.pk])
        return self.client.get(url) if name in ("live_room", "live_state") else self.client.post(url, data or {})

    def claims(self, user, lesson):
        return jwt.decode(self.call(user, "live_token", lesson).json()["token"], SECRET, algorithms=["HS256"])

    def livekit_methods(self):
        return [call.args[0] for call in self.livekit.call_args_list]

    def test_token_is_short_lived_and_bound_to_the_lesson_room(self):
        lesson = self.start()
        claims = self.claims(self.student, lesson)
        self.assertEqual(claims["video"]["room"], lesson.room_name)
        self.assertFalse(claims["video"]["canPublish"])
        self.assertFalse(claims["video"]["canPublishData"])
        self.assertNotIn("roomAdmin", claims["video"])
        self.assertLessEqual(claims["exp"] - claims["nbf"], 120)
        self.assertTrue(self.claims(self.teacher, lesson)["video"]["canPublish"])

    def test_outsiders_cannot_reach_a_lesson_even_with_its_id(self):
        lesson = self.start()
        admin = User.objects.create_user("admin", role=User.Role.ADMIN)
        loner = User.objects.create_user("loner", role=User.Role.STUDENT)
        for user in (self.other_student, self.other_teacher, admin, loner):
            for name in ("live_room", "live_token", "live_state", "live_message"):
                with self.subTest(user=user.username, view=name):
                    self.assertEqual(self.call(user, name, lesson, {"text": "salom"}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.post(reverse("live_token", args=[lesson.pk])).status_code, 302)

    def test_only_the_groups_own_teacher_can_start_and_end(self):
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.post(reverse("live_start", args=[self.group.pk])).status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(reverse("live_start", args=[self.group.pk])).status_code, 403)
        lesson = self.start()
        self.assertEqual(self.call(self.other_teacher, "live_end", lesson).status_code, 404)
        self.assertEqual(self.call(self.student, "live_end", lesson).status_code, 403)
        lesson.refresh_from_db()
        self.assertTrue(lesson.is_active)

    def test_groups_run_in_parallel_in_separate_rooms(self):
        first, second = self.start(), self.start(self.other_group)
        self.assertNotEqual(first.room_name, second.room_name)
        self.assertEqual(self.claims(self.student, first)["video"]["room"], first.room_name)
        self.assertEqual(self.claims(self.other_student, second)["video"]["room"], second.room_name)

    def test_listings_show_only_own_live_lessons(self):
        lesson = self.start()
        for name in ("live_index", "live_status", "dashboard", "student_group"):
            with self.subTest(view=name):
                self.client.force_login(self.student)
                self.assertContains(self.client.get(reverse(name)), reverse("live_room", args=[lesson.pk]))
                self.client.force_login(self.other_student)
                response = self.client.get(reverse(name))
                self.assertNotContains(response, str(lesson.pk))
                self.assertNotContains(response, self.group.name)

    def test_ending_closes_access_for_everyone(self):
        lesson = self.start()
        self.call(self.teacher, "live_end", lesson)
        self.assertIn("delete_room", self.livekit_methods())
        for user in (self.student, self.teacher):
            self.assertEqual(self.call(user, "live_token", lesson).status_code, 410)
            self.assertEqual(self.call(user, "live_state", lesson).status_code, 410)
        self.assertRedirects(self.call(self.student, "live_room", lesson), reverse("live_index"))
        self.assertNotContains(self.client.get(reverse("live_index")), str(lesson.pk))

    def test_removed_student_is_disconnected_and_refused(self):
        lesson = self.start()
        with self.captureOnCommitCallbacks(execute=True):
            self.group.students.remove(self.student)
        method, request = self.livekit.call_args.args
        self.assertEqual((method, request.room, request.identity), ("remove_participant", lesson.room_name, f"user-{self.student.pk}"))
        self.assertEqual(self.call(self.student, "live_token", lesson).status_code, 404)

    def test_heartbeat_removes_anyone_who_is_not_in_the_group(self):
        lesson = self.start()
        LiveLesson.objects.filter(pk=lesson.pk).update(teacher_seen_at=timezone.now() - timedelta(minutes=1))
        allowed = [live.participant_identity(user.pk) for user in (self.teacher, self.student)]
        outsider = live.participant_identity(self.other_student.pk)
        self.livekit.reset_mock()
        self.livekit.side_effect = lambda method, request: SimpleNamespace(
            participants=[SimpleNamespace(identity=identity) for identity in [*allowed, outsider]])
        self.call(self.teacher, "live_state", lesson)
        removed = [call.args[1].identity for call in self.livekit.call_args_list if call.args[0] == "remove_participant"]
        self.assertEqual(removed, [outsider])

    def test_starting_twice_returns_the_same_lesson(self):
        self.assertEqual(self.start(), self.start())
        self.assertEqual(LiveLesson.objects.count(), 1)

    def test_failed_livekit_start_leaves_no_lesson(self):
        self.livekit.side_effect = TimeoutError
        self.client.force_login(self.teacher)
        response = self.client.post(reverse("live_start", args=[self.group.pk]), follow=True)
        self.assertContains(response, "Dars boshlanmadi")
        self.assertFalse(LiveLesson.objects.exists())

    def test_abandoned_lesson_expires_and_teacher_heartbeat_keeps_it_alive(self):
        lesson = self.start()
        LiveLesson.objects.filter(pk=lesson.pk).update(teacher_seen_at=timezone.now() - timedelta(minutes=5))
        self.assertEqual(self.call(self.student, "live_state", lesson).status_code, 200)
        lesson.refresh_from_db()
        self.assertLess(lesson.teacher_seen_at, timezone.now() - timedelta(minutes=4))
        self.call(self.teacher, "live_state", lesson)
        lesson.refresh_from_db()
        self.assertGreater(lesson.teacher_seen_at, timezone.now() - timedelta(minutes=1))
        LiveLesson.objects.filter(pk=lesson.pk).update(teacher_seen_at=timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.call(self.student, "live_token", lesson).status_code, 410)
        self.client.get(reverse("live_index"))
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, LiveLesson.Status.ENDED)
        self.assertNotEqual(self.start(), lesson)

    def test_group_chat_is_shared_within_the_group_only(self):
        lesson = self.start()
        self.assertEqual(self.call(self.student, "live_message", lesson, {"text": "Savolim bor"}).status_code, 201)
        received = self.call(self.teacher, "live_state", lesson).json()["messages"]
        self.assertEqual([item["text"] for item in received], ["Savolim bor"])
        self.assertContains(self.client.get(reverse("chat")), "Savolim bor")

        conversation = Conversation.objects.get(group=self.group)
        for user in (self.other_student, self.other_teacher):
            self.client.force_login(user)
            self.assertNotContains(self.client.get(reverse("chat")), "Savolim bor")
            self.assertEqual(self.client.get(reverse("chat"), {"c": conversation.pk}).status_code, 404)
            self.assertEqual(self.client.post(f"{reverse('chat')}?c={conversation.pk}", {"text": "x"}).status_code, 404)
        self.group.students.remove(self.student)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("chat"), {"c": conversation.pk}).status_code, 404)

    def test_private_chat_still_works(self):
        self.client.force_login(self.student)
        response = self.client.post(reverse("chat"), {"action": "create", "title": "Shaxsiy", "recipient": self.teacher.pk})
        self.client.post(response.url, {"text": "Salom ustoz"})
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(response.url), "Salom ustoz")
        self.client.force_login(self.other_student)
        self.assertEqual(self.client.get(response.url).status_code, 404)

    def test_unconfigured_livekit_is_reported(self):
        with override_settings(LIVEKIT_API_KEY=""):
            with self.assertRaises(live.LiveError):
                live.start_lesson(self.group)


@override_settings(CANONICAL_HOST="maktab.example", DEPLOYMENT_HOSTS={"eski-deploy.example"}, ALLOWED_HOSTS=["maktab.example", "eski-deploy.example"])
class CanonicalHostTests(TestCase):
    def test_temporary_address_redirects_to_the_main_site(self):
        response = self.client.get("/live/?a=1", headers={"host": "eski-deploy.example"})
        self.assertRedirects(response, "https://maktab.example/live/?a=1", fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("login"), headers={"host": "maktab.example"}).status_code, 200)
