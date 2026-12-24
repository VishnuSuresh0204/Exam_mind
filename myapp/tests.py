import json
import shutil
import tempfile

import pymupdf
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from . import ml
from .models import (
    Exam,
    ExamAttempt,
    Login,
    Notification,
    Question,
    StudyMaterial,
    Topic,
    TopicPerformance,
    UserRegistration,
)


def _make_sample_pdf_bytes(text_pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for page_text in text_pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), page_text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


class ExamMindMLAndAPITests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.media_dir)
        self.override.enable()

        self.admin_login = Login.objects.create_user(
            username='admin1',
            email='admin@example.com',
            password='Password123!',
            user_type='Admin',
            is_active=True,
            is_superuser=True,
        )
        self.client = Client()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_dir, ignore_errors=True)

    def _sample_study_text(self) -> list[str]:
        return [
            (
                "1. Database Normalization\n"
                "Database Normalization is the process of structuring a relational database to reduce redundancy. "
                "First Normal Form ensures that every column holds atomic values without repeating groups. "
                "Second Normal Form removes partial dependencies on a composite primary key. "
                "Third Normal Form eliminates transitive dependencies between non-key attributes. "
                "Boyce Codd Normal Form strengthens relational schema integrity for complex candidate keys.\n\n"
                "2. Indexing and Query Optimization\n"
                "Database Indexing creates B-Tree data structures that speed up row lookups dramatically. "
                "Query Optimization selects the lowest cost execution plan using table statistics. "
                "Hash Indexing accelerates exact equality predicates in memory-resident tables. "
                "Covering Indexes allow queries to be answered directly from the index without heap reads."
            )
        ]

    def test_ml_pipeline_segmentation_summary_and_questions(self):
        pdf_bytes = _make_sample_pdf_bytes(self._sample_study_text())
        student_login = Login.objects.create_user(
            username='stu1', email='stu1@example.com', password='Password123!', user_type='User', is_active=True
        )
        profile = UserRegistration.objects.create(login=student_login, name='Student One', email='stu1@example.com')

        material = StudyMaterial.objects.create(
            user=profile,
            title='Database Systems Notes',
            pdf_file=SimpleUploadedFile('db_notes.pdf', pdf_bytes, content_type='application/pdf'),
        )

        result = ml.process_study_material(material, num_mcq=3, num_short=1)
        material.refresh_from_db()

        self.assertEqual(material.status, 'ready')
        self.assertIn('Database Normalization', material.extracted_text)
        self.assertGreaterEqual(result['total_topics'], 2)
        self.assertGreaterEqual(result['questions_created'], 2)

        topics = Topic.objects.filter(material=material)
        for topic in topics:
            self.assertTrue(len(topic.summary) > 20)
            mcqs = Question.objects.filter(topic=topic, question_type='mcq')
            for q in mcqs:
                self.assertIn(q.correct_answer, ('A', 'B', 'C', 'D'))
                opts = [q.option_a, q.option_b, q.option_c, q.option_d]
                self.assertEqual(len(set(opts)), 4)

    def test_end_to_end_api_workflow(self):
        # 1. Student registers via API
        reg_resp = self.client.post(
            '/api/auth/register',
            data=json.dumps({
                'name': 'Alice',
                'username': 'alice',
                'email': 'alice@example.com',
                'phone': '1234567890',
                'address': '123 Main St',
                'password': 'Password123!',
                'confirm_password': 'Password123!',
            }),
            content_type='application/json',
        )
        self.assertEqual(reg_resp.status_code, 201)
        student_id = reg_resp.json()['data']['user']['id']

        # Inactive student cannot log in
        login_blocked = self.client.post(
            '/api/auth/login',
            data=json.dumps({'username': 'alice', 'password': 'Password123!'}),
            content_type='application/json',
        )
        self.assertEqual(login_blocked.status_code, 403)

        # 2. Admin logs in and approves student
        admin_login_resp = self.client.post(
            '/api/auth/login',
            data=json.dumps({'username': 'admin1', 'password': 'Password123!'}),
            content_type='application/json',
        )
        self.assertEqual(admin_login_resp.status_code, 200)

        pending_resp = self.client.get('/api/admin/users/pending')
        self.assertEqual(pending_resp.status_code, 200)
        self.assertEqual(len(pending_resp.json()['data']['users']), 1)

        approve_resp = self.client.post(f'/api/admin/users/{student_id}/approve')
        self.assertEqual(approve_resp.status_code, 200)
        self.client.post('/api/auth/logout')

        # 3. Student logs in
        stu_login_resp = self.client.post(
            '/api/auth/login',
            data=json.dumps({'username': 'alice', 'password': 'Password123!'}),
            content_type='application/json',
        )
        self.assertEqual(stu_login_resp.status_code, 200)

        # 4. Upload PDF and auto-process with ML
        pdf_bytes = _make_sample_pdf_bytes(self._sample_study_text())
        upload_resp = self.client.post(
            '/api/materials',
            data={
                'title': 'DB Lecture PDF',
                'pdf_file': SimpleUploadedFile('lecture.pdf', pdf_bytes, content_type='application/pdf'),
                'auto_process': 'true',
            },
        )
        self.assertEqual(upload_resp.status_code, 201)
        material_id = upload_resp.json()['data']['material']['id']

        topics_resp = self.client.get(f'/api/materials/{material_id}/topics')
        self.assertEqual(topics_resp.status_code, 200)
        topics = topics_resp.json()['data']['topics']
        self.assertGreaterEqual(len(topics), 2)
        topic_ids = [t['id'] for t in topics]

        # Ensure enough MCQs exist for an exam
        for tid in topic_ids:
            self.client.post(
                f'/api/topics/{tid}/generate-questions',
                data=json.dumps({'num_mcq': 3, 'num_short': 1}),
                content_type='application/json',
            )

        total_mcqs = Question.objects.filter(topic_id__in=topic_ids, question_type='mcq').count()
        self.assertGreaterEqual(total_mcqs, 2)

        # 5. Create, start, and submit exam
        exam_resp = self.client.post(
            '/api/exams',
            data=json.dumps({
                'title': 'DB Midterm Practice',
                'topics': topic_ids,
                'question_count': 2,
                'time_limit_minutes': 15,
            }),
            content_type='application/json',
        )
        self.assertEqual(exam_resp.status_code, 201)
        exam_id = exam_resp.json()['data']['exam']['id']

        start_resp = self.client.post(f'/api/exams/{exam_id}/start')
        self.assertEqual(start_resp.status_code, 201)
        attempt_id = start_resp.json()['data']['attempt']['id']
        questions = start_resp.json()['data']['questions']
        self.assertEqual(len(questions), 2)
        self.assertNotIn('correct_answer', questions[0])

        answers_payload = {str(q['id']): 'A' for q in questions}
        submit_resp = self.client.post(
            f'/api/attempts/{attempt_id}/submit',
            data=json.dumps({'answers': answers_payload}),
            content_type='application/json',
        )
        self.assertEqual(submit_resp.status_code, 200)
        self.assertEqual(submit_resp.json()['data']['attempt']['status'], 'completed')

        # 6. Check results, performance, recommendations, notifications
        result_resp = self.client.get(f'/api/attempts/{attempt_id}/result')
        self.assertEqual(result_resp.status_code, 200)
        self.assertEqual(len(result_resp.json()['data']['answers']), 2)

        perf_resp = self.client.get('/api/performance')
        self.assertEqual(perf_resp.status_code, 200)
        self.assertEqual(perf_resp.json()['data']['total_attempts'], 1)
        self.assertIn('readiness', perf_resp.json()['data'])

        rec_resp = self.client.get('/api/performance/recommendations')
        self.assertEqual(rec_resp.status_code, 200)
        self.assertGreaterEqual(len(rec_resp.json()['data']['recommendations']), 1)

        notif_resp = self.client.get('/api/notifications')
        self.assertEqual(notif_resp.status_code, 200)
        self.assertGreaterEqual(len(notif_resp.json()['data']['notifications']), 2)

    def test_html_templates_render_for_all_entities(self):
        # Public pages
        self.assertEqual(self.client.get('/').status_code, 200)
        self.assertEqual(self.client.get('/login').status_code, 200)
        self.assertEqual(self.client.get('/user_registration').status_code, 200)

        # Admin login & pages
        self.client.post('/login', {'username': 'admin1', 'password': 'Password123!'})
        for path in [
            '/admin_home',
            '/view_pending_users',
            '/view_users',
            '/admin_view_materials',
            '/admin_student_performance',
            '/admin_view_attempts',
            '/admin_topic_performance',
            '/admin_view_notifications',
        ]:
            self.assertEqual(self.client.get(path).status_code, 200, f'Failed rendering {path}')
        self.client.get('/logout')

        # Student login & pages
        stu_login = Login.objects.create_user(
            username='bob', email='bob@example.com', password='Password123!', user_type='User', is_active=True
        )
        UserRegistration.objects.create(login=stu_login, name='Bob', email='bob@example.com')
        self.client.post('/login', {'username': 'bob', 'password': 'Password123!'})
        for path in [
            '/user_home',
            '/user_profile',
            '/user_view_materials',
            '/upload_material',
            '/user_view_exams',
            '/create_exam',
            '/exam_history',
            '/user_performance',
            '/revision_recommendations',
            '/user_notifications',
        ]:
            self.assertEqual(self.client.get(path).status_code, 200, f'Failed rendering {path}')

    def test_max_questions_and_no_pdf_artifact_questions(self):
        pdf_bytes = _make_sample_pdf_bytes([
            "Page 1\nlecture.pdf\nPDF\n\n" + self._sample_study_text()[0]
        ])
        stu = Login.objects.create_user(
            username='maxq', email='maxq@example.com', password='Password123!', user_type='User', is_active=True
        )
        profile = UserRegistration.objects.create(login=stu, name='Max Q', email='maxq@example.com')
        material = StudyMaterial.objects.create(
            user=profile,
            title='DB Max Questions',
            pdf_file=SimpleUploadedFile('db_max.pdf', pdf_bytes, content_type='application/pdf'),
        )
        result = ml.process_study_material(material)
        self.assertGreaterEqual(result['questions_created'], 9)
        for q in Question.objects.filter(topic__material=material):
            self.assertNotIn('"PDF"', q.question_text)
            self.assertNotIn('lecture.pdf', q.question_text.lower())
            self.assertNotIn('PDF', [q.option_a, q.option_b, q.option_c, q.option_d])

    def test_textrank_summary_more_than_five_sentences(self):
        long_text = (
            "Retrieval Augmented Generation combines information retrieval with language generation. "
            "Dense vector embeddings map text chunks into semantic coordinate spaces. "
            "Approximate nearest neighbor indexes accelerate similarity search across large corpora. "
            "Context windows receive the top ranked passages before generating grounded answers. "
            "Citation grounding reduces hallucination by anchoring claims to retrieved sources. "
            "Chunk overlap preserves boundary semantics between adjacent document passages. "
            "Hybrid retrieval merges lexical BM25 scoring with semantic vector similarity."
        )
        summary = ml.generate_topic_summary(long_text, max_sentences=3)
        self.assertTrue(len(summary) > 40)
        self.assertLess(len(summary), len(long_text))

    def test_create_exam_under_material(self):
        pdf_bytes = _make_sample_pdf_bytes(self._sample_study_text())
        stu = Login.objects.create_user(
            username='matexam', email='matexam@example.com', password='Password123!', user_type='User', is_active=True
        )
        profile = UserRegistration.objects.create(login=stu, name='Mat Exam', email='matexam@example.com')
        material = StudyMaterial.objects.create(
            user=profile,
            title='Material Exam PDF',
            pdf_file=SimpleUploadedFile('mat_exam.pdf', pdf_bytes, content_type='application/pdf'),
        )
        ml.process_study_material(material)
        self.client.post('/login', {'username': 'matexam', 'password': 'Password123!'})

        resp = self.client.post('/create_exam', {
            'title': 'Material Level Exam',
            'material_id': str(material.id),
            'question_count': '2',
            'time_limit_minutes': '15',
        })
        self.assertEqual(resp.status_code, 302)
        exam = Exam.objects.get(user=profile, title='Material Level Exam')
        self.assertGreaterEqual(exam.topics.count(), 1)
        self.assertTrue(all(t.material_id == material.id for t in exam.topics.all()))

        api_resp = self.client.post(
            '/api/exams',
            data=json.dumps({
                'title': 'API Material Exam',
                'material_id': material.id,
                'question_count': 2,
                'time_limit_minutes': 15,
            }),
            content_type='application/json',
        )
        self.assertEqual(api_resp.status_code, 201)
