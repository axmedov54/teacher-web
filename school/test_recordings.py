from unittest.mock import patch

from django.test import override_settings
from django.urls import reverse

from . import recordings, tests
from .models import LiveRecording, RecordingView, StudyGroup

S3 = {"endpoint": "https://s3.test", "region": "eu", "key": "key", "secret": "secret", "bucket": "videos"}


@override_settings(RECORDING_S3=S3, RECORDING_STORAGE_LIMIT=1000, RECORDING_TRAFFIC_LIMIT=250)
class RecordingTests(tests.LiveLessonTests):
    """Jonli dars testlari yozib olish yoqilganda ham o‘tishi kerak, shuning uchun ular meros olinadi."""

    def setUp(self):
        super().setUp()
        self.parts = [{"PartNumber": 1, "ETag": "a", "Size": 60}, {"PartNumber": 2, "ETag": "b", "Size": 40}]
        self.storage = patch("school.recordings._s3", side_effect=self.s3).start()
        self.addCleanup(patch.stopall)

    def s3(self, method, **params):
        return {"create_multipart_upload": {"UploadId": "up"}, "list_parts": {"Parts": self.parts},
                "generate_presigned_url": "https://s3.test/signed"}.get(method)

    def storage_methods(self):
        return [call.args[0] for call in self.storage.call_args_list]

    def record(self, lesson):
        self.client.force_login(lesson.group.teacher)
        response = self.client.post(reverse("recording_start", args=[lesson.pk]), {"type": "video/webm"})
        self.assertEqual(response.status_code, 201)
        return LiveRecording.objects.get(pk=response.json()["id"])

    def post(self, user, name, recording, data=None):
        self.client.force_login(user)
        return self.client.post(reverse(name, args=[recording.pk]), data or {})

    def watch(self, user, recording):
        self.client.force_login(user)
        return self.client.get(reverse("recording_watch", args=[recording.pk]))

    def test_recording_is_saved_when_the_lesson_ends(self):
        lesson = self.start()
        recording = self.record(lesson)
        self.assertTrue(self.call(self.student, "live_state", lesson).json()["recording"])
        self.assertEqual(self.post(self.teacher, "recording_part", recording, {"number": "1"}).json()["url"], "https://s3.test/signed")
        self.client.force_login(self.student)
        self.assertNotContains(self.client.get(reverse("recording_list")), str(recording.pk))
        # Brauzer `finish` so‘rovini yubora olmagan bo‘lsa ham darsni tugatish yozuvni yig‘adi.
        self.assertRedirects(self.call(self.teacher, "live_end", lesson), reverse("recording_list"))
        recording.refresh_from_db()
        self.assertEqual((recording.status, recording.size), (LiveRecording.Status.READY, 100))
        self.assertContains(self.watch(self.student, recording), "https://s3.test/signed")
        self.assertEqual(self.post(self.teacher, "recording_part", recording, {"number": "3"}).status_code, 410)

    def test_other_groups_and_students_cannot_touch_a_recording(self):
        lesson = self.start()
        recording = self.record(lesson)
        for name in ("recording_part", "recording_finish", "recording_delete"):
            self.assertEqual(self.post(self.other_teacher, name, recording, {"number": "1"}).status_code, 404)
            self.assertEqual(self.post(self.student, name, recording, {"number": "1"}).status_code, 403)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(reverse("recording_start", args=[lesson.pk]), {"type": "video/webm"}).status_code, 403)
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.post(reverse("recording_start", args=[lesson.pk]), {"type": "video/webm"}).status_code, 404)
        self.call(self.teacher, "live_end", lesson)
        for user in (self.other_teacher, self.other_student):
            self.assertEqual(self.watch(user, recording).status_code, 404)
            self.assertNotContains(self.client.get(reverse("recording_list")), str(recording.pk))
        self.client.logout()
        self.assertEqual(self.client.get(reverse("recording_watch", args=[recording.pk])).status_code, 302)

    def test_reload_keeps_the_first_part_and_bad_input_is_refused(self):
        lesson = self.start()
        first, second = self.record(lesson), self.record(lesson)
        first.refresh_from_db()
        self.assertEqual((first.status, second.status), (LiveRecording.Status.READY, LiveRecording.Status.UPLOADING))
        for number in ("0", "10001", "x", ""):
            self.assertEqual(self.post(self.teacher, "recording_part", second, {"number": number}).status_code, 400)
        self.assertEqual(self.client.post(reverse("recording_start", args=[lesson.pk]), {"type": "text/html"}).status_code, 400)

    def test_empty_recording_is_dropped(self):
        lesson = self.start()
        self.record(lesson)
        self.parts = []
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.call(self.teacher, "live_end", lesson), reverse("live_index"))
        self.assertFalse(LiveRecording.objects.exists())
        self.assertIn("abort_multipart_upload", self.storage_methods())

    def test_storage_failure_never_blocks_ending_and_is_finished_later(self):
        lesson = self.start()
        recording = self.record(lesson)
        self.storage.side_effect = recordings.RecordingError("xato")
        self.call(self.teacher, "live_end", lesson)
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, "ENDED")
        self.storage.side_effect = self.s3
        self.assertContains(self.client.get(reverse("recording_list")), str(recording.pk))

    def test_limits(self):
        lesson = self.start()
        recording = self.record(lesson)
        self.call(self.teacher, "live_end", lesson)
        self.assertEqual([self.watch(self.student, recording).status_code for _ in range(3)], [200, 200, 302])
        self.post(self.teacher, "recording_delete", recording)
        self.assertEqual((LiveRecording.objects.count(), RecordingView.objects.count()), (0, 2))  # trafik hisobi saqlanadi
        lesson = self.start()
        LiveRecording.objects.create(lesson=lesson, key="big", upload_id="x", size=1000, status=LiveRecording.Status.READY)
        response = self.client.post(reverse("recording_start", args=[lesson.pk]), {"type": "video/webm"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("to‘lgan", response.json()["error"])

    def test_deleting_removes_the_file(self):
        lesson = self.start()
        recording = self.record(lesson)
        self.call(self.teacher, "live_end", lesson)
        self.storage.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            StudyGroup.objects.get(pk=self.group.pk).delete()
        self.assertIn("delete_object", self.storage_methods())
        self.assertFalse(LiveRecording.objects.filter(pk=recording.pk).exists())
