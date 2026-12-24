"""Management command to populate ExamMind with realistic sample students,
generated study PDFs, ML-extracted topics/summaries/questions, exams,
random exam attempts/marks, topic performance, and notifications.
"""

from __future__ import annotations

import random
from datetime import timedelta

import pymupdf
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from myapp import ml
from myapp.models import (
    Exam,
    ExamAnswer,
    ExamAttempt,
    Login,
    Notification,
    Question,
    StudyMaterial,
    Topic,
    TopicPerformance,
    UserRegistration,
)


STUDY_PDF_CONTENT = {
    'Database Management Systems': (
        "1. Relational Model and Keys\n"
        "A Relational Database organizes data into structured tables called relations with rows and columns. "
        "A Primary Key uniquely identifies every tuple in a relation and cannot contain null values. "
        "A Foreign Key establishes referential integrity by referencing the primary key of another relation. "
        "Candidate Keys are minimal superkeys capable of uniquely identifying each record in a table. "
        "Entity Integrity guarantees that no primary key attribute holds a missing or undefined value.\n\n"
        "2. Database Normalization\n"
        "Database Normalization reduces data redundancy and prevents insertion, update, and deletion anomalies. "
        "First Normal Form requires that every attribute stores atomic values without repeating groups. "
        "Second Normal Form eliminates partial dependencies where a non-key column depends on part of a composite key. "
        "Third Normal Form removes transitive dependencies between non-prime attributes. "
        "Boyce Codd Normal Form enforces that every determinant in a functional dependency is a superkey.\n\n"
        "3. Indexing and Query Optimization\n"
        "Database Indexing builds balanced B-Tree structures that accelerate record retrieval on large tables. "
        "Query Optimization evaluates execution plans using table statistics to minimize disk input and output. "
        "Hash Indexing provides constant-time lookup for exact equality predicates in memory. "
        "Covering Indexes satisfy queries entirely from index pages without accessing the underlying heap."
    ),
    'Operating Systems': (
        "1. Process Scheduling\n"
        "Process Scheduling allocates central processing unit time among ready processes in memory. "
        "Round Robin Scheduling assigns a fixed time quantum to each process in a circular queue. "
        "Shortest Job First minimizes average waiting time by executing the smallest burst time first. "
        "Multilevel Feedback Queue dynamically adjusts process priorities based on observed execution behavior. "
        "Context Switching saves the current process control block and restores the next process state.\n\n"
        "2. Virtual Memory and Paging\n"
        "Virtual Memory separates logical addresses used by programs from physical memory frames. "
        "Demand Paging loads memory pages into physical frames only when a page fault occurs. "
        "The Translation Lookaside Buffer caches recent virtual-to-physical page translations for speed. "
        "Least Recently Used replacement evicts the page that has remained unreferenced for the longest duration. "
        "Thrashing happens when excessive paging consumes more time than actual instruction execution.\n\n"
        "3. Deadlocks and Synchronization\n"
        "A Deadlock occurs when processes wait indefinitely for resources held by each other. "
        "Mutual Exclusion, Hold and Wait, No Preemption, and Circular Wait are the four Coffman conditions. "
        "Semaphores coordinate concurrent access to shared critical sections using atomic wait and signal operations. "
        "Banker Algorithm checks resource allocation states to guarantee deadlock avoidance."
    ),
    'Machine Learning Fundamentals': (
        "1. Supervised Learning and Regression\n"
        "Supervised Learning trains predictive models from labeled input-output example pairs. "
        "Linear Regression models continuous target variables using a weighted linear combination of features. "
        "Logistic Regression estimates class probabilities using the sigmoid activation function. "
        "Gradient Descent iteratively updates model parameters in the opposite direction of the loss gradient. "
        "Regularization adds penalty terms such as Ridge or Lasso to prevent overfitting on noisy data.\n\n"
        "2. Decision Trees and Ensembles\n"
        "Decision Trees partition feature space recursively using impurity metrics like Gini or Entropy. "
        "Random Forest combines multiple bootstrap-aggregated trees to reduce prediction variance. "
        "Gradient Boosting builds sequential trees where each new tree corrects residual errors. "
        "Cross Validation splits training data into folds to estimate generalization performance reliably.\n\n"
        "3. Unsupervised Learning and Clustering\n"
        "Unsupervised Learning discovers hidden structure in unlabeled datasets without target labels. "
        "K-Means Clustering partitions observations into clusters by minimizing within-cluster variance. "
        "Principal Component Analysis projects high-dimensional features onto orthogonal directions of maximum variance. "
        "Silhouette Score measures how similar an object is to its own cluster compared to neighboring clusters."
    ),
    'Python Programming': (
        "1. Data Structures and Comprehensions\n"
        "Python Lists are mutable ordered sequences supporting dynamic resizing and slicing. "
        "Dictionaries store key-value pairs using hash tables for average constant-time lookup. "
        "Sets maintain unique unordered elements and support mathematical union and intersection operations. "
        "List Comprehensions provide a concise syntax for transforming and filtering iterable collections. "
        "Tuples are immutable sequences often used for fixed records and dictionary keys.\n\n"
        "2. Functions and Object Oriented Programming\n"
        "Decorators wrap existing functions to extend behavior without modifying source definitions. "
        "Generators produce values lazily using the yield keyword to conserve memory on large streams. "
        "Inheritance allows subclasses to reuse and override methods defined in parent classes. "
        "Polymorphism enables different classes to respond uniformly to a shared method interface."
    ),
}


def _build_pdf_bytes(title: str, body: str) -> bytes:
    doc = pymupdf.open()
    for section in body.split('\n\n'):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 545, 790), f"{title}\n\n{section}", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


class Command(BaseCommand):
    help = 'Seed ExamMind with students, PDFs, ML-generated topics/questions, exams, and random marks.'

    def handle(self, *args, **options):
        rng = random.Random(2026)

        # Ensure existing superuser has Admin user_type
        Login.objects.filter(is_superuser=True, user_type='').update(user_type='Admin')

        students_spec = [
            {
                'username': 'rahul',
                'name': 'Rahul Sharma',
                'email': 'rahul@exammind.edu',
                'phone': '9876543210',
                'address': '12 MG Road, Bengaluru',
                'is_active': True,
                'materials': ['Database Management Systems', 'Operating Systems'],
                'target_accuracy': 0.78,
            },
            {
                'username': 'priya',
                'name': 'Priya Nair',
                'email': 'priya@exammind.edu',
                'phone': '9876501234',
                'address': '45 Anna Salai, Chennai',
                'is_active': True,
                'materials': ['Machine Learning Fundamentals', 'Python Programming'],
                'target_accuracy': 0.55,
            },
            {
                'username': 'arjun',
                'name': 'Arjun Menon',
                'email': 'arjun@exammind.edu',
                'phone': '9845098450',
                'address': '78 Marine Drive, Kochi',
                'is_active': True,
                'materials': ['Database Management Systems', 'Python Programming'],
                'target_accuracy': 0.85,
            },
            {
                'username': 'neha',
                'name': 'Neha Verma',
                'email': 'neha@exammind.edu',
                'phone': '9811122233',
                'address': '22 Park Street, Kolkata',
                'is_active': False,  # Pending admin approval
                'materials': [],
                'target_accuracy': 0.7,
            },
        ]

        created_students = 0
        created_materials = 0
        created_exams = 0
        created_attempts = 0

        for spec in students_spec:
            login_user, login_created = Login.objects.get_or_create(
                username=spec['username'],
                defaults={
                    'email': spec['email'],
                    'user_type': 'User',
                    'view_pass': 'Password123!',
                    'is_active': spec['is_active'],
                },
            )
            if login_created:
                login_user.set_password('Password123!')
                login_user.save()
            elif not login_user.view_pass:
                login_user.view_pass = 'Password123!'
                login_user.save(update_fields=['view_pass'])

            profile, profile_created = UserRegistration.objects.get_or_create(
                login=login_user,
                defaults={
                    'name': spec['name'],
                    'email': spec['email'],
                    'phone': spec['phone'],
                    'address': spec['address'],
                },
            )
            if profile_created:
                created_students += 1

            if not spec['is_active']:
                continue

            # Create & process PDFs for this student
            student_topics = []
            for mat_title in spec['materials']:
                material = StudyMaterial.objects.filter(user=profile, title=mat_title).first()
                if not material:
                    pdf_bytes = _build_pdf_bytes(mat_title, STUDY_PDF_CONTENT[mat_title])
                    filename = f"{spec['username']}_{mat_title.lower().replace(' ', '_')}.pdf"
                    material = StudyMaterial.objects.create(
                        user=profile,
                        title=mat_title,
                        pdf_file=ContentFile(pdf_bytes, name=filename),
                        status='uploaded',
                    )
                    ml.process_study_material(material, num_mcq=4, num_short=2)
                    created_materials += 1

                student_topics.extend(list(Topic.objects.filter(material=material)))

            if not student_topics:
                continue

            # Create 2 exams per active student if not already created
            if Exam.objects.filter(user=profile).count() == 0:
                for exam_idx in range(1, 3):
                    chosen_topics = student_topics if exam_idx == 1 else student_topics[: max(2, len(student_topics) // 2)]
                    available_mcqs = list(
                        Question.objects.filter(topic__in=chosen_topics, question_type='mcq').distinct()
                    )
                    if not available_mcqs:
                        continue
                    q_count = min(len(available_mcqs), rng.randint(4, 8))
                    exam = Exam.objects.create(
                        user=profile,
                        title=f"{spec['materials'][0]} Practice Exam {exam_idx}",
                        question_count=q_count,
                        time_limit_minutes=20,
                    )
                    exam.topics.set(chosen_topics)
                    created_exams += 1

                    # Create 1-2 completed attempts with varied random marks per topic
                    num_attempts = 2 if exam_idx == 1 else 1
                    for att_i in range(num_attempts):
                        sampled_qs = rng.sample(available_mcqs, q_count)
                        completed_time = timezone.now() - timedelta(days=rng.randint(1, 10), hours=att_i * 3)
                        attempt = ExamAttempt.objects.create(
                            exam=exam,
                            user=profile,
                            total_marks=q_count,
                            status='completed',
                            completed_at=completed_time,
                        )
                        score = 0
                        for q in sampled_qs:
                            # Vary accuracy per topic so students get realistic weak & strong topics
                            topic_bias = 0.35 if (q.topic_id % 2 == 0 and spec['target_accuracy'] < 0.8) else spec['target_accuracy']
                            is_correct = rng.random() < topic_bias
                            if is_correct:
                                selected = q.correct_answer
                                score += 1
                            else:
                                wrong_choices = [opt for opt in ('A', 'B', 'C', 'D') if opt != q.correct_answer]
                                selected = rng.choice(wrong_choices)
                            ExamAnswer.objects.create(
                                attempt=attempt,
                                question=q,
                                selected_answer=selected,
                                is_correct=is_correct,
                            )

                        attempt.score = score
                        attempt.percentage = round((score / q_count) * 100, 2) if q_count else 0
                        attempt.save()

                        ml.update_topic_performance(profile, attempt)
                        feedback, tips = ml.generate_attempt_feedback_and_tips(
                            profile,
                            attempt,
                            topic_ids={q.topic_id for q in sampled_qs},
                        )
                        attempt.feedback = feedback
                        attempt.revision_tips = tips
                        attempt.save(update_fields=['feedback', 'revision_tips'])

                        Notification.objects.create(
                            user=profile,
                            title='Examination Completed',
                            message=f'You scored {score}/{q_count} ({attempt.percentage}%) in {exam.title}.',
                        )
                        created_attempts += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded: {created_students} students, {created_materials} PDFs, "
                f"{Topic.objects.count()} total topics, {Question.objects.count()} total questions, "
                f"{created_exams} exams, {created_attempts} attempts."
            )
        )
